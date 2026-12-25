"""The BRD pipeline: Fetch -> Validate -> Normalize -> Store (-> indicators, screens later).

    1. Fetch the primary source: Upstox daily candles per stock (PRIMARY_EOD_PROVIDER = UPSTOX,
       data/upstox_eod.py, already split/bonus adjusted), or NSE bhavcopy days (NSE; raw files
       in data/raw/nse/bhavcopy/). Without an Upstox token the run falls back to NSE and says so.
    2. Store normalized rows in store/eod/<year>.parquet (IST trading dates, `source` column).
    3. Fetch Yahoo rows for tracked symbols (secondary), raw kept in data/raw/yahoo/,
       normalized in store/yahoo/<year>.parquet with the day they were fetched.
    4. Validate every tracked NSE row -> store/eod_validated/<year>.parquet with status and reasons.
    5. Publish split-adjusted OHLCV from usable rows (VERIFIED by default) to store/ohlcv/,
       which the backtester reads.
    6. Write a run log to data/logs/.

Dates are NSE trading dates in IST (MARKET_TIMEZONE); bhavcopy dates carry no time of day.
No step reads a later date to decide an earlier one except the split adjustment, which is
the standard back-adjustment and is the reason actual prices are stored separately.
"""
from __future__ import annotations

import json
import logging
import re
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd

from ..config import Settings
from .providers import ProviderDisabled, build_providers
from . import instruments
from .store import Store
from .validate import ValidationConfig, summarize_quality, usable_ohlcv, validate
from ..files import write_text
from ..files import guarded

log = logging.getLogger(__name__)

EOD, YAHOO, VALIDATED = "eod", "yahoo", "eod_validated"


def parse_range(text: str, end: date) -> date:
    m = re.fullmatch(r"\s*(\d+)\s*([ymd])\s*", str(text).lower())
    if not m:
        raise ValueError(f"HISTORICAL_DATA_RANGE must look like 5y, 18m or 90d, got {text!r}")
    n, unit = int(m.group(1)), m.group(2)
    offset = {"y": pd.DateOffset(years=n), "m": pd.DateOffset(months=n), "d": pd.DateOffset(days=n)}[unit]
    return (pd.Timestamp(end) - offset).date()


def market_today(st: Settings) -> date:
    return datetime.now(ZoneInfo(st.data("MARKET_TIMEZONE"))).date()


def tracked_symbols(st: Settings, store: Store) -> list[str] | None:
    """Universe symbols ever in the index (point-in-time), or today's list, or None if not set up."""
    from .. import runs
    for mode in ("pit", "current"):
        try:
            return sorted(runs.load_universe(store, mode).all_symbols_ever())
        except runs.SetupError:
            continue
    return None


class RunLog:
    def __init__(self, store: Store, kind: str) -> None:
        self.path = store.data_dir / "logs" / f"{kind}-{datetime.now():%Y%m%d-%H%M%S}.json"
        self.data: dict = {"kind": kind, "started": datetime.now().isoformat(timespec="seconds"), "steps": []}

    def step(self, name: str, **info) -> None:
        log.info("%s: %s", name, info)
        self.data["steps"].append({"step": name, **info})

    def save(self, **extra) -> Path:
        self.data.update(extra, finished=datetime.now().isoformat(timespec="seconds"))
        self.path.parent.mkdir(parents=True, exist_ok=True)
        write_text(self.path, json.dumps(self.data, indent=2, default=str))
        return self.path


def latest_log(store: Store) -> dict | None:
    d = store.data_dir / "logs"
    files = sorted(d.glob("*.json")) if d.exists() else []
    return json.loads(files[-1].read_text()) if files else None


