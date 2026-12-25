"""More screener fields: weekly timeframe, candle patterns, delivery % and company numbers.

* Weekly: bars grouped into weeks ending Friday (the current, unfinished week counts as a week,
  as on TradingView's weekly chart). w_rsi14, 10- and 30-week averages (the 30-week line is the
  classic "stage 2" test), weekly MACD and a 52-week closing breakout.
* Candles: today's result of every pattern in patterns/candles.py, as cdl_<pattern> yes/no fields.
* Delivery: NSE's delivery % from the full bhavcopy, when the stored rows carry it (Upstox prices
  do not). Today's %, its 20-day average and the ratio of the two.
* Company numbers: the latest values from rules/fundamentals.py (Upstox and your own CSV), joined
  by symbol. Missing stays missing; a screen on ROE simply skips stocks without one.
All of these are measured for today only.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from ..patterns.candles import PATTERNS, detect
from .indicators import macd, rsi

WEEKLY_MIN = 35          # weeks needed before the 30-week average means anything
CANDLE_BARS = 60         # enough history for detect()'s 20-day context


def weekly_fields(bars: pd.DataFrame) -> dict:
    keys = ("w_close", "w_rsi14", "w_sma10", "w_sma30", "w_above_sma30", "w_sma30_rising", "w_macd_hist",
            "w_macd_above_signal", "w_breakout_52", "w_ret_4w")
    out: dict = dict.fromkeys(keys)
    if len(bars) < 10:
        return out
    d = bars[["date", "close"]].dropna(subset=["close"])
    day = pd.to_datetime(d["date"]).to_numpy().astype("datetime64[D]").astype("int64")
    week = (day + 5) // 7                                   # weeks end on Friday (day 0 was a Thursday)
    c = d["close"].astype(float)[np.append(week[1:] != week[:-1], True)].reset_index(drop=True)
    if len(c) < 2:
        return out
    out["w_close"] = float(c.iloc[-1])
    if len(c) >= 15:
        out["w_rsi14"] = float(rsi(c).iloc[-1])
    if len(c) >= 10:
        out["w_sma10"] = float(c.rolling(10).mean().iloc[-1])
    if len(c) >= 5:
        out["w_ret_4w"] = float((c.iloc[-1] / c.iloc[-5] - 1) * 100)
    if len(c) >= WEEKLY_MIN:
        sma30 = c.rolling(30).mean()
        out["w_sma30"] = float(sma30.iloc[-1])
        out["w_above_sma30"] = bool(c.iloc[-1] > sma30.iloc[-1])
        out["w_sma30_rising"] = bool(sma30.iloc[-1] > sma30.iloc[-5])
        line, sig, hist = macd(c)
        out["w_macd_hist"] = float(hist.iloc[-1])
        out["w_macd_above_signal"] = bool(line.iloc[-1] > sig.iloc[-1])
    if len(c) >= 53:
        out["w_breakout_52"] = bool(c.iloc[-1] > c.iloc[-53:-1].max())
    return out


def candle_fields(bars: pd.DataFrame) -> dict:
    out: dict = {f"cdl_{k}": None for k in PATTERNS}
    out.update(cdl_bullish_any=None, cdl_bearish_any=None)
    if len(bars) < 25:
        return out
    last = detect(bars.tail(CANDLE_BARS).reset_index(drop=True)).iloc[-1]
    for k in PATTERNS:
        out[f"cdl_{k}"] = bool(last[k])
    out["cdl_bullish_any"] = any(bool(last[k]) for k, v in PATTERNS.items() if v[1] == "bullish")
    out["cdl_bearish_any"] = any(bool(last[k]) for k, v in PATTERNS.items() if v[1] == "bearish")
    return out


def delivery_fields(bars: pd.DataFrame) -> dict:
    out = {"deliv_pct": None, "deliv_pct_avg20": None, "deliv_ratio": None}
    if "deliv_pct" not in bars:
        return out
    dp = pd.to_numeric(bars["deliv_pct"], errors="coerce")
    today = dp.iloc[-1]
    if pd.isna(today):
        return out
    out["deliv_pct"] = float(today)
    prev = dp.iloc[-21:-1].dropna()
    if len(prev) >= 10:
        avg = float(prev.mean())
        out["deliv_pct_avg20"] = avg
        out["deliv_ratio"] = float(today / avg) if avg > 0 else None
    return out


# Company-number fields offered to screens: id -> label (rules/fundamentals.py names them).
def fundamental_labels() -> dict[str, str]:
    from ..rules.fundamentals import DERIVED, FIELDS
    return {**FIELDS, **DERIVED}


def add_fundamentals(df: pd.DataFrame, st) -> pd.DataFrame:
    """Join the latest company numbers onto the screen. Never fails the screen."""
    labels = fundamental_labels()
    try:
        from ..rules.fundamentals import load_fundamentals
        f = load_fundamentals(st)
    except Exception:  # noqa: BLE001 - fundamentals are optional
        f = pd.DataFrame()
    if f.empty:
        for k in labels:
            df[k] = None
        df["fund_as_of"] = None
        return df
    keep = ["symbol", "fund_as_of", *[k for k in labels if k in f]]
    df = df.drop(columns=[c for c in keep[1:] if c in df], errors="ignore").merge(f[keep], on="symbol", how="left")
    for k in labels:
        if k not in df:
            df[k] = None
    return df.replace({np.nan: None})
