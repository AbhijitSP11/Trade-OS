"""Which stored prices still need a second source, and when to ask Yahoo again.

Yahoo is asked for the days that have no Yahoo price, or one that disagrees, not for "everything
since the last run": a day Yahoo missed (its outage, your PC off, a price "Track daily" stored first)
is asked for again on the next run. When Yahoo has nothing new for a stock, the next ask waits 2, 4,
8 ... days, at most 30, so a stock Yahoo does not carry is not requested every evening.

store/yahoo_asks.parquet keeps, per stock, the last ask that got an answer, how far it reached and
how many asks in a row brought nothing. A failed download is not an ask: it is tried again next run.
"""
from __future__ import annotations

from datetime import date, timedelta

import pandas as pd

from .store import Store
from .validate import yahoo_unadjusted_close

TABLE = "yahoo_asks"
COLS = ["symbol", "asked_on", "covered_to", "tries"]
MAX_WAIT_DAYS = 30
RECENT_DAYS = 45


def open_days(store: Store, symbols: list[str], tolerance_pct: float) -> pd.DataFrame:
    """Stored (symbol, date) rows with no Yahoo price, or a disagreeing one."""
    eod = store.read_partitioned("eod", symbols=symbols, columns=["date", "symbol", "close", "source"])
    if eod.empty:
        return pd.DataFrame(columns=["symbol", "date"])
    y = yahoo_unadjusted_close(store.read_partitioned("yahoo", symbols=symbols))
    m = eod.merge(y, on=["symbol", "date"], how="left")
    theirs = m["yahoo_close_adj"].where(m["source"].eq("UPSTOX"), m["yahoo_close"]).astype(float)
    off = (m["close"].astype(float) / theirs - 1).abs() * 100
    return m.loc[theirs.isna() | (off > tolerance_pct), ["symbol", "date"]].sort_values(["symbol", "date"]).reset_index(drop=True)


def asks(store: Store) -> dict[str, dict]:
    t = store.read_table(TABLE)
    return {} if t is None else {r["symbol"]: r for r in t.to_dict(orient="records")}


def plan(open_: pd.DataFrame, state: dict[str, dict], today: date) -> list[tuple[list[str], date, date]]:
    """(symbols, first day, last day) requests. Stocks that need about the same days share one."""
    todo: dict[str, tuple[date, date]] = {}
    for sym, g in open_.groupby("symbol"):
        days = [d.date() for d in g["date"]]
        s = state.get(sym)
        reached = pd.Timestamp(s["covered_to"]).date() if s else None
        fresh = [d for d in days if reached is None or d > reached]
        again = [d for d in days if reached is not None and d <= reached]
        wait = timedelta(days=min(MAX_WAIT_DAYS, 2 ** int(s["tries"]))) if s else timedelta(0)
        if again and today < pd.Timestamp(s["asked_on"]).date() + wait:
            again = []
        if fresh or again:
            todo[sym] = (min(fresh + again), days[-1])
    recent = today - timedelta(days=RECENT_DAYS)
    groups: dict[object, list[str]] = {}
    for sym, (first, _) in todo.items():
        groups.setdefault("recent" if first >= recent else first.year, []).append(sym)
    return [(sorted(g), min(todo[s][0] for s in g), max(todo[s][1] for s in g))
            for _, g in sorted(groups.items(), key=lambda kv: str(kv[0]))]


def record(store: Store, before: pd.DataFrame, after: pd.DataFrame, asked: list[str], last: dict[str, date],
           today: date) -> None:
    """Note what an answered ask achieved: a stock whose open days did not shrink waits longer next time."""
    if not asked:
        return
    state = asks(store)
    was, now = before["symbol"].value_counts(), after["symbol"].value_counts()
    rows = []
    for sym in asked:
        old = state.get(sym)
        helped = int(now.get(sym, 0)) < int(was.get(sym, 0))
        reach = max(filter(None, [last.get(sym), pd.Timestamp(old["covered_to"]).date() if old else None]))
        rows.append({"symbol": sym, "asked_on": pd.Timestamp(today), "covered_to": pd.Timestamp(reach),
                     "tries": 0 if helped else int(old["tries"]) + 1 if old else 1})
    store.append_table(TABLE, pd.DataFrame(rows, columns=COLS), ["symbol"])
