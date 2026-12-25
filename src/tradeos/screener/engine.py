"""Screener: one row of indicators per stock for the latest trading day, plus presets.

Data: NSE end-of-day bars from the store (split-adjusted using the validation table's split
factor; rows marked INVALID are dropped). Only measurements: a stock passing a filter is a
starting point for research, not a buy signal. No AI/LLM, no orders.
"""
from __future__ import annotations

import logging
import os
from concurrent.futures import ProcessPoolExecutor
from concurrent.futures.process import BrokenProcessPool
from dataclasses import dataclass
from multiprocessing import get_context

import numpy as np
import pandas as pd

from ..config import Settings
from ..data.bars import adjusted_bars, asked_stocks, latest_complete
from ..data.pipeline import EOD, VALIDATED
from ..data.store import Store
from .indicators import crossed_above, days_since, macd, rsi, sma
from .extra import add_relative_strength, extra_fields
from .levels import level_fields
from .more import add_fundamentals, candle_fields, delivery_fields, weekly_fields
from ..files import read_parquet, write_parquet, write_text

log = logging.getLogger(__name__)
MAX_WORKERS, STOCKS_PER_WORKER = 8, 100     # each extra process takes 1-3 s to start and about 200 MB
LOOKBACK_CALENDAR_DAYS = 1900     # 5 years: 3y/5y returns and the stored all-time high (indicators use the last 500 bars)
RECENT_CROSS_DAYS = 5             # "recent" golden cross / MACD cross = within this many sessions
SCHEMA = "5"                      # bump when the snapshot gains fields, so old caches are rebuilt


def latest_snapshot(bars: pd.DataFrame) -> dict | None:
    """Indicators for one symbol's last bar. bars: date-sorted, split-adjusted OHLCV."""
    if len(bars) < 30:
        return None
    return snapshots_at(bars, [len(bars) - 1])[0]


def snapshots_at(bars: pd.DataFrame, positions: list[int]) -> list[dict | None]:
    """Indicators as they stood at each row position (no look-ahead: row i uses rows 0..i only).
    Series are computed once, so sampling many past dates (rulebook backtest) stays fast."""
    c, h, l, v = bars["close"].reset_index(drop=True), bars["high"].reset_index(drop=True), \
        bars["low"].reset_index(drop=True), bars["volume"].astype(float).reset_index(drop=True)
    s20, s50, s200 = sma(c, 20), sma(c, 50), sma(c, 200)
    r = rsi(c)
    m_line, m_sig, m_hist = macd(c)
    vavg = v.shift(1).rolling(20, min_periods=20).mean()
    hi55 = c.shift(1).rolling(55, min_periods=55).max()
    hi20 = c.shift(1).rolling(20, min_periods=20).max()
    golden = crossed_above(s50, s200)
    death = crossed_above(s200, s50)
    macd_up = crossed_above(m_line, m_sig)
    tv = (c * v).rolling(20, min_periods=1).mean() / 1e7
    out: list[dict | None] = []
    for last in positions:
        if last < 29 or last >= len(c):
            out.append(None)
            continue

        def at(s, i=last):
            x = s.to_numpy()[i]
            return None if x != x else float(x)

        def ret(n):
            return None if last < n else float((c.iloc[last] / c.iloc[last - n] - 1) * 100)

        w = min(last + 1, 252)
        hi52, lo52 = h.iloc[last + 1 - w:last + 1].max(), l.iloc[last + 1 - w:last + 1].min()
        close = float(c.iloc[last])
        sma200_20ago = at(s200, last - 20) if last >= 20 else None
        sl = slice(last - 9, last + 1)
        out.append({
            "close": close,
            "day_pct": ret(1), "ret_1w": ret(5), "ret_1m": ret(21), "ret_3m": ret(63), "ret_1y": ret(252),
            "sma20": at(s20), "sma50": at(s50), "sma200": at(s200),
            "above_sma20": None if at(s20) is None else close > at(s20),
            "above_sma50": None if at(s50) is None else close > at(s50),
            "above_sma200": None if at(s200) is None else close > at(s200),
            "sma200_rising": None if at(s200) is None or sma200_20ago is None else at(s200) > sma200_20ago,
            "golden_cross_days": days_since(golden.iloc[:last + 1]), "death_cross_days": days_since(death.iloc[:last + 1]),
            "rsi14": at(r),
            "macd": at(m_line), "macd_signal": at(m_sig), "macd_hist": at(m_hist),
            "macd_above_signal": None if at(m_hist) is None else at(m_hist) > 0,
            "macd_cross_days": days_since(macd_up.iloc[:last + 1]),
            "volume": float(v.iloc[last]),
            "volume_ratio": None if at(vavg) in (None, 0) else float(v.iloc[last] / at(vavg)),
            "traded_value_cr": float(tv.iloc[last]),
            "high_52w": float(hi52), "low_52w": float(lo52),
            "from_52w_high_pct": float((close / hi52 - 1) * 100),
            "from_52w_low_pct": float((close / lo52 - 1) * 100),
            "breakout_55": None if at(hi55) is None else close > at(hi55),
            "breakout_20": None if at(hi20) is None else close > at(hi20),
            "prior_high_55": at(hi55), "prior_high_20": at(hi20),
            "high_10": float(h.iloc[sl].max()), "low_10": float(l.iloc[sl].min()),
            "range_10_pct": float((h.iloc[sl].max() / l.iloc[sl].min() - 1) * 100),
            "low_5": float(l.iloc[last - 4:last + 1].min()),
            "day_high": float(h.iloc[last]), "day_low": float(l.iloc[last]),
            "rsi14_prev": at(r, last - 1) if last >= 1 else None,
            "history_days": int(last + 1),
        })
    return out


