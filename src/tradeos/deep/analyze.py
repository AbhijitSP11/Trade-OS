"""Gemini reads your company documents section by section and writes an analyst-style report.

How a report is made:
  1. numbers.py works out the tables (annual and quarterly results, margins, growth, cash flow,
     shareholding, valuation, the industry comparison). Gemini never computes a number.
  2. One Gemini call per section of the analyst template in sections.py (business, financials,
     guidance and track record, governance, balance sheet, outlook). Each call gets only the pages
     that section needs (the annual report's MD&A for the business, its related party and auditor
     pages for governance...), the tables it needs, and a minimum length.
  3. A synthesis call reads the sections and writes the front page: verdict, executive summary,
     bull / base / bear cases.

Material labels in the prompts:
  D1..Dn   the kept pages of each document, oldest first, each page marked [p.N]
  TABLES   the tables from step 1;  NUM  price, rule score, indicators, headlines
  EARLIER  guidance recorded in this stock's previous report, so promises can be checked even
           after the old PDFs are gone

Checks on every answer: a citation to a page Gemini was not given is marked unchecked, and every
quote is searched for in the PDF text of the page it cites (verified, found on another page, or
not found).

Model: the strongest Pro model your key can use (listed from the API), falling back to the
YouTube Flash model when Pro is not on your plan or its limit is used up.
"""
from __future__ import annotations

import base64
import json
import re
import threading
import time
from typing import Any

import requests

from ..config import Settings
from ..youtube import sources
from . import numbers, pdftext, store
from .sections import (CONFIDENCE, ROLE, CITES, SECTION_PROMPT, SECTIONS, SYNTHESIS_PROMPT, PROMISE_STATUS, TONES,
                       VERDICTS, extra_rules, shape)

DEFAULTS = {"gemini_model": "", "prefer_pro": True, "section_max_chars": 160_000, "max_prompt_chars": 450_000,
            "inline_pdf_max_mb": 14}
MODELS_URL = "https://generativelanguage.googleapis.com/v1beta/models"


def settings(st: Settings) -> dict:
    from ..youtube.store import settings as yt
    s = {**DEFAULTS, **st.section("deep_research")}
    s["fallback_model"] = yt(st)["gemini_model"]
    return s


# ---- what Trade OS already knows -------------------------------------------------------------

def _num(v):
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return None if f != f else round(f, 3)


def context(st: Settings, symbol: str) -> dict:
    """Price, rule score, indicators, Upstox statements and headlines. Each part is optional."""
    out: dict[str, Any] = {"symbol": symbol}
    try:
        from ..rules.watchlist import stock_detail
        d = stock_detail(st, symbol)
        out.update({"company": d.get("company"), "sector": d.get("sector"), "date": d.get("date"), "close": d.get("close"),
                    "rule_score": d.get("score"), "rule_verdict": d.get("verdict"), "rule_reason": d.get("reason")})
    except Exception:  # noqa: BLE001 - no prices stored yet is fine
        pass
    try:
        from ..screener.engine import cached_screen
        scr = cached_screen(st)
        row = scr[scr["symbol"] == symbol]
        if not row.empty:
            tech = {k: _num(v) for k, v in row.iloc[0].to_dict().items() if _num(v) is not None}
            keys = [k for k in tech if any(w in k for w in ("rsi", "ema", "sma", "ret_", "vol", "high_52", "low_52", "from_52",
                                                             "adx", "atr", "rs_", "deliv", "macd", "close"))]
            out["indicators"] = {k: tech[k] for k in keys[:45]}
    except Exception:  # noqa: BLE001
        pass
    try:
        from ..data.store import Store
        from ..rules.upstox_fundamentals import FACTS
        facts = Store(st.data_dir).read_table(FACTS)
        if facts is not None and not facts.empty:
            f = facts[facts["symbol"] == symbol]
            stmts: dict[str, dict] = {}
            f = f.assign(basis=f["basis"].fillna("")) if "basis" in f else f.assign(basis="")
            for (ep0, basis, item), g in f.groupby(["endpoint", "basis", "item"]):
                ep = f"{ep0} ({basis})" if basis else ep0
                g = g.sort_values("period").tail(8)
                vals = {p.strftime("%b %Y"): _num(v) for p, v in zip(g["period"], g["value"]) if _num(v) is not None}
                if vals:
                    stmts.setdefault(ep, {})[item] = vals
            if stmts:
                out["upstox_statements"] = {ep: dict(list(items.items())[:60]) for ep, items in stmts.items()}
    except Exception:  # noqa: BLE001
        pass
    try:
        from ..rules.fundamentals import load_fundamentals
        fd = load_fundamentals(st)
        if not fd.empty:
            r = fd[fd["symbol"] == symbol]
            if not r.empty:
                out["fundamentals_latest"] = {k: (_num(v) if _num(v) is not None else v) for k, v in r.iloc[0].to_dict().items()
                                              if v is not None and v == v and k != "symbol"}
    except Exception:  # noqa: BLE001
        pass
    try:
        from ..news.store import news_view
        nv = news_view(st, symbol, days=45)
        out["headlines"] = [{"date": str(i.get("published", ""))[:10], "title": i.get("title"), "source": i.get("source")}
                            for i in nv.get("items", [])[:15]]
    except Exception:  # noqa: BLE001
        pass
    return out


