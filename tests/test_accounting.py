"""The event list and the one sum. Numbers worked out by hand."""
import json
import random
from decimal import Decimal as D

import pytest

from tradeos.accounting import desk as accounts
from tradeos.accounting import ledger
from tradeos.accounting.book import replay
from tradeos.accounting.ledger import Event, LedgerError
from tradeos.paper import desk

from test_borrowed import add_days, st  # noqa: F401
from test_safety import holding

START = Event("deposit", "2025-01-01", "start", amount="100000.00")
BUY = Event("buy", "2025-01-02", "A:buy", "ACME", "A", qty="100", amount="10000.00", fee="10.00")
SELL = Event("sell", "2025-02-03", "A:sell", "ACME", "A", qty="100", amount="12000.00", fee="20.00")


def adds_up(b):
    cost = sum((x.cost for x in b.held), D(0))
    assert abs(b.cash + b.receivable + cost - (b.deposits + b.realised + b.dividends)) < D("0.000001")
    return b


def book(st, *events, **kw):
    ledger.append(st, "t", list(events))
    return adds_up(replay(ledger.read(st, "t"), **kw))


def test_a_trade_by_hand(st):
    b = book(st, START, BUY)
    assert b.cash == D("89990.00") and b.lots["A"].cost == D("10010.00") and b.quantity("ACME") == 100
    assert b.equity({"ACME": 105}) == D("100490.00")
    b = book(st, SELL)
    assert b.cash == D("101970.00") and b.realised == D("1970.00") and b.fees == D("30.00") and not b.held


def test_the_same_event_twice_counts_once(st):
    book(st, START, BUY)
    r = ledger.append(st, "t", [START, BUY])
    assert r == {"added": [], "conflicts": []} and len(ledger.read(st, "t")) == 2
    r = ledger.append(st, "t", [Event("buy", "2025-01-02", "A:buy", "ACME", "A", qty="200", amount="10000.00", fee="10.00")])
    assert r["conflicts"][0]["key"] == "A:buy" and book(st).quantity("ACME") == 100      # the first record stands


def test_a_reversal_restores_exactly(st):
    before = book(st, START, BUY)
    book(st, SELL)
    sale = ledger.read(st, "t")[-1]
    ledger.reverse(st, "t", sale.id, "the sale price was wrong")
    after = adds_up(replay(ledger.read(st, "t")))
    assert after == before and len(ledger.read(st, "t")) == 4                            # nothing was removed
    with pytest.raises(LedgerError):
        ledger.reverse(st, "t", sale.id, "again")
    book(st, Event("sell", "2025-02-03", "A:sell:2", "ACME", "A", qty="100", amount="11900.00", fee="20.00"))


def test_what_was_known_when(st, monkeypatch):
    book(st, START, BUY, SELL)
    ev = ledger.read(st, "t")
    assert replay(ev, as_of="2025-01-31").quantity("ACME") == 100
    late = [Event(**{**e.__dict__, "recorded_at": f"2025-0{i}-10"}) for i, e in enumerate(ev, 1)]
    assert replay(late, known_at="2025-02-28").quantity("ACME") == 100 and not replay(late).held


def test_split_dividend_and_a_fraction_by_hand(st):
    """15 shares at 100. Dividend of 4 a share, then a 3:2 split: 22.5 shares, and the half share is paid at 70."""
    b = book(st, START, Event("buy", "2025-01-02", "A:buy", "ACME", "A", qty="15", amount="1500.00"),
             Event("split", "2025-01-10", "A:split", "ACME", ratio="1.5", amount="35.00"),
             Event("dividend", "2025-01-10", "A:div", "ACME", per_share="4"),
             Event("buy", "2025-01-10", "B:buy", "ACME", "B", qty="10", amount="700.00"))
    assert b.lots["A"].qty == 22 and b.receivable == D("60.00")                          # not on the shares bought that day
    assert b.lots["B"].qty == 10 and b.lots["B"].dividends == 0
    assert round(b.realised, 2) == D("1.67")                                             # 35 for a half share that cost 33.33
    div = next(e for e in ledger.read(st, "t") if e.type == "dividend")
    b = book(st, Event("dividend_paid", "2025-02-01", "A:paid", "ACME", amount="54.00", refers_to=div.id))
    assert b.receivable == 0 and b.dividends == D("54.00") and b.cash == D("97889.00")   # 10% tax taken off


