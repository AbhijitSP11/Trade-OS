"""The paper desk's events. The desk writes each fill, sale and confirmed split here as it happens; an
older desk.json is read in the same way, once. Its own numbers are kept beside this list until both are
shown to agree (accounting/reconcile.py)."""
from __future__ import annotations

import logging
import re

from ..config import Settings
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
    return led


def events(led: dict) -> list[Event]:
    """Everything the desk did, as events. Same desk, same events."""
    out = [Event("deposit", led["started"], "start", amount=money(led["capital"]), source="desk")]
    for p in led["positions"]:
        first = {"symbol": p["symbol"], "lot": p["id"], "source": "desk"}
        before = p.get("restated_before", 0)
        note = "read in after a split; quantity and value are the restated ones" if before else ""
        out.append(Event("buy", p["entry_date"], f"{p['id']}:buy", qty=str(p["bought_qty"]), fee=money(p["buy_cost"]),
                         amount=money(p["buy_value"]), note=note, **first))
        for a in p.get("actions", [])[before:]:
            out.append(Event("split", a["ex_date"], f"{p['id']}:split:{a['ex_date']}", ratio=str(a["shares_per_share"]),
                             amount=money(a.get("cash", 0)), **first))
        if p["status"] == "closed":
            out.append(Event("sell", p["exit_date"], f"{p['id']}:sell", qty=str(p["qty"]), fee=money(p["sell_cost"]),
                             amount=money(p.get("sell_value", p["qty"] * p["exit_price"])), note=p["exit_reason"], **first))
    return out


def sync(st: Settings, led: dict) -> dict:
    r = ledger.append(st, book_name(led), events(led))
    for c in r["conflicts"]:
        log.warning("paper desk: %s was recorded as %s and is now %s. The record was kept.", c["key"], c["recorded"], c["now"])
    return r