def _compact(obj) -> str:
    return json.dumps(obj, ensure_ascii=False, default=str, separators=(",", ":"))


# ---- the documents ---------------------------------------------------------------------------

def page_tags(d: dict) -> dict[int, list[str]]:
    """Annual report page -> the section keys it was kept for (auditor flag pages count as auditor)."""
    tags: dict[int, list[str]] = {}
    for s in d.get("sections", []):
        for p in s["pages"]:
            tags.setdefault(p, []).append(s["key"])
    for f in d.get("audit_flags", []):
        tags.setdefault(f["page"], []).append("auditor")
    return tags


def plan(st: Settings, symbol: str) -> dict:
    """Which documents and pages go to Gemini, as D1..Dn oldest first, within the size budget."""
    cfg = settings(st)
    items = list(reversed(store.docs(st, symbol)))            # oldest first
    sent, inline, skipped = [], [], []
    texts: dict[str, list[str]] = {}
    inline_budget = int(cfg["inline_pdf_max_mb"] * 1_000_000)
    for d in items:
        if d.get("scanned"):
            if d["bytes"] <= inline_budget:
                inline_budget -= d["bytes"]
                inline.append(d)
            else:
                skipped.append({**d, "why": "scanned images, too big to send whole: upload a text PDF or just the pages you need"})
            continue
        texts[d["id"]] = store.pages(st, symbol, d["id"])
        sent.append(d)
    budget = int(cfg["max_prompt_chars"]) - 40_000
    want = sum(d["kept_chars"] for d in sent) or 1
    out = []
    labels = {}
    for n, d in enumerate(sent + inline, 1):
        labels[d["id"]] = f"D{n}"
    scale = min(1.0, budget / want)              # over budget: every document gives up the same share
    for d in sent:
        cap = int(d["kept_chars"] * scale)
        pages, used = [], 0
        for p in d["kept_pages"]:
            t = texts[d["id"]][p - 1].strip()
            if not t:
                continue
            if used + len(t) > max(cap, 4000) and pages:
                break
            pages.append(p); used += len(t)
        out.append({"label": labels[d["id"]], "id": d["id"], "kind": d["kind"], "period": d.get("period", ""), "name": d["name"],
                    "pages": pages, "chars": used, "of_pages": d["pages"], "inline": False, "tags": page_tags(d),
                    "trimmed": len(pages) < len([p for p in d["kept_pages"] if texts[d["id"]][p - 1].strip()])})
    for d in inline:
        out.append({"label": labels[d["id"]], "id": d["id"], "kind": d["kind"], "period": d.get("period", ""), "name": d["name"],
                    "pages": list(range(1, d["pages"] + 1)), "chars": 0, "of_pages": d["pages"], "inline": True, "trimmed": False,
                    "tags": {}})
    return {"docs": out, "skipped": [{"id": s["id"], "name": s["name"], "why": s["why"]} for s in skipped], "texts": texts,
            "chars": sum(x["chars"] for x in out)}


def doc_title(d: dict) -> str:
    return f"{pdftext.KINDS.get(d['kind'], 'Document')}{' ' + d['period'] if d.get('period') else ''}"


