"""Upstox Fundamentals API client: read-only company statements, shareholding and ratios.

Checked against the official docs (upstox.com/developer/api-documentation, fundamentals pages) on
2026-12-16 and against a live probe on the owner's PC the same day:
  * Base URL https://api.upstox.com/v2/fundamentals/{isin}/<endpoint>, header
    `Authorization: Bearer <token>`. The Analytics token (Developer Apps > Analytics) lasts a year
    and is read from UPSTOX_ACCESS_TOKEN in .env. It is never printed, logged or stored.
  * Requests need a browser-like User-Agent, or Cloudflare answers with error 1010.
  * income-statement (time_period yearly|quarterly, type consolidated|standalone, fs=true adds the
    annual full statement), balance-sheet, cash-flow, share-holdings, key-ratios,
    corporate-actions, profile. Amounts in Rs crore, shareholding in % of shares, periods "Mar 2026".
  * Only about 4 years and 4 quarters come back, so longer history builds up from the dated
    snapshots this module keeps (data/raw/upstox/SYMBOL/DATE/*.json, private, never committed).
  * The Upstox API usage policy allows private storage for backtesting and paper trading.

Throttled to 1 request a second by default (Upstox limits: 50/s, 500/min, 2000 per 30 min).
"""
from __future__ import annotations

import json
import logging
import os
import time
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path

import requests

from .ratelimit import MinInterval
from .sessions import today_ist
from ..files import write_text

log = logging.getLogger(__name__)

API_ROOT = "https://api.upstox.com"
BASE_URL = f"{API_ROOT}/v2/fundamentals"
TOKEN_ENV = "UPSTOX_ACCESS_TOKEN"
USER_AGENT = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
              "Chrome/131.0.0.0 Safari/537.36")

# name -> (path, query, statement endpoint that takes type=consolidated|standalone)
ENDPOINTS: dict[str, tuple[str, dict[str, str], bool]] = {
    "income_yearly": ("income-statement", {"time_period": "yearly", "fs": "true"}, True),
    "income_quarterly": ("income-statement", {"time_period": "quarterly"}, True),
    "balance_sheet": ("balance-sheet", {"fs": "true"}, True),
    "cash_flow": ("cash-flow", {"fs": "true"}, True),
    "share_holdings": ("share-holdings", {}, False),
    "key_ratios": ("key-ratios", {}, False),
    "corporate_actions": ("corporate-actions", {}, False),
    "profile": ("profile", {}, False),
}


class UpstoxError(RuntimeError):
    pass


class UpstoxAuthError(UpstoxError):
    """Token missing, expired or refused: stop the whole run, every call would fail the same way."""


def token() -> str | None:
    return (os.environ.get(TOKEN_ENV) or "").strip() or None


class UpstoxClient:
    def __init__(self, access_token: str, limiter: MinInterval | None = None,
                 session: requests.Session | None = None, base_url: str = BASE_URL,
                 timeout: float = 30.0, max_retries: int = 3, sleep=time.sleep) -> None:
        if not access_token:
            raise UpstoxAuthError(f"No Upstox token: set {TOKEN_ENV} in .env")
        self.base_url = base_url.rstrip("/")
        self.limiter = limiter or MinInterval(1.0)
        self.session = session or requests.Session()
        self.session.headers.update({"Accept": "application/json", "User-Agent": USER_AGENT,
                                     "Authorization": f"Bearer {access_token}"})
        self.timeout = timeout
        self.max_retries = max_retries
        self._sleep = sleep

    def get(self, isin: str, path: str, params: dict[str, str] | None = None) -> tuple[int, object]:
        """One fundamentals GET for a company."""
        return self.request(f"{self.base_url}/{isin}/{path}", params, label=f"{path} for {isin}")

    def request(self, url: str, params: dict[str, str] | None = None, label: str = "") -> tuple[int, object]:
        """One GET to any Upstox URL. Returns (status, parsed JSON or text). Retries 429 and 5xx."""
        label = label or url.rsplit("/", 1)[-1]
        for attempt in range(self.max_retries + 1):
            self.limiter.wait()
            try:
                resp = self.session.get(url, params=params or None, timeout=self.timeout)
            except requests.RequestException as e:
                if attempt == self.max_retries:
                    raise UpstoxError(f"{label}: network error {type(e).__name__}") from None
                self._sleep(2 ** attempt)
                continue
            body = _body(resp)
            if resp.status_code in (401, 403) and "1010" not in str(body)[:500]:
                raise UpstoxAuthError(f"Upstox refused the token (HTTP {resp.status_code}). Generate a new "
                                      f"Analytics token and put it in .env as {TOKEN_ENV}.")
            if resp.status_code == 403:
                raise UpstoxError("Cloudflare blocked the request (error 1010): the User-Agent header was rejected.")
            if (resp.status_code == 429 or resp.status_code >= 500) and attempt < self.max_retries:
                self._sleep(2 ** (attempt + 1))
                continue
            return resp.status_code, body
        raise UpstoxError(f"{label}: gave up after {self.max_retries} retries")


def _body(resp) -> object:
    try:
        return resp.json()
    except ValueError:
        return (resp.text or "")[:500]


def has_data(body: object) -> bool:
    """Did a statement call return any rows? (Some companies only file standalone numbers.)"""
    if not isinstance(body, dict):
        return False
    data = body.get("data")
    if isinstance(data, dict):
        return any(isinstance(v, list) and v for k, v in data.items() if k != "full_statement")
    return bool(data)


@dataclass
class Snapshot:
    """Every endpoint for one stock on one day, as saved under data/raw/upstox/SYMBOL/DATE/."""
    symbol: str
    isin: str
    fetched_on: str
    folder: Path
    ok: list[str] = field(default_factory=list)
    errors: dict[str, str] = field(default_factory=dict)


