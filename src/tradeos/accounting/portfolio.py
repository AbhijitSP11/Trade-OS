"""Your holdings statement brought up to date: what splits, bonuses and dividends did since its date.

The statement is never changed. Each holding is an opening event, the listed actions since are events,
and book.replay adds them up. Shares you bought or sold after the statement are not known here.
"""
from __future__ import annotations

import pandas as pd

from ..data.actions import shares_ratio
from ..data.bars import rebase_factor
from .book import replay
from .ledger import Event, money

PRICE_TOLERANCE = 0.03     # statement closes can come from BSE
CREDIT_DAYS = 15           # bonus shares reach the account some days after the ex-date


def since_statement(sym: str, qty: float, cost: float | None, close: float | None, as_of: str, bars: pd.DataFrame,
                    actions: pd.DataFrame) -> dict:
    """One holding. bars: its split-adjusted days. Returns qty, dividends, notes, and unsure=True when the
    prices moved to another scale and nothing listed explains it; then nothing is changed."""
    out = {"qty": qty, "dividends": 0.0, "ratio": 1.0, "notes": [], "unsure": False}
    if bars.empty or qty <= 0:
        return out
    last = bars["date"].max()
    ratio, ex = shares_ratio(actions, sym, as_of, last)
    moved = rebase_factor(bars, as_of, close)
    if abs(moved - 1) <= PRICE_TOLERANCE:
        moved = 1.0
    if moved != 1.0 and abs(moved * ratio - 1) > PRICE_TOLERANCE:
        out["notes"].append(f"Its prices were restated by {moved:g}x since the statement and no listed split or bonus explains it. "
                            "Upload a newer statement")
        out["unsure"] = True
        return out
    if ex and moved == 1.0 and abs(ratio - 1) > PRICE_TOLERANCE:
        out["notes"].append(f"A split or bonus is listed for {ex}, but the stored prices do not show it yet. The quantity is not changed")
        out["unsure"] = True
        return out
    mine = actions[(actions["symbol"] == sym) & (actions["problem"] == "")]
    ev = [Event("opening", as_of, "open", sym, "h", qty=str(qty), amount=money(cost or 0), id="E0")]
    for i, a in enumerate(mine[(mine["ex_date"] > pd.Timestamp(as_of)) & (mine["ex_date"] <= last)].itertuples(), 1):
        day = str(a.ex_date.date())
        if a.kind == "shares":
            ev.append(Event("split", day, f"s{i}", sym, "h", ratio=str(a.value), id=f"E{i}"))
        elif a.kind == "dividend":
            ev.append(Event("dividend", day, f"d{i}", sym, "h", per_share=str(a.value), id=f"E{i}"))
    b = replay(ev)
    out.update(qty=float(b.lots["h"].qty), dividends=float(b.dividends), ratio=ratio)
    if ex:
        out["notes"].append(f"{qty:g} shares became {out['qty']:g} after a split or bonus on {ex}")
    recent = shares_ratio(actions, sym, pd.Timestamp(as_of) - pd.Timedelta(days=CREDIT_DAYS), as_of)
    if recent[1]:
        out["notes"].append(f"A split or bonus on {recent[1]} was just before the statement. New shares may be missing from it")
    return out
