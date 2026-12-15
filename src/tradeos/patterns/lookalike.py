"""Look-alike search: which past charts had the same shape as this one, and what happened next?

A chart is the last `bars` closes (default 20). Its shape is the log price path with its own mean
and spread removed (z-scored), so a Rs100 stock and a Rs3,000 stock with the same pattern match.
Every past window of every stock is compared by distance between shapes. Only windows whose
outcome (the close `max horizon` sessions later) landed before `cutoff` count, so the held-back
period stays unseen, and at most `per_stock` matches come from one stock, spaced apart.

The query can be a stock on a date, or candles you supply (a CSV of your own chart: date, open,
high, low, close). The answer is a distribution of what followed, set against what followed any
window (the base rate). A look-alike is a reading, not a forecast.
"""
from __future__ import annotations

import numpy as np
import pandas as pd
from numpy.lib.stride_tricks import sliding_window_view

HORIZONS = (5, 10, 20)


def shape(close: np.ndarray) -> np.ndarray | None:
    x = np.log(np.asarray(close, float))
    sd = x.std()
    if not np.isfinite(sd) or sd == 0:
        return None
    return (x - x.mean()) / sd


def _windows(close: np.ndarray, bars: int) -> np.ndarray:
    w = np.log(sliding_window_view(close.astype(float), bars))
    sd = w.std(axis=1, keepdims=True)
    sd[sd == 0] = np.nan
    return (w - w.mean(axis=1, keepdims=True)) / sd


def search(prices: dict[str, pd.DataFrame], query: np.ndarray, cutoff: pd.Timestamp, bars: int = 20, k: int = 30,
           per_stock: int = 3, exclude: tuple[str, pd.Timestamp] | None = None) -> dict:
    q = shape(query[-bars:])
    if q is None or len(query) < bars:
        raise ValueError(f"Need at least {bars} closes that are not all equal.")
    hmax = max(HORIZONS)
    cands, base = [], {n: [] for n in HORIZONS}
    for sym, p in prices.items():
        c = p["close"].astype(float).to_numpy()
        dates = pd.DatetimeIndex(p["date"])
        if len(c) < bars + hmax + 1:
            continue
        W = _windows(c, bars)                       # window i covers bars i .. i+bars-1
        end = np.arange(bars - 1, len(c))           # index of each window's last bar
        ok = end + hmax < len(c)
        ok[ok] &= dates[end[ok] + hmax] < cutoff
        if exclude is not None and sym == exclude[0]:
            ok &= np.abs(dates[end].to_numpy() - np.datetime64(exclude[1])) > np.timedelta64(60, "D")
        idx = np.where(ok & ~np.isnan(W).any(axis=1))[0]
        if idx.size == 0:
            continue
        e = end[idx]
        for n in HORIZONS:
            base[n].append((c[e + n] / c[e] - 1) * 100)
        dist = np.sqrt(((W[idx] - q) ** 2).mean(axis=1))
        order = np.argsort(dist)
        taken: list[int] = []
        for j in order:
            if len(taken) >= per_stock:
                break
            if all(abs(e[j] - e[t]) >= bars for t in taken):
                taken.append(j)
        for j in taken:
            i = e[j]
            cands.append({"symbol": sym, "end_date": str(dates[i].date()), "distance": float(dist[j]),
                          **{f"ret_{n}": float((c[i + n] / c[i] - 1) * 100) for n in HORIZONS},
                          "path": [float(v) for v in (c[i - bars + 1:i + hmax + 1] / c[i] * 100)]})
    cands.sort(key=lambda r: r["distance"])
    top = cands[:k]
    summary = {}
    for n in HORIZONS:
        r = np.array([m[f"ret_{n}"] for m in top])
        b = np.concatenate(base[n]) if base[n] else np.array([])
        summary[f"{n}"] = {"avg": float(r.mean()) if r.size else None, "median": float(np.median(r)) if r.size else None,
                           "up_pct": float((r > 0).mean() * 100) if r.size else None,
                           "base_avg": float(b.mean()) if b.size else None,
                           "base_up_pct": float((b > 0).mean() * 100) if b.size else None,
                           "p10": float(np.percentile(r, 10)) if r.size else None,
                           "p90": float(np.percentile(r, 90)) if r.size else None}
    avg_path = np.mean([m["path"] for m in top], axis=0).tolist() if top else []
    return {"bars": bars, "matches": top, "summary": summary, "avg_path": avg_path,
            "query_path": [float(v) for v in (np.asarray(query[-bars:], float) / float(query[-1]) * 100)],
            "windows_searched": int(sum(len(x) for x in base[HORIZONS[0]])), "cutoff": str(pd.Timestamp(cutoff).date())}


def parse_candles(text: str) -> pd.DataFrame:
    """Your own chart's candles: CSV with a close column (date/open/high/low/volume optional)."""
    from io import StringIO
    df = pd.read_csv(StringIO(text))
    df.columns = [str(c).strip().lower() for c in df.columns]
    if "close" not in df.columns:
        raise ValueError("The CSV needs a 'close' column (date, open, high, low, volume are optional).")
    df["close"] = pd.to_numeric(df["close"], errors="coerce")
    df = df.dropna(subset=["close"])
    if "date" in df.columns:
        df["date"] = pd.to_datetime(df["date"], errors="coerce", dayfirst=True)
        df = df.sort_values("date")
    if (df["close"] <= 0).any():
        raise ValueError("Closes must be positive.")
    return df.reset_index(drop=True)
