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
  * otherwise the last 10 days are fetched again with the new ones, from further back when a session
    inside the stored history has no price; if the overlap no longer matches what is stored (a split
    or bonus happened), the full history is fetched again.
Rows carry source = UPSTOX and the time they were fetched; validation treats them as already
split-adjusted. Every stored price a fetch changes is logged first (data/revisions.py).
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
from ..files import write_text
from . import revisions, sessions, upstox
from .store import Store

log = logging.getLogger(__name__)

SOURCE = "UPSTOX"
OVERLAP_DAYS = 10
MISMATCH_PCT = 1.0     # median close difference on overlapping days that means "re-adjusted"
SAVE_EVERY = 25        # stocks fetched between saves: an interrupted run loses at most these
GAP_TRIES = 3          # ask for a missing day on this many different days before believing it did not trade
GAPS = "price_gaps"
GAP_COLS = ["symbol", "date", "tries", "last_try"]
COLS = ["date", "symbol", "series", "open", "high", "low", "close", "volume", "source", "fetched_at"]


def candles_frame(symbol: str, candles: list[list]) -> pd.DataFrame:
    if not candles:
        return pd.DataFrame(columns=COLS)
    df = pd.DataFrame([c[:6] for c in candles], columns=["ts", "open", "high", "low", "close", "volume"])
    df["date"] = pd.to_datetime(df["ts"].astype(str).str[:10])
    for k in ("open", "high", "low", "close", "volume"):
        df[k] = pd.to_numeric(df[k], errors="coerce")
    df["symbol"], df["series"], df["source"], df["fetched_at"] = symbol, "EQ", SOURCE, revisions.stamp()
    return df.drop_duplicates("date", keep="last")[COLS].sort_values("date").reset_index(drop=True)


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


def _matches(stored: pd.DataFrame, new: pd.DataFrame) -> bool:
    """Is the stored history on the same scale as the new candles? A split, bonus or rights issue moves
    every earlier day by one ratio, even a small one."""
    old = stored[stored["fetched_at"].astype(str).str[:10] != stored["date"].astype(str).str[:10]]  # not provisional
    both = old.merge(new[["date", "close"]], on="date", suffixes=("_old", "_new"))
    if both.empty:
        return True
    ratio = both["close_new"].astype(float) / both["close_old"].astype(float)
    mid = float(np.nanmedian(ratio))
    if abs(mid - 1) * 100 > MISMATCH_PCT:
        return False
    noise = max(0.002, 0.03 / float(both["close_new"].median()))   # rounding to paise shows on cheap stocks
    return not (len(both) >= 3 and abs(mid - 1) > noise and (abs(ratio / mid - 1) < noise).mean() >= 0.8)


def _given_up(store: Store) -> set[tuple[str, pd.Timestamp]]:
    g = store.read_table(GAPS)
    return set() if g is None else {(r.symbol, pd.Timestamp(r.date)) for r in g.itertuples() if r.tries >= GAP_TRIES}


def holes(st: Settings, have: pd.DataFrame, given_up: set) -> dict[str, list[pd.Timestamp]]:
    """Per stock, the sessions inside its stored history that have no price. Days asked for on
    GAP_TRIES different days without an answer are taken as days it did not trade."""
    if have.empty:
        return {}
    cal = sessions.load(st)
    counts = have.groupby("date")["symbol"].nunique()
    busy = set(counts.index[counts >= 0.5 * counts.median()])
    out: dict[str, list[pd.Timestamp]] = {}
    days = [pd.Timestamp(d) for d in cal.between(have["date"].min(), have["date"].max())]
    days = [d for d in days if d in busy or (cal.covers(d) and not cal.is_special(d))]
    for sym, g in have.groupby("symbol"):
        got, lo, hi = set(g["date"]), g["date"].min(), g["date"].max()
        gone = [d for d in days if lo < d < hi and d not in got and (sym, d) not in given_up]
        if gone:
            out[sym] = gone
    return out


def _count_tries(store: Store, still: list[tuple[str, pd.Timestamp]], today: date) -> None:
    if not still:
        return
    old = store.read_table(GAPS)
    known = {} if old is None else {(r.symbol, pd.Timestamp(r.date)): (int(r.tries), str(r.last_try)) for r in old.itertuples()}
    rows = []
    for key in still:
        tries, last = known.get(key, (0, ""))
        if last != str(today):   # several runs on one day count once
            rows.append({"symbol": key[0], "date": key[1], "tries": tries + 1, "last_try": str(today)})
    if rows:
        store.append_table(GAPS, pd.DataFrame(rows, columns=GAP_COLS), ["symbol", "date"])


