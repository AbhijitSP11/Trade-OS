"""What happened next: find every past day that matched your conditions, and measure what followed.

Example: "fell 10% or more in 3 sessions, with delivery above 60%" ->
  how many times it happened, the return 5, 20 and 60 sessions later, how often it was up, and
  whether a 7% stop or a 20% target was touched first (same rules as the desk and the backtest).

Honesty checks built in:
  baseline    the same numbers for every day in the same stocks and years, so you see the edge
              over "any day", not just the raw average
  by year     the result per year, to spot an edge that came from one lucky year
  cooldown    after a match, the same stock is skipped for N sessions so one long slide does not
              count as twenty events
  held back   by default the research held-back period ([research] holdout_start) is left out
  survivors   today's Nifty 500 list is used, so stocks that dropped out are missing (said in notes)
Measurements on past data only. Not a forecast.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from ..config import Settings
from ..data.bars import adjusted_bars, sector_of
from ..screener.indicators import rsi

# field -> plain description (all measured at that day's close)
FIELDS = {
    "day_pct": "change on the day, %", "ret_3d": "change over 3 sessions, %", "ret_5d": "change over 5 sessions, %",
    "ret_20d": "change over 20 sessions, %", "ret_60d": "change over 60 sessions, %",
    "gap_pct": "open vs previous close, %", "range_pct": "day's high-low range, %",
    "volume_ratio": "volume / previous 20-session average", "rsi14": "RSI(14)",
    "dist_sma20_pct": "close vs 20-day average, %", "dist_sma50_pct": "close vs 50-day average, %",
    "dist_sma200_pct": "close vs 200-day average, %", "from_52w_high_pct": "close vs 52-week closing high, %",
    "from_52w_low_pct": "close vs 52-week closing low, %", "deliv_pct": "delivery %, NSE full bhavcopy",
    "close": "close, Rs",
}
HORIZONS = (5, 20, 60)
OPS = {">=": np.greater_equal, "<=": np.less_equal}
MAX_EVENTS = 20000


class ExploreError(ValueError):
    pass


def features(bars: pd.DataFrame) -> pd.DataFrame:
    """Per symbol, date-sorted: every FIELD plus forward returns. bars: adjusted_bars output."""
    out = []
    for sym, g in bars.groupby("symbol", sort=False):
        g = g.sort_values("date").reset_index(drop=True)
        c, o, h, l = g["close"], g["open"], g["high"], g["low"]
        v = g["volume"].astype(float)
        pc = c.shift()
        f = pd.DataFrame({"date": g["date"], "symbol": sym, "close": c, "open": o, "high": h, "low": l})
        f["day_pct"] = (c / pc - 1) * 100
        for n in (3, 5, 20, 60):
            f[f"ret_{n}d"] = (c / c.shift(n) - 1) * 100
        f["gap_pct"] = (o / pc - 1) * 100
        f["range_pct"] = (h / l - 1) * 100
        f["volume_ratio"] = v / v.shift().rolling(20, min_periods=20).mean()
        f["rsi14"] = rsi(c)
        for n in (20, 50, 200):
            f[f"dist_sma{n}_pct"] = (c / c.rolling(n, min_periods=n).mean() - 1) * 100
        f["from_52w_high_pct"] = (c / c.rolling(252, min_periods=120).max() - 1) * 100
        f["from_52w_low_pct"] = (c / c.rolling(252, min_periods=120).min() - 1) * 100
        f["deliv_pct"] = g["deliv_pct"] if "deliv_pct" in g else np.nan
        for n in HORIZONS:
            f[f"fwd_{n}"] = (c.shift(-n) / c - 1) * 100
        out.append(f)
    return pd.concat(out, ignore_index=True) if out else pd.DataFrame()


def parse_conditions(conds: list[dict]) -> list[tuple[str, str, float]]:
    if not conds:
        raise ExploreError("add at least one condition")
    out = []
    for i, c in enumerate(conds):
        f, op = c.get("field"), c.get("op")
        if f not in FIELDS:
            raise ExploreError(f"condition {i + 1}: unknown field {f!r}")
        if op not in OPS:
            raise ExploreError(f"condition {i + 1}: op must be >= or <=")
        try:
            out.append((f, op, float(c.get("value"))))
        except (TypeError, ValueError):
            raise ExploreError(f"condition {i + 1}: value must be a number") from None
    return out


def _mask(df: pd.DataFrame, conds) -> pd.Series:
    m = pd.Series(True, index=df.index)
    for f, op, v in conds:
        col = pd.to_numeric(df[f], errors="coerce")
        m &= col.notna() & OPS[op](col, v)
    return m


def _cooldown(ev: pd.DataFrame, sessions: int) -> pd.DataFrame:
    if sessions <= 0 or ev.empty:
        return ev
    keep = []
    for _, g in ev.groupby("symbol", sort=False):
        last = -10**9
        for i, pos in zip(g.index, g["_pos"]):
            if pos - last > sessions:
                keep.append(i)
                last = pos
    return ev.loc[keep]


def _first_hit(df: pd.DataFrame, ev: pd.DataFrame, stop_pct: float, target_pct: float, window: int) -> pd.Series:
    """For each event: target, stop or neither within `window` sessions after the event close.
    Stop is assumed when both fall on one day (the cautious reading)."""
    res = pd.Series("neither", index=ev.index, dtype=object)
    groups = {s: g for s, g in df.groupby("symbol", sort=False)}
    for sym, e in ev.groupby("symbol", sort=False):
        g = groups[sym]
        hi, lo = g["high"].to_numpy(), g["low"].to_numpy()
        base = g["_pos"].iloc[0]
        for idx, pos, close in zip(e.index, e["_pos"], e["close"]):
            a = pos - base + 1
            h, l = hi[a:a + window], lo[a:a + window]
            if len(h) == 0:
                res[idx] = "no data"
                continue
            stop, tgt = close * (1 - stop_pct), close * (1 + target_pct)
            s_hit = np.flatnonzero(l <= stop)
            t_hit = np.flatnonzero(h >= tgt)
            s0 = s_hit[0] if len(s_hit) else 10**9
            t0 = t_hit[0] if len(t_hit) else 10**9
            if s0 == t0 == 10**9:
                res[idx] = "neither" if len(h) == window else "open"
            else:
                res[idx] = "stop" if s0 <= t0 else "target"
    return res


def _stats(x: pd.Series) -> dict:
    x = pd.to_numeric(x, errors="coerce").dropna()
    if x.empty:
        return {"n": 0, "mean": None, "median": None, "up_pct": None, "p10": None, "p90": None}
    return {"n": int(len(x)), "mean": float(x.mean()), "median": float(x.median()), "up_pct": float((x > 0).mean() * 100),
            "p10": float(x.quantile(0.1)), "p90": float(x.quantile(0.9))}


def explore(st: Settings, conditions: list[dict], universe: str = "nifty500", symbols: list[str] | None = None,
            sector: str | None = None, start: str | None = None, end: str | None = None,
            include_holdout: bool = False, cooldown: int = 10) -> dict:
    conds = parse_conditions(conditions)
    notes = []
    from ..research import holdout_start
    holdout = holdout_start(st)
    if not include_holdout:
        cap = holdout - pd.Timedelta(days=1)
        end = str(min(pd.Timestamp(end), cap).date()) if end else str(cap.date())
        notes.append(f"Held-back period from {holdout.date()} left out (open it on purpose with include held-back; "
                     "every run is logged in reports/variants.csv).")
    members = sector_of(st)
    if symbols:
        pool = [s.strip().upper() for s in symbols if s.strip()]
    elif sector:
        pool = [s for s, sec in members.items() if sec == sector]
        if not pool:
            raise ExploreError(f"no Nifty 500 stocks in sector {sector!r}")
    elif universe == "nifty500" and members:
        pool = sorted(members)
        notes.append("Today's Nifty 500 list: stocks that left the index are missing, which flatters results a little.")
    else:
        pool = None
    need_deliv = any(f == "deliv_pct" for f, _, _ in conds)
    load_start = pd.Timestamp(start) - pd.Timedelta(days=420) if start else None
    load_end = pd.Timestamp(end) + pd.Timedelta(days=120) if end else None   # forward returns need later bars
    if not include_holdout:
        load_end = min(load_end, cap)      # but never a held-back one: those results are not known yet
    bars = adjusted_bars(st, symbols=pool, start=load_start, end=load_end, with_delivery=need_deliv)
    if bars.empty:
        raise ExploreError("No stored prices for that selection. Run: tradeos eod --backfill")
    df = features(bars)
    df["_pos"] = df.groupby("symbol").cumcount()
    lo = pd.Timestamp(start) if start else df["date"].min()
    hi = min(pd.Timestamp(end), df["date"].max()) if end else df["date"].max()
    in_range = (df["date"] >= lo) & (df["date"] <= hi)
    ev = df[in_range & _mask(df, conds)]
    raw_n = len(ev)
    ev = _cooldown(ev, cooldown)
    if len(ev) > MAX_EVENTS:
        ev = ev.sort_values("date").tail(MAX_EVENTS)
        notes.append(f"Only the latest {MAX_EVENTS} matches are measured.")
    ex = st.section("exits")
    stop_pct, target_pct = float(ex.get("stop_pct", 0.07)), float(ex.get("target_pct", 0.20))
    window = int(ex.get("time_exit_trading_days", 40))
    ev = ev.assign(first_hit=_first_hit(df, ev, stop_pct, target_pct, window)) if len(ev) else ev.assign(first_hit=[])
    base = df[in_range]
    summary = []
    for n in HORIZONS:
        e, b = _stats(ev[f"fwd_{n}"]), _stats(base[f"fwd_{n}"])
        summary.append({"horizon": n, **{f"event_{k}": v for k, v in e.items()},
                        **{f"base_{k}": v for k, v in b.items()},
                        "edge": None if e["mean"] is None or b["mean"] is None else e["mean"] - b["mean"]})
    fh = ev["first_hit"].value_counts().to_dict() if len(ev) else {}
    decided = fh.get("target", 0) + fh.get("stop", 0)
    by_year = []
    if len(ev):
        for y, g in ev.groupby(ev["date"].dt.year):
            s = _stats(g["fwd_20"])
            by_year.append({"year": int(y), "events": int(len(g)), "mean_20": s["mean"], "up_pct_20": s["up_pct"]})
    hist = []
    f20 = pd.to_numeric(ev["fwd_20"], errors="coerce").dropna() if len(ev) else pd.Series(dtype=float)
    if len(f20):
        edges = np.arange(-30, 32.5, 2.5)
        counts, _ = np.histogram(f20.clip(-30, 30), bins=edges)
        hist = [{"from": float(a), "to": float(b), "count": int(c)} for a, b, c in zip(edges[:-1], edges[1:], counts)]
    recent = ev.sort_values("date", ascending=False).head(100)
    cols = ["date", "symbol", "close", "day_pct", "ret_3d", "volume_ratio", "deliv_pct", "fwd_5", "fwd_20", "fwd_60", "first_hit"]
    recent = recent[cols].assign(date=recent["date"].dt.strftime("%Y-%m-%d"))
    small = len(ev) < 30
    if small:
        notes.append(f"Only {len(ev)} matches: too few to trust. Loosen a condition or widen the dates.")
    if by_year and len(by_year) >= 3:
        means = [y["mean_20"] for y in by_year if y["mean_20"] is not None]
        pos = sum(1 for m in means if m > 0)
        notes.append(f"20-session result was positive in {pos} of {len(means)} years.")
    _log(st, conds, universe, sector, symbols, lo, hi, include_holdout, len(ev), summary)
    return {
        "conditions": [{"field": f, "op": o, "value": v, "label": FIELDS[f]} for f, o, v in conds],
        "start": str(lo.date()), "end": str(hi.date()), "stocks": int(df["symbol"].nunique()),
        "matches_before_cooldown": int(raw_n), "events": int(len(ev)), "cooldown": cooldown,
        "summary": summary,
        "first_hit": {"stop_pct": stop_pct * 100, "target_pct": target_pct * 100, "window": window,
                      "target": int(fh.get("target", 0)), "stop": int(fh.get("stop", 0)),
                      "neither": int(fh.get("neither", 0)), "open": int(fh.get("open", 0)),
                      "target_first_pct": None if decided == 0 else fh.get("target", 0) / decided * 100},
        "by_year": by_year, "histogram": hist,
        "recent": [{k: (None if isinstance(v, float) and np.isnan(v) else v) for k, v in r.items()}
                   for r in recent.to_dict(orient="records")],
        "notes": notes, "small_sample": small,
    }


def _log(st, conds, universe, sector, symbols, lo, hi, include_holdout, n, summary) -> None:
    """Every explorer run is a thing tried: count it with the backtest variants (kind explore)."""
    import json

    from ..research import log_variant
    pool = ",".join(symbols) if symbols else (sector or universe)
    m20 = next((s["event_mean"] for s in summary if s["horizon"] == 20), None)
    log_variant(st, {"report": "", "kind": "explore", "strategy": "explore",
                     "params": json.dumps([list(c) for c in conds]), "universe": pool, "start": str(lo.date()),
                     "end": str(hi.date()), "synthetic": False, "used_holdout": include_holdout,
                     "cagr_pct": "" if m20 is None else round(m20, 3), "sharpe": "", "trades": n})


EXAMPLES = [
    {"label": "Sharp 3-day fall, high delivery", "conditions": [
        {"field": "ret_3d", "op": "<=", "value": -10}, {"field": "deliv_pct", "op": ">=", "value": 60}]},
    {"label": "Gap up on 3x volume", "conditions": [
        {"field": "gap_pct", "op": ">=", "value": 3}, {"field": "volume_ratio", "op": ">=", "value": 3}]},
    {"label": "Oversold above the 200-day", "conditions": [
        {"field": "rsi14", "op": "<=", "value": 30}, {"field": "dist_sma200_pct", "op": ">=", "value": 0}]},
    {"label": "New 52-week high", "conditions": [{"field": "from_52w_high_pct", "op": ">=", "value": 0}]},
]