def section_material(pl: dict, sec: dict, budget: int) -> dict:
    """The pages one section reads: annual report pages kept for its parts, whole documents of its kinds.
    Over budget, every document gives up the same share. Returns the text block, inline PDFs and pages sent."""
    picks = []
    for d in pl["docs"]:
        if d["inline"]:
            if d["kind"] in sec["kinds"] or (d["kind"] == "annual_report" and sec["annual"]):
                picks.append((d, []))
            continue
        if d["kind"] == "annual_report":
            pages = [p for p in d["pages"] if set(d["tags"].get(p, [])) & set(sec["annual"])]
            if not d["tags"]:                               # no section found: the kept pages are all we have
                pages = list(d["pages"])
        elif d["kind"] in sec["kinds"]:
            pages = list(d["pages"])
        else:
            continue
        if pages:
            picks.append((d, pages))
    want = sum(len(pl["texts"][d["id"]][p - 1]) for d, ps in picks if not d["inline"] for p in ps) or 1
    scale = min(1.0, budget / want)
    blocks, inline, sent = [], [], {}
    for d, ps in picks:
        head = f"=== {d['label']} · {doc_title(d)} · {d['name']} ({d['of_pages']} pages) ==="
        if d["inline"]:
            inline.append(d["id"]); sent[d["label"]] = {**d}
            blocks.append(f"{head}\n(attached as a PDF file after this text; cite its own page numbers)")
            continue
        cap = max(int(sum(len(pl["texts"][d["id"]][p - 1]) for p in ps) * scale), 4000)
        keep, used = [], 0
        for p in ps:
            t = pl["texts"][d["id"]][p - 1].strip()
            if not t:
                continue
            if used + len(t) > cap and keep:
                break
            keep.append(p); used += len(t)
        sent[d["label"]] = {**d, "pages": keep}
        blocks.append(head + "\n" + "\n".join(f"[p.{p}]\n{pl['texts'][d['id']][p - 1].strip()}" for p in keep))
    return {"text": "\n\n".join(blocks), "inline": inline, "sent": sent}


def earlier_guidance(st: Settings, symbol: str) -> list[dict]:
    last = store.latest(st, symbol)
    if not last:
        return []
    by_label = {d["label"]: d for d in last.get("docs", [])}
    out = []
    for g in last.get("guidance", [])[:40]:
        src = by_label.get((g.get("said_in") or "").strip())
        out.append({"metric": g.get("metric"), "target": g.get("target"), "period": g.get("period"),
                    "said_in": doc_title(src) if src else g.get("said_in"), "noted_on": (last.get("created") or "")[:10]})
    return out


# ---- checking Gemini's answer ----------------------------------------------------------------

_CITE = re.compile(r"\b(D\d{1,2})\s*,?\s*(?:p(?:age|g)?\.?\s*(\d{1,4})(?:\s*[-–]\s*(\d{1,4}))?)?|\b(NUM|EARLIER|TABLES?)\b", re.I)


def parse_cites(text: str, docs_by_label: dict[str, dict]) -> list[dict]:
    """'D2 p.41; NUM' -> [{label, doc_id, page, ok}, {label: NUM, ok}]. ok=False when the page was not sent."""
    out = []
    for m in _CITE.finditer(text or ""):
        if m.group(4):
            lab = m.group(4).upper()
            out.append({"label": "TABLES" if lab.startswith("TABLE") else lab, "ok": True})
            continue
        lab = m.group(1).upper()
        d = docs_by_label.get(lab)
        page = int(m.group(2)) if m.group(2) else None
        ok = d is not None and (page is None or d["inline"] or page in d["pages"])
        out.append({"label": lab, "doc_id": d["id"] if d else None, "page": page, "ok": bool(ok)})
    return out


