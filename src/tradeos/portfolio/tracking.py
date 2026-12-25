"""Daily close tracking for chosen portfolio stocks, from Upstox.

You switch tracking on per holding (Portfolio page "Track daily" button, or `tradeos track SYMBOL`).
Each trading day after the close, `run()` records one row per tracked stock:

  * today's daily candle from the Upstox intraday endpoint
    (GET /v3/historical-candle/intraday/NSE_EQ|ISIN/days/1). Upstox staff say today's candle only
    reaches the normal historical endpoint around 7 am the next day, so the intraday one is the
    only same-evening source. Checked against the Upstox docs on 2026-12-17;
  * the stored history up to yesterday is first brought up to date from the Upstox historical
    endpoint (data/upstox_eod.py), so the 50/200-day averages and the 52-week range are current;
  * today's candle is also written to store/eod (source UPSTOX), so the Portfolio page values
    the holding at today's close. The next morning's history fetch overwrites it with the final one.

What runs it:
  * the Trade OS server (`tradeos dev` / `tradeos serve`) checks every few minutes and runs once
    per weekday after [tracking] run_after (default 15:45 IST);
  * `tradeos track-run`, for Windows Task Scheduler (`tradeos track-schedule --install` adds a
    weekday 15:45 task) when the server is not open;
  * `tradeos daily` runs it too if today's run has not happened.
A weekday with no candle for today (an NSE holiday) is recorded as "no trading today".

Measurements only, not advice. Files (git-ignored, private):
    data/manual/portfolio_tracking.json   which stocks are tracked and since when
    data/store/portfolio_track.parquet    one row per stock per trading day
    data/store/portfolio_track_run.json   the last run: when, what happened, errors
"""
from __future__ import annotations

import json
import logging
import threading
import time
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

from ..accounting.portfolio import since_statement
from ..config import Settings
from ..data import entered
from ..data.actions import recorded
from ..data.bars import adjusted_bars, rebase_factor
from ..data.instruments import issuer
from ..data.store import Store
from ..files import write_text
from ..files import guarded

log = logging.getLogger(__name__)

TRACK_FILE = "portfolio_tracking.json"
TABLE = "portfolio_track"
RUN_FILE = "portfolio_track_run.json"
SOURCE = "UPSTOX"
MARKET_CLOSE = (15, 30)   # NSE equities close at 15:30 IST; earlier candles are still moving
DEFAULTS = {"run_after": "15:45", "in_app": True, "check_every_minutes": 5, "big_move_pct": 5.0}
INTRADAY_URL = "https://api.upstox.com/v3/historical-candle/intraday/NSE_EQ%7C{isin}/days/1"


def settings(st: Settings) -> dict:
    return {**DEFAULTS, **st.section("tracking")}


def _tz(st: Settings) -> ZoneInfo:
    return ZoneInfo(st.data("MARKET_TIMEZONE"))


# ---- which stocks --------------------------------------------------------------------------------

def _track_path(store: Store) -> Path:
    return store.manual / TRACK_FILE


def tracked(st: Settings) -> dict[str, dict]:
    p = _track_path(Store(st.data_dir))
    if not p.exists():
        return {}
    try:
        return json.loads(p.read_text()).get("stocks", {})
    except (ValueError, OSError):
        return {}


@guarded('tracked')
def set_tracking(st: Settings, symbol: str, on: bool, isin: str | None = None, name: str | None = None,
                 today: date | None = None) -> dict[str, dict]:
    store = Store(st.data_dir)
    stocks = tracked(st)
    sym = symbol.strip().upper()
    if not sym:
        raise ValueError("no symbol")
    if on:
        if sym not in stocks:
            from ..rules.upstox_fundamentals import isin_map
            isin = isin or isin_map(st).get(sym)
            if not isin:
                raise ValueError(f"{sym}: no ISIN known, so Upstox can't be asked for it (run tradeos nse-masters)")
            stocks[sym] = {"isin": isin, "name": name or sym,
                           "since": str(today or datetime.now(_tz(st)).date()),
                           "added": datetime.now().isoformat(timespec="seconds")}
    else:
        stocks.pop(sym, None)
    p = _track_path(store)
    p.parent.mkdir(parents=True, exist_ok=True)
    write_text(p, json.dumps({"stocks": stocks}, indent=2))
    return stocks


