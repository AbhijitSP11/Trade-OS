"""Dhan Data API client: read-only historical candles and the scrip master.

Verified against official sources on 2026-12-12:
  * Base URL https://api.dhan.co/v2, headers `access-token` and `client-id`
    (docs.dhanhq.co and the official DhanHQ-py SDK, dhan_http.py).
  * POST /charts/historical  body: securityId, exchangeSegment, instrument,
    expiryCode, oi, fromDate, toDate (toDate is NON-inclusive). Response holds
    parallel arrays open/high/low/close/volume/timestamp (epoch seconds).
  * Data API rate limit: 5 req/s, 100,000 req/day.
  * Scrip master CSV: https://images.dhan.co/api-data/api-scrip-master.csv
    (DhanHQ-py _security.py), columns such as SEM_EXM_EXCH_ID,
    SEM_SMST_SECURITY_ID, SEM_INSTRUMENT_NAME, SEM_TRADING_SYMBOL.
Daily candles are split/bonus adjusted by Dhan. Dividend adjustment is not
documented, so the backtester credits dividends as cash from NSE corporate
actions instead of trusting price adjustment.

This module never calls any order endpoint.
"""
from __future__ import annotations

import io
import logging
import time
from datetime import date, timedelta

import pandas as pd
import requests

from .ratelimit import RateLimiter

log = logging.getLogger(__name__)

IST = "Asia/Kolkata"


class DhanError(RuntimeError):
    pass


class DhanClient:
    def __init__(
        self,
        client_id: str,
        access_token: str,
        limiter: RateLimiter,
        base_url: str = "https://api.dhan.co/v2",
        session: requests.Session | None = None,
        timeout: float = 30.0,
        max_retries: int = 4,
    ) -> None:
        if not client_id or not access_token:
            raise DhanError("DHAN_CLIENT_ID and DHAN_ACCESS_TOKEN must be set (see .env.example)")
        self.base_url = base_url.rstrip("/")
        self.limiter = limiter
        self.timeout = timeout
        self.max_retries = max_retries
        self.session = session or requests.Session()
        self.session.headers.update(
            {
                "Content-Type": "application/json",
                "Accept": "application/json",
                "access-token": access_token,
                "client-id": client_id,
            }
        )

    def _post(self, path: str, body: dict) -> dict:
        url = f"{self.base_url}{path}"
        for attempt in range(self.max_retries + 1):
            self.limiter.acquire()
            resp = self.session.post(url, json=body, timeout=self.timeout)
            if resp.status_code == 429 or resp.status_code >= 500:
                wait = min(30, 2 ** attempt)
                log.warning("Dhan %s returned %s, retrying in %ss", path, resp.status_code, wait)
                time.sleep(wait)
                continue
            if resp.status_code != 200:
                raise DhanError(f"Dhan {path} failed: HTTP {resp.status_code}: {resp.text[:500]}")
            return resp.json()
        raise DhanError(f"Dhan {path} kept failing after {self.max_retries} retries")

    def daily_candles(
        self,
        security_id: str,
        start: date,
        end: date,
        exchange_segment: str = "NSE_EQ",
        instrument: str = "EQUITY",
        chunk_days: int = 365,
    ) -> pd.DataFrame:
        """Daily OHLCV from start to end, both inclusive, fetched in chunks."""
        frames = []
        cur = start
        while cur <= end:
            chunk_end = min(end, cur + timedelta(days=chunk_days - 1))
            body = {
                "securityId": str(security_id),
                "exchangeSegment": exchange_segment,
                "instrument": instrument,
                "expiryCode": 0,
                "oi": False,
                "fromDate": cur.isoformat(),
                # toDate is non-inclusive, so ask for the day after.
                "toDate": (chunk_end + timedelta(days=1)).isoformat(),
            }
            frames.append(parse_candles(self._post("/charts/historical", body)))
            cur = chunk_end + timedelta(days=1)
        frames = [f for f in frames if not f.empty]
        if not frames:
            return pd.DataFrame(columns=["date", "open", "high", "low", "close", "volume"])
        df = pd.concat(frames).drop_duplicates("date", keep="last")
        return df.sort_values("date").reset_index(drop=True)


def parse_candles(payload: dict) -> pd.DataFrame:
    """Turn Dhan's parallel-array response into a tidy frame."""
    if not payload or not payload.get("timestamp"):
        return pd.DataFrame(columns=["date", "open", "high", "low", "close", "volume"])
    ts = pd.to_datetime(payload["timestamp"], unit="s", utc=True).tz_convert(IST)
    df = pd.DataFrame(
        {
            "date": ts.tz_localize(None).normalize(),
            "open": payload["open"],
            "high": payload["high"],
            "low": payload["low"],
            "close": payload["close"],
            "volume": payload["volume"],
        }
    )
    return df


# ---- scrip master ------------------------------------------------------------

_COLS = {
    "exchange": ["SEM_EXM_EXCH_ID", "EXCH_ID"],
    "security_id": ["SEM_SMST_SECURITY_ID", "SECURITY_ID"],
    "instrument": ["SEM_INSTRUMENT_NAME", "INSTRUMENT"],
    "symbol": ["SEM_TRADING_SYMBOL", "UNDERLYING_SYMBOL", "SYMBOL_NAME"],
    "series": ["SEM_SERIES", "SERIES"],
    "segment": ["SEM_SEGMENT", "SEGMENT"],
}


def _pick(df: pd.DataFrame, key: str) -> str | None:
    for c in _COLS[key]:
        if c in df.columns:
            return c
    return None


def download_scrip_master(url: str, session: requests.Session | None = None) -> pd.DataFrame:
    s = session or requests.Session()
    resp = s.get(url, timeout=120)
    resp.raise_for_status()
    return pd.read_csv(io.StringIO(resp.text), low_memory=False)


def nse_equity_ids(master: pd.DataFrame) -> pd.DataFrame:
    """Map NSE cash-equity trading symbols to Dhan security IDs (series EQ/BE where present)."""
    cols = {k: _pick(master, k) for k in _COLS}
    for need in ("exchange", "security_id", "instrument", "symbol"):
        if cols[need] is None:
            raise DhanError(f"scrip master is missing a {need} column; got {list(master.columns)[:15]}")
    m = master
    mask = (m[cols["exchange"]].astype(str).str.upper() == "NSE") & (
        m[cols["instrument"]].astype(str).str.upper() == "EQUITY"
    )
    out = m.loc[mask, [cols["symbol"], cols["security_id"]] + ([cols["series"]] if cols["series"] else [])]
    out.columns = ["symbol", "security_id"] + (["series"] if cols["series"] else [])
    if "series" in out.columns:
        out["rank"] = out["series"].astype(str).str.upper().map({"EQ": 0, "BE": 1}).fillna(9)
        out = out.sort_values("rank").drop(columns="rank")
    out["symbol"] = out["symbol"].astype(str).str.strip().str.upper()
    out["security_id"] = out["security_id"].astype(str).str.replace(r"\.0$", "", regex=True)
    return out.drop_duplicates("symbol").reset_index(drop=True)
