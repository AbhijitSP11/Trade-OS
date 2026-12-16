"""API for deep research: add company PDFs per stock, see which pages are kept, run Gemini, read reports.
Registered by api.create_app()."""
from __future__ import annotations

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from .config import Settings


class DocPatch(BaseModel):
    kind: str | None = Field(None, max_length=20)
    period: str | None = Field(None, max_length=20)


GUIDE = [
    {"kind": "annual_report", "label": "Annual report, latest year", "need": "must",
     "why": "MD&A, chairman's letter, related parties, contingent liabilities, auditor's report, segments",
     "where": "Company website > Investors > Annual reports, or the company page on BSE or NSE"},
    {"kind": "annual_report", "label": "Annual report, the year before", "need": "should",
     "why": "Lets Gemini check last year's promises against what happened",
     "where": "Same place as the latest one"},
    {"kind": "transcript", "label": "Earnings call transcripts, last 2-3 quarters", "need": "must",
     "why": "The most recent guidance, order book, capex and the tone of the Q&A",
     "where": "Company website (SEBI requires it within 5 working days of the call), or the exchange announcements "
              "filed as \"Analysts/Institutional Investor Meet/Con. Call Updates\""},
    {"kind": "presentation", "label": "Investor presentation, latest", "need": "nice",
     "why": "A quick summary of segments and targets",
     "where": "Filed with NSE and BSE on results day; also on the company website"},
    {"kind": "rating", "label": "Credit rating report, latest", "need": "nice",
     "why": "A frank outside view of debt and liquidity",
     "where": "Free on CRISIL, ICRA, CARE Ratings or India Ratings: search the company, open the latest rationale PDF"},
]


def register(app: FastAPI, st: Settings) -> None:
    from .deep import analyze, pdftext, store

    def _call(fn, *a, **k):
        try:
            return fn(*a, **k)
        except (store.DeepError, pdftext.PdfError) as e:
            msg = str(e)
            raise HTTPException(404 if "not found" in msg else 400, msg)

    @app.get("/api/deep")
    def deep_home():
        import os
        cfg = analyze.settings(st)
        return {"stocks": store.researched(st), "kinds": [{"id": k, "label": v} for k, v in pdftext.KINDS.items()],
                "guide": GUIDE, "gemini_key": bool(os.environ.get("GEMINI_API_KEY")), "model": cfg["gemini_model"],
                "running": sorted(analyze._running), "prefer_pro": cfg["prefer_pro"], "fallback_model": cfg["fallback_model"]}

    @app.get("/api/deep/{symbol}")
    def deep_stock(symbol: str):
        sym = _call(store.check_symbol, symbol)
        pl = _call(analyze.plan, st, sym)
        last = store.latest(st, sym)
        return {"symbol": sym, "docs": store.docs(st, sym), "reports": store.reports(st, sym), "latest": last,
                "job": analyze.job(sym),
                "plan": {"docs": [{k: d[k] for k in ("label", "id", "pages", "chars", "inline", "trimmed")} for d in pl["docs"]],
                         "skipped": pl["skipped"], "chars": pl["chars"]},
                "running": sym in analyze._running}

    @app.post("/api/deep/{symbol}/docs")
    async def deep_add(symbol: str, file: UploadFile = File(...), kind: str = Form(""), period: str = Form("")):
        data = await file.read()
        return _call(store.add, st, symbol, data, file.filename or "document.pdf", kind or None, period or None)

    @app.post("/api/deep/{symbol}/docs/{doc_id}")
    def deep_patch(symbol: str, doc_id: str, req: DocPatch):
        return _call(store.update, st, symbol, doc_id, req.kind, req.period)

    @app.delete("/api/deep/{symbol}/docs/{doc_id}")
    def deep_drop(symbol: str, doc_id: str):
        if not _call(store.remove, st, symbol, doc_id):
            raise HTTPException(404, "document not found")
        return {"removed": doc_id}

    @app.get("/api/deep/{symbol}/docs/{doc_id}/file")
    def deep_file(symbol: str, doc_id: str):
        p = _call(store.pdf_path, st, symbol, doc_id)
        return FileResponse(p, media_type="application/pdf", headers={"Content-Disposition": "inline"})

    @app.post("/api/deep/{symbol}/run")
    def deep_run(symbol: str):
        """Starts the report in the background (several Gemini calls, a few minutes); poll /api/deep/{symbol}."""
        import os
        sym = _call(store.check_symbol, symbol)
        if not os.environ.get("GEMINI_API_KEY"):
            raise HTTPException(400, "GEMINI_API_KEY not set in .env: add the free key from AI Studio (the YouTube page uses the same one)")
        if not _call(analyze.plan, st, sym)["docs"]:
            raise HTTPException(400, "no documents to read yet: add at least one PDF")
        return _call(analyze.start, st, sym)

    @app.get("/api/deep/{symbol}/pack")
    def deep_pack(symbol: str):
        from fastapi.responses import Response
        from .deep import pack
        name, text = _call(pack.build, st, symbol)
        return Response(text, media_type="text/markdown; charset=utf-8",
                        headers={"Content-Disposition": f'attachment; filename="{name}"'})

    @app.get("/api/deep/{symbol}/reports/{rid}")
    def deep_report(symbol: str, rid: str):
        return _call(store.report, st, symbol, rid)
