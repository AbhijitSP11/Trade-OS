"""NSE master lists: company names and symbol changes, for stock search.

    EQUITY_L.csv     every listed equity: SYMBOL, NAME OF COMPANY, SERIES, DATE OF LISTING, ..., ISIN NUMBER
    symbolchange.csv symbol changes: company name, old symbol, new symbol, date it applies from

Both are free files on nsearchives.nseindia.com. If NSE blocks the download, save them from
nseindia.com in a browser and import with `tradeos nse-masters --file ...`. The symbol change
file is parsed by column meaning, not position, because its header has varied over time.
"""
from __future__ import annotations

import io
import re

import pandas as pd

EQUITY_LIST_URL = "https://nsearchives.nseindia.com/content/equities/EQUITY_L.csv"
ETF_LIST_URL = "https://nsearchives.nseindia.com/content/equities/eq_etfseclist.csv"
SYMBOL_CHANGE_URL = "https://nsearchives.nseindia.com/content/equities/symbolchange.csv"


def _clean_cols(df: pd.DataFrame) -> pd.DataFrame:
    df.columns = [re.sub(r"\s+", " ", str(c)).strip().upper() for c in df.columns]
    for c in df.columns:
        if df[c].dtype == object:
            df[c] = df[c].astype(str).str.strip()
    return df


def parse_equity_list(text: str) -> pd.DataFrame:
    df = _clean_cols(pd.read_csv(io.StringIO(text), dtype=str))
    name_col = next(c for c in df.columns if "NAME" in c)
    isin_col = next((c for c in df.columns if "ISIN" in c), None)
    list_col = next((c for c in df.columns if "LISTING" in c), None)
    out = pd.DataFrame({
        "symbol": df["SYMBOL"].str.upper(),
        "company": df[name_col],
        "series": df.get("SERIES", ""),
        "isin": df[isin_col] if isin_col else "",
        "listed": pd.to_datetime(df[list_col], format="mixed", dayfirst=True, errors="coerce") if list_col else pd.NaT,
    })
    return out.drop_duplicates("symbol").reset_index(drop=True)


def parse_etf_list(text: str) -> pd.DataFrame:
    """NSE ETF list: Symbol, Underlying, SecurityName, DateofListing, MarketLot, ISINNumber, FaceValue."""
    df = _clean_cols(pd.read_csv(io.StringIO(text), dtype=str))
    sym = next(c for c in df.columns if c.replace(" ", "") == "SYMBOL")
    name = next((c for c in df.columns if "SECURITY" in c and "NAME" in c), None) or next(c for c in df.columns if "NAME" in c)
    isin = next(c for c in df.columns if "ISIN" in c)
    out = pd.DataFrame({"symbol": df[sym].str.upper(), "company": df[name], "series": "ETF", "isin": df[isin],
                        "listed": pd.NaT})
    return out.drop_duplicates("symbol").reset_index(drop=True)


def parse_symbol_changes(text: str) -> pd.DataFrame:
    """Return old_symbol, symbol (new), company, effective_date."""
    raw = pd.read_csv(io.StringIO(text), dtype=str, header=None).fillna("")
    first = [str(x).upper() for x in raw.iloc[0]]
    has_header = any("SYMBOL" in x or "SM_" in x for x in first)
    if has_header:
        df = _clean_cols(raw.iloc[1:].copy().set_axis(first, axis=1))
        cols = list(df.columns)
        new_col = next(c for c in cols if "NEW" in c)
        old_col = next(c for c in cols if c != new_col and ("OLD" in c or "KEY" in c or ("SYMBOL" in c)))
        name_col = next((c for c in cols if "NAME" in c or "COMPANY" in c), None)
        date_col = next((c for c in cols if "DATE" in c or "FROM" in c or "APPLICABLE" in c), None)
    else:  # name, old, new, date
        df = _clean_cols(raw.copy())
        name_col, old_col, new_col, date_col = df.columns[:4]
    out = pd.DataFrame({
        "old_symbol": df[old_col].str.upper(),
        "symbol": df[new_col].str.upper(),
        "company": df[name_col] if name_col else "",
        "effective_date": pd.to_datetime(df[date_col], format="mixed", dayfirst=True, errors="coerce") if date_col else pd.NaT,
    })
    out = out[(out["old_symbol"] != "") & (out["symbol"] != "") & (out["old_symbol"] != out["symbol"])]
    return out.drop_duplicates(["old_symbol", "symbol"]).reset_index(drop=True)


def former_symbols(symbol: str, changes: pd.DataFrame | None) -> list[str]:
    """All earlier symbols of a stock, newest first (follows chains like A -> B -> C)."""
    if changes is None or changes.empty:
        return []
    back = {}
    for _, r in changes.sort_values("effective_date").iterrows():
        back.setdefault(r["symbol"], []).append(r["old_symbol"])
    out, todo, seen = [], [symbol.upper()], {symbol.upper()}
    while todo:
        s = todo.pop(0)
        for old in reversed(back.get(s, [])):
            if old not in seen:
                seen.add(old); out.append(old); todo.append(old)
    return out


def current_symbol(symbol: str, changes: pd.DataFrame | None) -> str:
    """Follow old -> new until today's symbol."""
    if changes is None or changes.empty:
        return symbol.upper()
    fwd = dict(zip(changes.sort_values("effective_date")["old_symbol"], changes.sort_values("effective_date")["symbol"]))
    s, seen = symbol.upper(), set()
    while s in fwd and s not in seen:
        seen.add(s); s = fwd[s]
    return s
