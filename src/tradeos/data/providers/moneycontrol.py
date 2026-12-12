"""Moneycontrol: disabled stub.

Moneycontrol publishes no official API and sells no authorized data access for this use.
Scraping it would break the BRD's own rule against unauthorized scraping, so this provider
always refuses, even if ENABLE_MONEYCONTROL is set.
"""
from __future__ import annotations

from datetime import date

import pandas as pd

from .base import MarketDataProvider, ProviderDisabled, ProviderInfo


class MoneycontrolProvider(MarketDataProvider):
    name = "MONEYCONTROL"

    def __init__(self, requested: bool = False) -> None:
        self.requested = requested

    def info(self) -> ProviderInfo:
        note = "No official API exists, so this stays off."
        if self.requested:
            note += " ENABLE_MONEYCONTROL is set but is ignored."
        return ProviderInfo("MONEYCONTROL", "Moneycontrol", False, "n/a", "disabled", False, note)

    def daily_bars(self, symbols: list[str] | None, start: date, end: date, progress=None) -> pd.DataFrame:
        raise ProviderDisabled("Moneycontrol has no official API; Trade OS does not scrape it.")
