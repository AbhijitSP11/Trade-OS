"""Local read-mostly API for the dashboard. Binds to 127.0.0.1 by default.

It can run backtests (simulation) and read reports, settings and data status.
There is no endpoint that places, modifies or cancels any order.
"""
from __future__ import annotations

import math
import threading
from pathlib import Path

import pandas as pd
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import runs
from .config import Settings

UI_DIST = Path(__file__).resolve().parents[2] / "ui" / "dist"


def _records(df: pd.DataFrame) -> list[dict]:
    if df.empty:
        return []
    rows = df.to_dict(orient="records")
    for r in rows:
        for k, v in r.items():
            if isinstance(v, float) and (math.isnan(v) or math.isinf(v)):
                r[k] = None
    return rows


class BacktestRequest(BaseModel):
    start: str = Field("2018-01-01", pattern=r"^\d{4}-\d{2}-\d{2}$")
    end: str = Field("2026-11-30", pattern=r"^\d{4}-\d{2}-\d{2}$")
    universe: str = Field("pit", pattern="^(pit|current)$")
    demo: bool = False


def create_app(st: Settings) -> FastAPI:
    app = FastAPI(title="Trade OS", version="0.1.0", docs_url="/api/docs", openapi_url="/api/openapi.json")
    # The Vite dev server runs on 5173 during UI development.
    app.add_middleware(CORSMiddleware, allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
                       allow_methods=["GET", "POST"], allow_headers=["*"])
    run_lock = threading.Lock()

    @app.get("/api/health")
    def health():
        return {"ok": True, "paper_only": True}

    @app.get("/api/status")
    def status():
        return runs.data_status(st)

    @app.get("/api/settings")
    def settings():
        return {k: st.section(k) for k in ("portfolio", "exits", "execution", "costs", "screen", "universe")}

    @app.get("/api/reports")
    def reports():
        return runs.list_reports(st)

    def _dir(report_id: str) -> Path:
        try:
            return runs.report_dir(st, report_id)
        except FileNotFoundError:
            raise HTTPException(404, "report not found")

    @app.get("/api/reports/{report_id}")
    def report(report_id: str):
        import json
        d = _dir(report_id)
        out = json.loads((d / "summary.json").read_text())
        if (d / "meta.json").exists():
            out["meta"] = json.loads((d / "meta.json").read_text())
        out["id"] = report_id
        return out

    @app.get("/api/reports/{report_id}/equity")
    def equity(report_id: str):
        d = _dir(report_id)
        eq = runs.read_csv(d / "equity.csv")
        if eq.empty:
            return []
        eq["date"] = pd.to_datetime(eq["date"])
        eq["drawdown_pct"] = (eq["equity"] / eq["equity"].cummax() - 1) * 100
        bench = runs.read_csv(d / "benchmark.csv")
        if not bench.empty:
            bench["date"] = pd.to_datetime(bench["date"])
            eq = eq.merge(bench, on="date", how="left")
            eq["tri"] = eq["tri"].ffill().bfill()
            eq["benchmark"] = eq["tri"] / eq["tri"].iloc[0] * eq["equity"].iloc[0]
            eq = eq.drop(columns="tri")
        eq["date"] = eq["date"].dt.strftime("%Y-%m-%d")
        return _records(eq.round(2))

    @app.get("/api/reports/{report_id}/trades")
    def trades(report_id: str):
        return _records(runs.read_csv(_dir(report_id) / "trades.csv"))

    @app.get("/api/reports/{report_id}/skipped")
    def skipped(report_id: str):
        return _records(runs.read_csv(_dir(report_id) / "skipped.csv"))

    @app.post("/api/backtests")
    def start_backtest(req: BacktestRequest):
        if not run_lock.acquire(blocking=False):
            raise HTTPException(409, "a backtest is already running")
        try:
            out = runs.run_demo(st, req.start, req.end) if req.demo else runs.run_backtest(st, req.start, req.end, req.universe)
        except runs.SetupError as e:
            raise HTTPException(400, str(e))
        finally:
            run_lock.release()
        return {"id": out.name}

    if UI_DIST.exists():
        app.mount("/assets", StaticFiles(directory=UI_DIST / "assets"), name="assets")

        @app.get("/{path:path}")
        def spa(path: str):
            if path.startswith("api/") or path == "api":
                raise HTTPException(404, "not found")
            f = UI_DIST / path
            if path and f.is_file() and UI_DIST in f.resolve().parents:
                return FileResponse(f)
            return FileResponse(UI_DIST / "index.html")

    return app


def app_factory() -> FastAPI:
    """Entry point for `uvicorn --factory` (used by `tradeos dev` and `tradeos serve --reload`).

    Settings are read on every (re)start, so edits to config/settings.toml apply on reload.
    """
    import os
    from .config import load_settings
    return create_app(load_settings(os.environ.get("TRADEOS_CONFIG") or None))
