"""Candle patterns and chart patterns (see chart.py) on daily bars, and how each did afterwards in the past.

Every pattern is a rule on the day's open, high, low, close and volume plus the bars before it, so
it is known at that day's close. "Afterwards" is the close 5, 10 and 20 sessions later.

Hit rates are judged honestly:
  edge      average return after the pattern minus the average return after any day (same stocks,
            same years), so a rising market does not make every pattern look good
  find      the first 70% of the dates before the held-back period
  verify    the last 30%: a pattern only "holds up" if its edge has the expected sign and t >= 2 in
            find, and the same sign again in verify
t values count each month once and compare with all stocks that month (backtest/significance.py).
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from ..backtest.significance import by_month, month_t
from .chart import CHART_PATTERNS, detect_chart

HORIZONS = (5, 10, 20)

# id -> (label, direction, what it is)
PATTERNS: dict[str, tuple[str, str, str]] = {
    "hammer": ("Hammer", "bullish", "After a fall: small body near the top, lower wick at least twice the body"),
    "shooting_star": ("Shooting star", "bearish", "After a rise: small body near the bottom, upper wick at least twice the body"),
    "bullish_engulfing": ("Bullish engulfing", "bullish", "After a fall: a green body that covers the previous red body"),
    "bearish_engulfing": ("Bearish engulfing", "bearish", "After a rise: a red body that covers the previous green body"),
    "morning_star": ("Morning star", "bullish", "After a fall: long red day, small-body day, then a green close above the red body's middle"),
    "evening_star": ("Evening star", "bearish", "After a rise: long green day, small-body day, then a red close below the green body's middle"),
    "three_white_soldiers": ("Three white soldiers", "bullish", "Three green days in a row, each closing higher with short upper wicks"),
    "three_black_crows": ("Three black crows", "bearish", "Three red days in a row, each closing lower with short lower wicks"),
    "doji": ("Doji", "neutral", "Open and close almost equal: indecision"),
    "inside_bar": ("Inside bar", "neutral", "High and low inside the previous day's range"),
    "nr7": ("Narrowest range in 7 days", "neutral", "Smallest high-low range of the last 7 sessions: a quiet day before a move"),
    "gap_up": ("Gap up", "bullish", "Opened more than 2% above the previous high"),
    "gap_down": ("Gap down", "bearish", "Opened more than 2% below the previous low"),
    "breakout_20d": ("20-day breakout on volume", "bullish", "Closed above the prior 20-day high on 1.5x average volume"),
    "breakdown_20d": ("20-day breakdown", "bearish", "Closed below the prior 20-day low"),
}
CANDLE_IDS = tuple(PATTERNS)
PATTERNS.update(CHART_PATTERNS)


def detect(bars: pd.DataFrame) -> pd.DataFrame:
    """One row per bar: date plus a True/False column per pattern."""
    o, h, l, c = (bars[k].astype(float).to_numpy() for k in ("open", "high", "low", "close"))
    v = bars["volume"].astype(float).to_numpy() if "volume" in bars else np.full(len(bars), np.nan)
    s = lambda a: pd.Series(a)  # noqa: E731
    body = c - o
    ab = np.abs(body)
    rng = h - l
    upper = h - np.maximum(o, c)
    lower = np.minimum(o, c) - l
    prev = lambda a, k=1: s(a).shift(k).to_numpy()  # noqa: E731
    sma20 = s(c).rolling(20, min_periods=20).mean().to_numpy()
    ret10 = c / prev(c, 10) - 1
    falling = (c < sma20) & (ret10 < 0)
    rising = (c > sma20) & (ret10 > 0)
    avg_body = s(ab).rolling(20, min_periods=10).mean().shift(1).to_numpy()
    o1, c1, h1, l1, b1 = prev(o), prev(c), prev(h), prev(l), prev(body)
    o2, c2, b2 = prev(o, 2), prev(c, 2), prev(body, 2)
    ok = rng > 0
    with np.errstate(invalid="ignore", divide="ignore"):
        small_top = (lower >= 2 * ab) & (upper <= np.maximum(0.3 * ab, 0.1 * rng)) & (ab >= 0.03 * rng)
        small_bot = (upper >= 2 * ab) & (lower <= np.maximum(0.3 * ab, 0.1 * rng)) & (ab >= 0.03 * rng)
        green, red = body > 0, body < 0
        out = {
            "hammer": ok & falling & small_top,
            "shooting_star": ok & rising & small_bot,
            "bullish_engulfing": falling & green & (b1 < 0) & (o <= c1) & (c >= o1) & (ab > np.abs(b1)),
            "bearish_engulfing": rising & red & (b1 > 0) & (o >= c1) & (c <= o1) & (ab > np.abs(b1)),
            "morning_star": falling & (b2 < 0) & (np.abs(b2) >= avg_body) & (np.abs(b1) <= 0.3 * np.abs(b2))
                            & green & (c > (o2 + c2) / 2),
            "evening_star": rising & (b2 > 0) & (np.abs(b2) >= avg_body) & (np.abs(b1) <= 0.3 * np.abs(b2))
                            & red & (c < (o2 + c2) / 2),
            "doji": ok & (ab <= 0.1 * rng),
            "inside_bar": (h < h1) & (l > l1),
            "nr7": ok & (rng <= s(rng).rolling(7, min_periods=7).min().to_numpy()) & (s(rng).rolling(7, min_periods=7).count().to_numpy() == 7),
            "gap_up": o > h1 * 1.02,
            "gap_down": o < l1 * 0.98,
        }
        up3 = np.ones(len(c), bool)
        down3 = np.ones(len(c), bool)
        for k in range(3):
            ck, ok_, ck1 = prev(c, k) if k else c, prev(o, k) if k else o, prev(c, k + 1)
            hk = prev(h, k) if k else h
            lk = prev(l, k) if k else l
            bk = ck - ok_
            up3 &= (bk > 0) & (ck > ck1) & ((hk - ck) <= 0.3 * np.abs(bk))
            down3 &= (bk < 0) & (ck < ck1) & ((ok_ - ck) > 0) & ((ck - lk) <= 0.3 * np.abs(bk))
        out["three_white_soldiers"] = up3
        out["three_black_crows"] = down3
        hi20 = s(h).rolling(20, min_periods=20).max().shift(1).to_numpy()
        lo20 = s(l).rolling(20, min_periods=20).min().shift(1).to_numpy()
        v20 = s(v).rolling(20, min_periods=20).mean().shift(1).to_numpy()
        out["breakout_20d"] = (c > hi20) & (v > 1.5 * v20)
        out["breakdown_20d"] = c < lo20
    out.update(detect_chart(bars))
    df = pd.DataFrame({k: np.nan_to_num(out[k].astype(float), nan=0.0).astype(bool) for k in PATTERNS})
    df.insert(0, "date", pd.to_datetime(bars["date"]).to_numpy())
    return df


def events(prices: dict[str, pd.DataFrame]) -> pd.DataFrame:
    """Every (stock, day) with its patterns and the returns that followed (NaN when not known yet)."""
    parts = []
    for sym, p in prices.items():
        d = detect(p)
        c = p["close"].astype(float).to_numpy()
        for n in HORIZONS:
            fwd = np.full(len(c), np.nan)
            if len(c) > n:
                fwd[:-n] = (c[n:] / c[:-n] - 1) * 100
            d[f"fwd_{n}"] = fwd
            d[f"fwd_{n}_date"] = pd.Series(p["date"].to_numpy()).shift(-n).to_numpy()
        d.insert(0, "symbol", sym)
        parts.append(d)
    return pd.concat(parts, ignore_index=True) if parts else pd.DataFrame()


MIN_MONTHS = 6      # months with matches before a pattern can be called more than luck
MIN_T = 2.0


def holds_up(sign: float, find_edge, find_t, verify_edge) -> bool:
    """Right way round in the first 70% of the dates, more than luck there, and again in the rest."""
    return bool(find_edge is not None and find_t is not None and verify_edge is not None and sign != 0
                and np.sign(find_edge) == sign and find_t * sign >= MIN_T and np.sign(verify_edge) == sign)


def pattern_stats(ev: pd.DataFrame, cutoff: pd.Timestamp, horizon: int = 10) -> list[dict]:
    """Track record of every pattern, using only outcomes that landed before `cutoff`."""
    if ev.empty:
        return []
    known = ev[ev[f"fwd_{horizon}_date"] < cutoff]
    if known.empty:
        return []
    dates = np.sort(known["date"].unique())
    split = dates[int(len(dates) * 0.7)] if len(dates) > 10 else dates[-1]
    halves = {"find": known[known["date"] < split], "verify": known[known["date"] >= split]}
    parts = {"all": known, **halves}
    months = {name: by_month(part["date"], part[f"fwd_{horizon}"]) for name, part in parts.items()}
    out = []
    for pid, (label, direction, desc) in PATTERNS.items():
        row = {"id": pid, "label": label, "direction": direction, "description": desc, "horizon": horizon}
        for name, part in parts.items():
            col = f"fwd_{horizon}"
            base = part[col].dropna().to_numpy()
            x = part.loc[part[pid], col].dropna().to_numpy()
            bm = float(base.mean()) if len(base) else 0.0
            row[f"{name}_n"] = int(len(x))
            row[f"{name}_avg"] = float(x.mean()) if len(x) else None
            row[f"{name}_edge"] = float(x.mean() - bm) if len(x) else None
            row[f"{name}_up_pct"] = float((x > 0).mean() * 100) if len(x) else None
            row[f"{name}_base_up_pct"] = float((base > 0).mean() * 100) if len(base) else None
            hit = part[pid].to_numpy()
            row[f"{name}_t"] = month_t(by_month(part["date"].to_numpy()[hit], part[col].to_numpy()[hit]), months[name], horizon, MIN_MONTHS)
        for n in HORIZONS:
            col = f"fwd_{n}"
            x = known.loc[known[pid], col].dropna().to_numpy()
            b = known[col].dropna().to_numpy()
            row[f"edge_{n}"] = float(x.mean() - b.mean()) if len(x) and len(b) else None
        sign = {"bullish": 1, "bearish": -1}.get(direction, 0)
        row["holds_up"] = None if sign == 0 else holds_up(sign, row["find_edge"], row["find_t"], row["verify_edge"])
        row["period"] = {"from": str(pd.Timestamp(dates[0]).date()), "split": str(pd.Timestamp(split).date()),
                         "to": str(pd.Timestamp(dates[-1]).date())}
        out.append(row)
    return out


def latest_hits(prices: dict[str, pd.DataFrame], sector: dict[str, str], stats: list[dict], days: int = 1) -> list[dict]:
    """Patterns on each stock's last `days` bars, with the pattern's track record attached."""
    by = {s["id"]: s for s in stats}
    rows = []
    for sym, p in prices.items():
        tail = p.tail(days + 160).reset_index(drop=True)
        d = detect(tail).tail(days)
        last = p["date"].max()
        for _, r in d.iterrows():
            for pid in PATTERNS:
                if r[pid]:
                    s = by.get(pid, {})
                    rows.append({"symbol": sym, "sector": sector.get(sym, ""), "date": str(pd.Timestamp(r["date"]).date()),
                                 "pattern": pid, "label": PATTERNS[pid][0], "direction": PATTERNS[pid][1],
                                 "close": float(p.loc[p["date"] == r["date"], "close"].iloc[0]),
                                 "edge_10": s.get("edge_10"), "up_pct": s.get("all_up_pct"), "n": s.get("all_n"),
                                 "holds_up": s.get("holds_up"), "stale": bool(r["date"] < last)})
    latest = max((p["date"].max() for p in prices.values()), default=None)
    rows = [r for r in rows if latest is None or pd.Timestamp(r["date"]) >= latest - pd.Timedelta(days=10)]
    return sorted(rows, key=lambda r: (r["date"], r["holds_up"] is True, abs(r["edge_10"] or 0)), reverse=True)


def stock_patterns(p: pd.DataFrame, bars: int = 120) -> list[dict]:
    """Pattern marks on one stock's recent bars (for drawing on its chart)."""
    d = detect(p.tail(bars + 160)).tail(bars)
    out = []
    for _, r in d.iterrows():
        for pid in PATTERNS:
            if r[pid]:
                out.append({"date": str(pd.Timestamp(r["date"]).date()), "pattern": pid, "label": PATTERNS[pid][0],
                            "direction": PATTERNS[pid][1], "kind": "candle" if pid in CANDLE_IDS else "chart"})
    return out