def _client(st: Settings) -> "upstox.UpstoxClient":
    from .ratelimit import MinInterval
    cfg = {"seconds_between_requests": 1.0, **st.section("upstox")}
    return upstox.UpstoxClient(upstox.token() or "", limiter=MinInterval(float(cfg["seconds_between_requests"])))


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
    client = client or _client(st)
    imap = isin_map(st)
    have = store.read_partitioned(eod_table, symbols=symbols, columns=COLS)
    groups = dict(tuple(have.groupby("symbol"))) if not have.empty else {}
    missing = holes(st, have, _given_up(store))
    raw = store.raw / "upstox_eod" / f"{end:%Y-%m}"
    raw.mkdir(parents=True, exist_ok=True)
    rows = 0
    fetched, full, readjusted, failures, no_isin = [], [], [], {}, []
    whole_new: dict[str, pd.DataFrame] = {}
    added: list[pd.DataFrame] = []
    still: list[tuple[str, pd.Timestamp]] = []

    def save() -> None:
        nonlocal rows
        if whole_new:
            df = pd.concat(whole_new.values(), ignore_index=True)
            revisions.note(store, have[have["symbol"].isin(whole_new)], df)
            rows += store.replace_symbols(eod_table, list(whole_new), df)
            whole_new.clear()
        if added:
            df = pd.concat(added, ignore_index=True)
            revisions.note(store, have[have["symbol"].isin(set(df["symbol"]))], df)
            rows += store.upsert_partitioned(eod_table, df, ["symbol", "date"])
            added.clear()

    try:
        for k, sym in enumerate(symbols, 1):
            isin = imap.get(sym)
            if not isin:
                no_isin.append(sym)
                continue
            old = groups.get(sym)
            upstox_only = old is not None and not old.empty and (old["source"] == SOURCE).all()
            whole = force_full or not upstox_only
            gaps = [] if whole else missing.get(sym, [])
            lo = full_start if whole else min([start, (old["date"].max() - timedelta(days=OVERLAP_DAYS)).date()]
                                              + [g.date() for g in gaps[:1]])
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
            got = set(df["date"])
            still += [(sym, g) for g in gaps if g not in got]
            if whole:
                whole_new[sym] = df
                full.append(sym)
            else:
                added.append(df)
            fetched.append(sym)
            if len(whole_new) + len(added) >= SAVE_EVERY:
                save()
            if echo and (k % 50 == 0 or k == len(symbols)):
                echo(f"  Upstox: {k}/{len(symbols)} stocks")
    finally:   # a stopped run (network, token) keeps what it already fetched
        save()
        _count_tries(store, still, sessions.today_ist())
    return {"rows": rows, "fetched": fetched, "full_history": full, "readjusted": readjusted,
            "failures": failures, "no_isin": no_isin, "gaps_asked": sum(map(len, missing.values())), "gaps_left": len(still)}


def fetch_today(st: Settings, store: Store, symbols: list[str], day: date, eod_table: str = "eod", client=None,
                echo=print) -> dict:
    """Today's candle from the Upstox intraday endpoint, for stocks that have no price for `day` yet.

    Upstox adds a day to its history only the next morning, after NSE's official file (Upstox staff,
    community.upstox.com). Until then its intraday endpoint has the day's open, high, low and last
    traded price. The close can differ a little from the official one: the next fetch replaces it and
    logs the change as "finalised".
    """
    from ..rules.upstox_fundamentals import isin_map
    client = client or _client(st)
    imap = isin_map(st)
    got = set(store.read_partitioned(eod_table, symbols=symbols, start=day, end=day, columns=["date", "symbol"])["symbol"])
    want = [s for s in symbols if s not in got and imap.get(s)]
    frames, no_candle, failures = [], [], {}

    def save() -> int:
        n = store.upsert_partitioned(eod_table, pd.concat(frames, ignore_index=True), ["symbol", "date"]) if frames else 0
        frames.clear()
        return n
    rows = 0
    try:
        for k, sym in enumerate(want, 1):
            candle, err = upstox.today_candle(client, imap[sym], day)
            if candle is not None:
                frames.append(candles_frame(sym, [candle]))
            elif err == upstox.NO_CANDLE:
                no_candle.append(sym)
                if k >= 20 and len(no_candle) == k:   # nobody has one: the market did not trade
                    break
            else:
                failures[sym] = err
            if len(frames) >= SAVE_EVERY:
                rows += save()
            if echo and (k % 100 == 0 or k == len(want)):
                echo(f"  Upstox, today's prices: {k}/{len(want)} stocks")
    finally:
        rows += save()
    return {"rows": rows, "asked": len(want), "no_candle": no_candle, "failures": failures}