# ---- run state -----------------------------------------------------------------------------------

def last_run(st: Settings) -> dict:
    p = Store(st.data_dir).store / RUN_FILE
    try:
        return json.loads(p.read_text()) if p.exists() else {}
    except (ValueError, OSError):
        return {}


def _save_run(st: Settings, info: dict) -> None:
    p = Store(st.data_dir).store / RUN_FILE
    p.parent.mkdir(parents=True, exist_ok=True)
    write_text(p, json.dumps(info, indent=2, default=str))


def due(st: Settings, now: datetime | None = None) -> tuple[bool, str]:
    """Is today's run due now? (weekday, after run_after, not done yet today, something tracked)."""
    now = now or datetime.now(_tz(st))
    if not tracked(st):
        return False, "nothing tracked"
    if now.weekday() >= 5:
        return False, "weekend"
    hh, mm = (int(x) for x in str(settings(st)["run_after"]).split(":"))
    if (now.hour, now.minute) < (hh, mm):
        return False, f"waiting for {hh:02d}:{mm:02d}"
    lr = last_run(st)
    if lr.get("market_date") == str(now.date()) and lr.get("status") in ("ok", "no_session", "partial"):
        return False, "already ran today"
    return True, "due"


# ---- fetching ------------------------------------------------------------------------------------

def today_candle(client, isin: str, day: date) -> tuple[list | None, str | None]:
    """Today's daily candle from the Upstox intraday endpoint, or (None, reason)."""
    status, body = client.request(INTRADAY_URL.format(isin=isin), label=f"today's candle for {isin}")
    if status != 200:
        return None, f"HTTP {status}: {str(body)[:160]}"
    candles = ((body.get("data") if isinstance(body, dict) else None) or {}).get("candles") or []
    for c in candles:
        if isinstance(c, list) and len(c) >= 6 and str(c[0])[:10] == str(day):
            return c, None
    return None, "no candle for today"


