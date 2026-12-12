"""Price-and-volume swing screen (v1: no fundamentals).

A stock is a candidate on day T (using only data up to T's close) when:
  1. close > highest close of the previous `breakout_lookback` days  (breakout)
  2. close > SMA(trend_ma)                                           (short trend up)
  3. SMA(long_trend_ma) today > SMA(long_trend_ma) 20 days ago         (long trend rising)
  4. volume >= volume_surge x average volume of the previous `volume_ma` days
  5. close >= min_price
  6. average daily traded value over `liquidity_lookback_days` >= min_avg_traded_value_cr
Candidates are ranked by volume surge. Entry happens at T+1 open in the engine.
This is a starting point for research, not a recommendation.
"""
from __future__ import annotations

from dataclasses import dataclass

import pandas as pd


@dataclass(frozen=True)
class ScreenConfig:
    breakout_lookback: int = 55
    trend_ma: int = 50
    long_trend_ma: int = 200
    volume_ma: int = 20
    volume_surge: float = 1.5
    min_price: float = 50.0
    min_avg_traded_value_cr: float = 10.0
    liquidity_lookback_days: int = 20

    @classmethod
    def from_settings(cls, screen: dict, universe: dict) -> "ScreenConfig":
        return cls(
            breakout_lookback=int(screen["breakout_lookback"]),
            trend_ma=int(screen["trend_ma"]),
            long_trend_ma=int(screen["long_trend_ma"]),
            volume_ma=int(screen["volume_ma"]),
            volume_surge=float(screen["volume_surge"]),
            min_price=float(screen["min_price"]),
            min_avg_traded_value_cr=float(universe["min_avg_traded_value_cr"]),
            liquidity_lookback_days=int(universe["liquidity_lookback_days"]),
        )


def compute_signals(df: pd.DataFrame, cfg: ScreenConfig) -> pd.DataFrame:
    """Return frame indexed by date with columns: signal (bool), score (float)."""
    d = df.set_index("date").sort_index()
    c, v = d["close"], d["volume"]
    prior_high = c.shift(1).rolling(cfg.breakout_lookback, min_periods=cfg.breakout_lookback).max()
    sma = c.rolling(cfg.trend_ma, min_periods=cfg.trend_ma).mean()
    lsma = c.rolling(cfg.long_trend_ma, min_periods=cfg.long_trend_ma).mean()
    vavg = v.shift(1).rolling(cfg.volume_ma, min_periods=cfg.volume_ma).mean()
    traded_value_cr = (c * v / 1e7).rolling(cfg.liquidity_lookback_days, min_periods=cfg.liquidity_lookback_days).mean()
    surge = v / vavg
    sig = (
        (c > prior_high)
        & (c > sma)
        & (lsma > lsma.shift(20))
        & (surge >= cfg.volume_surge)
        & (c >= cfg.min_price)
        & (traded_value_cr >= cfg.min_avg_traded_value_cr)
    )
    return pd.DataFrame({"signal": sig.fillna(False), "score": surge.fillna(0.0)})
