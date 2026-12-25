"""What you enter by hand because no list says what it did to your shares: rights, mergers, demergers,
and a split or dividend that NSE and Upstox disagree about. data/manual/actions.json, one entry each.

  shares    ratio = shares after for each share before
  dividend  amount = rupees a share
  rights    ratio = new shares taken for each share held, amount = price paid for each new share
  merger    ratio = shares of new_symbol for each old share, amount = cash paid for each old share.
            The whole cost moves to the new shares; the cash counts as profit
  demerger  ratio = shares of new_symbol for each share held, cost_pct = the part of the cost that goes
            to them, as the company announces it
  real      a big fall that was only a fall: nothing changes, and it is not asked about again

`books` says where it counts: paper, portfolio or both. An entry the paper desk already used cannot be
dropped, because its shares and cash were changed by it.
"""
from __future__ import annotations

import json
import math
import re
import uuid
from datetime import datetime

import pandas as pd

from ..config import Settings
from ..files import guarded, write_text
from .store import Store

KINDS = ("shares", "dividend", "rights", "merger", "demerger", "real")
BOOKS = ("paper", "portfolio")
_SYM = re.compile(r"^[A-Z0-9&._-]{1,30}$")


class ActionError(ValueError):
    pass


def _path(st: Settings):
    return Store(st.data_dir).manual / "actions.json"


def load(st: Settings, book: str | None = None) -> list[dict]:
    p = _path(st)
    rows = json.loads(p.read_text(encoding="utf-8")) if p.exists() else []
    return sorted((r for r in rows if book is None or book in r["books"]), key=lambda r: r["ex_date"])


def _number(raw: dict, key: str, low: float, high: float, strict: bool = True) -> float:
    try:
        v = float(raw.get(key))
    except (TypeError, ValueError):
        raise ActionError(f"{key} must be a number") from None
    if not math.isfinite(v) or v > high or v < low or (strict and v == low):
        raise ActionError(f"{key} must be {'above' if strict else 'at least'} {low:g} and at most {high:g}")
    return v


@guarded("actions")
def add(st: Settings, raw: dict) -> dict:
    kind, sym = raw.get("kind"), str(raw.get("symbol", "")).strip().upper()
    if kind not in KINDS:
        raise ActionError(f"kind must be one of {', '.join(KINDS)}")
    if not _SYM.match(sym):
        raise ActionError("symbol is required, e.g. TCS")
    try:
        ex = str(datetime.strptime(str(raw.get("ex_date")), "%Y-%m-%d").date())
    except ValueError:
        raise ActionError("ex_date must be YYYY-MM-DD") from None
    source = str(raw.get("source", "")).strip()
    if len(source) < 3:
        raise ActionError("Say where you know it from, e.g. the company's letter")
    books = [b for b in BOOKS if b in (raw.get("books") or BOOKS)]
    if not books:
        raise ActionError("books must be paper, portfolio or both")
    r = {"id": uuid.uuid4().hex[:8], "symbol": sym, "kind": kind, "ex_date": ex, "books": books, "source": source[:300],
         "entered": datetime.now().isoformat(timespec="seconds")}
    if kind in ("shares", "rights", "merger", "demerger"):
        r["ratio"] = _number(raw, "ratio", 0, 1000)
    if kind in ("dividend", "rights"):
        r["amount"] = _number(raw, "amount", 0, 1e6)
    if kind == "merger":
        r["amount"] = _number({"amount": 0, **{k: v for k, v in raw.items() if v is not None}}, "amount", 0, 1e6, strict=False)
    if kind == "demerger":
        r["cost_pct"] = _number(raw, "cost_pct", 0, 99.9)
    if kind in ("merger", "demerger"):
        r["new_symbol"] = str(raw.get("new_symbol") or "").strip().upper()
        if not _SYM.match(r["new_symbol"]) or r["new_symbol"] == sym:
            raise ActionError("new_symbol must be the symbol of the new share")
    rows = load(st)
    if any((x["symbol"], x["ex_date"], x["kind"]) == (sym, ex, kind) and set(x["books"]) & set(books) for x in rows):
        raise ActionError(f"{sym} already has a {kind} on {ex}. Drop that one first")
    write_text(_path(st), json.dumps(rows + [r], indent=1), encoding="utf-8")
    return r


@guarded("actions")
def drop(st: Settings, entry_id: str) -> dict:
    from ..paper.desk import load as desk
    rows = load(st)
    r = next((x for x in rows if x["id"] == entry_id), None)
    if r is None:
        raise ActionError(f"No entry {entry_id!r}")
    led = desk(st, create=False) or {"positions": []}
    if any(a.get("entry") == entry_id for p in led["positions"] for a in p.get("actions", [])):
        raise ActionError("The paper desk has already used this entry, so it stays on record")
    write_text(_path(st), json.dumps([x for x in rows if x["id"] != entry_id], indent=1), encoding="utf-8")
    return r


UNEXPLAINED_DROP = 0.90


def unexplained_drops(st: Settings, bars: pd.DataFrame, actions: pd.DataFrame, since) -> list[dict]:
    """Days a stock opened 10% or more below its last close with nothing listed or entered within 3 days.
    That can be a demerger or rights issue nobody recorded, which would make profit and loss wrong."""
    if bars.empty:
        return []
    known = {(r.symbol, r.ex_date) for r in actions.itertuples()} | {(r["symbol"], pd.Timestamp(r["ex_date"])) for r in load(st)}
    by: dict[str, list] = {}
    for s, d in known:
        by.setdefault(s, []).append(d)
    b = bars.sort_values(["symbol", "date"])
    gap = b["open"] / b.groupby("symbol")["close"].shift()
    hit = b[(gap <= UNEXPLAINED_DROP + 1e-9) & (b["date"] > pd.Timestamp(since))].assign(gap=gap)
    return [{"symbol": r.symbol, "date": str(r.date.date()), "pct": (r.gap - 1) * 100} for r in hit.itertuples()
            if not any(abs((r.date - d).days) <= 3 for d in by.get(r.symbol, ()))]