def trend_label(row: dict) -> str:
    a50, a200, rising = row.get("above_sma50"), row.get("above_sma200"), row.get("sma200_rising")
    if a200 is None:
        return "Short history"
    if a200 and a50 and rising:
        return "Uptrend"
    if not a200 and not a50 and rising is False:
        return "Downtrend"
    return "Mixed"


def load_bars(st: Settings) -> pd.DataFrame:
    store = Store(st.data_dir)
    probe = store.read_partitioned(EOD, columns=["date", "symbol"])
    if probe.empty:
        return probe
    end = latest_complete(probe, asked_stocks(st))
    return adjusted_bars(st, start=end - pd.Timedelta(days=LOOKBACK_CALENDAR_DAYS), end=end, with_delivery=True)


def _bench_returns(st: Settings, bars: pd.DataFrame) -> dict[str, float | None]:
    """Nifty 50 returns over 3, 6 and 12 months (imported TRI, else NIFTYBEES), for relative strength."""
    from .sectors import benchmark_series
    s, label, _ = benchmark_series(st, bars)
    if s is None or label.startswith("Nifty 500 median") or len(s) < 2:
        return {}
    s = s.dropna()

    def r(n):
        return None if len(s) <= n else float((s.iloc[-1] / s.iloc[-1 - n] - 1) * 100)
    return {"ret_3m": r(63), "ret_6m": r(126), "ret_1y": r(252)}


def _rows(bars: pd.DataFrame) -> list[dict]:
    rows = []
    for sym, g in bars.groupby("symbol", sort=False):
        snap = latest_snapshot(g.reset_index(drop=True))
        if snap is None:
            continue
        snap["symbol"] = sym
        snap["trend"] = trend_label(snap)
        snap.update(level_fields(g))
        snap.update(extra_fields(g))
        snap.update(weekly_fields(g))
        snap.update(candle_fields(g))
        snap.update(delivery_fields(g))
        rows.append(snap)
    return rows