@guarded('market')
def run_eod(st: Settings, start: date | None = None, end: date | None = None, backfill: bool = False,
            symbols: list[str] | None = None, use_yahoo: bool = True, echo=print) -> dict:
    store = Store(st.data_dir)
    providers = build_providers(st)
    end = end or market_today(st)
    if backfill:
        start = parse_range(st.data("HISTORICAL_DATA_RANGE"), end)
    elif start is None:
        last = store.read_partitioned(EOD, columns=["date"])
        start = (last["date"].max().date() + timedelta(days=1)) if not last.empty else end - timedelta(days=10)
    runlog = RunLog(store, "eod")
    tracked = [s.upper() for s in symbols] if symbols else tracked_symbols(st, store)

    # 1-2. Primary source
    primary = st.data("PRIMARY_EOD_PROVIDER").upper()
    readjusted: list[str] = []
    if primary == "UPSTOX" and not (providers.get("UPSTOX") and providers["UPSTOX"].enabled):
        echo("Upstox is the primary source but UPSTOX_ACCESS_TOKEN is not set in .env: using the NSE bhavcopy this run")
        runlog.step("upstox_fetch", skipped="no UPSTOX_ACCESS_TOKEN; fell back to NSE")
        primary = "NSE"
    if primary == "UPSTOX":
        from .upstox import UpstoxError
        from .upstox_eod import fetch_eod, targets
        if end == market_today(st) and datetime.now(ZoneInfo(st.data("MARKET_TIMEZONE"))).hour < 16:
            end = end - timedelta(days=1)  # today's candle is not final before the close
        listed = instruments.refresh(st)
        runlog.step("instruments", result=listed)
        echo(f"Upstox list of shares: {listed}")
        syms = [s.upper() for s in symbols] if symbols else targets(st, store, tracked)
        full_start = parse_range(st.data("HISTORICAL_DATA_RANGE"), end)
        echo(f"Upstox daily candles for {len(syms)} stocks up to {end} (1 request each, about {len(syms) // 60 + 1} min; "
             f"stocks without Upstox history get {st.data('HISTORICAL_DATA_RANGE')})")
        try:
            r = fetch_eod(st, store, syms, start, end, full_start, eod_table=EOD, echo=echo, force_full=backfill)
        except UpstoxError as e:
            echo(f"  Upstox stopped: {e}")
            runlog.step("upstox_fetch", error=str(e))
            r = {"rows": 0, "fetched": [], "full_history": [], "readjusted": [], "failures": {}, "no_isin": []}
        readjusted = r["readjusted"]
        runlog.step("upstox_fetch", end=end, rows=r["rows"], stocks=len(r["fetched"]), full_history=len(r["full_history"]),
                    readjusted=readjusted, failures=[f"{k}: {v}" for k, v in r["failures"].items()][:50],
                    no_isin=r["no_isin"][:50])
        echo(f"  stored {r['rows']} Upstox rows for {len(r['fetched'])} stocks"
             + (f"; full history for {len(r['full_history'])}" if r["full_history"] else "")
             + (f"; re-adjusted after a split or bonus: {', '.join(readjusted)}" if readjusted else "")
             + (f"; {len(r['failures'])} failed" if r["failures"] else "")
             + (f"; {len(r['no_isin'])} without an ISIN (tradeos nse-masters)" if r["no_isin"] else ""))
        if not symbols:
            tracked = sorted(set(tracked or []) | set(syms))
        if r["full_history"]:
            start = min(start, full_start)  # the cross-check below must cover the new history too
    else:
        _nse_fetch(st, store, providers, start, end, runlog, echo)

    # 3. Yahoo secondary
    yahoo = providers["YAHOO"]
    if use_yahoo and yahoo.enabled and tracked:
        echo(f"Yahoo cross-check data for {len(tracked)} symbols, {start} to {end}")
        try:
            y = yahoo.daily_bars(tracked, start, end, progress=lambda n, total: echo(f"  batch {n}/{total}"))
            if readjusted:  # a split or bonus re-adjusted the whole Upstox history: refresh Yahoo's too
                full = parse_range(st.data("HISTORICAL_DATA_RANGE"), end)
                y = pd.concat([y, yahoo.daily_bars(readjusted, full, end)], ignore_index=True)
            y["fetched_at"] = pd.Timestamp(market_today(st))
            yw = store.upsert_partitioned(YAHOO, y, ["symbol", "date"])
            runlog.step("yahoo_fetch", rows=yw, failures=[f"{b}: {e}" for b, e in yahoo.failures][:50])
            echo(f"  stored {yw} Yahoo rows ({len(yahoo.failures)} batches or symbols with problems)")
        except ProviderDisabled as e:
            runlog.step("yahoo_fetch", skipped=str(e))
            echo(f"  skipped: {e}")
    else:
        why = ("switched off" if not yahoo.enabled else "--no-yahoo" if not use_yahoo
               else "no symbol list: import the Nifty 500 list or pass --symbols")
        runlog.step("yahoo_fetch", skipped=why)
        echo(f"Yahoo skipped ({why}); rows can't be VERIFIED without it")

    summary = run_validate(st, symbols=tracked, runlog=runlog, echo=echo)
    path = runlog.save(summary={k: summary[k] for k in ("rows", "symbols", "counts", "last_date")})
    echo(f"log: {path}")
    return summary


