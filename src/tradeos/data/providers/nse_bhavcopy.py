"""Primary EOD source: NSE's daily security-wise bhavcopy (sec_bhavdata_full_DDMMYYYY.csv).

Official and free, published on nsearchives.nseindia.com each trading evening. Every file
fetched is kept untouched in the raw store (data/raw/nse/bhavcopy/YYYY/), so re-runs never
download a day twice and any parsed value can be traced back to NSE's own file. Requests are
throttled (default 1.5 s apart). Days NSE has no file for (weekends, holidays) are remembered
with a small marker once they are in the past.
"""
from __future__ import annotations

import logging
from datetime import date, timedelta
from pathlib import Path

import pandas as pd
import requests

from ..nse import NseSession, parse_bhavcopy_full
from ..sessions import Sessions, load as load_sessions, today_ist
from .base import MarketDataProvider, ProviderInfo, empty_bars
from ...files import write_text

log = logging.getLogger(__name__)

DEFAULT_URL = "https://nsearchives.nseindia.com/products/content/sec_bhavdata_full_{ddmmyyyy}.csv"


class NSEBhavcopyProvider(MarketDataProvider):
    name = "NSE"

    def __init__(self, raw_dir: Path, url_template: str = DEFAULT_URL, min_seconds: float = 1.5,
                 session: NseSession | None = None, today: date | None = None,
                 calendar: Sessions | None = None) -> None:
        self.raw_dir = Path(raw_dir) / "nse" / "bhavcopy"
        self.url_template = url_template
        self._session = session
        self._min_seconds = min_seconds
        self._today = today
        self._calendar = calendar or load_sessions()

    def _open(self, day: date) -> bool:
        return self._calendar.is_session(day)

    def info(self) -> ProviderInfo:
        return ProviderInfo("NSE", "NSE Bhavcopy", True, "Free", "primary", True,
                            "Official NSE end-of-day file. Personal use; no redistribution.")

    @property
    def session(self) -> NseSession:
        if self._session is None:
            self._session = NseSession(self._min_seconds)
        return self._session

    # ---- raw store -------------------------------------------------------------
    def raw_path(self, day: date) -> Path:
        return self.raw_dir / f"{day:%Y}" / f"sec_bhavdata_full_{day:%d%m%Y}.csv"

    def _missing_marker(self, day: date) -> Path:
        return self.raw_dir / f"{day:%Y}" / f"{day:%d%m%Y}.missing"

    def fetch_day(self, day: date) -> str | None:
        """Raw CSV text for one day, from the raw store or NSE. None when NSE has no file."""
        path = self.raw_path(day)
        if path.exists():
            return path.read_text()
        if self._missing_marker(day).exists() or not self._open(day):
            return None
        resp = self.session.get(self.url_template.format(ddmmyyyy=day.strftime("%d%m%Y")))
        today = self._today or today_ist()
        if resp.status_code == 404:
            if day < today:
                self._missing_marker(day).parent.mkdir(parents=True, exist_ok=True)
                self._missing_marker(day).touch()
            return None
        resp.raise_for_status()
        text = resp.text
        if "SYMBOL" not in text[:200].upper():
            # NSE sometimes answers with an HTML block page instead of the CSV.
            raise requests.HTTPError(f"NSE returned something that is not a bhavcopy for {day}")
        path.parent.mkdir(parents=True, exist_ok=True)
        write_text(path, text)
        return text

    def daily_bars(self, symbols: list[str] | None, start: date, end: date,
                   progress=None) -> pd.DataFrame:
        frames, failures = [], []
        d = start
        while d <= end:
            if self._open(d):
                try:
                    text = self.fetch_day(d)
                    if text is not None:
                        frames.append(parse_bhavcopy_full(text))
                except (requests.RequestException, ValueError, KeyError) as exc:
                    log.warning("NSE bhavcopy %s failed: %s", d, exc)
                    failures.append((d, str(exc)))
                if progress:
                    progress(d, len(frames), failures)
            d += timedelta(days=1)
        self.failures = failures
        if not frames:
            return empty_bars()
        out = pd.concat(frames, ignore_index=True)
        if symbols is not None:
            out = out[out["symbol"].isin({s.upper() for s in symbols})]
        return out.reset_index(drop=True)
