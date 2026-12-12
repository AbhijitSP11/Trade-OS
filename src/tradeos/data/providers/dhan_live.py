"""Optional paid source: Dhan Data API (about Rs 589/month with GST). Off unless ENABLE_DHAN=true.

Daily candles reuse the existing Dhan client. The live market feed (WebSocket) is not built:
it is the next step only if you approve the paid plan, and REALTIME_DATA_ENABLED stays false
until then. Trade OS never places orders through Dhan.
"""
from __future__ import annotations

from datetime import date
from pathlib import Path

import pandas as pd

from ..dhan import DhanClient
from ..ratelimit import RateLimiter
from .base import MarketDataProvider, ProviderDisabled, ProviderInfo, empty_bars


class DhanLiveProvider(MarketDataProvider):
    name = "DHAN"

    def __init__(self, enabled: bool, client_id: str | None, token: str | None, cfg: dict,
                 cache_dir: Path, security_ids: dict[str, str] | None = None) -> None:
        self._enabled = enabled
        self._has_creds = bool(client_id and token)
        self._client_id, self._token, self._cfg = client_id or "", token or "", cfg
        self._cache_dir = Path(cache_dir)
        self.security_ids = security_ids or {}

    def info(self) -> ProviderInfo:
        if not self._enabled:
            note = "Off (ENABLE_DHAN=false). Paid plan; needed for intraday and live data."
        elif not self._has_creds:
            note = "ENABLE_DHAN is on but DHAN_CLIENT_ID / DHAN_ACCESS_TOKEN are missing from .env."
        else:
            note = "Daily candles available. Live feed not built yet."
        return ProviderInfo("DHAN", "Dhan Data API", True, "About Rs 589/month", "optional",
                            self._enabled and self._has_creds, note)

    def daily_bars(self, symbols: list[str] | None, start: date, end: date, progress=None) -> pd.DataFrame:
        self.require_enabled()
        if not symbols:
            raise ValueError("Dhan needs an explicit symbol list.")
        limiter = RateLimiter(self._cfg.get("max_requests_per_second", 4), self._cfg.get("max_requests_per_day", 90000),
                              state_file=self._cache_dir / "dhan_ratelimit.json")
        client = DhanClient(self._client_id, self._token, limiter, self._cfg.get("base_url", "https://api.dhan.co/v2"))
        frames = []
        try:
            for s in symbols:
                sid = self.security_ids.get(s)
                if sid is None:
                    continue
                df = client.daily_candles(sid, start, end)
                if not df.empty:
                    df = df.assign(symbol=s, source="DHAN")
                    frames.append(df)
        finally:
            limiter.flush()
        return pd.concat(frames, ignore_index=True) if frames else empty_bars()

    def live_quotes(self, symbols: list[str]):
        raise ProviderDisabled("The Dhan live feed is not built. It needs your approval of the paid plan first.")
