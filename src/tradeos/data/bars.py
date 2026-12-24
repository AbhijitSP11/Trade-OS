"""Shared readers for stored NSE end-of-day bars, company names and sectors.

Used by the paper desk, breadth, the explorer, stock comparison and replay practice.
Bars are split-adjusted with the validation table's split factor (as the screener does) and rows
marked INVALID are dropped. Rows not yet validated are kept as they are.
"""
from __future__ import annotations

from fractions import Fraction

import pandas as pd

from ..config import Settings
from .pipeline import EOD, VALIDATED
from .store import Store

COLS = ["date", "symbol", "open", "high", "low", "close", "volume"]
REBASE_TOLERANCE = 0.005     # a stored close that moved by more than this was re-adjusted


def rebase_factor(bars: pd.DataFrame, day, recorded_close: float | None) -> float:
    """Multiply a price written down on `day` by this to put it on today's adjusted series.

    Splits, bonuses and rights issues re-adjust past prices, so a price saved before one (a signal,
    a paper position, a radar trigger) is on the old scale. The close stored for that same day shows
    by how much. 1.0 when it has not moved, or when there is no bar for that day to compare with.
    `bars` holds one symbol.
    """
    if not recorded_close or bars is None or bars.empty:
        return 1.0
    on = bars.loc[bars["date"] == pd.Timestamp(day), "close"]
    if on.empty or not on.iloc[-1] > 0:
        return 1.0
    f = float(on.iloc[-1]) / float(recorded_close)
    if abs(f - 1) <= REBASE_TOLERANCE:
        return 1.0
    # prices are rounded to paise: snap to the split or bonus ratio (1:2, 2:3 ...) when this is one
    ratio = float(Fraction(f).limit_denominator(20))
    return ratio if ratio and abs(ratio / f - 1) < 0.001 else f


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
