"""The documents and reports for each stock.

  data/manual/deep_research/<SYMBOL>/<doc_id>.pdf    the PDF you added (data/ is never committed)
  data/manual/deep_research/<SYMBOL>/docs.json       what each one is: kind, period, pages kept
  store/deep_research/<SYMBOL>/pages/<doc_id>.json   the extracted text, one string per page
  store/deep_research/<SYMBOL>/reports/<time>.json   each verdict Gemini wrote, newest last

A document's id is the start of its SHA-256, so adding the same file twice keeps one copy.
"""
from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime, timezone
from pathlib import Path

from ..config import Settings
from ..data.store import Store
from . import pdftext
from ..files import locked, write_bytes, write_text

MAX_BYTES = 80_000_000
_SYM = re.compile(r"^[A-Z0-9&._-]{1,30}$")
_DOC = re.compile(r"^[0-9a-f]{12}$")
_REP = re.compile(r"^\d{8}T\d{6}Z$")


class DeepError(ValueError):
    pass


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def check_symbol(symbol: str) -> str:
    s = (symbol or "").strip().upper()
    if not _SYM.match(s):
        raise DeepError("not a stock symbol")
    return s


def check_doc(doc_id: str) -> str:
    if not _DOC.match(doc_id or ""):
        raise DeepError("not a document id")
    return doc_id


def _docs_dir(st: Settings, symbol: str) -> Path:
    return Store(st.data_dir).manual / "deep_research" / check_symbol(symbol)


def _store_dir(st: Settings, symbol: str) -> Path:
    return Store(st.data_dir).store / "deep_research" / check_symbol(symbol)


