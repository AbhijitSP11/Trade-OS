"""The append-only list of events behind a book of holdings.

One file per book, data/store/ledger/<book>.jsonl, one event per line. A line is never changed or
removed: a mistake is taken back with a reversal event, which names the event it cancels. Every line
carries the hash of the one before it, so a change made outside this module is noticed.

Two dates per event: `day` is when it counts (a trade date, an ex-date), `recorded_at` is when it was
written down. A price that arrives late gives an old `day` and a new `recorded_at`.
`key` says what the event is ("P2:buy"): writing the same key twice has no effect.
Amounts are rupees to the paisa, kept as text so nothing is rounded on the way.
"""
from __future__ import annotations

import hashlib
import json
import re
from dataclasses import asdict, dataclass, replace
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path

from ..config import Settings
from ..data.store import Store
from ..files import locked, write_text

TYPES = ("deposit", "opening", "buy", "sell", "dividend", "dividend_paid", "split", "rights", "merger", "demerger", "correction", "settlement",
         "reversal")
CONTENT = ("type", "day", "symbol", "lot", "qty", "amount", "fee", "ratio", "per_share", "refers_to", "new_symbol", "new_lot", "note")


class LedgerError(ValueError):
    pass


def money(x) -> str:
    return str(Decimal(str(x)).quantize(Decimal("0.01")))


@dataclass(frozen=True)
class Event:
    type: str
    day: str                   # YYYY-MM-DD, when it counts
    key: str                   # what it is; the same key is never recorded twice
    symbol: str = ""
    lot: str = ""              # the purchase it belongs to; empty = oldest first
    qty: str = ""              # shares
    amount: str = ""           # rupees: deposit, trade value, dividend received, cash paid for a fraction
    fee: str = ""              # rupees of costs, never included in amount
    ratio: str = ""            # split or bonus: shares after for each share before
    per_share: str = ""        # dividend, rupees a share
    new_symbol: str = ""       # merger, demerger: the share received
    new_lot: str = ""          # demerger: the holding it goes into; per_share is then the part of the cost, 0 to 1
    refers_to: str = ""        # reversal or dividend_paid: the event's id
    note: str = ""
    source: str = ""           # who says so: desk, statement, upstox, you
    id: str = ""
    recorded_at: str = ""
    prev: str = ""
    hash: str = ""

    def content(self) -> dict:
        return {k: getattr(self, k) for k in CONTENT}


def _path(st: Settings, book: str) -> Path:
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,60}", book):
        raise LedgerError(f"{book!r} is not a book name")
    return Store(st.data_dir).store / "ledger" / f"{book}.jsonl"


def _hash(e: Event) -> str:
    body = {k: v for k, v in asdict(e).items() if k != "hash"}
    return hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest()[:24]


def read(st: Settings, book: str) -> list[Event]:
    p = _path(st, book)
    out: list[Event] = []
    for n, line in enumerate(p.read_text(encoding="utf-8").splitlines() if p.exists() else [], 1):
        e = Event(**json.loads(line))
        if e.prev != (out[-1].hash if out else "") or e.hash != _hash(e):
            raise LedgerError(f"{p.name} line {n} was changed after it was written. Restore a backup: tradeos restore")
        out.append(e)
    return out


def append(st: Settings, book: str, events: list[Event]) -> dict:
    """Add events that are not in the list yet. Returns what was added, and conflicts: events whose key
    is already there with other content. Nothing is written when the result would not add up.

    An event that was taken back stays taken back. Only when its content is different now is it added
    again, as key#2: that is how a wrong amount is corrected."""
    from .book import replay
    with locked(st.data_dir, "ledger"):
        have = read(st, book)
        by_key = {e.key: e for e in have}
        gone = {e.refers_to for e in have if e.type == "reversal"}
        added, conflicts = [], []
        for e in events:
            if e.type not in TYPES or not e.key or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", e.day):
                raise LedgerError(f"An event needs a known type, a key and a day: {e}")
            old, n = by_key.get(e.key), 1
            while f"{e.key}#{n + 1}" in by_key:
                n += 1
                old = by_key[f"{e.key}#{n}"]
            if old is not None and old.id in gone and old.content() != e.content():
                e = replace(e, key=f"{e.key}#{n + 1}")
            elif old is not None:
                if old.content() != e.content():
                    conflicts.append({"key": e.key, "recorded": old.content(), "now": e.content()})
                continue
            last = (have + added)[-1] if have or added else None
            e = replace(e, id=f"E{len(have) + len(added) + 1}", prev=last.hash if last else "",
                        recorded_at=datetime.now(timezone.utc).isoformat(timespec="seconds"))
            e = replace(e, hash=_hash(e))
            by_key[e.key] = e
            added.append(e)
        if added:
            replay(have + added)
            p = _path(st, book)
            p.parent.mkdir(parents=True, exist_ok=True)
            write_text(p, "".join(json.dumps(asdict(e), sort_keys=True) + "\n" for e in have + added), encoding="utf-8")
    return {"added": added, "conflicts": conflicts}


def reverse(st: Settings, book: str, event_id: str, why: str) -> Event:
    """Take one event back. The event stays in the list; the sums are as if it never happened."""
    if not why.strip():
        raise LedgerError("Say why the event is taken back")
    e = next((e for e in read(st, book) if e.id == event_id), None)
    if e is None:
        raise LedgerError(f"No event {event_id!r} in {book}")
    r = append(st, book, [Event("reversal", e.day, f"reverse:{e.id}", symbol=e.symbol, refers_to=e.id, note=why.strip(), source="you")])
    if not r["added"]:
        raise LedgerError(f"{event_id} was already taken back")
    return r["added"][0]