def _metrics(bars: pd.DataFrame, cfg: dict, since_close: float | None, avg_price: float | None,
             qty: float | None) -> dict:
    """Plain measurements for the last bar of one stock's history (sorted, today last)."""
    b = bars.sort_values("date").drop_duplicates("date", keep="last").reset_index(drop=True)
    c, hi, lo, v = b["close"].astype(float), b["high"].astype(float), b["low"].astype(float), b["volume"].astype(float)
    last = float(c.iloc[-1])
    prev = float(c.iloc[-2]) if len(c) > 1 else None
    yr = slice(max(0, len(c) - 252), len(c))
    ma50 = float(c.tail(50).mean()) if len(c) >= 50 else None
    ma200 = float(c.tail(200).mean()) if len(c) >= 200 else None
    prev50 = float(c.iloc[-51:-1].mean()) if len(c) >= 51 else None
    prev200 = float(c.iloc[-201:-1].mean()) if len(c) >= 201 else None
    hi52, lo52 = float(hi.iloc[yr].max()), float(lo.iloc[yr].min())
    prev_hi52 = float(hi.iloc[max(0, len(c) - 253):len(c) - 1].max()) if len(c) > 1 else None
    prev_lo52 = float(lo.iloc[max(0, len(c) - 253):len(c) - 1].min()) if len(c) > 1 else None
    vol20 = float(v.iloc[-21:-1].mean()) if len(v) > 1 else None
    day_pct = (last / prev - 1) * 100 if prev else None
    notes = []
    if day_pct is not None and abs(day_pct) >= float(cfg["big_move_pct"]):
        notes.append(f"{'Up' if day_pct > 0 else 'Down'} {abs(day_pct):.1f}% today")
    if ma200 and prev200 and prev is not None:
        if prev >= prev200 and last < ma200:
            notes.append("Closed below its 200-day average")
        elif prev < prev200 and last >= ma200:
            notes.append("Closed above its 200-day average")
    if ma50 and prev50 and prev is not None:
        if prev >= prev50 and last < ma50:
            notes.append("Closed below its 50-day average")
        elif prev < prev50 and last >= ma50:
            notes.append("Closed above its 50-day average")
    if prev_hi52 and float(hi.iloc[-1]) > prev_hi52 and len(c) >= 200:
        notes.append("New 52-week high")
    if prev_lo52 and float(lo.iloc[-1]) < prev_lo52 and len(c) >= 200:
        notes.append("New 52-week low")
    if vol20 and float(v.iloc[-1]) >= 2 * vol20:
        notes.append(f"Volume {float(v.iloc[-1]) / vol20:.1f}x its 20-day average")
    pnl_pct = (last / avg_price - 1) * 100 if avg_price else None
    return {
        "open": float(b["open"].iloc[-1]), "high": float(hi.iloc[-1]), "low": float(lo.iloc[-1]), "close": last,
        "volume": float(v.iloc[-1]), "prev_close": prev, "day_pct": day_pct,
        "since_tracking_pct": (last / since_close - 1) * 100 if since_close else None,
        "pnl_pct": pnl_pct, "value": last * qty if qty else None,
        "ma50": ma50, "ma200": ma200,
        "above_50dma": None if ma50 is None else last > ma50, "above_200dma": None if ma200 is None else last > ma200,
        "high_52w": hi52, "low_52w": lo52, "from_high_pct": (last / hi52 - 1) * 100 if hi52 else None,
        "volume_x20d": float(v.iloc[-1]) / vol20 if vol20 else None,
        "notes": "; ".join(notes),
    }


def _holdings(st: Settings) -> dict[str, dict]:
    """Symbol -> qty and average buy price from the latest holdings statement."""
    from .research import load_snapshot, snapshots
    store = Store(st.data_dir)
    snaps = snapshots(store)
    if not snaps:
        return {}
    h, _ = load_snapshot(store, snaps[-1])
    syms = [s for s in h["symbol"] if isinstance(s, str)]
    if not syms:
        return {}
    yours = entered.load(st, "portfolio")
    bars, listed = adjusted_bars(st, symbols=syms, start=pd.Timestamp(snaps[-1]) - pd.Timedelta(days=10)), recorded(st, syms)
    out = {}
    for _, r in h.iterrows():
        if isinstance(r["symbol"], str):
            cost = float(r["buy_value"] or 0) if r.get("cost_known") else None
            now = since_statement(r["symbol"], float(r["qty"] or 0), cost, r["close"], snaps[-1], bars[bars["symbol"] == r["symbol"]],
                                  listed, yours, None if bars.empty else bars["date"].max())
            for x in now["lots"]:
                out[x["symbol"]] = {"qty": None if now["unsure"] else x["qty"],
                                    "avg_price": x["cost"] / x["qty"] if x["cost"] and x["qty"] and not now["unsure"] else None}
    return out


_run_lock = threading.Lock()


@guarded('market')
def run(st: Settings, now: datetime | None = None, client=None, history_client=None, force: bool = False,
        echo=print) -> dict:
    """Record today's close for every tracked stock. Returns what happened (also saved as the last run).
    One run at a time: the server's timer and the Run now button wait for each other."""
    with _run_lock:
        return _run(st, now, client, history_client, force, echo)


