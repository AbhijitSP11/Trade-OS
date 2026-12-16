"""Upstox daily candles as an EOD source. The fetching itself is in data/upstox_eod.py, because it
works per stock (keeping each stock's history consistently adjusted) rather than per day."""
from __future__ import annotations

from datetime import date

import pandas as pd

from .. import upstox
from .base import MarketDataProvider, ProviderInfo


class UpstoxCandlesProvider(MarketDataProvider):
    name = "UPSTOX"

    def __init__(self, selected: bool) -> None:
        self.selected = selected

    def info(self) -> ProviderInfo:
        has = upstox.token() is not None
        note = ("Official broker API, free with the Analytics token. Split/bonus adjusted; private use only, "
                "no redistribution (Upstox API usage policy)." if has else
                f"Needs {upstox.TOKEN_ENV} in .env (Upstox Developer Apps > Analytics token).")
        role = "primary" if self.selected else "optional"
        return ProviderInfo("UPSTOX", "Upstox daily candles", True, "Free", role, has, note)

    def daily_bars(self, symbols: list[str] | None, start: date, end: date) -> pd.DataFrame:
        raise NotImplementedError("use tradeos.data.upstox_eod.fetch_eod (per-stock, keeps adjustments consistent)")
