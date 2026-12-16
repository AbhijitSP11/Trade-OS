"""Shared readers for stored NSE end-of-day bars, company names and sectors.

Used by the paper desk, breadth, the explorer, stock comparison and replay practice.
Bars are split-adjusted with the validation table's split factor (as the screener does) and rows
marked INVALID are dropped. Rows not yet validated are kept as they are.
"""
from __future__ import annotations

import pandas as pd

from ..config import Settings
from .pipeline import EOD, VALIDATED
from .store import Store

COLS = ["date", "symbol", "open", "high", "low", "close", "volume"]


def adjusted_bars(st: Settings, symbols: list[str] | None = None, start=None, end=None,
                  with_delivery: bool = False) -> pd.DataFrame:
    """Daily bars, one row per symbol and date, sorted by symbol then date."""
    store = Store(st.data_dir)
    cols = COLS + (["deliv_pct"] if with_delivery else [])
    try:
        bars = store.read_partitioned(EOD, symbols=symbols, start=start, end=end, columns=cols)
    except Exception:  # noqa: BLE001 - older files without deliv_pct
        bars = store.read_partitioned(EOD, symbols=symbols, start=start, end=end, columns=COLS)
    if bars.empty:
        return pd.DataFrame(columns=cols)
    if with_delivery and "deliv_pct" not in bars:
        bars["deliv_pct"] = float("nan")
    val = store.read_partitioned(VALIDATED, symbols=symbols, start=start, end=end,
                                 columns=["date", "symbol", "status", "split_factor"])
    if not val.empty:
        bars = bars.merge(val.drop_duplicates(["date", "symbol"]), on=["date", "symbol"], how="left")
        bars = bars[bars["status"] != "INVALID"]
        f = bars["split_factor"].fillna(1.0).astype(float)
        for k in ("open", "high", "low", "close"):
            bars[k] = bars[k] / f
        bars["volume"] = bars["volume"] * f
        bars = bars.drop(columns=["status", "split_factor"])
    bars = bars.dropna(subset=["close"]).drop_duplicates(["symbol", "date"], keep="last")
    return bars.sort_values(["symbol", "date"]).reset_index(drop=True)[cols]


def latest_date(st: Settings) -> pd.Timestamp | None:
    d = Store(st.data_dir).read_partitioned(EOD, columns=["date"])
    return None if d.empty else pd.Timestamp(d["date"].max())


def _constituents(st: Settings) -> pd.DataFrame | None:
    from ..runs import CONSTITUENTS_FILE
    from .universe import parse_constituents
    p = Store(st.data_dir).manual / CONSTITUENTS_FILE
    return parse_constituents(p.read_text()) if p.exists() else None


def sector_of(st: Settings) -> dict[str, str]:
    """Symbol -> Nifty 500 industry. Empty when the Nifty 500 file is not imported."""
    cons = _constituents(st)
    return {} if cons is None else dict(zip(cons["symbol"], cons["industry"]))


def company_of(st: Settings) -> dict[str, str]:
    """Symbol -> company name from the NSE equity and ETF lists and the Nifty 500 file."""
    store = Store(st.data_dir)
    names: dict[str, str] = {}
    for t in ("etf_list", "equity_list"):
        tab = store.read_table(t)
        if tab is not None and "company" in tab:
            names.update(dict(zip(tab["symbol"], tab["company"])))
    cons = _constituents(st)
    if cons is not None:
        names.update({k: v for k, v in zip(cons["symbol"], cons["company"]) if v})
    return names