def _run(st: Settings, now: datetime | None, client, history_client, force: bool, echo) -> dict:
    from ..data import upstox
    from ..data.pipeline import EOD, parse_range
    from ..data.upstox_eod import candles_frame, fetch_eod
    from ..rules.upstox_fundamentals import isin_map
    tz = _tz(st)
    now = now or datetime.now(tz)
    today = now.date()
    stocks = tracked(st)
    info = {"ran_at": now.isoformat(timespec="seconds"), "market_date": str(today), "stocks": len(stocks),
            "recorded": [], "errors": {}, "status": "ok", "message": ""}
    if not stocks:
        info.update(status="idle", message="No stocks are tracked yet.")
        return info
    if now.weekday() < 5 and (now.hour, now.minute) < MARKET_CLOSE:
        return {**info, "status": "skipped",
                "message": "The market is still open; today's close is recorded after 15:30 IST"}
    if not force:
        ok, why = due(st, now)
        if not ok:
            return {**info, "status": "skipped", "message": why}
    if client is None:
        if not upstox.token():
            info.update(status="error", message=f"No Upstox token: add {upstox.TOKEN_ENV} to .env")
            _save_run(st, info)
            return info
        from ..data.ratelimit import MinInterval
        gap = float({"seconds_between_requests": 1.0, **st.section("upstox")}["seconds_between_requests"])
        client = upstox.UpstoxClient(upstox.token() or "", limiter=MinInterval(gap))
    store = Store(st.data_dir)
    syms = list(stocks)
    cfg = settings(st)
    try:
        # 1) history up to yesterday from the normal Upstox daily endpoint
        yesterday = today - timedelta(days=1)
        full_start = parse_range(st.data("HISTORICAL_DATA_RANGE"), yesterday)
        h = fetch_eod(st, store, syms, yesterday - timedelta(days=10), yesterday, full_start, eod_table=EOD,
                      client=history_client or client, echo=None)
        info["errors"].update({s: f"history: {e}" for s, e in h["failures"].items()})
        # 2) today's candle per stock
        rows, no_candle, candles = [], [], {}
        old = store.read_table(TABLE)
        isins = isin_map(st)
        for sym in syms:
            meta = stocks[sym]
            now_isin = isins.get(sym, meta["isin"])
            if issuer(now_isin) == issuer(meta["isin"]):   # a split gave the share a new ISIN
                meta = {**meta, "isin": now_isin}
            candle, err = today_candle(client, meta["isin"], today)
            if candle is None:
                if err == "no candle for today":
                    no_candle.append(sym)
                else:
                    info["errors"][sym] = err
                continue
            candles[sym] = candle
            store.upsert_partitioned(EOD, candles_frame(sym, [candle]), ["symbol", "date"])
        hold = _holdings(st)   # after today's prices are in, so a split today is seen
        for sym in candles:
            meta = stocks[sym]
            bars = adjusted_bars(st, symbols=[sym])
            since_close = _since_close(old, bars, sym, meta["since"])
            hq = hold.get(sym, {})
            m = _metrics(bars, cfg, since_close, hq.get("avg_price"), hq.get("qty"))
            rows.append({"date": pd.Timestamp(today), "symbol": sym, **m, "source": SOURCE,
                         "recorded_at": now.isoformat(timespec="seconds")})
            info["recorded"].append(sym)
        if rows:
            store.append_table(TABLE, pd.DataFrame(rows), ["symbol", "date"])
    except upstox.UpstoxAuthError as e:
        info.update(status="error", message=str(e))
        _save_run(st, info)
        return info
    except upstox.UpstoxError as e:
        info["errors"]["_run"] = str(e)
    if not info["recorded"] and len(no_candle) == len(syms):
        info.update(status="no_session", message="No candle for today from Upstox: no trading today (holiday?)")
    elif info["errors"]:
        info.update(status="partial" if info["recorded"] else "error",
                    message=f"Recorded {len(info['recorded'])} of {len(syms)}; {len(info['errors'])} failed")
    else:
        info["message"] = f"Recorded today's close for {len(info['recorded'])} stock(s)"
    _save_run(st, info)
    if echo:
        echo(f"tracking: {info['message']}")
        for s, e in info["errors"].items():
            echo(f"  {s}: {e}")
    return info


