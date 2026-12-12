"""Free NSE data: daily security-wise delivery file and corporate actions.

Delivery: NSE publishes `sec_bhavdata_full_DDMMYYYY.csv` on nsearchives.nseindia.com
(full bhavcopy with delivery quantity and %). NSE serves archives only to browser-like
clients with a session cookie, and asks automated clients to stay around 1 request per
second, so we warm up a session on www.nseindia.com and throttle. Missing files
(holidays, weekends) return 404 and are skipped.

Corporate actions: NSE has no documented public API. Download the CSV by hand from
https://www.nseindia.com/companies-listing/corporate-filings-actions (Equity, date range,
"Download (.csv)") and import it with `tradeos import-corp-actions FILE`. The parser
reads SYMBOL, SERIES, PURPOSE and EX-DATE and classifies dividends, splits and bonuses.
"""
from __future__ import annotations

import io
import logging
import re
from datetime import date, timedelta

import pandas as pd
import requests

from .ratelimit import MinInterval

log = logging.getLogger(__name__)

BROWSER_HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36",
    "Accept": "text/csv,text/html,application/xhtml+xml,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
    "Referer": "https://www.nseindia.com/",
}


SERIES_KEPT = ["EQ", "BE", "BZ"]


class NseSession:
    def __init__(self, min_seconds: float = 1.5, session: requests.Session | None = None) -> None:
        self.session = session or requests.Session()
        self.session.headers.update(BROWSER_HEADERS)
        self.throttle = MinInterval(min_seconds)
        self._warm = False

    def _warmup(self) -> None:
        if not self._warm:
            self.throttle.wait()
            try:
                self.session.get("https://www.nseindia.com/", timeout=20)
            except requests.RequestException as exc:  # archives may still work without it
                log.warning("NSE warm-up failed: %s", exc)
            self._warm = True

    def get(self, url: str) -> requests.Response:
        self._warmup()
        self.throttle.wait()
        return self.session.get(url, timeout=30)


# ---- delivery ------------------------------------------------------------------

def fetch_delivery_day(nse: NseSession, day: date, url_template: str) -> pd.DataFrame | None:
    url = url_template.format(ddmmyyyy=day.strftime("%d%m%Y"))
    resp = nse.get(url)
    if resp.status_code == 404:
        return None
    resp.raise_for_status()
    return parse_delivery(resp.text)


def fetch_delivery_range(nse: NseSession, start: date, end: date, url_template: str) -> pd.DataFrame:
    frames, d = [], start
    while d <= end:
        if d.weekday() < 5:
            try:
                df = fetch_delivery_day(nse, d, url_template)
                if df is not None:
                    frames.append(df)
            except requests.RequestException as exc:
                log.warning("delivery %s failed: %s", d, exc)
        d += timedelta(days=1)
    return pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()


def parse_delivery(text: str) -> pd.DataFrame:
    """Parse sec_bhavdata_full. NSE pads headers and values with spaces."""
    df = pd.read_csv(io.StringIO(text), skipinitialspace=True)
    df.columns = [c.strip().upper() for c in df.columns]
    for c in df.columns:
        if df[c].dtype == object:
            df[c] = df[c].astype(str).str.strip()
    df = df[df["SERIES"].isin(["EQ", "BE", "BZ"])].copy()
    out = pd.DataFrame(
        {
            "date": pd.to_datetime(df["DATE1"], format="%d-%b-%Y"),
            "symbol": df["SYMBOL"].str.upper(),
            "series": df["SERIES"],
            "close": pd.to_numeric(df["CLOSE_PRICE"], errors="coerce"),
            "volume": pd.to_numeric(df["TTL_TRD_QNTY"], errors="coerce"),
            "turnover_lacs": pd.to_numeric(df["TURNOVER_LACS"], errors="coerce"),
            "deliv_qty": pd.to_numeric(df["DELIV_QTY"], errors="coerce"),
            "deliv_pct": pd.to_numeric(df["DELIV_PER"], errors="coerce"),
        }
    )
    return out.reset_index(drop=True)


def parse_bhavcopy_full(text: str) -> pd.DataFrame:
    """Full EOD bars from sec_bhavdata_full: actual (unadjusted) OHLC, previous close, volume, delivery.

    PREV_CLOSE is NSE's own reference price. On a split or bonus ex-date NSE adjusts it,
    so it no longer equals the last stored close; validation uses that as a signal.
    One row per symbol: EQ is preferred when a symbol trades in several series that day.
    """
    df = pd.read_csv(io.StringIO(text), skipinitialspace=True, dtype=str)
    df.columns = [c.strip().upper() for c in df.columns]
    df = df.apply(lambda col: col.str.strip())
    df = df[df["SERIES"].isin(SERIES_KEPT)].copy()
    num = lambda c: pd.to_numeric(df[c], errors="coerce")  # noqa: E731
    out = pd.DataFrame(
        {
            "date": pd.to_datetime(df["DATE1"], format="%d-%b-%Y"),
            "symbol": df["SYMBOL"].str.upper(),
            "series": df["SERIES"],
            "prev_close": num("PREV_CLOSE"),
            "open": num("OPEN_PRICE"),
            "high": num("HIGH_PRICE"),
            "low": num("LOW_PRICE"),
            "close": num("CLOSE_PRICE"),
            "volume": num("TTL_TRD_QNTY"),
            "turnover_lacs": num("TURNOVER_LACS"),
            "deliv_qty": num("DELIV_QTY"),
            "deliv_pct": num("DELIV_PER"),
        }
    )
    out["_rank"] = out["series"].map({s: i for i, s in enumerate(SERIES_KEPT)})
    out = out.sort_values(["symbol", "_rank"]).drop_duplicates("symbol").drop(columns="_rank")
    out["source"] = "NSE"
    return out.reset_index(drop=True)


