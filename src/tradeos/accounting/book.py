"""Cash, holdings, cost and profit, added up from a list of events. The only place this sum is done.

Same events in, same numbers out: nothing is read from disk and no price is needed, except to value
what is still held. Order within one day: what the company did (dividend, then split), then buys, then
sells. So a dividend goes to the shares held before the ex-date.

  cost      what the shares held now cost, fees included
  realised  money from closed shares minus what they cost, fees included
  dividends counted on the ex-date; the money is `receivable` until it is confirmed as paid
and always: cash + receivable + cost of what is held = deposits + realised + dividends
"""
from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal

from .ledger import Event, LedgerError

ORDER = {"deposit": 0, "opening": 0, "dividend": 1, "split": 2, "rights": 2, "merger": 2, "demerger": 2, "correction": 3, "dividend_paid": 3, "buy": 4, "sell": 5, "settlement": 5}
ZERO, PAISA = Decimal(0), Decimal("0.01")


def _d(x: str) -> Decimal:
    return Decimal(x) if x else ZERO


@dataclass
class Lot:
    id: str
    symbol: str
    opened: str
    qty: Decimal
    cost: Decimal
    realised: Decimal = ZERO
    dividends: Decimal = ZERO
    closed: str = ""


@dataclass
class Book:
    cash: Decimal = ZERO
    deposits: Decimal = ZERO
    receivable: Decimal = ZERO
    fees: Decimal = ZERO
    lots: dict[str, Lot] = field(default_factory=dict)

    @property
    def held(self) -> list[Lot]:
        return [x for x in self.lots.values() if x.qty > 0]

    @property
    def realised(self) -> Decimal:
        return sum((x.realised for x in self.lots.values()), ZERO)

    @property
    def dividends(self) -> Decimal:
        return sum((x.dividends for x in self.lots.values()), ZERO)

    def quantity(self, symbol: str) -> Decimal:
        return sum((x.qty for x in self.held if x.symbol == symbol), ZERO)

    def value(self, closes: dict[str, float]) -> Decimal:
        """What the shares held are worth. Every held stock needs a price; a missing one is an error."""
        missing = sorted({x.symbol for x in self.held if not closes.get(x.symbol)})
        if missing:
            raise LedgerError(f"No price for {', '.join(missing)}")
        return sum((x.qty * Decimal(str(closes[x.symbol])) for x in self.held), ZERO).quantize(PAISA)

    def equity(self, closes: dict[str, float]) -> Decimal:
        return self.cash + self.receivable + self.value(closes)


def replay(events: list[Event], as_of: str | None = None, known_at: str | None = None) -> Book:
    """Add the list up. as_of: only what counted by that day. known_at: only what was written down by then."""
    ids = {e.id: e for e in events}
    seen = [e for e in events if known_at is None or e.recorded_at <= known_at]
    gone: set[str] = set()
    for e in seen:
        if e.type == "reversal":
            target = ids.get(e.refers_to)
            if target is None or target.type == "reversal" or target.id in gone:
                raise LedgerError(f"{e.key}: there is nothing to take back")
            gone.add(target.id)
    live = [e for e in seen if e.type != "reversal" and e.id not in gone and (as_of is None or e.day <= as_of)]
    b, accrued = Book(), {}
    for _, e in sorted(enumerate(live), key=lambda x: (x[1].day, ORDER[x[1].type], x[0])):
        _apply(b, e, accrued)
    return b


