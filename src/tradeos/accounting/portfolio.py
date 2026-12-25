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
                    actions: pd.DataFrame, entries: list[dict] = (), today=None) -> dict:
    """One holding. bars: its split-adjusted days; entries: what you entered by hand; today: the newest day
    with prices for any stock. Returns lots (symbol, qty, cost, dividends), usually one, notes, and unsure=True
    when the prices moved to another scale and nothing explains it; then nothing is changed."""
    out = {"lots": [{"symbol": sym, "qty": qty, "cost": cost, "dividends": 0.0}], "notes": [], "unsure": False}
    yours = [e for e in entries if e["kind"] in ("rights", "merger", "demerger") and as_of < e["ex_date"]
             and today is not None and pd.Timestamp(e["ex_date"]) <= today]
    names, grew = {sym}, True
    while grew:       # a share received can itself be split or merged later
        more = {e["new_symbol"] for e in yours if e["symbol"] in names and e.get("new_symbol")} - names
        names, grew = names | more, bool(more)
    yours = [e for e in yours if e["symbol"] in names]
    if qty <= 0 or (bars.empty and not yours):
        return out
    last = today if yours else bars["date"].max()
    ratio, ex = shares_ratio(actions, sym, as_of, last)
    moved = rebase_factor(bars, as_of, close)
    if abs(moved - 1) <= PRICE_TOLERANCE:
        moved = 1.0
    if yours:
        moved = 1.0 / ratio      # what you entered explains the price, whatever scale it is on now
    if moved != 1.0 and abs(moved * ratio - 1) > PRICE_TOLERANCE:
        out["notes"].append(f"Its prices were restated by {moved:g}x since the statement and no listed split or bonus explains it. "
                            "Upload a newer statement")
        out["unsure"] = True
        return out
    if ex and moved == 1.0 and abs(ratio - 1) > PRICE_TOLERANCE:
        out["notes"].append(f"A split or bonus is listed for {ex}, but the stored prices do not show it yet. The quantity is not changed")
        out["unsure"] = True
        return out
    mine = actions[actions["symbol"].isin(names) & (actions["problem"] == "")]
    ev = [Event("opening", as_of, "open", sym, "h", qty=str(qty), amount=money(cost or 0), id="E0")]
    for i, a in enumerate(mine[(mine["ex_date"] > pd.Timestamp(as_of)) & (mine["ex_date"] <= last)].itertuples(), 1):
        day = str(a.ex_date.date())
        if a.kind == "shares":
            ev.append(Event("split", day, f"s{i}", a.symbol, ratio=str(a.value), id=f"E{i}"))
        elif a.kind == "dividend":
            ev.append(Event("dividend", day, f"d{i}", a.symbol, per_share=str(a.value), id=f"E{i}"))
    for i, e in enumerate(yours, 1):
        ratio_, new = str(e["ratio"]), e.get("new_symbol", "")
        held = replay(ev, as_of=e["ex_date"])
        if not held.quantity(e["symbol"]):
            continue
        same = {"day": e["ex_date"], "symbol": e["symbol"], "lot": next(x.id for x in held.held if x.symbol == e["symbol"]), "id": f"Y{i}"}
        n = held.quantity(e["symbol"])
        if e["kind"] == "rights":
            taken = int(float(n) * e["ratio"] + 1e-6)
            if taken:
                ev.append(Event("rights", key=f"y{i}", qty=str(taken), amount=money(taken * e["amount"]), **same))
            out["notes"].append(f"{taken} new shares taken at {e['amount']:g} on {e['ex_date']}")
        elif e["kind"] == "merger":
            ev.append(Event("merger", key=f"y{i}", ratio=ratio_, new_symbol=new, amount=money(float(n) * e["amount"]), **same))
            out["notes"].append(f"{e['symbol']} became {new} in a merger on {e['ex_date']}")
        else:
            ev.append(Event("demerger", key=f"y{i}", ratio=ratio_, new_symbol=new, new_lot=f"h{i}", per_share=str(e["cost_pct"] / 100), **same))
            out["notes"].append(f"{new} was split off from {e['symbol']} on {e['ex_date']}, with {e['cost_pct']:g}% of the cost")
    b = replay(ev)
    out["lots"] = [{"symbol": x.symbol, "qty": float(x.qty), "cost": None if cost is None else float(x.cost), "dividends": float(x.dividends)}
                   for x in b.lots.values()]
    if ex and not yours:
        out["notes"].append(f"{qty:g} shares became {out['lots'][0]['qty']:g} after a split or bonus on {ex}")
    recent = shares_ratio(actions, sym, pd.Timestamp(as_of) - pd.Timedelta(days=CREDIT_DAYS), as_of)
    if recent[1]:
        out["notes"].append(f"A split or bonus on {recent[1]} was just before the statement. New shares may be missing from it")
    return out
