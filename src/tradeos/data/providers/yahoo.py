"""Secondary EOD source: Yahoo Finance through the yfinance library.

yfinance is NOT an official Yahoo API. Its README says it is not affiliated with or endorsed
by Yahoo, is meant for research and education, and that Yahoo's data is for personal use.
Trade OS therefore uses it only to cross-check NSE rows and to backfill history for that
cross-check. A row seen only on Yahoo is never VERIFIED and never feeds a signal.

Yahoo's `Close` (with auto_adjust=False) is adjusted for splits and bonuses but not for
dividends; `Adj Close` is adjusted for both. The split events come back in `Stock Splits`,
so validation can undo the split adjustment and compare against NSE's actual close.
"""
from __future__ import annotations

import logging
import time
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Callable

import pandas as pd

from ...files import atomic_write
from .base import MarketDataProvider, ProviderDisabled, ProviderInfo, empty_bars

log = logging.getLogger(__name__)

YAHOO_COLUMNS = ["date", "symbol", "open", "high", "low", "close", "adj_close", "volume",
                 "dividend", "split", "source"]

Downloader = Callable[[list[str], date, date], pd.DataFrame]


def _yf_download(tickers: list[str], start: date, end: date) -> pd.DataFrame:
    try:
        import yfinance as yf
    except ImportError as exc:  # optional dependency
        raise ProviderDisabled('Yahoo needs the yfinance package: pip install -e ".[yahoo]"') from exc
    # yfinance's end date is exclusive.
    return yf.download(tickers=tickers, start=start.isoformat(), end=(end + timedelta(days=1)).isoformat(),
                       auto_adjust=False, actions=True, group_by="ticker", progress=False, threads=False)


def reshape_download(raw: pd.DataFrame, tickers: list[str], suffix: str) -> pd.DataFrame:
    """yfinance's wide frame (ticker -> OHLCV columns) to long Trade OS rows."""
    if raw is None or raw.empty:
        return pd.DataFrame(columns=YAHOO_COLUMNS)
    frames = []
    multi = isinstance(raw.columns, pd.MultiIndex)
    for t in tickers:
        if multi:
            if t not in raw.columns.get_level_values(0):
                continue
            sub = raw[t]
        else:
            sub = raw
        sub = sub.dropna(how="all")
        if sub.empty or "Close" not in sub:
            continue
        f = pd.DataFrame({
            "date": pd.to_datetime(sub.index).tz_localize(None).normalize(),
            "symbol": t[: -len(suffix)] if suffix and t.endswith(suffix) else t,
            "open": sub.get("Open"), "high": sub.get("High"), "low": sub.get("Low"),
            "close": sub.get("Close"), "adj_close": sub.get("Adj Close", sub.get("Close")),
            "volume": sub.get("Volume"),
            "dividend": sub.get("Dividends", 0.0), "split": sub.get("Stock Splits", 0.0),
        }).reset_index(drop=True)
        frames.append(f.dropna(subset=["close"]))
    if not frames:
        return pd.DataFrame(columns=YAHOO_COLUMNS)
    out = pd.concat(frames, ignore_index=True)
    out[["dividend", "split"]] = out[["dividend", "split"]].fillna(0.0)
    out["source"] = "YAHOO"
    return out[YAHOO_COLUMNS]


class YahooFinanceProvider(MarketDataProvider):
    name = "YAHOO"

    def __init__(self, raw_dir: Path, enabled: bool = True, batch_size: int = 50,
                 seconds_between_batches: float = 2.0, symbol_suffix: str = ".NS",
                 downloader: Downloader | None = None) -> None:
        self.raw_dir = Path(raw_dir) / "yahoo"
        self._enabled = enabled
        self.batch_size = max(1, int(batch_size))
        self.pause = float(seconds_between_batches)
        self.suffix = symbol_suffix
        self.downloader = downloader or _yf_download

    def info(self) -> ProviderInfo:
        return ProviderInfo("YAHOO", "Yahoo Finance (yfinance)", False, "Free", "secondary", self._enabled,
                            "Unofficial; personal research only. Used to cross-check NSE, never as a sole source."
                            if self._enabled else "Switched off (SECONDARY_EOD_PROVIDER is not YAHOO).")

    def daily_bars(self, symbols: list[str] | None, start: date, end: date, progress=None) -> pd.DataFrame:
        self.require_enabled()
        if not symbols:
            raise ValueError("Yahoo needs an explicit symbol list (it has no whole-market file).")
        frames, self.failures = [], []
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        batches = [symbols[i:i + self.batch_size] for i in range(0, len(symbols), self.batch_size)]
        for n, batch in enumerate(batches, 1):
            tickers = [f"{s}{self.suffix}" for s in batch]
            try:
                raw = self.downloader(tickers, start, end)
            except ProviderDisabled:
                raise
            except Exception as exc:  # yfinance raises many kinds of errors
                log.warning("Yahoo batch %s failed: %s", n, exc)
                self.failures.append((batch, str(exc)))
                continue
            if raw is not None and not raw.empty:
                self.raw_dir.mkdir(parents=True, exist_ok=True)
                keep = raw.copy()
                if isinstance(keep.columns, pd.MultiIndex):
                    keep.columns = ["|".join(map(str, c)) for c in keep.columns]
                atomic_write(self.raw_dir / f"{stamp}-batch{n:03d}.parquet", lambda tmp: keep.to_parquet(tmp))
            got = reshape_download(raw, tickers, self.suffix)
            missing = set(batch) - set(got["symbol"])
            if missing:
                self.failures.append((sorted(missing), "no data from Yahoo"))
            frames.append(got)
            if progress:
                progress(n, len(batches))
            if n < len(batches) and self.pause:
                time.sleep(self.pause)
        if not frames:
            return empty_bars(["adj_close", "dividend", "split"])
        return pd.concat(frames, ignore_index=True)