def _apply(b: Book, e: Event, accrued: dict[str, dict[str, Decimal]]) -> None:
    amount, fee, qty = _d(e.amount), _d(e.fee), _d(e.qty)
    b.fees += fee
    if e.type == "deposit":
        b.cash += amount
        b.deposits += amount
    elif e.type in ("buy", "opening"):
        lot = e.lot or e.key
        if lot in b.lots or qty <= 0 or amount < 0:
            raise LedgerError(f"{e.key}: a purchase needs its own lot and a quantity")
        b.lots[lot] = Lot(lot, e.symbol, e.day, qty, amount + fee)
        if e.type == "opening":          # held before the list starts: money came in and went straight into it
            b.deposits += amount + fee
        else:
            b.cash -= amount + fee
    elif e.type in ("sell", "settlement"):
        b.cash += amount - fee
        left = qty
        lots = [x for x in b.held if x.symbol == e.symbol and e.lot in ("", x.id)]
        if qty <= 0 or sum((x.qty for x in lots), ZERO) < qty:
            raise LedgerError(f"{e.key}: more shares of {e.symbol} sold on {e.day} than were held")
        for x in sorted(lots, key=lambda x: x.opened):
            take = min(left, x.qty)
            if take <= 0:
                break
            cost = x.cost * take / x.qty
            x.realised += (amount - fee) * take / qty - cost
            x.qty, x.cost, left = x.qty - take, x.cost - cost, left - take
            if x.qty == 0:
                x.closed = e.day
    elif e.type in ("split", "merger"):
        if _d(e.ratio) <= 0:
            raise LedgerError(f"{e.key}: the shares after for each share before are missing")
        lots = _lots(b, e)
        if amount and len(lots) != 1:
            raise LedgerError(f"{e.key}: money for a part of a share belongs to one holding")
        b.cash += amount
        for x in lots:
            _whole(x, x.qty * _d(e.ratio), amount)
            x.closed = "" if x.qty else e.day
            x.symbol = e.new_symbol or x.symbol
    elif e.type == "rights":             # new shares join the holding at the price paid for them
        lots = _lots(b, e)
        if len(lots) != 1 or qty <= 0:
            raise LedgerError(f"{e.key}: rights need one holding and the shares taken")
        b.cash -= amount + fee
        lots[0].qty += qty
        lots[0].cost += amount + fee
    elif e.type == "demerger":           # the old shares stay; a part of their cost moves to the new ones
        lots, part = _lots(b, e), _d(e.per_share)
        if len(lots) != 1 or not 0 < part < 1 or not e.new_symbol or not e.new_lot or e.new_lot in b.lots or _d(e.ratio) <= 0:
            raise LedgerError(f"{e.key}: a demerger needs one holding, the new share, its ratio and its part of the cost")
        b.cash += amount
        x, moved = lots[0], lots[0].cost * part
        x.cost -= moved
        new = b.lots[e.new_lot] = Lot(e.new_lot, e.new_symbol, x.opened, ZERO, moved)
        _whole(new, x.qty * _d(e.ratio), amount)
    elif e.type == "dividend":
        accrued[e.id] = {x.id: (x.qty * _d(e.per_share)).quantize(PAISA) for x in _lots(b, e)}
        for lot, due in accrued[e.id].items():
            b.lots[lot].dividends += due
            b.receivable += due
    elif e.type == "dividend_paid":
        due = accrued.pop(e.refers_to, None)
        total = sum(due.values(), ZERO) if due else ZERO
        if not total:
            raise LedgerError(f"{e.key}: no dividend is due for that")
        b.receivable -= total
        b.cash += amount
        for lot, part in due.items():    # tax taken off, or a different amount than announced
            b.lots[lot].dividends += (amount - total) * part / total
    elif e.type == "correction":
        b.cash += amount
        if e.lot:
            x = b.lots.get(e.lot)
            if x is None or x.qty + qty < 0:
                raise LedgerError(f"{e.key}: no such holding to correct")
            x.qty += qty
            x.realised += amount
        else:
            b.deposits += amount


def _whole(x: Lot, exact: Decimal, amount: Decimal) -> None:
    """Only whole shares are given out; the rest is paid in money, as if that part was sold. Less than one
    share with no money paid stays a part, so nothing disappears."""
    whole = Decimal(int(exact + Decimal("0.000001")))
    if amount:
        cost = x.cost * max(exact - whole, ZERO) / exact
        x.realised += amount - cost
        x.cost -= cost
    x.qty = whole if whole or amount else exact


def _lots(b: Book, e: Event) -> list[Lot]:
    return [x for x in b.held if x.symbol == e.symbol and e.lot in ("", x.id)]
