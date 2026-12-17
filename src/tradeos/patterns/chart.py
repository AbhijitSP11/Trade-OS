"""Chart patterns (head and shoulders, double tops and bottoms, triangles, flags) on daily bars.

How it stays honest (no look-ahead):
  * A swing high at day j is a high that is the highest of the 5 bars either side. It is only
    *known* at day j + 5, once those 5 later bars exist.
  * A pattern is a run of known swings with the right shape. It fires on the first close that
    breaks its neckline after the last swing became known, and only within 20 sessions of that.
    A move past the pattern's extreme before the break cancels it.
So a pattern is marked on the day you could have seen it at the close, which is what the track
record (candles.pattern_stats) measures from.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

ORDER = 5          # bars either side that make a swing
EXPIRY = 20        # sessions after the last swing is known in which the break must happen

# id -> (label, direction, what it is)
CHART_PATTERNS: dict[str, tuple[str, str, str]] = {
    "head_shoulders": ("Head and shoulders", "bearish",
                       "Three highs with the middle one highest and the outer two level; fires on a close below the neckline"),
    "inv_head_shoulders": ("Inverse head and shoulders", "bullish",
                           "Three lows with the middle one lowest and the outer two level; fires on a close above the neckline"),
    "double_top": ("Double top", "bearish", "Two highs within 3% of each other, 10+ sessions apart; fires on a close below the low between them"),
    "double_bottom": ("Double bottom", "bullish", "Two lows within 3% of each other, 10+ sessions apart; fires on a close above the high between them"),
    "ascending_triangle": ("Ascending triangle", "bullish", "Level highs with rising lows; fires on a close above the highs"),
    "descending_triangle": ("Descending triangle", "bearish", "Level lows with falling highs; fires on a close below the lows"),
    "bull_flag": ("Bull flag", "bullish", "A 15%+ rise in 20 sessions or less, a pullback of under half of it, then a close above the top"),
}


def swings(high: np.ndarray, low: np.ndarray, order: int = ORDER) -> list[tuple[int, str, float]]:
    """Alternating swing points (index, 'H' or 'L', price). Same-side runs keep the more extreme one."""
    w = 2 * order + 1
    hmax = pd.Series(high).rolling(w, center=True, min_periods=w).max().to_numpy()
    lmin = pd.Series(low).rolling(w, center=True, min_periods=w).min().to_numpy()
    pts = [(i, "H", float(high[i])) for i in np.flatnonzero(high == hmax)]
    pts += [(i, "L", float(low[i])) for i in np.flatnonzero(low == lmin)]
    pts.sort()
    out: list[tuple[int, str, float]] = []
    for p in pts:
        if out and out[-1][1] == p[1]:
            if (p[1] == "H" and p[2] > out[-1][2]) or (p[1] == "L" and p[2] < out[-1][2]):
                out[-1] = p
            continue
        if out and out[-1][0] == p[0]:
            continue  # a bar that is both: keep the first reading
        out.append(p)
    return out


def _near(a: float, b: float, tol: float) -> bool:
    return abs(a - b) / max(abs(a), abs(b), 1e-9) <= tol


def _fire(close: np.ndarray, high: np.ndarray, low: np.ndarray, start: int, level, up: bool, cancel: float):
    """First day from `start` (inclusive) within EXPIRY whose close breaks `level` (a number or a
    function of the day). Returns the day or None; a move past `cancel` first stops the search."""
    end = min(len(close), start + EXPIRY)
    for t in range(start, end):
        lv = level(t) if callable(level) else level
        if up:
            if low[t] < cancel:
                return None
            if close[t] > lv:
                return t
        else:
            if high[t] > cancel:
                return None
            if close[t] < lv:
                return t
    return None


def find(bars: pd.DataFrame, order: int = ORDER) -> list[dict]:
    """Every chart pattern in the bars: id, the day it fired, its swing points and neckline."""
    h = bars["high"].astype(float).to_numpy()
    l = bars["low"].astype(float).to_numpy()
    c = bars["close"].astype(float).to_numpy()
    sw = swings(h, l, order)
    out: list[dict] = []

    def add(pid, t, pts, neck):
        out.append({"pattern": pid, "fire": t, "points": [(i, p) for i, _, p in pts], "neckline": neck})

    for k in range(len(sw)):
        known = lambda j: sw[j][0] + order  # noqa: E731  day the swing became visible
        # three-swing shapes ending at k: double top/bottom, bull flag
        if k >= 2:
            a, m, b = sw[k - 2], sw[k - 1], sw[k]
            start = known(k)
            if a[1] == "H" and b[1] == "H" and b[0] - a[0] >= 10 and _near(a[2], b[2], 0.03) and m[2] <= min(a[2], b[2]) * 0.96:
                t = _fire(c, h, l, start, m[2], False, max(a[2], b[2]) * 1.01)
                if t is not None:
                    add("double_top", t, [a, m, b], [(m[0], m[2]), (t, m[2])])
            if a[1] == "L" and b[1] == "L" and b[0] - a[0] >= 10 and _near(a[2], b[2], 0.03) and m[2] >= max(a[2], b[2]) * 1.04:
                t = _fire(c, h, l, start, m[2], True, min(a[2], b[2]) * 0.99)
                if t is not None:
                    add("double_bottom", t, [a, m, b], [(m[0], m[2]), (t, m[2])])
            if a[1] == "L" and m[1] == "H" and b[1] == "L" and m[0] - a[0] <= 20 and m[2] >= a[2] * 1.15 \
                    and (m[2] - b[2]) <= 0.5 * (m[2] - a[2]) and 3 <= b[0] - m[0] <= 20:
                t = _fire(c, h, l, start, m[2], True, b[2])
                if t is not None:
                    add("bull_flag", t, [a, m, b], [(m[0], m[2]), (t, m[2])])
        # four-swing triangles ending at k
        if k >= 3:
            p0, p1, p2, p3 = sw[k - 3], sw[k - 2], sw[k - 1], sw[k]
            start = known(k)
            if p0[1] == "L" and p1[1] == "H" and p3[1] == "H" and _near(p1[2], p3[2], 0.015) and p2[2] >= p0[2] * 1.02:
                top = max(p1[2], p3[2])
                t = _fire(c, h, l, start, top, True, p2[2])
                if t is not None:
                    add("ascending_triangle", t, [p0, p1, p2, p3], [(p1[0], top), (t, top)])
            if p0[1] == "H" and p1[1] == "L" and p3[1] == "L" and _near(p1[2], p3[2], 0.015) and p2[2] <= p0[2] * 0.98:
                bot = min(p1[2], p3[2])
                t = _fire(c, h, l, start, bot, False, p2[2])
                if t is not None:
                    add("descending_triangle", t, [p0, p1, p2, p3], [(p1[0], bot), (t, bot)])
        # five-swing head and shoulders ending at k (the right shoulder)
        if k >= 4:
            s1, n1, hd, n2, s2 = sw[k - 4:k + 1]
            start = known(k)
            slope = (n2[2] - n1[2]) / max(n2[0] - n1[0], 1)
            neck = lambda t, n1=n1, slope=slope: n1[2] + slope * (t - n1[0])  # noqa: E731
            if s1[1] == "H" and hd[1] == "H" and s2[1] == "H" and hd[2] >= max(s1[2], s2[2]) * 1.03 \
                    and _near(s1[2], s2[2], 0.05) and max(n1[2], n2[2]) < min(s1[2], s2[2]):
                t = _fire(c, h, l, start, neck, False, hd[2])
                if t is not None:
                    add("head_shoulders", t, [s1, n1, hd, n2, s2], [(n1[0], n1[2]), (t, float(neck(t)))])
            if s1[1] == "L" and hd[1] == "L" and s2[1] == "L" and hd[2] <= min(s1[2], s2[2]) * 0.97 \
                    and _near(s1[2], s2[2], 0.05) and min(n1[2], n2[2]) > max(s1[2], s2[2]):
                t = _fire(c, h, l, start, neck, True, hd[2])
                if t is not None:
                    add("inv_head_shoulders", t, [s1, n1, hd, n2, s2], [(n1[0], n1[2]), (t, float(neck(t)))])
    # Overlapping swing runs can describe the same pattern twice: keep the first of a kind within 10 sessions.
    out.sort(key=lambda f: (f["fire"], f["pattern"]))
    kept: list[dict] = []
    last: dict[str, int] = {}
    for f in out:
        if f["fire"] - last.get(f["pattern"], -10**9) > 10:
            kept.append(f)
            last[f["pattern"]] = f["fire"]
    return kept


def detect_chart(bars: pd.DataFrame) -> dict[str, np.ndarray]:
    """True on the day each chart pattern fired (one column per pattern)."""
    n = len(bars)
    cols = {pid: np.zeros(n, bool) for pid in CHART_PATTERNS}
    if n < 2 * ORDER + 3:
        return cols
    for f in find(bars):
        cols[f["pattern"]][f["fire"]] = True
    return cols


def shapes(bars: pd.DataFrame, last: int = 120) -> list[dict]:
    """Patterns that fired in the last `last` bars, with dated points to draw on a chart."""
    if len(bars) < 2 * ORDER + 3:
        return []
    dates = pd.to_datetime(bars["date"]).dt.strftime("%Y-%m-%d").to_numpy()
    first = len(bars) - last
    out = []
    for f in find(bars):
        if f["fire"] < first:
            continue
        label, direction, _ = CHART_PATTERNS[f["pattern"]]
        out.append({"pattern": f["pattern"], "label": label, "direction": direction, "date": dates[f["fire"]],
                    "points": [{"date": dates[i], "price": round(p, 2)} for i, p in f["points"]],
                    "neckline": [{"date": dates[i], "price": round(float(p), 2)} for i, p in f["neckline"]]})
    return out