def _all_rows(bars: pd.DataFrame) -> list[dict]:
    """Every stock's indicators. A whole market is shared out over the processor's cores; each stock is
    worked out by the same code either way, and in one process if the others cannot start."""
    syms = bars["symbol"].drop_duplicates().tolist()
    workers = min(MAX_WORKERS, (os.cpu_count() or 1), len(syms) // STOCKS_PER_WORKER)
    if workers < 2:
        return _rows(bars)
    bars = bars[[c for c in ("date", "symbol", "open", "high", "low", "close", "volume", "deliv_pct") if c in bars]]
    code = pd.factorize(bars["symbol"])[0]                   # stocks follow each other, so each share is one slice
    cuts = np.searchsorted(code, [len(syms) * k // (workers * 4) for k in range(workers * 4 + 1)])
    parts = [bars.iloc[a:b] for a, b in zip(cuts, cuts[1:]) if b > a]
    try:
        with ProcessPoolExecutor(workers, mp_context=get_context("spawn")) as pool:
            return [r for rows in pool.map(_rows, parts) for r in rows]
    except (BrokenProcessPool, OSError) as e:
        log.warning("screener: working in one process, the others did not start (%s)", e)
        return _rows(bars)


def run_screen(st: Settings) -> pd.DataFrame:
    """Indicator table for every stored symbol that traded on the latest trading day."""
    bars = load_bars(st)
    if bars.empty:
        return pd.DataFrame()
    latest = bars["date"].max()
    last_day = bars.groupby("symbol", sort=False)["date"].last()     # not traded that day: suspended, delisted, renamed
    df = pd.DataFrame(_all_rows(bars[bars["symbol"].isin(last_day.index[last_day == latest])]))
    if df.empty:
        return df
    df = add_relative_strength(df, _bench_returns(st, bars))
    df = add_fundamentals(df, st)
    df["date"] = str(pd.Timestamp(latest).date())
    store = Store(st.data_dir)
    names, sectors, nifty = {}, {}, set()
    for t in ("etf_list", "equity_list"):
        tab = store.read_table(t)
        if tab is not None:
            names.update(dict(zip(tab["symbol"], tab["company"])))
    from ..runs import CONSTITUENTS_FILE
    cpath = store.manual / CONSTITUENTS_FILE
    if cpath.exists():
        from ..data.universe import parse_constituents
        cons = parse_constituents(cpath.read_text())
        names.update({k: v for k, v in zip(cons["symbol"], cons["company"]) if v})
        sectors = dict(zip(cons["symbol"], cons["industry"]))
        nifty = set(cons["symbol"])
    held = set()
    try:
        from ..portfolio.research import load_snapshot, snapshots
        snaps = snapshots(store)
        if snaps:
            held = set(load_snapshot(store, snaps[-1])[0]["symbol"].dropna())
    except Exception:  # noqa: BLE001 - portfolio is optional
        pass
    df["company"] = df["symbol"].map(names).fillna("")
    df["sector"] = df["symbol"].map(sectors)
    df["in_nifty500"] = df["symbol"].isin(nifty)
    df["in_portfolio"] = df["symbol"].isin(held)
    return df.replace({np.nan: None})


# ---- presets ------------------------------------------------------------------------------
# Each condition is (field, op, value). The dashboard applies the same list, so the command
# line and the Screener tab always agree.

@dataclass(frozen=True)
class Preset:
    id: str
    label: str
    description: str
    conditions: tuple
    sort: str
    descending: bool = True


LIQUID = ("traded_value_cr", ">=", 10.0)
PRESETS = [
    Preset("breakout", "55-day breakout", "Close above the highest close of the previous 55 days, on 1.5x volume, in an uptrend.",
           (("breakout_55", "==", True), ("volume_ratio", ">=", 1.5), ("above_sma50", "==", True), LIQUID), "volume_ratio"),
    Preset("near_high", "Near 52-week high", "Within 5% of the 52-week high and above the 200-day average.",
           (("from_52w_high_pct", ">=", -5.0), ("above_sma200", "==", True), LIQUID), "from_52w_high_pct"),
    Preset("golden_cross", "Golden cross", f"50-day average crossed above the 200-day in the last {RECENT_CROSS_DAYS} sessions.",
           (("golden_cross_days", "<=", RECENT_CROSS_DAYS - 1), LIQUID), "volume_ratio"),
    Preset("macd_cross", "MACD bullish cross", f"MACD crossed above its signal line in the last {RECENT_CROSS_DAYS} sessions, above the 200-day.",
           (("macd_cross_days", "<=", RECENT_CROSS_DAYS - 1), ("above_sma200", "==", True), LIQUID), "macd_hist"),
    Preset("pullback", "Pullback in uptrend", "RSI(14) below 40 while the stock stays above a rising 200-day average.",
           (("rsi14", "<=", 40.0), ("above_sma200", "==", True), ("sma200_rising", "==", True), LIQUID), "rsi14", False),
    Preset("at_support", "Pullback to support", "Within 3% above a support level touched at least twice, above a rising 200-day average.",
           (("near_support", "==", True), ("support_touches", ">=", 2), ("above_sma200", "==", True), ("sma200_rising", "==", True), LIQUID),
           "support_dist_pct", False),
    Preset("oversold", "Oversold", "RSI(14) below 30.", (("rsi14", "<=", 30.0), LIQUID), "rsi14", False),
    Preset("volume_surge", "Volume surge", "Volume at least 3x the 20-day average.",
           (("volume_ratio", ">=", 3.0), LIQUID), "volume_ratio"),
    Preset("momentum", "Strong momentum", "Up over 3 and 12 months, above the 50 and 200-day averages, RSI 55 to 75.",
           (("ret_3m", ">=", 10.0), ("ret_1y", ">=", 20.0), ("above_sma50", "==", True), ("above_sma200", "==", True),
            ("rsi14", ">=", 55.0), ("rsi14", "<=", 75.0), LIQUID), "ret_3m"),
    Preset("death_cross", "Death cross", f"50-day average crossed below the 200-day in the last {RECENT_CROSS_DAYS} sessions.",
           (("death_cross_days", "<=", RECENT_CROSS_DAYS - 1), LIQUID), "traded_value_cr"),
]
PRESET_BY_ID = {p.id: p for p in PRESETS}

_OPS = {">=": lambda a, b: a >= b, "<=": lambda a, b: a <= b, "==": lambda a, b: a == b,
        ">": lambda a, b: a > b, "<": lambda a, b: a < b}


def _num(df: pd.DataFrame, col: str) -> pd.Series:
    return pd.to_numeric(df[col], errors="coerce") if col in df else pd.Series(np.nan, index=df.index)


def condition_mask(df: pd.DataFrame, field: str, op: str, value) -> pd.Series:
    """One screen condition. value: a number/bool, or another field's name (field vs field).
    crosses_above / crosses_below: today above (below) and yesterday at or below (above), using
    the p_ (previous session) columns."""
    if field not in df:
        return pd.Series(False, index=df.index)
    if op in ("crosses_above", "crosses_below"):
        a, pa = _num(df, field), _num(df, f"p_{field}")
        if isinstance(value, str):
            b, pb = _num(df, value), _num(df, f"p_{value}")
        else:
            b = pb = pd.Series(float(value), index=df.index)
        m = (a > b) & (pa <= pb) if op == "crosses_above" else (a < b) & (pa >= pb)
        return m.fillna(False)
    if isinstance(value, str) and not isinstance(value, bool):
        a, b = _num(df, field), _num(df, value)
        return _OPS[op](a, b).fillna(False) & a.notna() & b.notna()
    col = df[field]
    return col.notna() & col.map(lambda x, op=op, value=value: x is not None and bool(_OPS[op](x, value)))


def apply(df: pd.DataFrame, conditions) -> pd.DataFrame:
    if df.empty:
        return df
    mask = pd.Series(True, index=df.index)
    for field, op, value in conditions:
        mask &= condition_mask(df, field, op, value)
    return df[mask]


def preset_dicts() -> list[dict]:
    return [{"id": p.id, "label": p.label, "description": p.description, "sort": p.sort, "descending": p.descending,
             "conditions": [{"field": f, "op": o, "value": v} for f, o, v in p.conditions]} for p in PRESETS]


# ---- cache ----------------------------------------------------------------------------------

def _stamp(st: Settings) -> str:
    store = Store(st.data_dir)
    files = sorted((store.store / EOD).glob("*.parquet")) + sorted((store.store / VALIDATED).glob("*.parquet"))
    return SCHEMA + "|" + "|".join(f"{f.name}:{f.stat().st_mtime_ns}" for f in files)


def cached_screen(st: Settings, force: bool = False) -> pd.DataFrame:
    """The screen for the latest data, recomputed only when the stored EOD data changed. The company numbers
    are joined again each time: they change, and expire, without a new price."""
    store = Store(st.data_dir)
    path, meta = store.store / "screener.parquet", store.store / "screener.stamp"
    stamp = _stamp(st)
    if not force and path.exists() and meta.exists() and meta.read_text() == stamp:
        return add_fundamentals(read_parquet(path), st).replace({np.nan: None})
    df = run_screen(st)
    if not df.empty:
        write_parquet(path, df)
        write_text(meta, stamp)
    return df
