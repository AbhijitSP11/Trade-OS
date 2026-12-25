"""The paper desk's events. The desk writes each fill, sale and confirmed split here as it happens; an
older desk.json is read in the same way, once. Its own numbers are kept beside this list until both are
shown to agree (accounting/reconcile.py)."""
from __future__ import annotations

import logging
import math
import re

import pandas as pd

from ..config import Settings
from ..data import actions
from . import ledger
from .ledger import Event, money

log = logging.getLogger(__name__)


def book_name(led: dict) -> str:
    """A reset desk starts a new book; the old one is kept."""
    return "paper-" + re.sub(r"[^0-9]", "", str(led["created"]))[:14]


def adopt(led: dict) -> dict:
    """Give positions from before this list existed the quantity and value they were bought at. After a
    split only the restated numbers are left, so those are used and that split is not counted again."""
    for p in led["positions"]:
        if "bought_qty" not in p:
            p.update({"bought_qty": p["qty"], "buy_value": round(p["qty"] * p["entry_price"], 2), "restated_before": len(p.get("actions", []))})
        p.setdefault("buy_cost_paid", p["buy_cost"])
    return led


def events(led: dict, dividends: pd.DataFrame | None = None) -> list[Event]:
    """Everything the desk did, as events, and the dividends listed for what it held. Same input, same events."""
    out = [Event("deposit", led["started"], "start", amount=money(led["capital"]), source="desk")]
    for p in led["positions"]:
        sym, since = p.get("bought_symbol", p["symbol"]), p.get("since", p["entry_date"])
        first = {"lot": p["id"], "source": "desk"}
        before = p.get("restated_before", 0)
        note = "read in after a split; quantity and value are the restated ones" if before else ""
        if not p.get("child_of"):      # a demerger puts those shares in, see below
            out.append(Event("buy", p["entry_date"], f"{p['id']}:buy", sym, qty=str(p["bought_qty"]), fee=money(p["buy_cost_paid"]),
                             amount=money(p["buy_value"]), note=note, **first))
        names = []                     # which share this was, from after one day up to another
        for a in p.get("actions", []):
            kind, ex = a.get("kind", "split"), a["ex_date"]
            if a in p["actions"][before:]:
                extra = {"split": {"ratio": str(a.get("shares_per_share"))},
                         "rights": {"qty": str(a.get("shares"))},
                         "merger": {"ratio": str(a.get("ratio")), "new_symbol": a.get("new_symbol", "")},
                         "demerger": {"ratio": str(a.get("ratio")), "new_symbol": a.get("new_symbol", ""), "new_lot": a.get("child", ""),
                                      "per_share": str(a.get("part"))}}[kind]
                out.append(Event(kind, ex, f"{p['id']}:{kind}:{ex}", sym, amount=money(a.get("cash", 0)), **extra, **first))
            if kind == "merger":
                names.append((sym, since, ex))
                sym, since = a["new_symbol"], ex
        names.append((sym, since, p.get("exit_date", led["processed_through"])))
        for name, after, upto in names:
            d = dividends[dividends["symbol"] == name] if dividends is not None and len(dividends) else None
            for r in d.itertuples() if d is not None else ():
                ex = str(r.ex_date.date())
                if after < ex <= upto:     # held at the close before the ex-date
                    earlier = [a["shares_per_share"] for a in p.get("actions", [])[:before] if a["ex_date"] >= ex]
                    out.append(Event("dividend", ex, f"{p['id']}:dividend:{ex}", name, per_share=f"{r.value / math.prod(earlier):.8g}",
                                     **{**first, "source": r.source}))
        if p["status"] == "closed" and p["exit_reason"] != "merger":
            out.append(Event("settlement" if p["exit_reason"] == "settlement" else "sell", p["exit_date"], f"{p['id']}:sell", p["symbol"],
                             qty=str(p["qty"]), fee=money(p["sell_cost"]), amount=money(p.get("sell_value", p["qty"] * p["exit_price"])),
                             note=p["exit_reason"], **first))
    for d in led.get("dividends_paid", []):
        out.append(Event("dividend_paid", d["day"], f"paid:{d['event']}", d["symbol"], amount=money(d["amount"]), refers_to=d["event"], source="you"))
    return out


def use_events(st: Settings) -> bool:
    return bool(st.section("accounting").get("use_events", True))


def sync(st: Settings, led: dict) -> dict:
    divs = actions.usable(st, "dividend", sorted({s for p in led["positions"] for s in (p["symbol"], p.get("bought_symbol", p["symbol"]))}
                                                 | {a["new_symbol"] for p in led["positions"] for a in p.get("actions", []) if a.get("new_symbol")})) if led["positions"] else None
    r = ledger.append(st, book_name(led), events(led, divs))
    for c in r["conflicts"]:
        log.warning("paper desk: %s was recorded as %s and is now %s. The record was kept.", c["key"], c["recorded"], c["now"])
    return r