def fetch_snapshot(client: UpstoxClient, symbol: str, isin: str, raw_root: Path,
                   basis: str = "consolidated", endpoints: list[str] | None = None,
                   today: date | None = None) -> Snapshot:
    """Call each endpoint for one stock and save the raw JSON. Statement endpoints fall back to
    standalone numbers when the consolidated call comes back empty."""
    day = (today or today_ist()).isoformat()
    folder = raw_root / _safe(symbol) / day
    folder.mkdir(parents=True, exist_ok=True)
    snap = Snapshot(symbol, isin, day, folder)
    for name in endpoints or list(ENDPOINTS):
        path, query, statement = ENDPOINTS[name]
        tries = [basis, "standalone" if basis == "consolidated" else "consolidated"] if statement else [None]
        status, body, used = 0, None, None
        for b in tries:
            params = {**query, **({"type": b} if b else {})}
            status, body = client.get(isin, path, params)
            used = b
            if status != 200 or has_data(body):
                break
        record = {"symbol": symbol, "isin": isin, "endpoint": name, "path": path, "basis": used,
                  "fetched_at": f"{day}T{datetime.now():%H:%M:%S}", "status": status, "body": body}
        write_text((folder / f"{name}.json"), json.dumps(record, ensure_ascii=False), encoding="utf-8")
        if status == 200:
            snap.ok.append(name)
        else:
            snap.errors[name] = f"HTTP {status}: {str(body)[:160]}"
    return snap


def _safe(symbol: str) -> str:
    return symbol.replace("/", "_").replace("&", "AND")


# ---- daily candles ------------------------------------------------------------------------------
# GET /v3/historical-candle/{instrument_key}/days/1/{to_date}/{from_date}; daily data from Jan 2000,
# at most a decade per request. Candles: [timestamp, open, high, low, close, volume, oi].
# Upstox re-adjusts past candles for splits and bonuses (Upstox staff, community.upstox.com),
# so stored history is re-fetched whole when a later fetch no longer matches it.
CANDLE_CHUNK_DAYS = 3650


def instrument_key(isin: str) -> str:
    return f"NSE_EQ|{isin}"


def daily_candles(client: UpstoxClient, isin: str, start: date, end: date) -> tuple[list[list], str | None]:
    """Raw daily candles from start to end (inclusive), oldest first, and an error if one failed."""
    out: list[list] = []
    hi = end
    while hi >= start:
        lo = max(start, hi - timedelta(days=CANDLE_CHUNK_DAYS - 1))
        url = f"{API_ROOT}/v3/historical-candle/NSE_EQ%7C{isin}/days/1/{hi:%Y-%m-%d}/{lo:%Y-%m-%d}"
        status, body = client.request(url, label=f"candles for {isin}")
        if status != 200:
            return out, f"HTTP {status}: {str(body)[:160]}"
        data = body.get("data") if isinstance(body, dict) else None
        candles = (data or {}).get("candles") or []
        out += [c for c in candles if isinstance(c, list) and len(c) >= 6]
        if not candles and lo > start:  # nothing older exists (listing date)
            break
        hi = lo - timedelta(days=1)
    out.sort(key=lambda c: str(c[0]))
    return out, None


INTRADAY_URL = "https://api.upstox.com/v3/historical-candle/intraday/NSE_EQ%7C{isin}/days/1"
NO_CANDLE = "no candle for today"


def today_candle(client, isin: str, day: date) -> tuple[list | None, str | None]:
    """Today's daily candle from the intraday endpoint, or (None, reason)."""
    status, body = client.request(INTRADAY_URL.format(isin=isin), label=f"today's candle for {isin}")
    if status != 200:
        return None, f"HTTP {status}: {str(body)[:160]}"
    candles = ((body.get("data") if isinstance(body, dict) else None) or {}).get("candles") or []
    for c in candles:
        if isinstance(c, list) and len(c) >= 6 and str(c[0])[:10] == str(day):
            return c, None
    return None, NO_CANDLE


# ---- news ---------------------------------------------------------------------------------------
# GET /v2/news?category=instrument_keys&instrument_keys=K1,K2 (at most 30), the last 7 days,
# page_size up to 100. data = {instrument_key: [{heading, summary, thumbnail, article_link,
# published_time (epoch ms)}]}.
NEWS_KEYS_PER_CALL = 30


def news(client: UpstoxClient, isins: list[str], max_pages: int = 5) -> tuple[list[dict], list[str]]:
    items, errors = [], []
    for i in range(0, len(isins), NEWS_KEYS_PER_CALL):
        keys = ",".join(instrument_key(x) for x in isins[i:i + NEWS_KEYS_PER_CALL])
        for page in range(1, max_pages + 1):
            status, body = client.request(f"{API_ROOT}/v2/news", {"category": "instrument_keys", "instrument_keys": keys,
                                                                   "page_number": str(page), "page_size": "100"},
                                          label="news")
            if status != 200 or not isinstance(body, dict):
                errors.append(f"Upstox news: HTTP {status}: {str(body)[:160]}")
                break
            data = body.get("data") or {}
            for key, arts in (data.items() if isinstance(data, dict) else []):
                isin = str(key).split("|")[-1]
                for a in arts if isinstance(arts, list) else []:
                    if isinstance(a, dict) and a.get("heading") and a.get("article_link"):
                        items.append({"isin": isin, **a})
            meta = (body.get("metadata") or {}).get("page") or {}
            if page >= int(meta.get("total_pages") or 1):
                break
    return items, errors
