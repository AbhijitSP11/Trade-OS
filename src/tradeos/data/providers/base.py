"""The provider interface every data source implements."""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import date

import pandas as pd

# Every provider returns daily bars in this shape. Prices are ACTUAL traded prices
# (not adjusted for splits or dividends) unless a column name says otherwise.
BAR_COLUMNS = ["date", "symbol", "open", "high", "low", "close", "volume", "source"]


class ProviderDisabled(RuntimeError):
    """The provider is switched off in settings, or cannot be used legitimately."""


@dataclass(frozen=True)
class ProviderInfo:
    name: str               # NSE, YAHOO, DHAN, MONEYCONTROL
    label: str
    official: bool          # an official, documented source from the publisher
    cost: str
    role: str               # primary, secondary, optional, disabled
    enabled: bool
    note: str


class MarketDataProvider(ABC):
    name: str = ""

    @abstractmethod
    def info(self) -> ProviderInfo: ...

    @property
    def enabled(self) -> bool:
        return self.info().enabled

    def require_enabled(self) -> None:
        i = self.info()
        if not i.enabled:
            raise ProviderDisabled(f"{i.label} is off: {i.note}")

    @abstractmethod
    def daily_bars(self, symbols: list[str] | None, start: date, end: date) -> pd.DataFrame:
        """Daily bars for symbols (None = every symbol the source has) from start to end, inclusive."""


def empty_bars(extra: list[str] | None = None) -> pd.DataFrame:
    return pd.DataFrame(columns=BAR_COLUMNS + (extra or []))
