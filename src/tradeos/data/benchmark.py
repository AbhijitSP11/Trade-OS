"""Nifty 50 TRI benchmark import.

niftyindices.com offers Total Returns Index history as a CSV download (Reports >
Historical Data > Total Returns Index), but bans automated scraping, so download it by
hand and import with `tradeos import-tri FILE [FILE ...]`. The importer finds the date
column and the TRI value column by name, so small header changes do not break it.
"""
from __future__ import annotations

import io

import pandas as pd


def parse_tri(text: str) -> pd.DataFrame:
    df = pd.read_csv(io.StringIO(text))
    cols = {c: c.strip().lower() for c in df.columns}
    date_col = next((c for c, l in cols.items() if "date" in l), None)
    val_col = next((c for c, l in cols.items() if "total" in l or l in ("tri", "close", "value")), None)
    if date_col is None or val_col is None:
        raise ValueError(f"could not find date and TRI columns in {list(df.columns)}")
    out = pd.DataFrame(
        {
            "date": pd.to_datetime(df[date_col].astype(str).str.strip(), format="mixed", dayfirst=True),
            "tri": pd.to_numeric(df[val_col].astype(str).str.replace(",", ""), errors="coerce"),
        }
    ).dropna()
    return out.drop_duplicates("date").sort_values("date").reset_index(drop=True)
