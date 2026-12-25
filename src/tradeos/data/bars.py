"""Shared readers for stored NSE end-of-day bars, company names and sectors.

Used by the paper desk, breadth, the explorer, stock comparison and replay practice.
Bars are split-adjusted with the validation table's split factor (as the screener does) and rows
marked INVALID are dropped. Rows not yet validated are kept as they are.
"""
from __future__ import annotations

from fractions import Fraction

import pandas as pd

from ..config import Settings
from .actions import recorded, rescale_unadjusted
from .instruments import renames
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
                  with_delivery: bool = False, source: str | None = None) -> pd.DataFrame:
    """Daily bars, one row per symbol and date, sorted by symbol then date. `source`: only its rows."""
    store = Store(st.data_dir)
    cols = COLS + (["deliv_pct"] if with_delivery else [])
    bars = store.read_partitioned(EOD, symbols=symbols, start=start, end=end, columns=cols + ["source"])
    if source:
        bars = bars[bars["source"] == source]
    if symbols is None and not bars.empty:   # one company, one row: an old name can still be fetched for what you hold
        bars = bars[~bars["symbol"].isin(renames(st))]
    if bars.empty:
        return pd.DataFrame(columns=cols)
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
    bars = bars.dropna(subset=["close"]).drop_duplicates(["symbol", "date"], keep="last").sort_values(["symbol", "date"])
    return rescale_unadjusted(bars.reset_index(drop=True)[cols], recorded(st, symbols))


COMPLETE_SHARE = 0.9    # a day with prices for fewer of the recently trading stocks is still arriving
COMPLETE_LOOKBACK = 10  # sessions that say which stocks are trading


def asked_stocks(st: Settings) -> set[str] | None:
    """The stocks the daily run asks Upstox for, one by one. None: the whole market, from NSE's files."""
    from .pipeline import tracked_symbols
    from .upstox_eod import targets
    if st.data("PRIMARY_EOD_PROVIDER").upper() != "UPSTOX":
        return None
    store = Store(st.data_dir)
    tracked = tracked_symbols(st, store)
    return set(targets(st, store, tracked)) if tracked else None


def expected_on(by_day: dict, days: list, i: int, asked: set[str] | None = None) -> set[str]:
    """The stocks that should have a price on days[i]: those that traded in the sessions before it.
    After a move from NSE's files to Upstox only the asked ones count, or every day would look
    part-filled until the last NSE day is out of sight."""
    recent = set().union(*(by_day[d] for d in days[max(0, i - COMPLETE_LOOKBACK):i])) if i else set()
    return (recent & asked) or recent if asked else recent


def latest_complete(rows: pd.DataFrame, asked: set[str] | None = None) -> pd.Timestamp:
    """The newest day that has prices for most stocks. "Track daily" stores today's price for a few
    stocks only; treating that as today would empty the screener and skew the market mood.
    `rows` needs the columns date and symbol; `asked` comes from asked_stocks()."""
    by_day = {d: set(g) for d, g in rows.groupby("date")["symbol"]}
    days = sorted(by_day)
    for i in range(len(days) - 1, 0, -1):
        due = expected_on(by_day, days, i, asked)
        if len(by_day[days[i]] & due) >= COMPLETE_SHARE * len(due):
            return pd.Timestamp(days[i])
    return pd.Timestamp(days[0])


def latest_date(st: Settings) -> pd.Timestamp | None:
    """The newest complete day of stored prices."""
    d = Store(st.data_dir).read_partitioned(EOD, columns=["date", "symbol"])
    return None if d.empty else latest_complete(d, asked_stocks(st))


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
