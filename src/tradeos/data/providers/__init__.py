"""Market data providers behind one interface (BRD: MarketDataProvider).

Free end-of-day first: NSE Bhavcopy is the primary source, Yahoo Finance (yfinance) the
secondary cross-check. Dhan (paid) and Moneycontrol (no official API) are off by default.
"""
from .base import BAR_COLUMNS, MarketDataProvider, ProviderDisabled, ProviderInfo
from .registry import build_providers, provider_status

__all__ = ["BAR_COLUMNS", "MarketDataProvider", "ProviderDisabled", "ProviderInfo",
           "build_providers", "provider_status"]