def test_oldest_shares_go_first(st):
    b = book(st, START, Event("buy", "2025-01-02", "1", "ACME", qty="10", amount="1000.00"),
             Event("buy", "2025-01-03", "2", "ACME", qty="10", amount="2000.00"),
             Event("sell", "2025-01-06", "3", "ACME", qty="15", amount="3000.00"))
    assert b.realised == D("1000.00") and b.quantity("ACME") == 5 and b.lots["2"].cost == D("1000.00")


def test_a_list_that_does_not_add_up_is_refused(st):
    book(st, START, BUY)
    for bad in (Event("sell", "2025-01-03", "x", "ACME", qty="101", amount="1.00"),
                Event("sell", "2025-01-01", "x", "ACME", qty="1", amount="1.00"),             # before it was bought
                Event("reversal", "2025-01-02", "x", refers_to="E9"),
                Event("dividend_paid", "2025-01-03", "x", "ACME", amount="1.00", refers_to="E1"),
                Event("bonus", "2025-01-03", "x")):
        with pytest.raises(LedgerError):
            ledger.append(st, "t", [bad])
    assert len(ledger.read(st, "t")) == 2


def test_a_line_changed_by_hand_is_noticed(st):
    book(st, START, BUY)
    p = ledger._path(st, "t")
    p.write_text(p.read_text().replace("10000.00", "9000.00"))
    with pytest.raises(LedgerError, match="line 2"):
        ledger.read(st, "t")


# ---- the paper desk --------------------------------------------------------------------------

def same(st):
    """The desk's own numbers against the sum of its events."""
    led = desk.load(st)
    b = adds_up(replay(ledger.read(st, accounts.book_name(led))))
    held = {p["id"]: p for p in led["positions"] if p["status"] == "open"}
    assert {x.id: float(x.qty) for x in b.held} == {k: p["qty"] for k, p in held.items()}
    assert float(b.cash) == pytest.approx(led["cash"], abs=0.05 * max(1, len(b.lots)))
    for p in led["positions"]:
        if p["status"] == "closed":
            assert float(b.lots[p["id"]].realised) == pytest.approx(p["pnl"], abs=0.05)
    return led, b


def test_every_desk_trade_is_in_the_list(st):
    holding(st)
    same(st)
    add_days(st, [("BANKA", "2025-01-02", 99, 99, 79, 80)])
    desk.update(st)
    led, b = same(st)
    assert led["positions"][0]["status"] == "closed" and not b.held


def test_a_confirmed_split_reaches_the_list_once(st):
    pos = holding(st)
    add_days(st, [("BANKA", "2025-01-02", 67, 68, 66, 67)])
    desk.resolve(st, pos["id"], "split", 1.5, "2025-01-02")
    desk.update(st)
    led, b = same(st)
    kinds = [e.type for e in ledger.read(st, accounts.book_name(led))]
    assert kinds == ["deposit", "buy", "split"] and float(b.held[0].qty) == int(pos["qty"] * 1.5)


def test_an_older_desk_file_is_read_in(st):
    holding(st)
    led = desk.load(st)
    for p in led["positions"]:
        for k in ("bought_qty", "buy_value"):
            p.pop(k)
    ledger._path(st, accounts.book_name(led)).unlink()
    desk._path(st).write_text(json.dumps(led))
    accounts.sync(st, desk.load(st))
    led, b = same(st)
    assert b.held[0].qty == led["positions"][0]["qty"]
    add_days(st, [("BANKA", "2025-01-02", 67, 68, 66, 67)])         # and a split after that is still counted
    desk.resolve(st, led["positions"][0]["id"], "split", 1.5, "2025-01-02")
    same(st)