def _alnum(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", pdftext.norm(s))


def verify_quote(quote: str, cites: list[dict], texts: dict[str, list[str]]) -> dict:
    """Is the quote in the PDF text? 'page' (on the cited page), 'nearby' (elsewhere in that document),
    'not_found', or 'unchecked' (scanned or no document cited). Returns {status, page}."""
    q = _alnum(quote)
    if len(q) < 12:
        return {"status": "unchecked", "page": None}
    docs = [c for c in cites if c.get("doc_id")]
    for c in docs:
        pages = texts.get(c["doc_id"])
        if not pages:
            continue
        if c.get("page") and 0 < c["page"] <= len(pages) and q in _alnum(pages[c["page"] - 1]):
            return {"status": "page", "page": c["page"]}
        for i, t in enumerate(pages):
            if q in _alnum(t):
                return {"status": "nearby", "page": i + 1}
        # A quote that runs across a page break.
        for i in range(len(pages) - 1):
            if q in _alnum(pages[i][-600:] + " " + pages[i + 1][:600]):
                return {"status": "nearby", "page": i + 1}
    if not docs or not any(texts.get(c["doc_id"]) for c in docs):
        return {"status": "unchecked", "page": None}
    return {"status": "not_found", "page": None}


def _s(v, n: int = 600) -> str:
    return str(v or "").strip()[:n]


def _pick(v, allowed: tuple[str, ...], default: str) -> str:
    v = _s(v, 30).lower().replace(" ", "_").replace("-", "_")
    return v if v in allowed else default


ENUM_DEFAULT = {"severity": "medium", "match": "partly", "status": "unclear", "area": "other"}


class _Cleaner:
    """Cleans one answer and counts citations to pages that were not sent."""

    def __init__(self, docs_by_label: dict[str, dict]):
        self.docs, self.bad = docs_by_label, 0

    def cites(self, text: str) -> list[dict]:
        c = parse_cites(_s(text, 200), self.docs)
        self.bad += sum(1 for x in c if not x["ok"])
        return c

    def rows(self, items, fields: dict[str, Any], limit: int = 25) -> list[dict]:
        out = []
        for it in (items or [])[:limit]:
            if not isinstance(it, dict):
                continue
            row = {f: (_pick(it.get(f), spec, ENUM_DEFAULT.get(f, spec[-1])) if spec else _s(it.get(f)))
                   for f, spec in fields.items()}
            row["cite"] = _s(it.get("cite"), 200)
            row["cites"] = self.cites(row["cite"])
            if any(v for k, v in row.items() if k not in ("cite", "cites")):
                out.append(row)
        return out

    def obj(self, v, fields: list[str]) -> dict:
        v = v if isinstance(v, dict) else {}
        out = {f: _s(v.get(f), 800) for f in fields}
        if "cite" in v:
            out["cite"] = _s(v.get("cite"), 200)
            out["cites"] = self.cites(out["cite"])
        return out


def clean_section(raw: dict, sec: dict, sent: dict[str, dict], texts: dict[str, list[str]]) -> tuple[dict, int]:
    if not isinstance(raw, dict):
        raise sources.SourceError(f"Gemini's {sec['title']} answer was not a JSON object")
    c = _Cleaner(sent)
    analysis = _s(raw.get("analysis"), 20000)
    quotes = []
    for q in c.rows(raw.get("quotes"), {"quote": None}, 8):
        q["quote"] = _s(q["quote"], 800).strip('"“” ')
        q.update(verify_quote(q["quote"], q["cites"], texts))
        if q["status"] in ("page", "nearby"):           # found in the PDF: the cite stands even if that page was not sent here
            for x in q["cites"]:
                if x.get("doc_id") and not x["ok"]:
                    x["ok"] = True; c.bad -= 1
        quotes.append(q)
    out = {"key": sec["key"], "title": sec["title"], "analysis": analysis, "words": len(analysis.split()),
           "min_words": sec["min_words"], "key_points": c.rows(raw.get("key_points"), {"point": None}, 10), "quotes": quotes}
    for k, spec in sec["extra"].items():
        if isinstance(spec, str) and spec.startswith("object:"):
            fields = spec[7:].split(",")
            out[k] = c.obj(raw.get(k), fields + (["cite"] if k == "tone" else []))
            if k == "tone":
                out[k]["label"] = _pick(out[k].get("label"), TONES, "mixed")
                out[k].setdefault("cites", c.cites(_s((raw.get(k) or {}).get("cite"), 200)) if isinstance(raw.get(k), dict) else [])
        else:
            out[k] = c.rows(raw.get(k), spec, 40)
    return out, c.bad


def promise_score(promises: list[dict]) -> dict:
    """Of the promises that can be judged, how many were kept (partly counts half)."""
    c = {s: sum(1 for p in promises if p["status"] == s) for s in PROMISE_STATUS}
    judged = c["kept"] + c["partly"] + c["missed"]
    return {**c, "judged": judged, "kept_pct": round(100 * (c["kept"] + 0.5 * c["partly"]) / judged) if judged else None}


# ---- which model -----------------------------------------------------------------------------

def _version(name: str) -> tuple:
    return tuple(int(x) for x in re.findall(r"\d+", name.split("/")[-1])[:3])


def candidates(cfg: dict, key: str, http=requests) -> list[str]:
    """Models to try, best first: your [deep_research] gemini_model if set, else the newest Pro
    model the key lists, then the Flash model the YouTube page uses."""
    if cfg.get("gemini_model"):
        return [cfg["gemini_model"]]
    out = []
    if cfg.get("prefer_pro", True):
        try:
            r = http.get(MODELS_URL, headers={"x-goog-api-key": key}, params={"pageSize": 200}, timeout=20)
            names = [m["name"].split("/")[-1] for m in (r.json().get("models") or [])
                     if "generateContent" in (m.get("supportedGenerationMethods") or [])] if r.status_code == 200 else []
        except (requests.RequestException, ValueError, KeyError, TypeError):
            names = []
        bad = ("tts", "image", "embedding", "live", "audio", "vision", "lite", "learnlm", "computer", "thinking-exp")
        pro = [n for n in names if n.startswith("gemini") and "-pro" in n and not any(b in n for b in bad)]
        # Newest version first; a stable name before a preview of the same version.
        pro.sort(key=lambda n: (_version(n), "preview" not in n and "exp" not in n), reverse=True)
        out += pro[:2]
    out.append(cfg["fallback_model"])
    return list(dict.fromkeys(out))


class Caller:
    """Sends each call to the best model that still works. A Pro model that says it is not on the plan
    (404, 403 or a 429 with a zero limit) is dropped for the rest of the run; a per-minute 429 waits once."""

    def __init__(self, models: list[str], key: str, http=requests, sleep=time.sleep, on_note=None):
        self.models, self.key, self.http, self.sleep, self.on_note = list(models), key, http, sleep, on_note or (lambda m: None)
        self.used: list[str] = []
        self.tokens = {"in": 0, "out": 0}
        self.calls = 0

    def __call__(self, parts: list[dict]) -> dict:
        waited = False
        while True:
            model = self.models[0]
            try:
                raw, usage = sources.gemini_json(parts, self.key, model, http=self.http)
            except sources.SourceError as e:
                msg = str(e)
                last = len(self.models) == 1
                zero = "limit: 0" in msg or "limit:0" in msg or "PerDay" in msg or "per day" in msg.lower()
                if not last and ("Gemini API 404" in msg or "Gemini API 403" in msg or ("Gemini API 429" in msg and zero)
                                 or "not found" in msg.lower() and "model" in msg.lower()):
                    self.on_note(f"{model} is not available on this key ({msg[:80]}); using {self.models[1]}")
                    self.models.pop(0)
                    continue
                if "Gemini API 429" in msg and not waited:
                    waited = True
                    self.on_note(f"{model}: per-minute limit reached, waiting 60 seconds")
                    self.sleep(60)
                    continue
                if "Gemini API 429" in msg and not last:
                    self.on_note(f"{model}: still limited; using {self.models[1]}")
                    self.models.pop(0); waited = False
                    continue
                raise
            self.calls += 1
            if model not in self.used:
                self.used.append(model)
            self.tokens["in"] += usage.get("promptTokenCount") or 0
            self.tokens["out"] += usage.get("candidatesTokenCount") or 0
            return raw


# ---- the run ---------------------------------------------------------------------------------

_running: set[str] = set()
jobs: dict[str, dict] = {}
_jobs_lock = threading.Lock()


def run(st: Settings, symbol: str, http=requests, key: str | None = None, progress=None, sleep=time.sleep) -> dict:
    """Write a full report. progress(step, total, text) is told before each call."""
    import os
    symbol = store.check_symbol(symbol)
    key = key or os.environ.get("GEMINI_API_KEY")
    if not key:
        raise store.DeepError("GEMINI_API_KEY not set in .env: add the free key from AI Studio (the YouTube page uses the same one)")
    if symbol in _running:
        raise store.DeepError(f"a deep research run for {symbol} is already going")
    cfg = settings(st)
    pl = plan(st, symbol)
    if not pl["docs"]:
        why = "; ".join(f"{s['name']}: {s['why']}" for s in pl["skipped"])
        raise store.DeepError("no documents to read yet: add at least one PDF" + (f" ({why})" if why else ""))
    say = progress or (lambda i, n, t: None)
    notes: list[str] = []
    _running.add(symbol)
    try:
        total = len(SECTIONS) + 2
        say(0, total, "Working out the tables and choosing the model")
        ctx = context(st, symbol)
        tabs = numbers.tables(st, symbol)
        tables_text = "\n\n".join(numbers.as_text(t) for t in tabs.values()) or "(no Upstox data stored for this stock)"
        earlier = earlier_guidance(st, symbol)
        caller = Caller(candidates(cfg, key, http), key, http=http, sleep=sleep, on_note=notes.append)
        company = ctx.get("company") or symbol
        num_text = _compact({k: v for k, v in ctx.items() if k != "upstox_statements"})
        out_sections, bad = [], 0
        for i, sec in enumerate(SECTIONS, 1):
            say(i, total, f"{sec['title']} ({caller.models[0]})")
            mat = section_material(pl, sec, int(cfg["section_max_chars"]))
            if not mat["sent"] and not sec["tables"]:
                continue
            tab_text = "\n\n".join(numbers.as_text(tabs[k]) for k in sec["tables"] if k in tabs)
            material = f"=== NUM ===\n{num_text}\n\n=== TABLES ===\n{tab_text or '(none for this section)'}"
            if sec.get("earlier"):
                material += f"\n\n=== EARLIER ===\n{_compact(earlier) if earlier else '(none)'}"
            material += "\n\n" + (mat["text"] or "(no document pages for this section)")
            prompt = SECTION_PROMPT.format(role=ROLE, cites=CITES, title=sec["title"], symbol=symbol, company=company,
                                           brief=sec["brief"], min_words=sec["min_words"], extra_rules=extra_rules(sec),
                                           shape=shape(sec), material=material)
            parts: list[dict] = [{"text": prompt}]
            for doc_id in mat["inline"]:
                data = store.pdf_path(st, symbol, doc_id).read_bytes()
                parts.append({"inline_data": {"mime_type": "application/pdf", "data": base64.b64encode(data).decode()}})
            raw = _ask(caller, parts)
            sec_out, b = clean_section(raw, sec, mat["sent"], pl["texts"])
            bad += b
            out_sections.append(sec_out)
        say(total - 1, total, f"Verdict and executive summary ({caller.models[0]})")
        digest = "\n\n".join(f"## {s['title']}\n{s['analysis']}\nKey points: " +
                             "; ".join(f"{k['point']} [{k['cite']}]" for k in s["key_points"]) for s in out_sections)
        prompt = SYNTHESIS_PROMPT.format(role=ROLE, cites=CITES, symbol=symbol, company=company, num=num_text,
                                         tables=tables_text, sections=digest)
        front = _ask(caller, [{"text": prompt}])
        c = _Cleaner({lab: d for s in [section_material(pl, x, int(cfg["section_max_chars"]))["sent"] for x in SECTIONS] for lab, d in s.items()})
        thesis = front.get("thesis") if isinstance(front.get("thesis"), dict) else {}
        horizon = front.get("horizon") if isinstance(front.get("horizon"), dict) else {}
        rep = {
            "version": 2,
            "verdict": _pick(front.get("verdict"), VERDICTS, "hold"), "confidence": _pick(front.get("confidence"), CONFIDENCE, "low"),
            "one_line": _s(front.get("one_line"), 300), "executive_summary": _s(front.get("executive_summary"), 4000),
            "thesis": {k: c.obj(thesis.get(k), ["case", "must_happen", "signposts"]) for k in ("bull", "base", "bear")},
            "for": c.rows(front.get("for"), {"point": None}), "against": c.rows(front.get("against"), {"point": None}),
            "horizon": {k: _s(horizon.get(k), 600) for k in ("3m", "6m", "12m")},
            "watch_next": [_s(x, 300) for x in (front.get("watch_next") or [])[:12] if _s(x)],
            "missing": [_s(x, 300) for x in (front.get("missing") or [])[:12] if _s(x)],
            "sections": out_sections,
        }
    finally:
        _running.discard(symbol)
    bysec = {s["key"]: s for s in out_sections}
    for k, src in (("guidance", "guidance"), ("promises", "guidance"), ("red_flags", "governance"),
                   ("numbers_vs_words", "financials"), ("segments", "business"), ("catalysts", "outlook"), ("risks", "outlook")):
        rep[k] = bysec.get(src, {}).get(k, [])
    rep["outlook"] = bysec.get("outlook", {}).get("outlook", {})
    rep["tone"] = bysec.get("outlook", {}).get("tone", {"label": "mixed", "evidence": "", "cite": "", "cites": []})
    rep["summary"] = rep["executive_summary"]
    qs = [q for s in out_sections for q in s["quotes"]]
    rep.update({
        "promise_score": promise_score(rep["promises"]), "unchecked_cites": bad + c.bad,
        "quotes_checked": {"total": len(qs), "verified": sum(q["status"] in ("page", "nearby") for q in qs),
                           "not_found": sum(q["status"] == "not_found" for q in qs)},
        "tables": tabs, "created": store.now(), "model": caller.used[0] if caller.used else caller.models[0],
        "models_used": caller.used, "model_notes": notes, "calls": caller.calls,
        "docs": [{k: d[k] for k in ("label", "id", "kind", "period", "name", "pages", "of_pages", "inline", "trimmed")} for d in pl["docs"]],
        "skipped": pl["skipped"], "earlier_used": len(earlier), "tokens": caller.tokens,
        "context": {k: ctx.get(k) for k in ("date", "close", "rule_score", "rule_verdict", "sector", "company")},
        "had_numbers": bool(tabs),
    })
    say(total, total, "Saved")
    return store.save_report(st, symbol, rep)


def _ask(caller: Caller, parts: list[dict]) -> dict:
    try:
        return caller(parts)
    except sources.SourceError as e:
        from ..youtube.store import explain_error
        raise store.DeepError(explain_error(str(e))) from e


def start(st: Settings, symbol: str) -> dict:
    """Run in the background; the page polls job(symbol)."""
    symbol = store.check_symbol(symbol)
    with _jobs_lock:
        j = jobs.get(symbol)
        if j and j.get("running"):
            raise store.DeepError(f"a deep research run for {symbol} is already going")
        jobs[symbol] = j = {"running": True, "step": 0, "total": len(SECTIONS) + 2, "text": "Starting", "started": store.now(),
                            "error": None, "report_id": None, "notes": []}

    def go():
        try:
            r = run(st, symbol, progress=lambda i, n, t: j.update(step=i, total=n, text=t))
            j["report_id"] = r["id"]
        except Exception as e:  # noqa: BLE001 - shown on the page
            j["error"] = str(e)
        finally:
            j["running"] = False
            j["finished"] = store.now()

    threading.Thread(target=go, daemon=True, name=f"deep-{symbol}").start()
    return j


def job(symbol: str) -> dict | None:
    return jobs.get(symbol)


def brief(st: Settings, symbol: str) -> dict | None:
    """The latest report, short, for /predict and the stock page."""
    r = store.latest(st, symbol)
    if not r:
        return None
    return {"created": r.get("created"), "verdict": r.get("verdict"), "confidence": r.get("confidence"),
            "one_line": r.get("one_line"), "summary": r.get("executive_summary") or r.get("summary"),
            "promise_score": r.get("promise_score"),
            "red_flags": [f"{f['severity']}: {f['detail']}" for f in r.get("red_flags", [])][:8],
            "guidance": [f"{g['metric']}: {g['target']} ({g['period']})" for g in r.get("guidance", [])][:10],
            "documents": [f"{doc_title(d)}" for d in r.get("docs", [])]}