def _write(path: Path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    write_text(path, json.dumps(obj, indent=1, ensure_ascii=False), encoding="utf-8")


def docs(st: Settings, symbol: str) -> list[dict]:
    p = _docs_dir(st, symbol) / "docs.json"
    if not p.exists():
        return []
    try:
        items = json.loads(p.read_text(encoding="utf-8"))
    except ValueError:
        return []
    return sorted(items, key=lambda d: (pdftext.period_key(d.get("period", "")), d.get("added", "")), reverse=True)


def _save_docs(st: Settings, symbol: str, items: list[dict]) -> None:
    _write(_docs_dir(st, symbol) / "docs.json", items)


def pdf_path(st: Settings, symbol: str, doc_id: str) -> Path:
    p = _docs_dir(st, symbol) / f"{check_doc(doc_id)}.pdf"
    if not p.exists():
        raise DeepError("document not found")
    return p


def pages(st: Settings, symbol: str, doc_id: str) -> list[str]:
    p = _store_dir(st, symbol) / "pages" / f"{check_doc(doc_id)}.json"
    if p.exists():
        return json.loads(p.read_text(encoding="utf-8"))
    text = pdftext.extract_pages(pdf_path(st, symbol, doc_id).read_bytes())
    _write(p, text)
    return text


def describe_doc(meta: dict, page_texts: list[str]) -> dict:
    """Refresh the pages kept for a document's kind (after it is added or its kind is changed)."""
    picked = pdftext.pick_pages(page_texts, meta["kind"])
    kept_chars = sum(len(page_texts[p - 1]) for p in picked.pages)
    return {**meta, "kept_pages": picked.pages, "sections": picked.sections, "audit_flags": picked.flags,
            "pick_note": picked.note, "kept_chars": kept_chars}


def add(st: Settings, symbol: str, data: bytes, filename: str, kind: str | None = None, period: str | None = None) -> dict:
    symbol = check_symbol(symbol)
    if len(data) > MAX_BYTES:
        raise DeepError(f"file is larger than {MAX_BYTES // 1_000_000} MB")
    if not data.startswith(b"%PDF"):
        raise DeepError("not a PDF file (download the PDF version of the document)")
    if kind and kind not in pdftext.KINDS:
        raise DeepError(f"kind must be one of {', '.join(pdftext.KINDS)}")
    doc_id = hashlib.sha256(data).hexdigest()[:12]
    page_texts = pdftext.extract_pages(data)
    if not page_texts:
        raise DeepError("this PDF has no pages")
    with locked(st.data_dir, "deep"):
        items = docs(st, symbol)
        old = next((d for d in items if d["id"] == doc_id), None)
        d = _docs_dir(st, symbol)
        d.mkdir(parents=True, exist_ok=True)
        write_bytes((d / f"{doc_id}.pdf"), data)
        _write(_store_dir(st, symbol) / "pages" / f"{doc_id}.json", page_texts)
        meta = {
            "id": doc_id, "name": Path(filename or "document.pdf").name[:160],
            "kind": kind or (old or {}).get("kind") or pdftext.guess_kind(page_texts, filename),
            "period": (period if period is not None else (old or {}).get("period")) or pdftext.guess_period(page_texts, filename),
            "pages": len(page_texts), "bytes": len(data), "scanned": pdftext.is_scanned(page_texts),
            "added": (old or {}).get("added") or now(),
        }
        meta = describe_doc(meta, page_texts)
        items = [x for x in items if x["id"] != doc_id] + [meta]
        _save_docs(st, symbol, items)
    return meta


def update(st: Settings, symbol: str, doc_id: str, kind: str | None = None, period: str | None = None) -> dict:
    check_doc(doc_id)
    if kind is not None and kind not in pdftext.KINDS:
        raise DeepError(f"kind must be one of {', '.join(pdftext.KINDS)}")
    with locked(st.data_dir, "deep"):
        items = docs(st, symbol)
        meta = next((d for d in items if d["id"] == doc_id), None)
        if meta is None:
            raise DeepError("document not found")
        if period is not None:
            meta["period"] = period.strip()[:20]
        if kind is not None and kind != meta["kind"]:
            meta["kind"] = kind
            meta = describe_doc(meta, pages(st, symbol, doc_id))
        _save_docs(st, symbol, [x for x in items if x["id"] != doc_id] + [meta])
    return meta


def remove(st: Settings, symbol: str, doc_id: str) -> bool:
    check_doc(doc_id)
    with locked(st.data_dir, "deep"):
        items = docs(st, symbol)
        if not any(d["id"] == doc_id for d in items):
            return False
        _save_docs(st, symbol, [x for x in items if x["id"] != doc_id])
        for p in (_docs_dir(st, symbol) / f"{doc_id}.pdf", _store_dir(st, symbol) / "pages" / f"{doc_id}.json"):
            p.unlink(missing_ok=True)
    return True


# ---- reports -------------------------------------------------------------------------------

def save_report(st: Settings, symbol: str, report: dict) -> dict:
    rid = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    report = {**report, "id": rid, "symbol": check_symbol(symbol)}
    _write(_store_dir(st, symbol) / "reports" / f"{rid}.json", report)
    return report


def reports(st: Settings, symbol: str) -> list[dict]:
    """Every report for a stock, newest first, as short rows."""
    d = _store_dir(st, symbol) / "reports"
    out = []
    for p in sorted(d.glob("*.json"), reverse=True) if d.exists() else []:
        try:
            r = json.loads(p.read_text(encoding="utf-8"))
        except ValueError:
            continue
        out.append({"id": r["id"], "created": r.get("created"), "verdict": r.get("verdict"), "confidence": r.get("confidence"),
                    "one_line": r.get("one_line", ""), "docs": len(r.get("docs", [])), "model": r.get("model")})
    return out


def report(st: Settings, symbol: str, rid: str) -> dict:
    if not _REP.match(rid or ""):
        raise DeepError("not a report id")
    p = _store_dir(st, symbol) / "reports" / f"{rid}.json"
    if not p.exists():
        raise DeepError("report not found")
    return json.loads(p.read_text(encoding="utf-8"))


def latest(st: Settings, symbol: str) -> dict | None:
    rows = reports(st, symbol)
    return report(st, symbol, rows[0]["id"]) if rows else None


def researched(st: Settings) -> list[dict]:
    """Stocks that have documents or reports: symbol, documents, latest verdict."""
    roots = [Store(st.data_dir).manual / "deep_research", Store(st.data_dir).store / "deep_research"]
    syms = sorted({p.name for r in roots if r.exists() for p in r.iterdir() if p.is_dir() and _SYM.match(p.name)})
    out = []
    for s in syms:
        rows = reports(st, s)
        n = len(docs(st, s))
        if not n and not rows:
            continue
        out.append({"symbol": s, "docs": n, "reports": len(rows), "verdict": rows[0]["verdict"] if rows else None,
                    "created": rows[0]["created"] if rows else None, "one_line": rows[0]["one_line"] if rows else ""})
    return out
