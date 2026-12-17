"""Key price and volume numbers for every stock on every past day, rebuilt from stored daily bars.

Stored snapshots (rules/watchlist.py) only start on the day Trade OS began saving them, and only
they hold fundamentals. These numbers can be rebuilt for any date, so "what changed" works for any
past signal and a setup can be tested over years of history. Field names match the screener's,
so a pattern card written from a snapshot diff can be checked here too.
Every value on day t uses bars up to t only.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

# field -> plain meaning (shown in the UI next to a change)
FIELDS: dict[str, str] = {
    "close": "Closing price",
    "ret_1w": "Return over 1 week, %",
    "ret_1m": "Return over 1 month, %",
    "ret_3m": "Return over 3 months, %",
    "rsi14": "RSI (14 days)",
    "volume_ratio": "Volume vs its 20-day average",
    "volume_ratio_5d": "5-day average volume vs the 20 days before",
    "dist_sma20_pct": "% above the 20-day average",
    "dist_sma50_pct": "% above the 50-day average",
    "dist_sma200_pct": "% above the 200-day average",
    "above_sma20": "Above the 20-day average",
    "above_sma50": "Above the 50-day average",
    "above_sma200": "Above the 200-day average",
    "sma50_above_sma200": "50-day average above the 200-day",
    "macd_above_signal": "MACD above its signal line",
    "from_52w_high_pct": "% from the 52-week high",
    "range_10_pct": "10-day high-low range, %",
    "atr_pct": "Average daily range (14 days), % of price",
    "sector_ret_1m": "Its sector's 1-month return (median), %",
    "vs_sector_1m": "1-month return minus its sector's, % points",
}
BOOL_FIELDS = {"above_sma20", "above_sma50", "above_sma200", "sma50_above_sma200", "macd_above_signal"}


def _rsi(c: pd.Series, n: int = 14) -> pd.Series:
    d = c.diff()
    up = d.clip(lower=0).ewm(alpha=1 / n, adjust=False, min_periods=n).mean()
    dn = (-d.clip(upper=0)).ewm(alpha=1 / n, adjust=False, min_periods=n).mean()
    rs = up / dn.replace(0, np.nan)
    return (100 - 100 / (1 + rs)).where(dn != 0, 100.0)


def frame(p: pd.DataFrame) -> pd.DataFrame:
    """One row per bar: date plus every field above except the sector ones."""
    c, h, l = (p[k].astype(float).reset_index(drop=True) for k in ("close", "high", "low"))
    v = p["volume"].astype(float).reset_index(drop=True) if "volume" in p else pd.Series(np.nan, index=c.index)
    s20, s50, s200 = (c.rolling(n, min_periods=n).mean() for n in (20, 50, 200))
    vavg = v.shift(1).rolling(20, min_periods=20).mean()
    ema12, ema26 = c.ewm(span=12, adjust=False).mean(), c.ewm(span=26, adjust=False).mean()
    macd = ema12 - ema26
    sig = macd.ewm(span=9, adjust=False).mean()
    tr = pd.concat([h - l, (h - c.shift()).abs(), (l - c.shift()).abs()], axis=1).max(axis=1)
    hi52 = h.rolling(252, min_periods=1).max()
    f = pd.DataFrame({"date": pd.to_datetime(p["date"]).to_numpy(), "close": c})
    for name, n in (("ret_1w", 5), ("ret_1m", 21), ("ret_3m", 63)):
        f[name] = (c / c.shift(n) - 1) * 100
    f["rsi14"] = _rsi(c)
    f["volume_ratio"] = v / vavg.replace(0, np.nan)
    f["volume_ratio_5d"] = v.rolling(5, min_periods=5).mean() / v.shift(5).rolling(20, min_periods=20).mean().replace(0, np.nan)
    for name, s in (("20", s20), ("50", s50), ("200", s200)):
        f[f"dist_sma{name}_pct"] = (c / s - 1) * 100
        f[f"above_sma{name}"] = (c > s).where(s.notna())
    f["sma50_above_sma200"] = (s50 > s200).where(s200.notna())
    f["macd_above_signal"] = (macd > sig).where(c.index >= 34)
    f["from_52w_high_pct"] = (c / hi52 - 1) * 100
    f["range_10_pct"] = (h.rolling(10, min_periods=10).max() / l.rolling(10, min_periods=10).min() - 1) * 100
    f["atr_pct"] = tr.rolling(14, min_periods=14).mean() / c * 100
    return f


def all_frames(prices: dict[str, pd.DataFrame], sector: dict[str, str]) -> dict[str, pd.DataFrame]:
    """frame() for every stock, with its sector's median 1-month return and the gap to it."""
    out = {s: frame(p) for s, p in prices.items()}
    by_sec: dict[str, list[str]] = {}
    for s in out:
        if sector.get(s):
            by_sec.setdefault(sector[s], []).append(s)
    for sec, syms in by_sec.items():
        wide = pd.concat({s: out[s].set_index("date")["ret_1m"] for s in syms}, axis=1)
        med = wide.median(axis=1) if len(syms) >= 3 else pd.Series(np.nan, index=wide.index)
        for s in syms:
            m = out[s]["date"].map(med)
            out[s]["sector_ret_1m"] = m.to_numpy()
            out[s]["vs_sector_1m"] = (out[s]["ret_1m"] - m).to_numpy()
    for f in out.values():
        if "sector_ret_1m" not in f:
            f["sector_ret_1m"] = np.nan
            f["vs_sector_1m"] = np.nan
    return out


def _clean(v):
    if v is None or (isinstance(v, float) and np.isnan(v)):
        return None
    if isinstance(v, (bool, np.bool_)):
        return bool(v)
    if isinstance(v, (int, float, np.integer, np.floating)):
        return round(float(v), 4)
    return v


def params_on(f: pd.DataFrame, date) -> tuple[str | None, dict]:
    """The row on or before `date`: (its date, {field: value}). Booleans stay booleans."""
    rows = f[f["date"] <= pd.Timestamp(date)]
    if rows.empty:
        return None, {}
    r = rows.iloc[-1]
    out = {}
    for k in FIELDS:
        if k not in r.index:
            continue
        v = r[k]
        if k in BOOL_FIELDS and not pd.isna(v):
            v = bool(v)
        v = _clean(v)
        if v is not None:
            out[k] = v
    return str(pd.Timestamp(r["date"]).date()), out