# ---- corporate actions -----------------------------------------------------------

_NUM = r"(\d+(?:\.\d+)?)"
_DIV_RE = re.compile(r"(?:dividend|div)\b[^0-9]*?(?:rs\.?|re\.?|inr|₹)?\s*" + _NUM, re.I)
_SPLIT_RE = re.compile(r"(?:split|sub-?division).*?(?:rs\.?|re\.?)\s*" + _NUM + r".*?(?:rs\.?|re\.?)\s*" + _NUM, re.I)
_BONUS_RE = re.compile(r"bonus\D*" + _NUM + r"\s*:\s*" + _NUM, re.I)


def classify_purpose(purpose: str) -> list[dict]:
    """Return one or more events from an NSE PURPOSE string.

    Examples handled:
      "Interim Dividend - Rs 5 Per Share"            -> dividend 5.0
      "Dividend - Rs 2.50 Per Share / Special Dividend - Rs 1 Per Share" -> 2 dividends
      "Face Value Split (Sub-Division) - From Rs 10/- Per Share To Rs 2/- Per Share" -> split 5.0
      "Bonus 1:1"                                    -> bonus ratio 2.0 (shares multiply by 2)
    """
    events: list[dict] = []
    for part in re.split(r"\s/\s|\bAND\b", purpose, flags=re.I):
        p = part.strip()
        if not p:
            continue
        if re.search(r"bonus", p, re.I):
            m = _BONUS_RE.search(p)
            if m:
                new, old = float(m.group(1)), float(m.group(2))
                events.append({"kind": "bonus", "value": (new + old) / old})
            continue
        if re.search(r"split|sub-?division", p, re.I):
            m = _SPLIT_RE.search(p)
            if m:
                frm, to = float(m.group(1)), float(m.group(2))
                if to > 0:
                    events.append({"kind": "split", "value": frm / to})
            continue
        if re.search(r"dividend", p, re.I):
            m = _DIV_RE.search(p)
            if m:
                events.append({"kind": "dividend", "value": float(m.group(1))})
            continue
    return events


def parse_corporate_actions(text: str) -> pd.DataFrame:
    df = pd.read_csv(io.StringIO(text), skipinitialspace=True)
    df.columns = [c.strip().upper().replace('"', "") for c in df.columns]
    sym_col = "SYMBOL"
    ex_col = next(c for c in df.columns if c.replace(" ", "").replace("-", "") == "EXDATE")
    rows = []
    for _, r in df.iterrows():
        series = str(r.get("SERIES", "EQ")).strip().upper()
        if series not in ("EQ", "BE", "BZ", "NAN"):
            continue
        ex = pd.to_datetime(str(r[ex_col]).strip(), format="mixed", dayfirst=True, errors="coerce")
        if pd.isna(ex):
            continue
        purpose = str(r.get("PURPOSE", ""))
        for ev in classify_purpose(purpose):
            rows.append(
                {
                    "symbol": str(r[sym_col]).strip().upper(),
                    "ex_date": ex.normalize(),
                    "kind": ev["kind"],
                    "value": ev["value"],
                    "purpose": purpose.strip(),
                }
            )
    return pd.DataFrame(rows, columns=["symbol", "ex_date", "kind", "value", "purpose"])


def find_unadjusted_splits(prices: pd.DataFrame, actions: pd.DataFrame, symbol: str, tol: float = 0.25) -> list[pd.Timestamp]:
    """Data-quality check: flag split/bonus ex-dates where the price still drops by roughly the ratio.

    Dhan says daily data is split/bonus adjusted. If the close-to-open move on an ex-date
    is close to 1/ratio, the series was not adjusted and the backtest would see a fake crash.
    """
    flagged = []
    ev = actions[(actions["symbol"] == symbol) & actions["kind"].isin(["split", "bonus"])]
    if ev.empty or prices is None or prices.empty:
        return flagged
    p = prices.set_index("date").sort_index()
    for _, e in ev.iterrows():
        before = p[p.index < e["ex_date"]]
        after = p[p.index >= e["ex_date"]]
        if before.empty or after.empty:
            continue
        move = after["open"].iloc[0] / before["close"].iloc[-1]
        if abs(move * e["value"] - 1) < tol:
            flagged.append(e["ex_date"])
    return flagged
