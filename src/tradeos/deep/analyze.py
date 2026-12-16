"""Gemini reads the kept pages of your documents next to Trade OS's numbers and writes a verdict.

The prompt holds three things:
  NUM      what Trade OS already knows: price, rule score, indicators, Upstox statements, news
  EARLIER  guidance Gemini recorded in this stock's earlier reports, so promises can be checked
           even after the old PDFs are gone
  D1..Dn   the kept pages of each document, oldest first, each page marked [p.N]

Every claim must cite "D2 p.41", "NUM" or "EARLIER". Citations are checked afterwards: one that
points at a document or page Gemini was not given is marked unchecked, so you know to look.
"""
from __future__ import annotations

import base64
import re
from typing import Any

import requests

from ..config import Settings
from ..youtube import sources
from . import pdftext, store

DEFAULTS = {"gemini_model": "", "max_prompt_chars": 450_000, "inline_pdf_max_mb": 14}
VERDICTS = ("buy", "hold", "avoid")
CONFIDENCE = ("low", "medium", "high")
PROMISE_STATUS = ("kept", "partly", "missed", "too_early", "unclear")
SEVERITY = ("high", "medium", "low")
FLAG_AREAS = ("related_party", "auditor", "contingent", "debt", "governance", "accounting", "pledge", "other")
TONES = ("confident", "cautious", "defensive", "evasive", "mixed")
MATCH = ("yes", "partly", "no")

PROMPT = """You are an equity research analyst for Indian listed stocks. Write a deep-research note on {symbol} ({company}) for a
swing/positional investor with a 3 to 12 month horizon. Use ONLY the material below. Do not use outside knowledge of the company.

Material:
- NUM: numbers Trade OS already has (prices, rule score, indicators, statements from Upstox, recent headlines).
- EARLIER: guidance recorded from this company's documents in earlier notes (may be empty).
- D1..D{n}: pages of company documents, oldest first. Each page starts with [p.N], its page number in that PDF.

Cite every point as "D2 p.41" (document and page), "NUM" or "EARLIER". Several cites: "D1 p.12; D3 p.4". No point without a cite.

Tasks:
1. Guidance: every forward-looking target management gave (revenue or volume growth, margin, capex, order book, debt, capacity,
   launches) with the period it is for.
2. Promise check: for guidance from older documents and EARLIER, say whether later documents or NUM show it was kept, partly
   kept, missed, too early to tell, or unclear. Give the evidence. This is the most important task: does management deliver?
3. Red flags: related party transactions with promoter entities (size, trend), auditor qualifications, emphasis of matter or
   auditor changes, large contingent liabilities versus net worth, debt or liquidity strain, pledges, governance issues.
   Say "none found" by leaving the list empty, never invent one.
4. Numbers versus words: where management's claims can be checked against NUM, say whether the numbers agree.
5. Segments: which business makes the profit and where it is heading.
6. Outlook on demand, margins, capex, order book and debt, in management's words but judged by you.
7. Tone of management, mostly from the Q&A in transcripts.
8. Verdict for the next 3-12 months: buy, hold or avoid, with confidence low, medium or high. Weigh the documents with NUM
   (trend, rule score). Low confidence when material is thin or old.

Answer in JSON only, exactly this shape (keep strings short and plain; lists can be empty):
{{
 "verdict": "buy|hold|avoid", "confidence": "low|medium|high",
 "one_line": "the verdict in one sentence",
 "summary": "under 120 words",
 "for": [{{"point": "", "cite": ""}}],
 "against": [{{"point": "", "cite": ""}}],
 "guidance": [{{"metric": "", "target": "", "period": "", "said_in": "D2 or EARLIER", "cite": ""}}],
 "promises": [{{"promise": "", "made_in": "", "due": "", "status": "kept|partly|missed|too_early|unclear", "evidence": "", "cite": ""}}],
 "red_flags": [{{"area": "related_party|auditor|contingent|debt|governance|accounting|pledge|other", "severity": "high|medium|low", "detail": "", "cite": ""}}],
 "numbers_vs_words": [{{"claim": "", "numbers_say": "", "match": "yes|partly|no", "cite": ""}}],
 "segments": [{{"name": "", "note": "", "cite": ""}}],
 "outlook": {{"demand": "", "margins": "", "capex": "", "order_book": "", "debt": ""}},
 "tone": {{"label": "confident|cautious|defensive|evasive|mixed", "evidence": "", "cite": ""}},
 "catalysts": [{{"event": "", "when": "", "cite": ""}}],
 "risks": [{{"risk": "", "cite": ""}}],
 "watch_next": ["what to check in the next results or call"],
 "missing": ["documents or periods that would have changed the note, e.g. no transcript after Q2 FY27"]
}}

=== NUM ===
{num}

=== EARLIER ===
{earlier}

{docs}
"""


