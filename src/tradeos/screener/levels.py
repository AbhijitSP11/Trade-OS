"""Support and resistance levels from swing highs and lows ("the map" of a chart).

How a level is found, on split-adjusted daily bars, using only bars up to the day asked about:
  swing high   a day whose high is the highest of the PIVOT sessions on each side of it
  swing low    a day whose low is the lowest of the PIVOT sessions on each side of it
               (a swing is confirmed only PIVOT sessions later, so nothing looks ahead)
  zone         swings within TOLERANCE_PCT of each other are merged into one level; its price is
               the average of the swings, its touches the number of swings in it
A level below the last close is support, above it resistance (a broken resistance becomes support).
Levels with more touches and more recent touches rank higher. Measurements only, no signals.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

PIVOT = 5               # sessions on each side of a swing
LOOKBACK = 250          # sessions searched for swings (about a year)
TOLERANCE_PCT = 1.5     # swings this close together are one level
NEAR_PCT = 3.0          # "near a level": close within this % of it
STOP_BUFFER_PCT = 0.5   # a level-based stop sits this far below the support
MAX_LEVELS = 8


def swings(bars: pd.DataFrame, pivot: int = PIVOT) -> pd.DataFrame:
    """Confirmed swing highs and lows: date, price, kind (high/low). bars sorted by date."""
    h, l = bars["high"].to_numpy(float), bars["low"].to_numpy(float)
    if len(h) < 2 * pivot + 1:
        return pd.DataFrame([], columns=["date", "price", "kind", "pos"])

    def alone_on_top(x: np.ndarray) -> np.ndarray:     # the only highest of the sessions around it; gaps are skipped
        mid, around = x[pivot:len(x) - pivot], np.lib.stride_tricks.sliding_window_view(np.where(np.isnan(x), -np.inf, x), 2 * pivot + 1)
        return np.flatnonzero(np.isfinite(mid) & (mid >= around.max(axis=1)) & ((around == mid[:, None]).sum(axis=1) == 1)) + pivot
    found = sorted([(int(i), 0) for i in alone_on_top(h)] + [(int(i), 1) for i in alone_on_top(-l)])
    out = [(bars["date"].iloc[i], float((l if low else h)[i]), "low" if low else "high", i) for i, low in found]
    return pd.DataFrame(out, columns=["date", "price", "kind", "pos"])


def find_levels(bars: pd.DataFrame, lookback: int = LOOKBACK, pivot: int = PIVOT,
                tolerance_pct: float = TOLERANCE_PCT, max_levels: int = MAX_LEVELS) -> dict:
    """Levels for the last bar of `bars` (one symbol). Returns levels, nearest support/resistance."""
    bars = bars.sort_values("date").reset_index(drop=True).iloc[-(lookback + pivot):]
    bars = bars.reset_index(drop=True)
    empty = {"levels": [], "support": None, "resistance": None, "close": None}
    if len(bars) < 2 * pivot + 1:
        return empty
    close = float(bars["close"].iloc[-1])
    sw = swings(bars, pivot)
    if sw.empty:
        return {**empty, "close": close}
    sw = sw.sort_values("price").reset_index(drop=True)
    prices, pos = sw["price"].to_numpy(float), sw["pos"].to_numpy(int)
    zones: list[list[int]] = []
    for i, p in enumerate(prices):
        if zones and p <= prices[zones[-1][0]] * (1 + tolerance_pct / 100):
            zones[-1].append(i)
        else:
            zones.append([i])
    n = len(bars)
    levels = []
    for z in zones:
        price = float(prices[z].mean())
        last_pos = int(pos[z].max())
        recency = 1 - (n - 1 - last_pos) / max(n, 1)          # 1 = touched at the end, 0 = at the start
        levels.append({"price": round(price, 2), "touches": len(z),
                       "last_touch": str(pd.Timestamp(bars["date"].iloc[last_pos]).date()),
                       "kind": "support" if price < close else "resistance",
                       "distance_pct": round((price / close - 1) * 100, 2),
                       "strength": round(len(z) + recency, 2)})
    # the nearest level on each side is always kept; the rest by strength, then closeness
    below = [x for x in levels if x["price"] < close]
    above = [x for x in levels if x["price"] >= close]
    support = max(below, key=lambda x: x["price"]) if below else None
    resistance = min(above, key=lambda x: x["price"]) if above else None
    keep = [x for x in (support, resistance) if x is not None]
    rest = sorted((x for x in levels if x not in keep), key=lambda x: (-x["strength"], abs(x["distance_pct"])))
    levels = sorted(keep + rest[:max(0, max_levels - len(keep))], key=lambda x: -x["price"])
    return {"levels": levels, "support": support, "resistance": resistance, "close": round(close, 2)}


def level_fields(bars: pd.DataFrame) -> dict:
    """Screener fields for the last bar: distance to the nearest support/resistance and a stop."""
    lv = find_levels(bars)
    s, r = lv["support"], lv["resistance"]
    sup_d = None if s is None else round(-s["distance_pct"], 2)       # % the close sits above support
    res_d = None if r is None else round(r["distance_pct"], 2)        # % the close sits below resistance
    return {
        "support": None if s is None else s["price"],
        "resistance": None if r is None else r["price"],
        "support_dist_pct": sup_d,
        "resistance_dist_pct": res_d,
        "support_touches": None if s is None else s["touches"],
        "near_support": bool(sup_d is not None and sup_d <= NEAR_PCT),
        "near_resistance": bool(res_d is not None and res_d <= NEAR_PCT),
        "level_stop_pct": None if s is None else round(sup_d + STOP_BUFFER_PCT, 2),
    }


def levels_for(st, symbol: str) -> dict:
    """Levels for one stored stock, as of its last bar."""
    from ..data.bars import adjusted_bars
    bars = adjusted_bars(st, symbols=[symbol.strip().upper()])
    if bars.empty:
        return {"symbol": symbol.upper(), "levels": [], "support": None, "resistance": None, "close": None, "date": None}
    out = find_levels(bars)
    out.update({"symbol": symbol.strip().upper(), "date": str(pd.Timestamp(bars["date"].iloc[-1]).date()),
                "pivot": PIVOT, "lookback": LOOKBACK, "tolerance_pct": TOLERANCE_PCT,
                "stop": None if out["support"] is None else round(out["support"]["price"] * (1 - STOP_BUFFER_PCT / 100), 2)})
    return out