def test_a_save_cut_off_before_the_list_heals(st, monkeypatch):
    def full(*a, **k):
        raise OSError("disk full")
    monkeypatch.setattr(ledger, "write_text", full)
    holding(st)                                                    # the desk itself keeps working
    assert not ledger.read(st, accounts.book_name(desk.load(st)))
    monkeypatch.undo()
    desk.save(st, desk.load(st))
    same(st)


def test_a_reset_desk_starts_a_new_book(st, monkeypatch):
    holding(st)
    old = accounts.book_name(desk.load(st))
    led = {**desk.load(st), "created": "2031-01-01T00:00:00"}
    assert accounts.book_name(led) != old and ledger.read(st, old)


def test_random_trading_always_agrees(st):
    """Forty days of random orders, prices and splits: both ways of counting stay together."""
    rng, price = random.Random(3), {"BANKA": 100.0, "BANKB": 200.0, "ITA": 50.0, "ITB": 80.0}
    from tradeos.data import sessions
    for d in sessions.load(st).between("2025-01-01", "2025-02-28"):
        for s in price:
            if rng.random() < 0.25:
                desk.place_buy(st, s, ignore_stale=True)
        for p in list(desk._open(desk.load(st))):
            if rng.random() < 0.2 and not any(o["position_id"] == p["id"] for o in desk._pending(desk.load(st), "sell")):
                desk.place_sell(st, p["id"])
        rows = []
        for s in price:
            f = rng.choice([0.5, 1 / 1.5]) if rng.random() < 0.05 else 1.0
            o = price[s] * f * (1 + rng.gauss(0, 0.01))
            price[s] = o * (1 + rng.gauss(0, 0.04))
            rows.append((s, str(d), o, max(o, price[s]) * 1.01, min(o, price[s]) * 0.99, price[s]))
        add_days(st, rows + [("NIFTYBEES", str(d), 130, 130, 130, 130)])
        for p in desk._open(desk.update(st)["ledger"]):
            h = p.get("hold")
            if h:
                desk.resolve(st, p["id"], "split", 2 if h["factor"] < 0.6 else 1.5, str(d))
        led, b = same(st)
    kinds = [e.type for e in ledger.read(st, accounts.book_name(led))]
    assert kinds.count("sell") >= 8 and kinds.count("split") >= 1
    closes = {p["symbol"]: p["last_close"] for p in desk._open(led)}
    assert float(b.equity(closes)) == pytest.approx(led["equity"][-1]["equity"], abs=1.0)


def test_the_backtester_agrees_with_the_same_sum():
    """Every made-up backtest trade, replayed as events, ends with the engine's own cash."""
    from tradeos.config import load_settings
    from tradeos.runs import _demo_inputs, build_backtester
    st = load_settings()
    prices, universe, divs, _ = _demo_inputs()
    bt = build_backtester(st, prices, universe, divs)
    res = bt.run("2018-01-01", "2020-12-31")
    ev = [Event("deposit", "2018-01-01", "start", amount=str(bt.capital), id="E0")]
    for i, t in enumerate(res.trades.itertuples()):
        buy, sell = D(str(t.qty)) * D(str(t.entry_price)), D(str(t.qty)) * D(str(t.exit_price))
        ev += [Event("buy", str(t.entry_date), f"{i}:b", t.symbol, str(i), str(t.qty), str(buy), id=f"B{i}"),
               Event("sell", str(t.exit_date), f"{i}:s", t.symbol, str(i), str(t.qty), str(sell + D(str(t.dividends))), str(t.costs), id=f"S{i}")]
    b = adds_up(replay(ev))
    assert len(res.trades) > 50
    assert float(b.cash) == pytest.approx(res.equity["equity"].iloc[-1], abs=0.05 * len(res.trades))