def _nse_fetch(st: Settings, store: Store, providers: dict, start: date, end: date, runlog: "RunLog", echo) -> None:
    """NSE bhavcopy days (PRIMARY_EOD_PROVIDER = NSE, or no Upstox token)."""
    nse = providers["NSE"]
    echo(f"NSE bhavcopy {start} to {end} (about {max(0, (end - start).days) * 5 // 7} trading days, "
         f"{nse.info().note.split('.')[0].lower()}; cached days are not downloaded again)")
    seen_month = {"m": None}

    def nse_progress(d, n, failures):
        if d.month != seen_month["m"]:
            seen_month["m"] = d.month
            echo(f"  {d:%b %Y}: {n} files so far, {len(failures)} failures")
    bars = nse.daily_bars(None, start, end, progress=nse_progress) if start <= end else pd.DataFrame()
    written = store.upsert_partitioned(EOD, bars, ["symbol", "date"]) if not bars.empty else 0
    if not bars.empty:
        store.append_table("delivery", bars[["date", "symbol", "series", "close", "volume", "turnover_lacs",
                                             "deliv_qty", "deliv_pct"]], ["date", "symbol", "series"])
    runlog.step("nse_fetch", start=start, end=end, rows=written,
                days=0 if bars.empty else int(bars["date"].nunique()),
                failures=[f"{d}: {e}" for d, e in getattr(nse, "failures", [])])
    echo(f"  stored {written} NSE rows")


@guarded('market')
def run_validate(st: Settings, symbols: list[str] | None = None, runlog: RunLog | None = None, echo=print) -> dict:
    store = Store(st.data_dir)
    own_log = runlog is None
    runlog = runlog or RunLog(store, "validate")
    symbols = symbols or tracked_symbols(st, store)
    nse = store.read_partitioned(EOD, symbols=symbols)
    yahoo = store.read_partitioned(YAHOO, symbols=symbols)
    actions = store.read_table("corporate_actions")
    yahoo_on = build_providers(st)["YAHOO"].enabled
    cfg = ValidationConfig.from_settings(st.validation(), secondary_enabled=yahoo_on)
    v = validate(nse, yahoo, actions, cfg)
    # Replace only the stocks checked in this run; everyone else's rows stay as they were.
    before = store.read_partitioned(VALIDATED)
    if not before.empty and not v.empty:
        before = before[~before["symbol"].isin(set(v["symbol"]))]
    if not v.empty:
        store.write_partitioned(VALIDATED, v if before.empty else pd.concat([before, v], ignore_index=True))
    usable = st.validation()["usable_statuses"]
    published = usable_ohlcv(v, usable)
    for sym, df in published.items():
        store.write_ohlcv(sym, df, merge=False)  # the NSE history is the source of truth
    withdrawn = sorted(set() if v.empty else {s for s in set(v["symbol"]) - set(published) if store.ohlcv_path(s).exists()})
    for sym in withdrawn:
        store.drop_ohlcv(sym)  # none of its prices pass any more, so backtests must not keep the old ones
    summary = summarize_quality(v)
    runlog.step("validate", rows=summary["rows"], counts=summary["counts"], published_symbols=len(published), withdrawn=withdrawn[:50],
                usable_statuses=usable, scope="tracked universe" if symbols else "all NSE symbols")
    c = summary["counts"]
    echo(f"validated {summary['rows']} rows: {c['VERIFIED']} VERIFIED, {c['UNVERIFIED']} UNVERIFIED, "
         f"{c['INVALID']} INVALID; {len(published)} symbols published for backtests ({', '.join(usable)} rows only)"
         + (f"; {len(withdrawn)} taken out, because none of their prices pass any more" if withdrawn else ""))
    if own_log:
        runlog.save(summary={k: summary[k] for k in ("rows", "symbols", "counts", "last_date")})
    return summary
