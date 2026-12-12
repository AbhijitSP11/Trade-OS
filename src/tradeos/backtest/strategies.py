"""Entry strategies to compare. Every strategy shares the same engine, costs, sizing and exits
(target, stop, time exit from settings), so only the entry rule differs between them.

A strategy turns daily bars into, per stock and day, `signal` (a candidate at that day's close)
and `score` (rank among candidates when there are more than free slots). Everything uses data
up to that day's close only; the engine fills at the next session's open.

Strategies:
- breakout: your swing rules (55-day closing high, trend, volume surge). See strategy.py.
- ts_momentum: time-series momentum. The stock's own return over the lookback, skipping the
  most recent month, is above a threshold and the stock is above its 200-day average.
- xs_momentum: cross-sectional momentum. The stock's lookback return (skipping the last month)
  is in the top fraction of that day's index members.
- low_vol: low volatility. The stock's daily-return volatility is in the lowest fraction of that
  day's index members, and it is above its 200-day average.
Research ideas, not recommendations.
"""
from __future__ import annotations

from dataclasses import dataclass, field, replace

import numpy as np
import pandas as pd

from .strategy import ScreenConfig, compute_signals


@dataclass(frozen=True)
class StrategySpec:
    id: str
    label: str
    description: str
    defaults: dict
    grid: list[dict] = field(default_factory=list)   # variants tried in walk-forward (defaults included)


STRATEGIES = [
    StrategySpec("breakout", "Swing breakout (your rules)",
                 "Close above the prior N-day closing high, above the 50-day, rising 200-day, volume surge.",
                 {"breakout_lookback": 55, "volume_surge": 1.5},
                 [{"breakout_lookback": b, "volume_surge": v} for b in (20, 55) for v in (1.5, 2.0)]),
    StrategySpec("ts_momentum", "Time-series momentum",
                 "Own return over the lookback (skipping the last month) above a threshold, above the 200-day.",
                 {"lookback": 252, "min_return": 0.0},
                 [{"lookback": lb, "min_return": m} for lb in (126, 252) for m in (0.0, 0.20)]),
    StrategySpec("xs_momentum", "Cross-sectional momentum",
                 "Lookback return (skipping the last month) in the top fraction of the day's index members.",
                 {"lookback": 252, "top_fraction": 0.10},
                 [{"lookback": lb, "top_fraction": f} for lb in (126, 252) for f in (0.10, 0.20)]),
    StrategySpec("low_vol", "Low volatility",
                 "Daily-return volatility in the lowest fraction of the day's index members, above the 200-day.",
                 {"window": 60, "bottom_fraction": 0.20},
                 [{"window": w, "bottom_fraction": f} for w in (60, 120) for f in (0.10, 0.20)]),
]
BY_ID = {s.id: s for s in STRATEGIES}
SKIP_DAYS = 21   # momentum skips the most recent month (short-term reversal)


def spec(strategy_id: str) -> StrategySpec:
    if strategy_id not in BY_ID:
        raise ValueError(f"unknown strategy {strategy_id!r}; choose from {', '.join(BY_ID)}")
    return BY_ID[strategy_id]


def params_label(params: dict) -> str:
    return ", ".join(f"{k}={v}" for k, v in params.items())


def _wide(prices: dict[str, pd.DataFrame], col: str) -> pd.DataFrame:
    return pd.DataFrame({s: df.set_index("date")[col] for s, df in prices.items() if df is not None and not df.empty}).sort_index()


def _eligible(close: pd.DataFrame, volume: pd.DataFrame, base: ScreenConfig) -> pd.DataFrame:
    """Liquidity and price floor shared by every strategy."""
    tv = (close * volume / 1e7).rolling(base.liquidity_lookback_days, min_periods=base.liquidity_lookback_days).mean()
    return (tv >= base.min_avg_traded_value_cr) & (close >= base.min_price)


def _membership(index: pd.DatetimeIndex, columns, universe) -> pd.DataFrame:
    """True where the stock was an index member that day (point in time when the universe is)."""
    if universe is None:
        return pd.DataFrame(True, index=index, columns=columns)
    cols = list(columns)
    rows, cache = [], {}
    for day in index:
        m = universe.members(day)
        key = id(m)
        if key not in cache:
            cache[key] = np.array([c in m for c in cols])
        rows.append(cache[key])
    return pd.DataFrame(np.vstack(rows) if rows else np.zeros((0, len(cols)), bool), index=index, columns=cols)


def _split(sig: pd.DataFrame, score: pd.DataFrame) -> dict[str, pd.DataFrame]:
    sig = sig.fillna(False).astype(bool)
    score = score.reindex_like(sig).fillna(0.0)
    return {s: pd.DataFrame({"signal": sig[s], "score": score[s]}) for s in sig.columns}


def compute_strategy_signals(strategy_id: str, params: dict, prices: dict[str, pd.DataFrame],
                             base: ScreenConfig, universe=None) -> dict[str, pd.DataFrame]:
    """Per-symbol frames indexed by date with `signal` and `score`."""
    spec(strategy_id)
    p = {**BY_ID[strategy_id].defaults, **(params or {})}
    if strategy_id == "breakout":
        cfg = replace(base, breakout_lookback=int(p["breakout_lookback"]), volume_surge=float(p["volume_surge"]))
        return {s: compute_signals(df, cfg) for s, df in prices.items() if df is not None and not df.empty}

    close, volume = _wide(prices, "close"), _wide(prices, "volume")
    ok = _eligible(close, volume, base)
    sma200 = close.rolling(200, min_periods=200).mean()
    above = close > sma200
    if strategy_id in ("ts_momentum", "xs_momentum"):
        lb = int(p["lookback"])
        mom = close.shift(SKIP_DAYS) / close.shift(lb) - 1
        if strategy_id == "ts_momentum":
            vol = close.pct_change().rolling(63, min_periods=63).std() * np.sqrt(248)
            sig = ok & above & (mom > float(p["min_return"]))
            return _split(sig, mom / vol.replace(0, np.nan))
        member = _membership(close.index, close.columns, universe)
        pool = mom.where(ok & member)
        rank = pool.rank(axis=1, pct=True)
        sig = rank >= 1 - float(p["top_fraction"])
        return _split(sig, mom)
    if strategy_id == "low_vol":
        w = int(p["window"])
        vol = close.pct_change().rolling(w, min_periods=w).std()
        member = _membership(close.index, close.columns, universe)
        pool = vol.where(ok & member)
        rank = pool.rank(axis=1, pct=True, ascending=True)
        sig = (rank <= float(p["bottom_fraction"])) & above
        return _split(sig, -vol)
    raise AssertionError(strategy_id)
