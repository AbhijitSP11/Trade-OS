"""More screener indicators, like TradingView/Chartink filters, for the latest bar of each stock.

All from split-adjusted daily bars, each value on day T using data up to T's close only:
  averages      SMA and EMA of 5, 10, 20, 50, 100, 200 sessions
  trend         Supertrend (10, 3), ADX / +DI / -DI (14, Wilder), Donchian 20-day channel
  oscillators   Stochastic %K/%D (14, 3, 3), CCI (20), Williams %R (14), MFI (14)
  volatility    ATR (14) in Rs and % of price, Bollinger Bands (20, 2): %B, width, squeeze
  volume        OBV above its 20-day average
  returns       6 months, year to date, 3 and 5 years, distance from the all-time (stored) high
  candles       gap at the open, inside bar, NR4 / NR7 (narrowest range of 4 / 7 sessions), up-day streak
Yesterday's value of the price and averages is kept too (p_ columns), so the screen can ask
"crossed above today". Relative strength against the Nifty is added across stocks in run_screen.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from .indicators import ema, sma

MA_LENGTHS = (5, 10, 20, 50, 100, 200)
INDICATOR_BARS = 500
CROSSABLE = ("close", *(f"sma{n}" for n in MA_LENGTHS), *(f"ema{n}" for n in MA_LENGTHS), "supertrend",
             "bb_upper", "bb_lower", "stoch_k", "stoch_d", "plus_di", "minus_di", "rsi14", "macd", "macd_signal")


def _wilder(s: pd.Series, n: int) -> pd.Series:
    return s.ewm(alpha=1 / n, adjust=False, min_periods=n).mean()


def atr(h: pd.Series, l: pd.Series, c: pd.Series, n: int = 14) -> pd.Series:
    pc = c.shift()
    tr = pd.Series(np.fmax.reduce([(h - l).to_numpy(float), (h - pc).abs().to_numpy(float), (l - pc).abs().to_numpy(float)]), index=c.index)
    return _wilder(tr, n)


def adx(h: pd.Series, l: pd.Series, c: pd.Series, n: int = 14, a: pd.Series | None = None) -> tuple[pd.Series, pd.Series, pd.Series]:
    up, dn = h.diff(), -l.diff()
    plus_dm = up.where((up > dn) & (up > 0), 0.0)
    minus_dm = dn.where((dn > up) & (dn > 0), 0.0)
    a = atr(h, l, c, n) if a is None else a
    pdi = 100 * _wilder(plus_dm, n) / a
    mdi = 100 * _wilder(minus_dm, n) / a
    dx = 100 * (pdi - mdi).abs() / (pdi + mdi).replace(0, np.nan)
    return _wilder(dx, n), pdi, mdi


def supertrend(h: pd.Series, l: pd.Series, c: pd.Series, n: int = 10, mult: float = 3.0) -> tuple[pd.Series, pd.Series]:
    """Supertrend line and direction (True = up trend, line below price)."""
    a = atr(h, l, c, n).to_numpy()
    hl2 = ((h + l) / 2).to_numpy()
    cl = c.to_numpy()
    ub, lb = (hl2 + mult * a).tolist(), (hl2 - mult * a).tolist()
    known, above_mid, cl = (~np.isnan(a)).tolist(), (cl >= hl2).tolist(), cl.tolist()    # plain lists: this loop is per day
    line = np.full(len(cl), np.nan)
    up = np.zeros(len(cl), dtype=bool)
    fu = fl = None
    for i in range(len(cl)):
        if not known[i]:
            continue
        if fu is None:
            fu, fl, up[i] = ub[i], lb[i], above_mid[i]
        else:
            fu = ub[i] if (ub[i] < fu or cl[i - 1] > fu) else fu
            fl = lb[i] if (lb[i] > fl or cl[i - 1] < fl) else fl
            if up[i - 1]:
                up[i] = cl[i] >= fl
            else:
                up[i] = cl[i] > fu
        line[i] = fl if up[i] else fu
    return pd.Series(line, index=c.index), pd.Series(up, index=c.index).where(~np.isnan(line))


def _mean_dev(s: pd.Series, n: int) -> pd.Series:
    """Rolling mean absolute deviation (for CCI), vectorised."""
    out = np.full(len(s), np.nan)
    if len(s) >= n:
        w = np.lib.stride_tricks.sliding_window_view(s.to_numpy(float), n)
        out[n - 1:] = np.abs(w - w.mean(axis=1, keepdims=True)).mean(axis=1)
    return pd.Series(out, index=s.index)


def extra_fields(bars: pd.DataFrame) -> dict:
    """Indicators for the last bar of one stock (date-sorted, split-adjusted OHLCV)."""
    full = bars.reset_index(drop=True)
    b = full.iloc[-INDICATOR_BARS:].reset_index(drop=True)      # indicators settle well within this
    o, h, l, c = (b[k].astype(float) for k in ("open", "high", "low", "close"))
    v = b["volume"].astype(float)
    n = len(c)
    last = n - 1
    out: dict = {}

    def at(s: pd.Series, i: int = last):
        if i < 0 or i >= len(s):
            return None
        x = s.to_numpy()[i]
        return None if x != x else float(x)

    series: dict[str, pd.Series] = {"close": c}
    for k in MA_LENGTHS:
        series[f"sma{k}"] = sma(c, k)
        series[f"ema{k}"] = ema(c, k)
    st_line, st_up = supertrend(h, l, c)
    series["supertrend"] = st_line
    a14 = atr(h, l, c)
    adx14, pdi, mdi = adx(h, l, c, a=a14)
    series["plus_di"], series["minus_di"] = pdi, mdi
    ll14, hh14 = l.rolling(14, min_periods=14).min(), h.rolling(14, min_periods=14).max()
    raw_k = 100 * (c - ll14) / (hh14 - ll14).replace(0, np.nan)
    k = raw_k.rolling(3, min_periods=3).mean()
    d = k.rolling(3, min_periods=3).mean()
    series["stoch_k"], series["stoch_d"] = k, d
    mid, sd = sma(c, 20), c.rolling(20, min_periods=20).std(ddof=0)
    bu, bl = mid + 2 * sd, mid - 2 * sd
    series["bb_upper"], series["bb_lower"] = bu, bl
    width = (bu - bl) / mid * 100
    tp = (h + l + c) / 3
    md = _mean_dev(tp, 20)
    cci = (tp - sma(tp, 20)) / (0.015 * md.replace(0, np.nan))
    willr = -100 * (hh14 - c) / (hh14 - ll14).replace(0, np.nan)
    flow = tp * v
    pos = flow.where(tp > tp.shift(), 0.0).rolling(14, min_periods=14).sum()
    neg = flow.where(tp < tp.shift(), 0.0).rolling(14, min_periods=14).sum()
    mfi = 100 - 100 / (1 + pos / neg.replace(0, np.nan))
    mfi = mfi.where(neg != 0, 100.0).where(pos.notna())
    obv = (np.sign(c.diff().fillna(0)) * v).cumsum()
    from .indicators import macd as _macd, rsi as _rsi
    series["rsi14"] = _rsi(c)
    m_line, m_sig, _ = _macd(c)
    series["macd"], series["macd_signal"] = m_line, m_sig

    for name in CROSSABLE:
        s = series[name]
        if name != "close" and name not in ("rsi14", "macd", "macd_signal"):
            out[name] = at(s)
        out[f"p_{name}"] = at(s, last - 1)
    out["supertrend_up"] = None if pd.isna(st_up.iloc[last]) else bool(st_up.iloc[last])
    flips = st_up.ne(st_up.shift()) & st_up.notna() & st_up.shift().notna()
    idx = np.flatnonzero(flips.to_numpy())
    out["supertrend_flip_days"] = None if len(idx) == 0 else float(last - idx[-1])
    out["adx14"], out["plus_di"], out["minus_di"] = at(adx14), at(pdi), at(mdi)
    out["atr14"] = at(a14)
    out["atr_pct"] = None if out["atr14"] is None else out["atr14"] / float(c.iloc[last]) * 100
    out["stoch_k"], out["stoch_d"] = at(k), at(d)
    out["cci20"], out["williams_r"], out["mfi14"] = at(cci), at(willr), at(mfi)
    out["bb_pctb"] = None if at(bu) is None or at(bu) == at(bl) else (float(c.iloc[last]) - at(bl)) / (at(bu) - at(bl))
    out["bb_width_pct"] = at(width)
    recent = width.iloc[-120:].dropna()
    out["bb_squeeze"] = None if at(width) is None or len(recent) < 60 else bool(at(width) <= float(recent.min()) * 1.05)
    obv_avg = sma(obv, 20)
    out["obv_rising"] = None if at(obv_avg) is None else bool(obv.iloc[last] > obv_avg.iloc[last])
    before_h, before_l = h.iloc[-21:-1].dropna(), l.iloc[-21:-1].dropna()
    out["donchian_high_20"] = float(before_h.max()) if len(before_h) == 20 else None
    out["donchian_low_20"] = float(before_l.min()) if len(before_l) == 20 else None

    close = float(c.iloc[last])
    fc, fh = full["close"].astype(float), full["high"].astype(float)
    fl = len(fc) - 1

    def ret(k):
        return None if fl < k else float((close / fc.iloc[fl - k] - 1) * 100)
    out["ret_6m"], out["ret_3y"], out["ret_5y"] = ret(126), ret(756), ret(1260)
    dates = pd.to_datetime(full["date"])
    year_start = dates.iloc[fl].replace(month=1, day=1)
    prev = fc[dates < year_start]
    out["ret_ytd"] = None if prev.empty else float((close / prev.iloc[-1] - 1) * 100)
    ath = float(fh.max())
    out["ath"] = ath
    out["from_ath_pct"] = (close / ath - 1) * 100
    out["history_years"] = round(len(fc) / 252, 1)
    out["gap_pct"] = None if last < 1 else float((o.iloc[last] / c.iloc[last - 1] - 1) * 100)
    rng = h - l
    out["inside_bar"] = None if last < 1 else bool(h.iloc[last] <= h.iloc[last - 1] and l.iloc[last] >= l.iloc[last - 1])
    out["nr4"] = None if last < 3 else bool(rng.iloc[last] <= rng.iloc[last - 3:last + 1].min())
    out["nr7"] = None if last < 6 else bool(rng.iloc[last] <= rng.iloc[last - 6:last + 1].min())
    ups = (c.diff() > 0).to_numpy()[::-1]
    streak = 0
    for u in ups:
        if not u:
            break
        streak += 1
    downs = (c.diff() < 0).to_numpy()[::-1]
    dstreak = 0
    for u in downs:
        if not u:
            break
        dstreak += 1
    out["up_streak"] = float(streak)
    out["down_streak"] = float(dstreak)
    return out


def add_relative_strength(df: pd.DataFrame, bench_ret: dict[str, float | None]) -> pd.DataFrame:
    """RS vs the Nifty and an RS rating 0-99 across the stocks in df (IBD-style weights:
    40% last 3 months, 20% each of the three quarters before)."""
    if df.empty:
        return df
    for col, key in (("rs_3m", "ret_3m"), ("rs_6m", "ret_6m"), ("rs_1y", "ret_1y")):
        b = bench_ret.get(key)
        df[col] = None if b is None else pd.to_numeric(df[key], errors="coerce") - b
    r3, r6 = pd.to_numeric(df["ret_3m"], errors="coerce"), pd.to_numeric(df["ret_6m"], errors="coerce")
    r12 = pd.to_numeric(df["ret_1y"], errors="coerce")
    # chained quarter returns: q1 = last 3m, q2..q4 from 6m and 12m
    g3, g6, g12 = 1 + r3 / 100, 1 + r6 / 100, 1 + r12 / 100
    q2 = g6 / g3
    q34 = (g12 / g6) ** 0.5
    score = 0.4 * g3 + 0.2 * q2 + 0.4 * q34
    rank = score.rank(pct=True) * 99
    df["rs_rating"] = rank.round(0).where(score.notna())
    return df