def settings(st: Settings) -> dict:
    from ..youtube.store import settings as yt
    s = {**DEFAULTS, **st.section("deep_research")}
    s["gemini_model"] = s["gemini_model"] or yt(st)["gemini_model"]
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
    import json
    return json.dumps(obj, ensure_ascii=False, default=str, separators=(",", ":"))


# ---- the documents ---------------------------------------------------------------------------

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
                    "pages": pages, "chars": used, "of_pages": d["pages"], "inline": False,
                    "trimmed": len(pages) < len([p for p in d["kept_pages"] if texts[d["id"]][p - 1].strip()])})
    for d in inline:
        out.append({"label": labels[d["id"]], "id": d["id"], "kind": d["kind"], "period": d.get("period", ""), "name": d["name"],
                    "pages": list(range(1, d["pages"] + 1)), "chars": 0, "of_pages": d["pages"], "inline": True, "trimmed": False})
    return {"docs": out, "skipped": [{"id": s["id"], "name": s["name"], "why": s["why"]} for s in skipped], "texts": texts,
            "chars": sum(x["chars"] for x in out)}


def doc_title(d: dict) -> str:
    return f"{pdftext.KINDS.get(d['kind'], 'Document')}{' ' + d['period'] if d.get('period') else ''}"


def build_prompt(st: Settings, symbol: str, pl: dict, ctx: dict, earlier: list[dict]) -> str:
    blocks = []
    for d in pl["docs"]:
        head = f"=== {d['label']} · {doc_title(d)} · {d['name']} ({d['of_pages']} pages) ==="
        if d["inline"]:
            blocks.append(f"{head}\n(attached as a PDF file after this text, in this order; cite its own page numbers)")
            continue
        body = "\n".join(f"[p.{p}]\n{pl['texts'][d['id']][p - 1].strip()}" for p in d["pages"])
        blocks.append(f"{head}\n{body}")
    return PROMPT.format(symbol=symbol, company=ctx.get("company") or symbol, n=max(1, len(pl["docs"])),
                         num=_compact(ctx), earlier=_compact(earlier) if earlier else "(none)", docs="\n\n".join(blocks))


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

_CITE = re.compile(r"\b(D\d{1,2})\s*,?\s*(?:p(?:age|g)?\.?\s*(\d{1,4})(?:\s*[-–]\s*(\d{1,4}))?)?|\b(NUM|EARLIER)\b", re.I)


def parse_cites(text: str, docs_by_label: dict[str, dict]) -> list[dict]:
    """'D2 p.41; NUM' -> [{label, doc_id, page, ok}, {label: NUM, ok}]. ok=False when the page was not sent."""
    out = []
    for m in _CITE.finditer(text or ""):
        if m.group(4):
            out.append({"label": m.group(4).upper(), "ok": True})
            continue
        lab = m.group(1).upper()
        d = docs_by_label.get(lab)
        page = int(m.group(2)) if m.group(2) else None
        ok = d is not None and (page is None or d["inline"] or page in d["pages"])
        out.append({"label": lab, "doc_id": d["id"] if d else None, "page": page, "ok": bool(ok)})
    return out


def _s(v, n: int = 600) -> str:
    return str(v or "").strip()[:n]


def _pick(v, allowed: tuple[str, ...], default: str) -> str:
    v = _s(v, 30).lower().replace(" ", "_").replace("-", "_")
    return v if v in allowed else default


