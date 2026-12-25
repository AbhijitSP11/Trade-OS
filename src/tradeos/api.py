"""Local read-mostly API for the dashboard. Binds to 127.0.0.1 by default.

It can run backtests (simulation) and read reports, settings and data status. The paper desk
endpoints record simulated orders in a local file. There is no endpoint that places, modifies or
cancels any real order, and nothing here talks to a broker.
"""
from __future__ import annotations

import math
import os
import threading
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd
from fastapi import FastAPI, HTTPException, Query, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import local_only, runs
from .config import Settings
from .files import LockTimeout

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
    strategy: str = Field("breakout", pattern="^(breakout|ts_momentum|xs_momentum|low_vol)$")
    use_holdout: bool = False


class RulesRequest(BaseModel):
    text: str = Field(..., max_length=200_000)


class WatchRequest(BaseModel):
    symbol: str = Field(..., pattern=r"^[A-Za-z0-9&._-]{1,30}$")
    note: str = Field("", max_length=500)


class CompareRequest(BaseModel):
    start: str = Field("2016-01-01", pattern=r"^\d{4}-\d{2}-\d{2}$")
    end: str = Field("2026-11-30", pattern=r"^\d{4}-\d{2}-\d{2}$")
    universe: str = Field("pit", pattern="^(pit|current)$")
    demo: bool = False
    use_holdout: bool = False


class RulebookTestRequest(BaseModel):
    start: str = Field("2016-01-01", pattern=r"^\d{4}-\d{2}-\d{2}$")
    end: str = Field("2026-11-30", pattern=r"^\d{4}-\d{2}-\d{2}$")
    universe: str = Field("pit", pattern="^(pit|current)$")
    demo: bool = False
    use_holdout: bool = False
    top_n: int = Field(5, ge=1, le=50)
    rules_text: str | None = Field(None, max_length=200_000)
    compare_text: str | None = Field(None, max_length=200_000)


class ChannelRequest(BaseModel):
    handle: str = Field(..., min_length=2, max_length=200)


class VideoRequest(BaseModel):
    url: str = Field(..., min_length=11, max_length=20_000)     # one link, or many separated by lines/spaces
    channel: str | None = Field(None, max_length=120)


class LabRulesRequest(BaseModel):
    conditions: list[dict] = Field(..., max_length=20)
    sort: str = Field("volume_ratio", max_length=40)
    descending: bool = True
    exits: dict | None = None
    assumptions: list[str] = Field(default_factory=list, max_length=10)
    cannot_test: str = Field("", max_length=500)
    checked: bool = False


class LabTestRequest(BaseModel):
    demo: bool = False
    start: str = Field("2017-01-01", pattern=r"^\d{4}-\d{2}-\d{2}$")


class AliasRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=120)
    symbol: str = Field(..., pattern=r"^[A-Za-z0-9&_-]{1,20}$")


class PatternSpecRequest(BaseModel):
    text: str = Field(..., max_length=50_000)


class SetupRequest(BaseModel):
    setup: dict
    demo: bool = False
    save_id: str = Field("", max_length=60)


class CandlesRequest(BaseModel):
    text: str = Field(..., max_length=500_000)
    bars: int = Field(20, ge=10, le=120)
    demo: bool = False


