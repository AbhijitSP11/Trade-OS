"""Point-in-time Nifty 500 membership, rebuilt from index change announcements.

Why: backtesting on today's Nifty 500 list only includes companies that survived and
grew, which inflates results (survivorship bias).

How: NSE Indices publishes the current constituent list (ind_nifty500list.csv) and a
press release for every reconstitution or replacement. niftyindices.com does not allow
scraping and there is no API for past membership, so changes are kept in a hand-curated
file, data/manual/nifty500_changes.csv:

    effective_date,action,symbol,industry,old_symbol,source
    2024-03-28,add,ZOMATO,Consumer Services,,NSE Indices press release 2024-02-23
    2024-03-28,remove,XYZ,Capital Goods,,NSE Indices press release 2024-02-23
    2023-07-10,rename,NEWSYM,,OLDSYM,symbol change

`effective_date` is the first trading day the change applies. To get membership on a
past date we start from today's list and undo every change dated after it.
"""
from __future__ import annotations

import io
from dataclasses import dataclass

import pandas as pd

CHANGE_COLS = ["effective_date", "action", "symbol", "industry", "old_symbol", "source"]


def parse_constituents(text: str) -> pd.DataFrame:
    """Parse an NSE Indices constituent CSV: Company Name, Industry, Symbol, Series, ISIN Code."""
    df = pd.read_csv(io.StringIO(text))
    df.columns = [c.strip().lower() for c in df.columns]
    out = pd.DataFrame(
        {
            "symbol": df["symbol"].astype(str).str.strip().str.upper(),
            "industry": df["industry"].astype(str).str.strip() if "industry" in df else "UNKNOWN",
            "company": df["company name"].astype(str).str.strip() if "company name" in df else "",
            "isin": df["isin code"].astype(str).str.strip() if "isin code" in df else "",
        }
    )
    return out.drop_duplicates("symbol").reset_index(drop=True)


def parse_changes(text: str) -> pd.DataFrame:
    df = pd.read_csv(io.StringIO(text), comment="#", dtype=str).fillna("")
    df.columns = [c.strip().lower() for c in df.columns]
    for c in CHANGE_COLS:
        if c not in df.columns:
            df[c] = ""
    df["effective_date"] = pd.to_datetime(df["effective_date"])
    df["action"] = df["action"].str.strip().str.lower()
    bad = set(df["action"]) - {"add", "remove", "rename"}
    if bad:
        raise ValueError(f"unknown actions in changes file: {bad}")
    df["symbol"] = df["symbol"].str.strip().str.upper()
    df["old_symbol"] = df["old_symbol"].str.strip().str.upper()
    return df[CHANGE_COLS].sort_values("effective_date").reset_index(drop=True)


@dataclass
class PointInTimeUniverse:
    current: pd.DataFrame          # symbol, industry
    changes: pd.DataFrame          # parse_changes output

    def __post_init__(self) -> None:
        renames = self.changes[self.changes["action"] == "rename"]
        # Prices are stored under today's symbol, so translate old names forward.
        self._rename = dict(zip(renames["old_symbol"], renames["symbol"]))
        ch = self.changes[self.changes["action"] != "rename"].copy()
        ch["symbol"] = ch["symbol"].map(self._canonical)
        self._changes = ch.sort_values("effective_date", ascending=False).reset_index(drop=True)
        self._industry = dict(zip(self.current["symbol"], self.current["industry"]))
        for _, r in self.changes.iterrows():
            sym = self._canonical(r["symbol"])
            if r["industry"] and sym not in self._industry:
                self._industry[sym] = r["industry"]
        self._cache: dict[pd.Timestamp, frozenset[str]] = {}

    def _canonical(self, sym: str) -> str:
        seen = set()
        while sym in self._rename and sym not in seen:
            seen.add(sym)
            sym = self._rename[sym]
        return sym

    def members(self, on: pd.Timestamp | str) -> frozenset[str]:
        on = pd.Timestamp(on).normalize()
        if on in self._cache:
            return self._cache[on]
        members = set(self.current["symbol"])
        for _, r in self._changes.iterrows():
            if r["effective_date"] <= on:
                break
            if r["action"] == "add":
                members.discard(r["symbol"])
            elif r["action"] == "remove":
                members.add(r["symbol"])
        result = frozenset(members)
        self._cache[on] = result
        return result

    def all_symbols_ever(self) -> list[str]:
        syms = set(self.current["symbol"]) | set(self._changes["symbol"])
        return sorted(syms)

    def industry(self, symbol: str) -> str:
        return self._industry.get(symbol, "UNKNOWN") or "UNKNOWN"

    def change_dates(self) -> list[pd.Timestamp]:
        return sorted(set(self._changes["effective_date"]))


class StaticUniverse(PointInTimeUniverse):
    """Today's list applied to every date. Only for comparison: it has survivorship bias."""

    def __init__(self, current: pd.DataFrame) -> None:
        super().__init__(current, pd.DataFrame(columns=CHANGE_COLS).astype({"effective_date": "datetime64[ns]"}))
