"""A log of every stored price that a later fetch changed.

New bars replace old ones, so before that happens each price that moved is written to
store/price_changes.parquet: what it was, what it became, and why it probably moved.

  finalised   the evening's provisional price replaced by the next morning's official one
  revised     the source changed a price it had already finalised
  readjusted  the whole history moved by one ratio (a split or bonus): one row per stock
  source      the row now comes from another source (NSE file to Upstox, say)
"""
from __future__ import annotations

import pandas as pd

from .sessions import now_ist
from .store import Store

TABLE = "price_changes"
PRICES = ("open", "high", "low", "close")
COLS = ["changed_at", "symbol", "date", "kind", "field", "old", "new", "days"]
MIN_RUPEES = 0.05           # a smaller change is rounding
MIN_VOLUME_PCT = 1.0
SAME_RATIO = 0.002          # days whose close moved by the same ratio, within this, moved together
READJUSTED_FROM = 0.005     # and by at least this much
FINALISED, REVISED, READJUSTED, SOURCE = "finalised", "revised", "readjusted", "source"


def stamp() -> str:
    """When a row was fetched, with its timezone."""
    return now_ist().isoformat(timespec="seconds")


def compare(old: pd.DataFrame, new: pd.DataFrame, when: str | None = None) -> pd.DataFrame:
    """Rows of the change log for the days both frames hold."""
    if old is None or old.empty or new is None or new.empty:
        return pd.DataFrame(columns=COLS)
    when = when or stamp()
    cols = ["symbol", "date", *PRICES, "volume", "source", "fetched_at"]
    both = old.reindex(columns=cols).merge(new.reindex(columns=cols), on=["symbol", "date"], suffixes=("_old", "_new"))
    out: list[dict] = []
    for sym, g in both.groupby("symbol"):
        ratio = (g["close_new"] / g["close_old"]).astype(float)
        moved = (ratio - 1).abs() > READJUSTED_FROM
        if moved.sum() >= 3:
            r = float(ratio[moved].median())
            together = moved & ((ratio / r - 1).abs() <= SAME_RATIO)
            if together.sum() >= 3:
                out.append({"changed_at": when, "symbol": sym, "date": g.loc[together, "date"].max(), "kind": READJUSTED,
                            "field": "history", "old": 1.0, "new": r, "days": int(together.sum())})
                g = g[~together]
        for x in g.itertuples():
            provisional = str(x.fetched_at_old)[:10] == str(x.date.date())
            kind = (SOURCE if pd.notna(x.source_old) and x.source_old != x.source_new
                    else FINALISED if provisional else REVISED)
            for f in PRICES:
                a, b = getattr(x, f"{f}_old"), getattr(x, f"{f}_new")
                if pd.notna(a) and pd.notna(b) and abs(b - a) > MIN_RUPEES:
                    out.append({"changed_at": when, "symbol": sym, "date": x.date, "kind": kind, "field": f,
                                "old": float(a), "new": float(b), "days": 1})
            a, b = x.volume_old, x.volume_new
            if pd.notna(a) and pd.notna(b) and a > 0 and abs(b / a - 1) * 100 > MIN_VOLUME_PCT:
                out.append({"changed_at": when, "symbol": sym, "date": x.date, "kind": kind, "field": "volume",
                            "old": float(a), "new": float(b), "days": 1})
    return pd.DataFrame(out, columns=COLS)


def note(store: Store, old: pd.DataFrame, new: pd.DataFrame) -> pd.DataFrame:
    """Append what changed to the log. Asking twice logs a change once."""
    ch = compare(old, new)
    if not ch.empty:
        store.append_table(TABLE, ch, ["symbol", "date", "kind", "field", "old", "new"])
    return ch


def load(store: Store, symbol: str | None = None) -> pd.DataFrame:
    df = store.read_table(TABLE)
    if df is None:
        return pd.DataFrame(columns=COLS)
    return df if symbol is None else df[df["symbol"] == symbol.upper()].reset_index(drop=True)
