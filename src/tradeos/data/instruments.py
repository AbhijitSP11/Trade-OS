"""Which symbol and ISIN a company trades under, today and before.

Upstox publishes the list of everything it trades each morning, free and without a login. One row per
ISIN and symbol is kept with the first and last day it was seen, so an old name leads to the new one.

An ISIN is INE + 4 characters for the company + 2 for the kind of share + a serial number and a check
digit. A face value split gives a new serial number, so the first nine characters say it is the same
share of the same company. A symbol that someone else trades under now is never followed.
"""
from __future__ import annotations

import gzip
import json
import logging
from datetime import date, datetime

import pandas as pd
import requests

from ..config import Settings
from . import sessions
from .nse_masters import current_symbol
from .store import Store

log = logging.getLogger(__name__)

URL = "https://assets.upstox.com/market-quote/instruments/exchange/NSE.json.gz"
TABLE = "instruments"
COLUMNS = ["isin", "symbol", "name", "first_seen", "last_seen"]
MIN_ROWS = 1000      # NSE lists over 2,000 shares; a short file is a broken one


def issuer(isin: str) -> str:
    return str(isin).strip().upper()[:9]


def download() -> bytes:
    r = requests.get(URL, timeout=60)
    r.raise_for_status()
    return r.content


def parse(raw: bytes) -> pd.DataFrame:
    rows = json.loads(gzip.decompress(raw) if raw[:2] == b"\x1f\x8b" else raw)
    out = [{"isin": r["isin"], "symbol": str(r["trading_symbol"]).upper(), "name": r.get("name", "")} for r in rows
           if r.get("segment") == "NSE_EQ" and str(r.get("isin", "")).startswith("IN") and r.get("trading_symbol")]
    return pd.DataFrame(out, columns=["isin", "symbol", "name"]).drop_duplicates(["isin", "symbol"])


def refresh(st: Settings, today: date | None = None) -> str:
    """Fetch today's list once a day. A failure keeps the last one."""
    today = today or datetime.now(sessions.IST).date()
    old = Store(st.data_dir).read_table(TABLE)
    if old is not None and len(old) and old["last_seen"].max() >= pd.Timestamp(today):
        return "up to date"
    try:
        new = parse(download())
    except (requests.RequestException, OSError, ValueError, KeyError) as e:
        return f"not refreshed: {e}"
    if len(new) < MIN_ROWS:
        return f"not refreshed: the list has only {len(new)} shares"
    record(st, new, today)
    return f"{len(new)} shares listed"


def record(st: Settings, new: pd.DataFrame, day: date) -> None:
    store, d = Store(st.data_dir), pd.Timestamp(day)
    new = new.assign(first_seen=d, last_seen=d)[COLUMNS]
    old = store.read_table(TABLE)
    if old is not None and len(old):
        both = pd.concat([old, new], ignore_index=True)
        first = both.groupby(["isin", "symbol"])["first_seen"].min()
        new = both.drop_duplicates(["isin", "symbol"], keep="last").reset_index(drop=True)
        new["first_seen"] = [first[k] for k in zip(new["isin"], new["symbol"])]
    store.write_table(TABLE, new)


def listed_now(st: Settings) -> dict[str, str]:
    """Symbol -> ISIN on the newest list. Empty when no list was fetched yet."""
    t = Store(st.data_dir).read_table(TABLE)
    if t is None or t.empty:
        return {}
    t = t[t["last_seen"] == t["last_seen"].max()]
    return dict(zip(t["symbol"], t["isin"]))


def renames(st: Settings) -> dict[str, str]:
    """Old symbol -> today's symbol, from NSE's list of symbol changes and from the ISINs seen."""
    store = Store(st.data_dir)
    now = listed_now(st)
    trading = set(now)
    if not trading:
        eq = store.read_table("equity_list")
        trading = set() if eq is None else set(eq["symbol"])
    out: dict[str, str] = {}
    ch = store.read_table("symbol_changes")
    if ch is not None:
        out = {s: current_symbol(s, ch) for s in ch["old_symbol"]}
    t = store.read_table(TABLE)
    if t is not None and now:
        names: dict[str, set] = {}
        for s, i in now.items():
            names.setdefault(issuer(i), set()).add(s)
        for r in t[~t["symbol"].isin(trading)].itertuples():
            to = names.get(issuer(r.isin), set())
            if len(to) == 1:
                out[r.symbol] = next(iter(to))
    return {a: b for a, b in out.items() if a != b and a not in trading and (not trading or b in trading)}