def clean(raw: dict, docs_by_label: dict[str, dict]) -> dict:
    if not isinstance(raw, dict):
        raise sources.SourceError("Gemini's answer was not a JSON object")
    bad = 0

    def cites(item: dict) -> list[dict]:
        nonlocal bad
        c = parse_cites(_s(item.get("cite"), 200), docs_by_label)
        bad += sum(1 for x in c if not x["ok"])
        return c

    def rows(key: str, fields: dict[str, tuple], limit: int = 25) -> list[dict]:
        out = []
        for it in (raw.get(key) or [])[:limit]:
            if not isinstance(it, dict):
                continue
            row = {}
            for f, spec in fields.items():
                row[f] = _pick(it.get(f), spec[0], spec[1]) if spec else _s(it.get(f))
            row["cite"] = _s(it.get("cite"), 200)
            row["cites"] = cites(it)
            if any(v for k, v in row.items() if k not in ("cite", "cites")):
                out.append(row)
        return out

    tone = raw.get("tone") if isinstance(raw.get("tone"), dict) else {}
    outlook = raw.get("outlook") if isinstance(raw.get("outlook"), dict) else {}
    tone_row = {"label": _pick(tone.get("label"), TONES, "mixed"), "evidence": _s(tone.get("evidence")), "cite": _s(tone.get("cite"), 200)}
    tone_row["cites"] = cites(tone_row)
    out = {
        "verdict": _pick(raw.get("verdict"), VERDICTS, "hold"),
        "confidence": _pick(raw.get("confidence"), CONFIDENCE, "low"),
        "one_line": _s(raw.get("one_line"), 300),
        "summary": _s(raw.get("summary"), 1500),
        "for": rows("for", {"point": None}),
        "against": rows("against", {"point": None}),
        "guidance": rows("guidance", {"metric": None, "target": None, "period": None, "said_in": None}, 40),
        "promises": rows("promises", {"promise": None, "made_in": None, "due": None, "status": (PROMISE_STATUS, "unclear"),
                                      "evidence": None}, 40),
        "red_flags": rows("red_flags", {"area": (FLAG_AREAS, "other"), "severity": (SEVERITY, "medium"), "detail": None}),
        "numbers_vs_words": rows("numbers_vs_words", {"claim": None, "numbers_say": None, "match": (MATCH, "partly")}),
        "segments": rows("segments", {"name": None, "note": None}),
        "outlook": {k: _s(outlook.get(k), 500) for k in ("demand", "margins", "capex", "order_book", "debt")},
        "tone": tone_row,
        "catalysts": rows("catalysts", {"event": None, "when": None}),
        "risks": rows("risks", {"risk": None}),
        "watch_next": [_s(x, 300) for x in (raw.get("watch_next") or [])[:12] if _s(x)],
        "missing": [_s(x, 300) for x in (raw.get("missing") or [])[:12] if _s(x)],
    }
    out["promise_score"] = promise_score(out["promises"])
    out["unchecked_cites"] = bad
    return out


def promise_score(promises: list[dict]) -> dict:
    """Of the promises that can be judged, how many were kept (partly counts half)."""
    c = {s: sum(1 for p in promises if p["status"] == s) for s in PROMISE_STATUS}
    judged = c["kept"] + c["partly"] + c["missed"]
    return {**c, "judged": judged, "kept_pct": round(100 * (c["kept"] + 0.5 * c["partly"]) / judged) if judged else None}


# ---- the run ---------------------------------------------------------------------------------

_running: set[str] = set()


def run(st: Settings, symbol: str, http=requests, key: str | None = None) -> dict:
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
    _running.add(symbol)
    try:
        ctx = context(st, symbol)
        earlier = earlier_guidance(st, symbol)
        prompt = build_prompt(st, symbol, pl, ctx, earlier)
        parts: list[dict] = [{"text": prompt}]
        for d in pl["docs"]:
            if d["inline"]:
                data = store.pdf_path(st, symbol, d["id"]).read_bytes()
                parts.append({"inline_data": {"mime_type": "application/pdf", "data": base64.b64encode(data).decode()}})
        try:
            raw, usage = sources.gemini_json(parts, key, cfg["gemini_model"], http=http)
        except sources.SourceError as e:
            from ..youtube.store import explain_error
            raise store.DeepError(explain_error(str(e))) from e
        by_label = {d["label"]: d for d in pl["docs"]}
        note = clean(raw, by_label)
    finally:
        _running.discard(symbol)
    rep = {**note, "created": store.now(), "model": cfg["gemini_model"],
           "docs": [{k: d[k] for k in ("label", "id", "kind", "period", "name", "pages", "of_pages", "inline", "trimmed")} for d in pl["docs"]],
           "skipped": pl["skipped"], "earlier_used": len(earlier), "prompt_chars": len(prompt),
           "tokens": {"in": usage.get("promptTokenCount"), "out": usage.get("candidatesTokenCount")},
           "context": {k: ctx.get(k) for k in ("date", "close", "rule_score", "rule_verdict", "sector", "company")},
           "had_numbers": bool(ctx.get("upstox_statements") or ctx.get("fundamentals_latest"))}
    return store.save_report(st, symbol, rep)


def brief(st: Settings, symbol: str) -> dict | None:
    """The latest report, short, for /predict and the stock page."""
    r = store.latest(st, symbol)
    if not r:
        return None
    return {"created": r.get("created"), "verdict": r.get("verdict"), "confidence": r.get("confidence"),
            "one_line": r.get("one_line"), "summary": r.get("summary"), "promise_score": r.get("promise_score"),
            "red_flags": [f"{f['severity']}: {f['detail']}" for f in r.get("red_flags", [])][:8],
            "guidance": [f"{g['metric']}: {g['target']} ({g['period']})" for g in r.get("guidance", [])][:10],
            "documents": [f"{doc_title(d)}" for d in r.get("docs", [])]}
