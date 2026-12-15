"""Company numbers for the fundamental rules (ROE, debt, growth, pledge, valuation).

Source for now: data/manual/fundamentals.csv, a file you fill or export yourself (for example from
a Trendlyne screen you run, for your own use). Later the Upstox fundamentals API can write the same
columns. Columns are listed in config/fundamentals.template.csv. When a stock has several rows,
the one with the latest as_of date wins. Nothing is guessed: a missing number stays missing.
"""
from __future__ import annotations

import pandas as pd

from ..config import Settings
from ..data.store import Store

FILE = "fundamentals.csv"
FIELDS = {
    "roe": "Return on equity, %",
    "debt_equity": "Debt / equity",
    "sales_growth_3y": "Sales growth, % a year over 3 years",
    "profit_growth_3y": "Net profit growth, % a year over 3 years",
    "promoter_holding_pct": "Promoter holding, %",
    "promoter_pledge_pct": "Promoter shares pledged, %",
    "pe": "Price / earnings",
    "pe_5y_avg": "5-year average P/E",
    "peg": "PEG ratio",
}
DERIVED = {"pe_vs_5y_avg": "P/E divided by its 5-year average (below 1 = cheaper than usual)"}


def load_fundamentals(st: Settings) -> pd.DataFrame:
    """One row per symbol: the FIELDS that are present, plus derived ratios and as_of."""
    path = Store(st.data_dir).manual / FILE
    if not path.exists():
        return pd.DataFrame(columns=["symbol", "fund_as_of", *FIELDS, *DERIVED])
    df = pd.read_csv(path)
    df.columns = [c.strip().lower() for c in df.columns]
    if "symbol" not in df:
        raise ValueError(f"{path} needs a 'symbol' column (see config/fundamentals.template.csv)")
    df["symbol"] = df["symbol"].astype(str).str.strip().str.upper()
    df = df[df["symbol"] != "EXAMPLE"]
    for c in FIELDS:
        df[c] = pd.to_numeric(df[c], errors="coerce") if c in df else float("nan")
    df["fund_as_of"] = pd.to_datetime(df["as_of"], errors="coerce") if "as_of" in df else pd.NaT
    df = df.sort_values("fund_as_of").drop_duplicates("symbol", keep="last")
    pe, avg = df["pe"], df["pe_5y_avg"]
    df["pe_vs_5y_avg"] = (pe / avg).where((avg > 0) & (pe > 0))
    df["fund_as_of"] = df["fund_as_of"].dt.strftime("%Y-%m-%d")
    return df[["symbol", "fund_as_of", *FIELDS, *DERIVED]].reset_index(drop=True)
