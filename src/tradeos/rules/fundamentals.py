"""Company numbers for the fundamental rules (ROE, debt, growth, pledge, valuation).

Two sources, merged field by field:
  * Upstox (`tradeos upstox-fund`, run by `tradeos daily` when UPSTOX_ACCESS_TOKEN is set): dated
    point-in-time rows in store/fundamentals_upstox.parquet, see rules/upstox_fundamentals.py.
  * data/manual/fundamentals.csv, a file you fill or export yourself (for example from a Trendlyne
    screen you run, for your own use). Columns are listed in config/fundamentals.template.csv; any
    field below may be a column. When a stock has several rows, the latest as_of wins.
On any day, each field takes the value from whichever source published it more recently; on the
same day your CSV wins. Nothing is guessed: a missing number stays missing.
"""
from __future__ import annotations

import pandas as pd

from ..config import Settings
from ..data.store import Store
from .upstox_fundamentals import UPSTOX_FIELDS, load_rows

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
    **UPSTOX_FIELDS,
}
DERIVED = {"pe_vs_5y_avg": "P/E divided by its 5-year average (below 1 = cheaper than usual)"}


def load_fundamentals(st: Settings) -> pd.DataFrame:
    """One row per symbol: the FIELDS that are present, plus derived ratios and as_of."""
    df = fundamentals_history(st)
    if df.empty:
        return df
    df = df.sort_values("fund_as_of").drop_duplicates("symbol", keep="last")
    df["fund_as_of"] = df["fund_as_of"].dt.strftime("%Y-%m-%d")
    return df.reset_index(drop=True)


def fundamentals_history(st: Settings) -> pd.DataFrame:
    """Every dated row (as_of = the day the numbers were public) from your CSV and from Upstox,
    for point-in-time use in the rulebook backtest. CSV rows without a valid as_of are dropped."""
    store = Store(st.data_dir)
    df = _combine(_manual(store), load_rows(store))
    pe, avg = df["pe"], df["pe_5y_avg"]
    df["pe_vs_5y_avg"] = (pe / avg).where((avg > 0) & (pe > 0))
    return df[["symbol", "fund_as_of", *FIELDS, *DERIVED]].sort_values("fund_as_of").reset_index(drop=True)


def _combine(manual: pd.DataFrame, ups: pd.DataFrame) -> pd.DataFrame:
    """Field by field: the source whose row (on or before each date) is newer wins; ties go to the CSV."""
    cols = ["symbol", "fund_as_of", *FIELDS]
    for d in (manual, ups):
        for c in cols:
            if c not in d:
                d[c] = float("nan")
    undated = manual[manual["fund_as_of"].isna()][cols]  # kept as before: live view only, never in the past
    manual = manual.dropna(subset=["fund_as_of"])[cols]
    ups = ups.dropna(subset=["fund_as_of"])[cols]
    if ups.empty:
        return pd.concat([manual, undated]).reset_index(drop=True)
    if manual.empty:
        return pd.concat([ups, undated]).reset_index(drop=True) if not undated.empty else ups.reset_index(drop=True)
    keys = (pd.concat([manual[["symbol", "fund_as_of"]], ups[["symbol", "fund_as_of"]]])
            .drop_duplicates().sort_values("fund_as_of").reset_index(drop=True))

    def at(src: pd.DataFrame) -> pd.DataFrame:
        s = src.sort_values("fund_as_of").drop_duplicates(["symbol", "fund_as_of"], keep="last")
        s = s.rename(columns={"fund_as_of": "src_as_of"})
        return pd.merge_asof(keys, s, left_on="fund_as_of", right_on="src_as_of", by="symbol")

    m, u = at(manual), at(ups)
    out = keys.copy()
    u_newer = (u["src_as_of"] > m["src_as_of"]) | m["src_as_of"].isna()
    for c in FIELDS:
        first = u[c].where(u_newer, m[c])
        other = m[c].where(u_newer, u[c])
        out[c] = first.fillna(other)
    return pd.concat([out, undated]).reset_index(drop=True) if not undated.empty else out


def _manual(store: Store) -> pd.DataFrame:
    """Rows of data/manual/fundamentals.csv."""
    path = store.manual / FILE
    if not path.exists():
        return pd.DataFrame(columns=["symbol", "fund_as_of", *FIELDS])
    df = pd.read_csv(path)
    df.columns = [c.strip().lower() for c in df.columns]
    if "symbol" not in df:
        raise ValueError(f"{path} needs a 'symbol' column (see config/fundamentals.template.csv)")
    df["symbol"] = df["symbol"].astype(str).str.strip().str.upper()
    df = df[df["symbol"] != "EXAMPLE"]
    for c in FIELDS:
        df[c] = pd.to_numeric(df[c], errors="coerce") if c in df else float("nan")
    df["fund_as_of"] = pd.to_datetime(df["as_of"], errors="coerce") if "as_of" in df else pd.NaT
    return df[["symbol", "fund_as_of", *FIELDS]]