def create_app(st: Settings) -> FastAPI:
    app = FastAPI(title="Trade OS", version="0.1.0", docs_url="/api/docs", openapi_url="/api/openapi.json")
    # The Vite dev server runs on 5173 during UI development.
    app.add_middleware(CORSMiddleware, allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
                       allow_methods=["GET", "POST"], allow_headers=["*"])

    @app.middleware("http")
    async def this_computer_only(request, call_next):
        no = local_only.refusal(request.method, request.headers.get("host", ""), request.headers.get("origin"),
                                os.environ.get("TRADEOS_HOST"))
        if no:
            return JSONResponse({"detail": no[1]}, status_code=no[0])
        return await call_next(request)

    @app.exception_handler(LockTimeout)
    async def busy(request, e):
        return JSONResponse({"detail": str(e)}, status_code=503)

    run_lock = threading.Lock()
    if "PYTEST_CURRENT_TEST" not in os.environ:
        from .portfolio.tracking import start_scheduler
        start_scheduler(st)  # records tracked portfolio stocks' close once per weekday while the server is open
        from .news.poll import start_scheduler as start_news_poll
        start_news_poll(st)  # RSS headlines every [news] poll_minutes during market hours

    @app.get("/api/health")
    def health():
        return {"ok": True, "paper_only": True}

    @app.get("/api/system")
    def system():
        from .data.revisions import load as changes
        from .data.store import Store
        from .health import check
        ch = changes(Store(st.data_dir)).tail(200).iloc[::-1].copy()
        ch["date"] = pd.to_datetime(ch["date"]).dt.strftime("%Y-%m-%d")
        return {**check(st), "price_changes": _records(ch)}

    @app.get("/api/setup")
    def setup_status():
        from .data.setup import status as what
        return {"items": what(st)}

    @app.post("/api/setup/files")
    async def setup_files(files: list[UploadFile]):
        from .data.setup import take_all
        got = [(f.filename or "file.csv", await f.read()) for f in files[:50]]
        if sum(len(d) for _, d in got) > 50_000_000:
            raise HTTPException(413, "The files are larger than 50 MB together")
        return {"files": take_all(st, got)}

    @app.get("/api/status")
    def status():
        return runs.data_status(st)

    @app.get("/api/settings")
    def settings():
        return {k: st.section(k) for k in ("portfolio", "exits", "execution", "costs", "screen", "universe")}

    quality_cache: dict = {}

    def _validated() -> pd.DataFrame:
        from .data.pipeline import VALIDATED
        from .data.store import Store
        store = Store(st.data_dir)
        d = store.store / VALIDATED
        stamp = tuple(sorted((f.name, f.stat().st_mtime) for f in d.glob("*.parquet"))) if d.exists() else ()
        if quality_cache.get("stamp") != stamp:
            quality_cache.update(stamp=stamp, df=store.read_partitioned(VALIDATED))
        return quality_cache["df"]

    @app.get("/api/providers")
    def providers():
        from .data.providers import provider_status
        try:
            items = provider_status(st)
            error = None
        except ValueError as e:  # a contradictory BRD setting
            items, error = [], str(e)
        return {"config": st.data_config(), "providers": items, "config_error": error}

    @app.get("/api/quality")
    def quality():
        from .data.pipeline import latest_log
        from .data.store import Store
        from .data.validate import summarize_quality
        out = summarize_quality(_validated())
        out["last_run"] = latest_log(Store(st.data_dir))
        out["usable_statuses"] = st.validation()["usable_statuses"]
        out["tolerance_pct"] = st.validation()["close_tolerance_pct"]
        return out

    @app.get("/api/quality/rows")
    def quality_rows(status: str = "", symbol: str = "", limit: int = 500):
        v = _validated()
        if v.empty:
            return []
        if status:
            v = v[v["status"] == status.upper()]
        else:
            v = v[v["status"] != "VERIFIED"]
        if symbol:
            v = v[v["symbol"].str.contains(symbol.upper(), regex=False)]
        v = v.sort_values(["date", "symbol"], ascending=[False, True]).head(max(1, min(limit, 5000)))
        cols = ["date", "symbol", "close", "yahoo_close", "diff_pct", "status", "reasons"]
        out = v[cols].copy()
        out["date"] = pd.to_datetime(out["date"]).dt.strftime("%Y-%m-%d")
        out["id"] = out["symbol"] + ":" + out["date"]
        return _records(out.round({"close": 2, "yahoo_close": 2, "diff_pct": 2}))

    lookup_cache: dict = {}

    def _index():
        from . import lookup
        from .data.store import Store
        store = Store(st.data_dir)
        files = list((store.store / "eod").glob("*.parquet")) + [store.store / "equity_list.parquet",
                 store.store / "symbol_changes.parquet", store.manual / runs.CONSTITUENTS_FILE]
        stamp = tuple(sorted((f.name, f.stat().st_mtime) for f in files if f.exists()))
        if lookup_cache.get("stamp") != stamp:
            lookup_cache.update(stamp=stamp, idx=lookup.build_index(st))
        return lookup_cache["idx"]

    @app.get("/api/stocks")
    def stock_search(q: str = "", limit: int = 12):
        from . import lookup
        return lookup.search(_index(), q, max(1, min(limit, 50)))

    @app.get("/api/stocks/{symbol}")
    def stock_history(symbol: str):
        from . import lookup
        h = lookup.history(st, symbol, _index())
        if h is None:
            raise HTTPException(404, f"no stored NSE data for {symbol.upper()}. Run tradeos eod first.")
        h["bars"] = _records(h["bars"].round(4))
        return h

    @app.get("/api/screener")
    def screener(refresh: bool = False):
        from .screener.custom import custom_screens, to_dict
        from .screener.engine import cached_screen, preset_dicts
        df = cached_screen(st, force=refresh)
        presets = [{**p, "custom": False} for p in preset_dicts()] + [to_dict(p, True) for p in custom_screens(st)]
        return {"date": None if df.empty else df["date"].iloc[0], "presets": presets,
                "rows": [] if df.empty else _records(df.round(4))}

    @app.get("/api/sectors")
    def sectors():
        from .screener.sectors import sector_map
        return sector_map(st)

    @app.get("/api/sectors/{sector}")
    def sector(sector: str):
        from .screener.sectors import sector_detail
        d = sector_detail(st, sector)
        if d is None:
            raise HTTPException(404, f"no stocks in sector {sector!r}")
        series = d["series"].assign(date=d["series"]["date"].dt.strftime("%Y-%m-%d"))
        return {"sector": d["sector"], "benchmark_name": d["benchmark_name"], "series": _records(series.round(3)),
                "stocks": _records(d["stocks"].round(4))}

    @app.get("/api/radar")
    def radar():
        from .screener.radar import SETUPS, run_radar, summarize_history
        res = run_radar(st)
        return {"date": res["date"],
                "setup_types": [{"id": s.id, "label": s.label, "description": s.description, "trigger_rule": s.trigger_rule} for s in SETUPS],
                "setups": _records(res["setups"].round(4)), "history": _records(res["history"].round(4)),
                "history_summary": summarize_history(res["history"])}

    @app.get("/api/rules")
    def rules():
        from .rules.fundamentals import DERIVED, FIELDS
        from .rules.rulebook import RulebookError, load_rulebook, rules_path, versions
        text = rules_path(st).read_text(encoding="utf-8")
        try:
            rb = load_rulebook(st).to_dict()
            error = None
        except RulebookError as e:
            rb, error = None, str(e)
        return {"rulebook": rb, "error": error, "text": text, "versions": versions(st),
                "fundamentals_fields": {**FIELDS, **DERIVED}}

    @app.post("/api/rules")
    def save_rules(req: RulesRequest):
        from .rules.rulebook import RulebookError, save_rulebook
        try:
            return save_rulebook(st, req.text).to_dict()
        except RulebookError as e:
            raise HTTPException(400, str(e)) from e

    @app.get("/api/watchlist")
    def watchlist():
        from .rules.rulebook import RulebookError
        from .rules.watchlist import watchlist_view
        try:
            return watchlist_view(st)
        except RulebookError as e:
            raise HTTPException(400, f"Rulebook problem: {e}") from e

    @app.post("/api/watchlist/update")
    def watchlist_update():
        from .rules.watchlist import update_watchlist
        return update_watchlist(st)

    @app.get("/api/watchlist/{symbol}")
    def watchlist_stock(symbol: str):
        from .rules.watchlist import stock_detail
        try:
            return stock_detail(st, symbol)
        except KeyError as e:
            raise HTTPException(404, f"{symbol}: no recent NSE data stored") from e

    @app.post("/api/watchlist")
    def watchlist_add(req: WatchRequest):
        from .rules.watchlist import add_manual
        try:
            return add_manual(st, req.symbol, req.note)
        except ValueError as e:
            raise HTTPException(400, str(e)) from e

    @app.post("/api/watchlist/{symbol}/drop")
    def watchlist_drop(symbol: str):
        from .rules.watchlist import drop
        if not drop(st, symbol):
            raise HTTPException(404, f"{symbol} is not on the active watchlist")
        return {"ok": True}

    @app.get("/api/journal")
    def journal():
        from .journal.changes import cards, match_patterns, review_events
        from .journal.grading import grade_all, scorecard
        from .journal.store import signals, verify
        g = grade_all(st)
        return {"signals": signals(st), "grades": _records(g),
                "scorecard": scorecard(g, "source") if not g.empty else [],
                "by_author": scorecard(g, "author") if not g.empty else [],
                "tampered": verify(st), "events": review_events(st) if not g.empty else [],
                "patterns": cards(st), "matches": match_patterns(st)}

    @app.get("/api/journal/insights")
    def journal_insights():
        """Claude's calibration, live score bands and Claude vs rules, from the graded journal."""
        from .journal.grading import grade_all
        from .journal.insights import agreement, calibration, score_bands, with_rule_verdicts
        g = grade_all(st)
        return {"calibration": calibration(g), "score_bands": score_bands(with_rule_verdicts(st, g)), "agreement": agreement(g)}

    pjob: dict = {"running": False, "message": "", "card": None, "result": None, "error": None}

    @app.post("/api/patterns/{card_id}/prove")
    def prove_pattern(card_id: str):
        """Tests a pattern card on past prices in the background; poll /api/patterns/prove/status."""
        if not run_lock.acquire(blocking=False):
            raise HTTPException(409, "a backtest is already running")
        pjob.update(running=True, message="starting", card=card_id, result=None, error=None)

        def work():
            from .journal.prove import prove
            try:
                pjob.update(result=prove(st, card_id, progress=lambda m: pjob.update(message=m)), message="done")
            except Exception as e:  # noqa: BLE001 - shown to the user
                pjob.update(error=str(e))
            finally:
                pjob.update(running=False)
                run_lock.release()

        threading.Thread(target=work, daemon=True).start()
        return dict(pjob)

    @app.get("/api/patterns/prove/status")
    def prove_status():
        return dict(pjob)

    @app.get("/api/news")
    def news(symbol: str = "", days: int = 7, scope: str = "all", sector: str = "", sentiment: str = "", limit: int = 200):
        from .news.store import news_view
        return news_view(st, symbol or None, days=max(1, min(days, 400)), scope=scope, sector=sector or None,
                         sentiment=sentiment or None, limit=max(1, min(limit, 1000)))

    @app.post("/api/news/fetch")
    def news_fetch(mode: str = "full"):
        from .news.store import fetch_news
        r = fetch_news(st, mode="quick" if mode == "quick" else "full")
        r.pop("new_rows", None)
        return r

    @app.get("/api/news/poll")
    def news_poll_status():
        from .news import poll
        return poll.status(st)

    @app.get("/api/journal/{signal_id}/news")
    def journal_signal_news(signal_id: str):
        from .journal.store import signals
        from .news.store import signal_news
        sig = next((s for s in signals(st) if s["signal_id"] == signal_id), None)
        if sig is None:
            raise HTTPException(404, f"no signal {signal_id}")
        return signal_news(st, sig)

    @app.get("/api/portfolio")
    def portfolio(as_of: str = ""):
        from .portfolio.research import portfolio_report
        try:
            rep = portfolio_report(st, as_of or None)
        except FileNotFoundError:
            raise HTTPException(404, "no statement for that date")
        if rep is None:
            return {"as_of": None, "snapshots": []}
        h = rep["holdings"]
        rep["holdings"] = _records(h.drop(columns=["flags"])) if not h.empty else []
        for row, f in zip(rep["holdings"], h["flags"] if not h.empty else []):
            row["flags"] = f
            row["id"] = row["isin"]
        return rep

    @app.post("/api/portfolio/upload")
    async def portfolio_upload(file: UploadFile):
        from .portfolio.research import save_statement
        from .portfolio.statement import StatementError, parse_statement
        data = await file.read()
        if len(data) > 5_000_000:
            raise HTTPException(413, "file is larger than 5 MB")
        try:
            stmt = parse_statement(data, file.filename or "upload.xlsx")
        except StatementError as e:
            raise HTTPException(400, str(e))
        return save_statement(st, stmt, data, file.filename or "upload.xlsx")

    @app.get("/api/portfolio/tracking")
    def portfolio_tracking():
        from .portfolio import tracking
        return tracking.summary(st)

    @app.get("/api/portfolio/tracking/{symbol}")
    def portfolio_tracking_history(symbol: str):
        from .portfolio import tracking
        return {"symbol": symbol.upper(), "rows": _records(tracking.history(st, symbol))}

    @app.post("/api/portfolio/tracking/{symbol}")
    def portfolio_tracking_set(symbol: str, body: dict):
        from .portfolio import tracking
        try:
            tracking.set_tracking(st, symbol, on=bool(body.get("on", True)), isin=body.get("isin"), name=body.get("name"))
        except ValueError as e:
            raise HTTPException(400, str(e))
        return tracking.summary(st)

    @app.post("/api/portfolio/tracking-run")
    def portfolio_tracking_run():
        from .portfolio import tracking
        r = tracking.run(st, force=True, echo=None)
        return {"run": r, **tracking.summary(st)}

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
        if out.get("kind") != "compare":
            ck = d / "checklist.json"
            if ck.exists():
                out["checklist"] = json.loads(ck.read_text())
            else:  # older reports: work it out now
                from .research import checklist
                out["checklist"] = checklist(st, out, runs.read_csv(d / "trades.csv"), out.get("meta", {}))
        return out

    @app.get("/api/reports/{report_id}/curves")
    def compare_curves(report_id: str):
        """Strategy comparison: each default variant and the TRI rebased to 100, plus walk-forward curves."""
        d = _dir(report_id)
        eq = runs.read_csv(d / "equity.csv")
        if eq.empty:
            return {"in_sample": [], "oos": []}
        eq["date"] = pd.to_datetime(eq["date"])
        cols = [c for c in eq.columns if c != "date"]
        for c in cols:
            first = eq[c].dropna()
            eq[c] = eq[c] / first.iloc[0] * 100 if not first.empty else None
        bench = runs.read_csv(d / "benchmark.csv")
        if not bench.empty:
            bench["date"] = pd.to_datetime(bench["date"])
            eq = eq.merge(bench, on="date", how="left")
            eq["tri"] = eq["tri"].ffill().bfill()
            eq["benchmark"] = eq["tri"] / eq["tri"].iloc[0] * 100
            eq = eq.drop(columns="tri")
        eq["date"] = eq["date"].dt.strftime("%Y-%m-%d")
        oos = []
        for f in sorted(d.glob("oos-*.csv")):
            o = runs.read_csv(f)
            if not o.empty:
                oos.append(o.assign(equity=o["equity"] * 100))
        wide = pd.DataFrame()
        if oos:
            allo = pd.concat(oos).pivot_table(index="date", columns="strategy", values="equity").reset_index()
            wide = allo.round(2)
        return {"in_sample": _records(eq.round(2)), "oos": _records(wide)}

    @app.get("/api/strategies")
    def strategies():
        from .backtest.strategies import STRATEGIES
        from .research import research_settings, variant_counts
        rs = research_settings(st)
        return {"research": rs, "strategies": [
            {"id": s.id, "label": s.label, "description": s.description, "defaults": s.defaults,
             "grid": s.grid, "counts": variant_counts(st, s.id, False)} for s in STRATEGIES]}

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
            out = (runs.run_demo(st, req.start, req.end, strategy=req.strategy, use_holdout=req.use_holdout) if req.demo
                   else runs.run_backtest(st, req.start, req.end, req.universe, req.strategy, use_holdout=req.use_holdout))
        except runs.SetupError as e:
            raise HTTPException(400, str(e))
        finally:
            run_lock.release()
        return {"id": out.name}

    job: dict = {"running": False, "message": "", "id": None, "error": None}

    @app.post("/api/compare")
    def start_compare(req: CompareRequest):
        """Runs in the background (several minutes on real data); poll /api/compare/status."""
        if not run_lock.acquire(blocking=False):
            raise HTTPException(409, "a backtest is already running")
        job.update(running=True, message="starting", id=None, error=None)

        def work():
            try:
                out = runs.compare(st, req.start, req.end, req.universe, demo=req.demo, use_holdout=req.use_holdout,
                                   progress=lambda m: job.update(message=m))
                job.update(id=out.name, message="done")
            except Exception as e:  # noqa: BLE001 - shown to the user
                job.update(error=str(e))
            finally:
                job.update(running=False)
                run_lock.release()

        threading.Thread(target=work, daemon=True).start()
        return dict(job)

    @app.get("/api/compare/status")
    def compare_status():
        return dict(job)

    # ---- part 4: patterns, look-alikes, links ---------------------------------------------
    def _research(fn, *a, **kw):
        try:
            return fn(*a, **kw)
        except runs.SetupError as e:
            raise HTTPException(400, str(e))
        except KeyError as e:
            raise HTTPException(404, f"no price history for {e.args[0]}")
        except ValueError as e:
            raise HTTPException(400, str(e))

    @app.get("/api/patterns")
    def patterns(demo: bool = False):
        from .patterns.service import patterns_overview
        return _research(patterns_overview, st, demo)

    @app.get("/api/patterns/stock/{symbol}")
    def pattern_marks(symbol: str, demo: bool = False, bars: int = Query(120, ge=20, le=500)):
        from .patterns.service import stock_marks
        return _research(stock_marks, st, symbol, demo, bars)

    @app.get("/api/lookalike")
    def lookalike(symbol: str, date: str | None = Query(None, pattern=r"^\d{4}-\d{2}-\d{2}$"),
                  bars: int = Query(20, ge=10, le=120), demo: bool = False):
        from .patterns.service import lookalike_stock
        return _research(lookalike_stock, st, symbol, date, bars, demo)

    @app.post("/api/lookalike")
    def lookalike_csv(req: CandlesRequest):
        from .patterns.service import lookalike_candles
        return _research(lookalike_candles, st, req.text, req.bars, req.demo)

    @app.get("/api/chart-patterns")
    def chart_patterns():
        from .patterns.library import all_specs
        return all_specs(st)

    @app.post("/api/chart-patterns")
    def chart_pattern_save(req: PatternSpecRequest):
        from .patterns.library import save
        from .patterns.spec import SpecError
        try:
            return save(st, req.text)
        except SpecError as e:
            raise HTTPException(400, str(e))

    @app.delete("/api/chart-patterns/{slug}")
    def chart_pattern_delete(slug: str):
        from .patterns.library import delete
        if not delete(st, slug):
            raise HTTPException(404, "no such pattern")
        return {"ok": True}

    @app.get("/api/chart-patterns/{slug}/matches")
    def chart_pattern_matches(slug: str, demo: bool = False):
        from .patterns.library import load, match
        from .patterns.spec import SpecError
        try:
            spec = load(st, slug)
        except SpecError as e:
            raise HTTPException(404, str(e))
        return _research(match, st, spec, demo)

    @app.get("/api/links")
    def links(demo: bool = False):
        from .patterns.service import links_overview
        return _research(links_overview, st, demo)

    @app.get("/api/links/peers/{symbol}")
    def link_peers(symbol: str, demo: bool = False):
        from .patterns.service import peers
        return _research(peers, st, symbol, demo)

    @app.get("/api/links/sector")
    def link_sector(name: str, demo: bool = False):
        from .patterns.service import sector_links
        return _research(sector_links, st, name, demo)

    @app.get("/api/links/pair")
    def link_pair(a: str, b: str, demo: bool = False, window: int = 60):
        from .patterns.service import pair_links
        if window not in (20, 60, 120, 250):
            raise HTTPException(400, "window must be 20, 60, 120 or 250 sessions")
        return _research(pair_links, st, a, b, demo, window)

    # ---- setups: look-alikes by what changed -----------------------------------------------
    def _setup(fn, *a, **kw):
        from .patterns.setups import SetupError
        try:
            return _research(fn, *a, **kw)
        except SetupError as e:
            raise HTTPException(400, str(e))

    @app.get("/api/setups/event")
    def setup_from_event(symbol: str, start: str = Query(..., pattern=r"^\d{4}-\d{2}-\d{2}$"),
                         end: str = Query(..., pattern=r"^\d{4}-\d{2}-\d{2}$"), demo: bool = False):
        from .patterns.setups import from_event
        return _setup(from_event, st, symbol, start, end, demo)

    @app.post("/api/setups/scan")
    def setup_scan(req: SetupRequest):
        from .patterns.setups import scan_setup
        return _setup(scan_setup, st, req.setup, req.demo)

    @app.post("/api/setups/save")
    def setup_save(req: SetupRequest):
        from .journal.changes import PatternError, add_card
        if not req.save_id.strip():
            raise HTTPException(400, "give the setup a short id")
        try:
            return add_card(st, {**req.setup, "id": req.save_id.strip()})
        except PatternError as e:
            raise HTTPException(400, str(e))

    @app.get("/api/setups/cards")
    def setup_cards():
        from .journal.changes import cards
        return cards(st)

    @app.get("/api/setups/card/{card_id}")
    def setup_card(card_id: str, demo: bool = False):
        from .patterns.setups import scan_card
        try:
            return _setup(scan_card, st, card_id, demo)
        except HTTPException as e:
            if e.status_code == 404:
                raise HTTPException(404, f"no pattern card {card_id!r}")
            raise

    # ---- part 5: YouTube channel calls --------------------------------------------------
    yjob: dict = {"running": False, "message": "", "result": None, "error": None, "started_at": None,
                  "stages": {}, "current": None}
    yctl: dict = {"control": None}       # the RunControl of the run going now

    def _job() -> dict:
        c = yctl["control"]
        s = c.state() if c is not None and yjob["running"] else {"asks": {}, "stopping": False}
        return {**yjob, "asks": s["asks"], "stopping": s["stopping"]}

    def _in_run(vid: str) -> bool:
        s = yjob["stages"].get(vid)
        return bool(yjob["running"] and yctl["control"] is not None and s and s["stage"] in ("waiting", "watching"))

    @app.get("/api/youtube")
    def youtube():
        from .youtube.store import overview
        return {**overview(st), "job": _job()}

    @app.post("/api/youtube/stop")
    def youtube_stop_run():
        """Stop the run going now: the video being watched and the rest stay waiting."""
        if not yjob["running"] or yctl["control"] is None:
            raise HTTPException(409, "no run is going")
        yctl["control"].stop_run()
        yjob.update(message="stopping the run")
        return _job()

    @app.post("/api/youtube/videos/{video_id}/stop")
    def youtube_stop_video(video_id: str):
        """Stop Gemini watching this video (or skip it if it is still waiting its turn in this run)."""
        from .youtube.sources import SourceError, video_id as vid_of
        try:
            vid = vid_of(video_id)
        except SourceError as e:
            raise HTTPException(400, str(e))
        if not _in_run(vid):
            raise HTTPException(409, "this video is not being read now; use Remove to take it off the queue")
        yctl["control"].request(vid, "stop")
        return {"ok": True, "stopping": True}

    @app.post("/api/youtube/channels")
    def youtube_add_channel(req: ChannelRequest):
        from .youtube.sources import SourceError
        from .youtube.store import add_channel
        try:
            return add_channel(st, req.handle)
        except SourceError as e:
            raise HTTPException(400, str(e))

    def _ch(fn, channel):
        if not fn(st, channel):
            raise HTTPException(404, "not following that channel")
        return {"ok": True}

    @app.post("/api/youtube/channels/{channel}/drop")
    @app.post("/api/youtube/channels/{channel}/pause")
    def youtube_pause_channel(channel: str):
        from .youtube.store import drop_channel
        return _ch(drop_channel, channel)

    @app.post("/api/youtube/channels/{channel}/resume")
    def youtube_resume_channel(channel: str):
        from .youtube.store import set_channel_active
        return _ch(lambda s, c: set_channel_active(s, c, True), channel)

    @app.delete("/api/youtube/channels/{channel}")
    def youtube_remove_channel(channel: str):
        from .youtube.store import remove_channel
        return _ch(remove_channel, channel)

    @app.post("/api/youtube/videos")
    def youtube_add_video(req: VideoRequest):
        from .youtube.store import add_videos
        r = add_videos(st, req.url, req.channel)
        if not r["added"] and not r["already"]:
            raise HTTPException(400, "; ".join(r["errors"]) or "no YouTube links found")
        return r

    @app.delete("/api/youtube/videos/{video_id}")
    def youtube_remove_video(video_id: str):
        from .youtube.sources import SourceError
        from .youtube.sources import video_id as vid_of
        from .youtube.store import remove_video
        try:
            if _in_run(vid_of(video_id)):           # the run drops it (and throws away Gemini's answer)
                yctl["control"].request(vid_of(video_id), "remove")
                return {"ok": True, "stopping": True}
            ok = remove_video(st, video_id)
        except SourceError as e:
            raise HTTPException(400, str(e))
        if not ok:
            raise HTTPException(409, "only videos not yet read can be removed (read ones have locked calls)")
        return {"ok": True}

    @app.post("/api/youtube/videos/{video_id}/retry")
    def youtube_retry_video(video_id: str):
        from .youtube.sources import SourceError
        from .youtube.store import retry_video
        try:
            ok = retry_video(st, video_id)
        except SourceError as e:
            raise HTTPException(400, str(e))
        if not ok:
            raise HTTPException(409, "only failed or skipped videos can be retried")
        return {"ok": True}

    @app.post("/api/youtube/videos/retry-failed")
    def youtube_retry_failed():
        from .youtube.store import retry_failed
        return {"requeued": retry_failed(st)}

    @app.post("/api/youtube/aliases")
    def youtube_alias(req: AliasRequest):
        from .youtube.store import set_alias
        set_alias(st, req.name, req.symbol)
        return {"ok": True}

    @app.get("/api/youtube/videos/{video_id}")
    def youtube_video(video_id: str):
        from .youtube.sources import SourceError
        from .youtube.store import extraction
        try:
            ex = extraction(st, video_id)
        except SourceError as e:
            raise HTTPException(400, str(e))
        if ex is None:
            raise HTTPException(404, "not read yet")
        return ex

    @app.post("/api/youtube/run")
    def youtube_run():
        """Find new videos and have Gemini read them, in the background; poll GET /api/youtube."""
        from .youtube.store import RunControl
        if yjob["running"]:
            raise HTTPException(409, "already reading videos")
        yctl["control"] = control = RunControl()
        now = lambda: datetime.now(timezone.utc).isoformat(timespec="seconds")  # noqa: E731
        yjob.update(running=True, message="checking followed channels for new uploads", result=None, error=None,
                    started_at=now(), stages={}, current=None)

        def step(vid: str, stage: str, detail: str) -> None:
            # Live per-video state: {video_id: {stage, detail, since}}; `current` is the one Gemini is on.
            yjob["stages"] = {**yjob["stages"], vid: {"stage": stage, "detail": detail, "since": now()}}
            if stage in ("watching", "reading", "logging"):
                yjob["current"] = vid
            elif yjob["current"] == vid:
                yjob["current"] = None

        def work():
            from .youtube.store import discover, process
            try:
                d = discover(st)
                yjob.update(message="sending queued videos to Gemini")
                r = {"processed": 0, "logged": 0, "unmatched": 0, "errors": [], "stopped": None,
                     "cancelled": "You stopped the run before any video was sent."} if control.stopping else \
                    process(st, log=lambda m: yjob.update(message=m), progress=step, control=control)
                yjob.update(result={"new": d["new"], **r, "errors": d["errors"] + r["errors"]}, message="done")
            except Exception as e:  # noqa: BLE001 - shown to the user
                yjob.update(error=str(e))
            finally:
                yjob.update(running=False)

        threading.Thread(target=work, daemon=True).start()
        return _job()

    # ---- testing strategies heard in videos ----------------------------------------------
    ljob: dict = {"running": False, "id": None, "message": "", "error": None}

    @app.get("/api/youtube/lab")
    def youtube_lab():
        from .youtube.lab import overview
        return {**overview(st), "job": dict(ljob), "has_prices": bool(runs.data_status(st).get("price_symbols"))}

    def _lab(fn, *a):
        from .youtube.lab import LabError
        try:
            return fn(*a)
        except LabError as e:
            raise HTTPException(400, str(e))

    @app.post("/api/youtube/lab/{sid}/draft")
    def youtube_lab_draft(sid: str):
        from .youtube.lab import draft_rules
        return _lab(draft_rules, st, sid)

    @app.put("/api/youtube/lab/{sid}")
    def youtube_lab_save(sid: str, req: LabRulesRequest):
        from .youtube.lab import save_rules
        return _lab(save_rules, st, sid, req.model_dump())

    @app.post("/api/youtube/lab/{sid}/test")
    def youtube_lab_test(sid: str, req: LabTestRequest):
        """Backtest + walk-forward of the strategy's rules, in the background; poll GET /api/youtube/lab."""
        from .youtube.lab import LabError, check_id, get_rules, run_test
        _lab(check_id, sid)
        if ljob["running"]:
            raise HTTPException(409, "a strategy test is already running")
        if not get_rules(st, sid):
            raise HTTPException(400, "write or draft the rules first")
        ljob.update(running=True, id=sid, message="starting", error=None)

        def work():
            try:
                run_test(st, sid, start=req.start, demo=req.demo, progress=lambda m: ljob.update(message=m))
                ljob.update(message="done")
            except (LabError, runs.SetupError) as e:
                ljob.update(error=str(e))
            except Exception as e:  # noqa: BLE001 - shown to the user
                ljob.update(error=f"the test broke off: {e}")
            finally:
                ljob.update(running=False)

        threading.Thread(target=work, daemon=True).start()
        return dict(ljob)

    rjob: dict = {"running": False, "message": "", "id": None, "error": None}

    @app.post("/api/rulebook-tests")
    def start_rulebook_test(req: RulebookTestRequest):
        """Replays the rulebook at past month-ends in the background; poll /api/rulebook-tests/status."""
        if not run_lock.acquire(blocking=False):
            raise HTTPException(409, "a backtest is already running")
        rjob.update(running=True, message="starting", id=None, error=None)

        def work():
            try:
                out = runs.rulebook_test(st, req.start, req.end, req.universe, demo=req.demo, use_holdout=req.use_holdout,
                                         top_n=req.top_n, rules_text=req.rules_text, compare_text=req.compare_text,
                                         progress=lambda m: rjob.update(message=m))
                rjob.update(id=out.name, message="done")
            except Exception as e:  # noqa: BLE001 - shown to the user
                rjob.update(error=str(e))
            finally:
                rjob.update(running=False)
                run_lock.release()

        threading.Thread(target=work, daemon=True).start()
        return dict(rjob)

    @app.get("/api/rulebook-tests/status")
    def rulebook_test_status():
        return dict(rjob)

    @app.get("/api/rulebook-tests")
    def rulebook_tests():
        from .backtest.rulebook_test import list_runs
        return list_runs(st)

    @app.get("/api/rulebook-tests/{run_id}")
    def rulebook_test_result(run_id: str):
        from .backtest.rulebook_test import read_run
        try:
            return read_run(st, run_id)
        except FileNotFoundError:
            raise HTTPException(404, "run not found")

    from .api_extra import register
    register(app, st, _records)
    from .api_deep import register as register_deep
    register_deep(app, st)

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