def _since_close(old: pd.DataFrame | None, bars: pd.DataFrame, sym: str, since: str) -> float | None:
    """The close on the first tracked day (the first recorded row, else the last close before tracking began)."""
    if old is not None and not old.empty:
        mine = old[old["symbol"] == sym].sort_values("date")
        if not mine.empty:
            first = float(mine["close"].iloc[0])
            return first * rebase_factor(bars, mine["date"].iloc[0], first)   # a split since then moved the scale
    b = bars.sort_values("date")
    before = b[b["date"] < pd.Timestamp(since)]
    if not before.empty:
        return float(before["close"].iloc[-1])
    return float(b["close"].iloc[-1]) if not b.empty else None


# ---- reading -------------------------------------------------------------------------------------

def history(st: Settings, symbol: str | None = None, days: int | None = None) -> pd.DataFrame:
    df = Store(st.data_dir).read_table(TABLE)
    if df is None or df.empty:
        return pd.DataFrame()
    if symbol:
        df = df[df["symbol"] == symbol.upper()]
    df = df.sort_values(["symbol", "date"])
    if days:
        df = df.groupby("symbol").tail(days)
    return df.reset_index(drop=True)


def summary(st: Settings, now: datetime | None = None) -> dict:
    """Tracked stocks with their latest recorded row and a short close history, plus run status."""
    stocks = tracked(st)
    hist = history(st, days=60)
    out = []
    for sym, meta in stocks.items():
        mine = hist[hist["symbol"] == sym] if not hist.empty else pd.DataFrame()
        latest = mine.iloc[-1].replace({np.nan: None}).to_dict() if not mine.empty else None
        if latest:
            latest["date"] = str(pd.Timestamp(latest["date"]).date())
        out.append({"symbol": sym, **meta, "days": int(len(mine)), "latest": latest,
                    "closes": [{"date": str(pd.Timestamp(d).date()), "close": float(c)}
                               for d, c in zip(mine["date"], mine["close"])] if not mine.empty else []})
    ok, why = due(st, now)
    from ..data import upstox
    return {"stocks": out, "last_run": last_run(st), "due": ok, "state": why,
            "run_after": str(settings(st)["run_after"]), "token": bool(upstox.token())}


# ---- in-app scheduler ----------------------------------------------------------------------------

_started = threading.Event()


def start_scheduler(st: Settings) -> bool:
    """Run tracking once per weekday after the close while the server is open. Starts once per process."""
    cfg = settings(st)
    if not cfg["in_app"] or _started.is_set():
        return False
    _started.set()
    every = max(1, int(cfg["check_every_minutes"])) * 60

    def loop() -> None:
        while True:
            try:
                ok, _ = due(st)
                if ok:
                    run(st, echo=log.info)
            except Exception:  # noqa: BLE001 - never let the thread die
                log.exception("portfolio tracking run failed")
            time.sleep(every)

    threading.Thread(target=loop, name="portfolio-tracking", daemon=True).start()
    return True


# ---- Windows Task Scheduler ----------------------------------------------------------------------

def schedule_command(st: Settings, exe: str | None = None) -> list[str]:
    """schtasks arguments for a weekday task at run_after (local clock; set to IST on an Indian PC)."""
    import shutil
    import sys
    exe = exe or shutil.which("tradeos") or str(Path(sys.executable).with_name("tradeos.exe"))
    t = str(settings(st)["run_after"])
    return ["schtasks", "/Create", "/TN", "TradeOS portfolio tracking", "/TR", f'"{exe}" track-run',
            "/SC", "WEEKLY", "/D", "MON,TUE,WED,THU,FRI", "/ST", t, "/F"]
