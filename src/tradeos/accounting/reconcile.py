"""The old sums and the event list, side by side. Every difference is listed; none is rounded away.

The tolerances were fixed before the first comparison and are not to be widened to make one pass:
quantities, dates and the number of trades exactly; Rs 0.05 a position; Rs 1 for the whole book.
Dividends are the one difference that is expected: the desk's old sums never had them.
"""
from __future__ import annotations

from ..config import Settings
from ..data.store import Store
from . import desk as accounts
from . import ledger
from .book import replay
from .ledger import LedgerError

PER_POSITION = 0.05
PER_BOOK = 1.0


def _line(what: str, old, new, tolerance: float, explained: str = "") -> dict:
    exact = isinstance(old, str) or isinstance(new, str) or old is None or new is None
    diff = None if exact else round(float(new) - float(old), 4)
    ok = old == new if exact else abs(diff) <= tolerance + 1e-9
    return {"what": what, "old": old, "new": new, "difference": diff, "tolerance": tolerance, "ok": ok or bool(explained), "explained": "" if ok else explained}


def desk(st: Settings, led: dict | None = None) -> dict:
    from ..paper import desk as paper
    led = led or paper.load(st, create=False)
    if not led or not led["positions"]:
        return {"book": "paper desk", "compared": 0, "clean": None, "lines": [], "text": "Nothing to compare: the paper desk has made no trade yet"}
    try:
        conflicts = accounts.sync(st, led)["conflicts"]
        events = ledger.read(st, accounts.book_name(led))
        b = replay(events)
    except (LedgerError, OSError, ValueError) as e:
        return {"book": "paper desk", "compared": 0, "clean": False, "lines": [], "text": f"The event list cannot be used: {e}"}
    lines = [_line(f"{c['key']}, as first recorded", str(c["now"]), str(c["recorded"]), 0) for c in conflicts]
    lines.append(_line("holdings and closed trades", len(led["positions"]), len(b.lots), 0))
    by_lot = {(e.lot, e.type): e for e in events}
    for p in led["positions"]:
        name, x = f"{p['symbol']} ({p['id']})", b.lots.get(p["id"])
        if x is None:
            lines.append(_line(f"{name} is in the list", "yes", "no", 0))
            continue
        lines.append(_line(f"{name} stock", p["symbol"], x.symbol, 0))
        lines.append(_line(f"{name} quantity", 0 if p["status"] == "closed" else p["qty"], float(x.qty), 0))
        lines.append(_line(f"{name} bought on", p["entry_date"], x.opened, 0))
        if p["status"] == "closed":
            lines.append(_line(f"{name} closed on", p["exit_date"], x.closed, 0))
            lines.append(_line(f"{name} profit without dividends", p["pnl"], float(x.realised), PER_POSITION))
        else:
            basis = p["qty"] * p["entry_price"] + p["buy_cost"] - p.get("adjust_pnl", 0.0)
            lines.append(_line(f"{name} cost less money already got back", basis, float(x.cost - x.realised), PER_POSITION))
    lines.append(_line("cash", led["cash"], float(b.cash), PER_BOOK))
    closes = {}
    for p in paper._open(led):
        closes[p["symbol"]] = p["last_close"]
    lines.append(_line("total without dividends still due", led["equity"][-1]["equity"], float(b.equity(closes) - b.receivable), PER_BOOK))
    held_cost = float(sum(x.cost for x in b.held))
    lines.append(_line("cash + due + cost of holdings = capital + profit + dividends", float(b.deposits + b.realised + b.dividends),
                       float(b.cash + b.receivable) + held_cost, 0.01))
    # each day's cash as the desk wrote it that evening; a trade or split booked later changes days already written
    late = [d for p in led["positions"] for d in ([p["entry_date"], p.get("exit_date")] if p.get("recorded_late") else [])
            + [a["ex_date"] for a in p.get("actions", [])] + ([p["exit_date"]] if p.get("exit_reason") == "settlement" else []) if d]
    late += [e.day for (_, t), e in by_lot.items() if t == "dividend_paid"]
    cash_after = [(d, float(replay(events, as_of=d).cash)) for d in sorted({e.day for e in events})]
    i = 0
    for row in led["equity"][:-1]:
        while i + 1 < len(cash_after) and cash_after[i + 1][0] <= row["date"]:
            i += 1
        why = "a price, split or payment for an earlier day was booked later" if late and row["date"] >= min(late) else ""
        r = _line(f"cash on {row['date']}", row["cash"], cash_after[i][1], PER_BOOK, why)
        if not r["ok"] or r["explained"]:
            lines.append(r)
    bad = [x for x in lines if not x["ok"]]
    return {"book": "paper desk", "compared": len(led["positions"]), "clean": not bad, "lines": lines, "dividends": float(b.dividends), "receivable": float(b.receivable),
            "text": f"{len(led['positions'])} positions compared over {len(led['equity'])} days: " + ("all agree" if not bad else f"{len(bad)} differences")
            + (f". Dividends of Rs {float(b.dividends):,.2f} are only in the new sums" if b.dividends else "")}


def portfolio(st: Settings) -> dict:
    """Your statement as uploaded (old) and brought up to date (new). A changed quantity needs a reason."""
    from ..portfolio.research import load_snapshot, portfolio_report, snapshots
    store = Store(st.data_dir)
    snaps = snapshots(store)
    if not snaps:
        return {"book": "portfolio", "compared": 0, "clean": None, "lines": [], "text": "Nothing to compare: no holdings statement was uploaded"}
    h, _ = load_snapshot(store, snaps[-1])
    new = portfolio_report(st, use_events=True)["holdings"]
    lines = []
    for r in h.itertuples():
        mine = new[new["isin"].astype(str).str.startswith(r.isin)]
        why = "; ".join(n for x in mine["notes"] for n in x)
        main = mine[mine["isin"] == r.isin]
        lines.append(_line(f"{r.name} quantity", float(r.qty or 0), float(main["qty"].iloc[0]) if len(main) else None, 0, why))
        if r.cost_known:
            lines.append(_line(f"{r.name} cost", float(r.buy_value or 0), float(mine["cost"].fillna(0).sum()), PER_POSITION, why if "new shares taken" in why else ""))
    bad = [x for x in lines if not x["ok"]]
    n = sum(bool(x["explained"]) for x in lines)
    return {"book": "portfolio", "compared": len(h), "clean": not bad, "lines": lines, "dividends": float(new["dividends_since"].sum()),
            "text": f"{len(h)} holdings of the {snaps[-1]} statement compared: " + ("all agree" if not bad else f"{len(bad)} differences")
            + (f", {n} changed for a reason that is given" if n else "")}


def everything(st: Settings) -> list[dict]:
    return [desk(st), portfolio(st)]
