"""Primary daily prices from Upstox (PRIMARY_EOD_PROVIDER = UPSTOX), replacing the NSE bhavcopy
auto-download, whose terms (NSE ToU, Oct 2025) forbid automated collection.

One request per stock per run, at 1 request a second (Upstox: 2000 per 30 minutes). Stocks: the
Nifty 500 (every symbol ever in it, from the change log), your portfolio, your watchlist and the
NIFTYBEES benchmark ETF; `[upstox] eod_scope = "all"` adds every NSE equity in the master list.

Upstox candles are already adjusted for splits and bonuses, and Upstox re-adjusts the past after
each one. So each stock's history in store/eod is kept wholly from Upstox and adjusted as of the
latest fetch:
  * a stock with no Upstox rows yet (first run, or old NSE rows) gets its full history
    (HISTORICAL_DATA_RANGE) and its old rows are replaced;
  * otherwise the last 10 days are fetched again with the new ones; if the overlap no longer
    matches what is stored (a split or bonus happened), the full history is fetched again.
Rows carry source = UPSTOX; validation then treats them as already split-adjusted.
Each answer is saved under data/raw/upstox_eod/YEAR-MONTH/SYMBOL_DATE.json (private).
Delivery % is not in the Upstox candles; those columns stay empty for Upstox rows.
"""
from __future__ import annotations

import json
import logging
from datetime import date, timedelta

import numpy as np
import pandas as pd

from ..config import Settings
from . import upstox
from .store import Store
from ..files import write_text

log = logging.getLogger(__name__)

SOURCE = "UPSTOX"
OVERLAP_DAYS = 10
MISMATCH_PCT = 1.0     # median close difference on overlapping days that means "re-adjusted"


def candles_frame(symbol: str, candles: list[list]) -> pd.DataFrame:
    cols = ["date", "symbol", "series", "open", "high", "low", "close", "volume", "source"]
    if not candles:
        return pd.DataFrame(columns=cols)
    df = pd.DataFrame([c[:6] for c in candles], columns=["ts", "open", "high", "low", "close", "volume"])
    df["date"] = pd.to_datetime(df["ts"].astype(str).str[:10])
    for k in ("open", "high", "low", "close", "volume"):
        df[k] = pd.to_numeric(df[k], errors="coerce")
    df["symbol"], df["series"], df["source"] = symbol, "EQ", SOURCE
    return df.drop_duplicates("date", keep="last")[cols].sort_values("date").reset_index(drop=True)


def targets(st: Settings, store: Store, tracked: list[str] | None) -> list[str]:
    from ..rules import upstox_fundamentals as uf
    from ..screener.sectors import BENCH_ETF
    out = list(tracked or [])
    out += uf.default_targets(st)
    if {"eod_scope": "tracked", **st.section("upstox")}["eod_scope"] == "all":
        eq = store.read_table("equity_list")
        if eq is not None:
            keep = eq["series"].astype(str).str.strip().eq("EQ") if "series" in eq else pd.Series(True, index=eq.index)
            out += eq.loc[keep, "symbol"].tolist()
    out.append(BENCH_ETF)
    return list(dict.fromkeys(s.upper() for s in out))


def replace_symbol(store: Store, name: str, symbol: str, df: pd.DataFrame) -> int:
    """Drop every stored row of one symbol from a partitioned table, then write df for it."""
    return store.replace_symbol(name, symbol, df)


def _matches(stored: pd.DataFrame, new: pd.DataFrame) -> bool:
    both = stored.merge(new[["date", "close"]], on="date", suffixes=("_old", "_new"))
    if both.empty:
        return True
    diff = (both["close_old"] / both["close_new"] - 1).abs() * 100
    return bool(np.nanmedian(diff) <= MISMATCH_PCT)


def _keep_earlier(store: Store, eod_table: str, sym: str, df: pd.DataFrame) -> pd.DataFrame:
    """The new days with the older stored ones in front, on the new price scale where both have a price."""
    have = store.read_partitioned(eod_table, symbols=[sym])
    both = have.merge(df[["date", "close"]], on="date", suffixes=("", "_new"))
    f = float((both["close_new"] / both["close"]).median()) if len(both) else 1.0
    earlier = have[have["date"] < df["date"].min()].copy()
    for k in ("open", "high", "low", "close"):
        earlier[k] = earlier[k] * f
    earlier["volume"] = earlier["volume"] / f
    return pd.concat([earlier, df], ignore_index=True)


def fetch_eod(st: Settings, store: Store, symbols: list[str], start: date, end: date, full_start: date,
              eod_table: str = "eod", client=None, echo=print, force_full: bool = False) -> dict:
    """Bring each symbol's Upstox history up to `end`. Returns counts, failures and re-adjusted symbols."""
    from ..rules.upstox_fundamentals import isin_map
    if client is None:
        from .ratelimit import MinInterval
        cfg = {"seconds_between_requests": 1.0, **st.section("upstox")}
        client = upstox.UpstoxClient(upstox.token() or "", limiter=MinInterval(float(cfg["seconds_between_requests"])))
    imap = isin_map(st)
    have = store.read_partitioned(eod_table, symbols=symbols, columns=["date", "symbol", "close", "source"])
    groups = dict(tuple(have.groupby("symbol"))) if not have.empty else {}
    raw = store.raw / "upstox_eod" / f"{end:%Y-%m}"
    raw.mkdir(parents=True, exist_ok=True)
    rows = 0
    fetched, full, readjusted, failures, no_isin = [], [], [], {}, []
    for k, sym in enumerate(symbols, 1):
        isin = imap.get(sym)
        if not isin:
            no_isin.append(sym)
            continue
        old = groups.get(sym)
        upstox_only = old is not None and not old.empty and (old["source"] == SOURCE).all()
        whole = force_full or not upstox_only
        lo = full_start if whole else min(start, (old["date"].max() - timedelta(days=OVERLAP_DAYS)).date())
        if lo > end:
            continue
        candles, err = upstox.daily_candles(client, isin, lo, end)
        if err and not candles:
            failures[sym] = err
            continue
        df = candles_frame(sym, candles)
        if not whole and not _matches(old, df):
            candles, err = upstox.daily_candles(client, isin, full_start, end)
            if err and not candles:
                failures[sym] = err
                continue
            df, whole = candles_frame(sym, candles), True
            readjusted.append(sym)
        if whole and upstox_only and not df.empty and old["date"].min() < df["date"].min() - timedelta(days=30):
            df = _keep_earlier(store, eod_table, sym, df)   # a new ISIN starts a new, short history
        write_text((raw / f"{sym.replace('/', '_')}_{end:%Y%m%d}.json"), 
            json.dumps({"symbol": sym, "isin": isin, "from": str(lo), "to": str(end), "candles": candles}))
        if df.empty:
            continue
        rows += replace_symbol(store, eod_table, sym, df) if whole else store.upsert_partitioned(eod_table, df, ["symbol", "date"])
        fetched.append(sym)
        if whole:
            full.append(sym)
        if echo and (k % 50 == 0 or k == len(symbols)):
            echo(f"  Upstox: {k}/{len(symbols)} stocks")
    return {"rows": rows, "fetched": fetched, "full_history": full, "readjusted": readjusted,
            "failures": failures, "no_isin": no_isin}
