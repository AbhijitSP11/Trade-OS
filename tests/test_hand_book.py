"""Twelve trades worked out by hand, and both ways of adding up must give the same rupees.

The expected money is written out here from the published charges, not taken from the app's own cost
code: STT 0.1% each way, stamp duty 0.015% on buying, NSE 0.0030699%, SEBI 0.0001%, IPFT 0.0000001%,
GST 18% on those three, and Rs 12.50 + GST for each sale. The desk fills 0.1% worse than the price.
Every stock is bought at an open of 100, so at 100.10; the stop is 93.093 and the target 120.12.
"""
import pandas as pd
import pytest

from tradeos.accounting import ledger, reconcile
from tradeos.accounting import desk as accounts
from tradeos.accounting.book import replay
from tradeos.data import entered, sessions
from tradeos.data.store import Store
from tradeos.paper import desk

from test_actions import nse
from test_borrowed import add_days, st  # noqa: F401

BUY, STOP, TARGET = 100.10, 93.093, 120.12
LEVY = (0.000030699 + 0.000001 + 0.000000001) * 1.18


def buy_fee(value):
    return value * (0.001 + 0.00015 + LEVY)


def sell_fee(value):
    return value * (0.001 + LEVY) + 14.75


def profit(qty, sold_qty, price, other=0.0):
    """Bought qty at 100.10, sold sold_qty at price less 0.1%, plus anything else received."""
    got = sold_qty * price * 0.999
    return got - sell_fee(got) - qty * BUY - buy_fee(qty * BUY) + other


# What each stock does. Day 1 is the day it is bought. (day, open, high, low, close); other days are flat at the last close.
FLAT = (1, 100, 101, 99, 100)
STORY = {
    "STOPPED": [FLAT, (3, 95, 96, 90, 92)],                         # 1  falls through the stop: sold at 93.093
    "GAPDOWN": [FLAT, (3, 91, 92, 90, 91)],                         # 2  opens below the stop: sold at the open, 91
    "TARGET": [FLAT, (3, 110, 125, 109, 118)],                      # 3  reaches the target: sold at 120.12
    "GAPUP": [FLAT, (3, 110, 112, 109, 112), (4, 125, 126, 124, 125)],   # 4  opens above it: sold at the open, 125
    "TIMEUP": [FLAT],                                               # 5  forty sessions: sold at the close, 100
    "MANUAL": [FLAT, (5, 104, 105, 103, 104)],                      # 6  your own sale at the open of day 5, 104
    "PAYER": [FLAT, (4, 98, 99, 97, 98)],                           # 7  Rs 2 dividend on day 4, 0.2 a share withheld, your sale on day 6 at 98
    "BONUS": [FLAT, (4, 50, 51, 49, 50), (6, 55, 62, 54, 61)],      # 8  1:1 bonus on day 4: target is 60.06
    "SPLIT": [FLAT, (4, 20, 20.5, 19.5, 20), (6, 19, 19.2, 17, 18)],     # 9  1:5 split on day 4: stop is 18.6186
    "ODDBONUS": [FLAT, (4, 66.67, 67, 66, 66.67)],                  # 10 1:2 bonus on day 4 with half a share left over, your sale on day 6
    "HALTED": [FLAT, (8, 96, 97, 95, 96)],                          # 11 no trading on days 3 to 7, your sale on day 9
    "GONE": [FLAT],                                                 # 12 never trades again after day 2, Rs 40 a share paid
}
BATCHES = [["STOPPED", "GAPDOWN", "TARGET", "GAPUP"], ["MANUAL", "PAYER", "BONUS", "SPLIT"], ["ODDBONUS", "HALTED", "GONE", "TIMEUP"]]
SILENT = {"HALTED": set(range(3, 8)), "GONE": set(range(3, 200))}
SELL_ON = {"MANUAL": 5, "PAYER": 6, "ODDBONUS": 6, "HALTED": 9}
LAST_DAY = [6, 8, 42]


@pytest.fixture()
def done(st):
    manual = Store(st.data_dir).manual
    rows = "\n".join(f"{s},Industry {i},{s},EQ,X{i}" for i, s in enumerate(STORY))
    (manual / "ind_nifty500list.csv").write_text("Company Name,Industry,Symbol,Series,ISIN Code\n" + rows + "\n")
    days = [str(d) for d in sessions.load(st).between("2025-01-01", "2025-12-31")]
    add_days(st, [(s, d, 100, 101, 99, 100) for s in STORY for d in ("2024-12-30", "2024-12-31")])
    start, checked = 0, []
    for batch, last in zip(BATCHES, LAST_DAY):
        day_of = {n: days[start + n - 1] for n in range(1, last + 1)}
        if "BONUS" in batch:
            nse(st, ("BONUS", day_of[4], "bonus", 2), ("SPLIT", day_of[4], "split", 5), ("PAYER", day_of[4], "dividend", 2))
        if "ODDBONUS" in batch:
            entered.add(st, {"symbol": "ODDBONUS", "kind": "shares", "ex_date": day_of[4], "ratio": 1.5, "source": "company letter"})
        for s in batch:
            assert desk.place_buy(st, s, ignore_stale=True)["status"] == "pending"
        for n in range(1, last + 1):
            for s in batch:
                p = next((p for p in desk._open(desk.load(st)) if p["symbol"] == s), None)
                if SELL_ON.get(s) == n:
                    desk.place_sell(st, p["id"])
            bars = [("NIFTYBEES", day_of[n], 130, 130, 130, 130)]
            for s in batch:
                told = [b for b in STORY[s] if b[0] <= n]
                b = told[-1]
                if n not in SILENT.get(s, ()):
                    bars.append((s, day_of[n], *(b[1:] if b[0] == n else (b[4],) * 4)))
            # stocks of the other batches keep trading quietly, so only the story's own silences are silences
            bars += [(s, day_of[n], 100, 101, 99, 100) for s in STORY if s not in batch and BATCHES.index(next(x for x in BATCHES if s in x)) > BATCHES.index(batch)]
            add_days(st, bars)
            led = desk.update(st)["ledger"]
            halted = next((p for p in desk._open(led) if p["symbol"] == "HALTED" and p.get("waiting_for")), None)
            if halted and n == 8:
                desk.confirm_no_trade(st, halted["id"])
            r = reconcile.desk(st)                     # every evening, not only at the end
            assert r["clean"], [x for x in r["lines"] if not x["ok"]]
            checked.append(day_of[n])
        if "GONE" in batch:
            p = next(p for p in desk._open(desk.load(st)) if p["symbol"] == "GONE")
            assert p["stopped_since"] == day_of[2]
            desk.settle(st, p["id"], 40, day_of[30], "delisting offer")
        if "PAYER" in batch:
            due = desk.dividends_due(st, desk.load(st))
            assert [d["symbol"] for d in due] == ["PAYER"]
            desk.dividend_paid(st, due[0]["event"], due[0]["amount"] * 0.9, day_of[last])
        assert not desk._open(desk.load(st))
        start += last
    assert len(checked) == sum(LAST_DAY)
    return st


def test_twelve_trades_both_ways_to_the_rupee(done):
    st = done
    led = desk.load(st)
    b = replay(ledger.read(st, accounts.book_name(led)))
    p = {x["symbol"]: x for x in led["positions"]}
    q = {s: x["bought_qty"] for s, x in p.items()}
    assert q["STOPPED"] == 2594                       # 260,000 / 1.0011874 / 100.10, whole shares only
    odd = q["ODDBONUS"] * 1.5
    assert odd != int(odd), "pick prices that leave half a share"
    expected = {
        "STOPPED": profit(q["STOPPED"], q["STOPPED"], STOP),
        "GAPDOWN": profit(q["GAPDOWN"], q["GAPDOWN"], 91),
        "TARGET": profit(q["TARGET"], q["TARGET"], TARGET),
        "GAPUP": profit(q["GAPUP"], q["GAPUP"], 125),
        "TIMEUP": profit(q["TIMEUP"], q["TIMEUP"], 100),
        "MANUAL": profit(q["MANUAL"], q["MANUAL"], 104),
        "PAYER": profit(q["PAYER"], q["PAYER"], 98),
        "BONUS": profit(q["BONUS"], 2 * q["BONUS"], TARGET / 2),
        "SPLIT": profit(q["SPLIT"], 5 * q["SPLIT"], STOP / 5),
        "ODDBONUS": profit(q["ODDBONUS"], int(odd), 66.67, other=0.5 * 100 / 1.5),
        "HALTED": profit(q["HALTED"], q["HALTED"], 96),
        "GONE": q["GONE"] * 40 - q["GONE"] * BUY - buy_fee(q["GONE"] * BUY),
    }
    assert len(expected) == len(p) == 12
    for s, want in expected.items():
        old, new = p[s]["pnl"], float(b.lots[p[s]["id"]].realised)
        assert old == pytest.approx(want, abs=0.06), s         # paise: each fee is rounded once
        assert new == pytest.approx(want, abs=0.06), s
    dividend = q["PAYER"] * 2 * 0.9
    assert float(b.dividends) == pytest.approx(dividend, abs=0.01) and b.receivable == 0
    total = 1_300_000 + sum(expected.values()) + dividend
    assert led["cash"] == pytest.approx(total, abs=1.0) and float(b.cash) == pytest.approx(total, abs=1.0)
    reasons = {s: x["exit_reason"] for s, x in p.items()}
    assert reasons == {"STOPPED": "stop", "GAPDOWN": "stop_gap", "TARGET": "target", "GAPUP": "target_gap", "TIMEUP": "time", "MANUAL": "manual",
                       "PAYER": "manual", "BONUS": "target", "SPLIT": "stop", "ODDBONUS": "manual", "HALTED": "manual", "GONE": "settlement"}


def test_the_page_can_go_back_to_the_old_sums(done):
    st = done
    new = desk.view(st)
    st.raw["accounting"] = {"use_events": False}
    old = desk.view(st)
    assert new["accounting"]["source"] == "events" and old["accounting"]["source"] == "desk"
    gap = {n["symbol"]: n["pnl"] - o["pnl"] for n, o in zip(new["closed"], old["closed"])}
    payer = gap.pop("PAYER")
    assert all(abs(g) <= 0.05 for g in gap.values()) and payer == pytest.approx(next(x["dividends"] for x in new["closed"] if x["symbol"] == "PAYER"), abs=0.05)
    st.raw["accounting"] = {"use_events": True}
    assert desk.view(st) == new                                # and forward again, nothing lost


def test_a_wrong_number_is_found_and_the_page_falls_back(done):
    st = done
    led = desk.load(st)
    p = next(x for x in led["positions"] if x["symbol"] == "MANUAL")
    p["pnl"] += 0.10
    r = reconcile.desk(st, led)
    assert not r["clean"] and [x["what"] for x in r["lines"] if not x["ok"]] == [f"MANUAL ({p['id']}) profit without dividends"]
    led = desk.load(st)
    led["cash"] += 5
    led["equity"][-1]["equity"] += 5
    desk.save(st, led)
    v = desk.view(st)
    assert v["accounting"]["source"] == "desk" and v["accounting"]["clean"] is False and "differences" in v["accounting"]["text"]


def test_an_empty_desk_is_not_called_clean(st):
    for r in reconcile.everything(st):
        assert r["clean"] is None and r["text"].startswith("Nothing to compare")


def test_the_portfolio_comparison_gives_a_reason_for_each_change(st):
    from test_actions import last_close, statement
    c = last_close(st)
    statement(st, ["Bank A", "INE000A01011", 10, 100, 1000, c, 10 * c, 10 * c - 1000], ["Bank B", "INE000B01012", 5, 100, 500, 100, 500, 0])
    assert reconcile.portfolio(st)["clean"] is True
    nse(st, ("BANKA", "2025-01-01", "bonus", 2))
    add_days(st, [("BANKA", "2025-01-01", c / 2, c / 2, c / 2, c / 2)])
    r = reconcile.portfolio(st)
    changed = [x for x in r["lines"] if x["explained"]]
    assert r["clean"] is True and len(changed) == 1 and (changed[0]["old"], changed[0]["new"]) == (10, 20) and "split or bonus" in changed[0]["explained"]
    st.raw["accounting"] = {"use_events": False}
    from tradeos.portfolio.research import portfolio_report
    assert portfolio_report(st)["holdings"].set_index("symbol").loc["BANKA", "qty"] == 10        # the way back


def test_dividend_payment_is_checked(st):
    from test_safety import holding
    pos = holding(st)
    nse(st, ("BANKA", "2025-01-02", "dividend", 2))
    add_days(st, [("BANKA", "2025-01-02", 100, 101, 99, 100)])
    v = desk.view(st)
    due = v["accounting"]["due"][0]
    assert due["amount"] == 2 * pos["qty"] and v["positions"][0]["dividends"] == due["amount"]
    assert v["equity"] == pytest.approx(desk.load(st)["equity"][-1]["equity"] + due["amount"], abs=0.01)
    for bad in (dict(event="E99", amount=1, day="2025-01-02"), dict(event=due["event"], amount=due["amount"] * 2, day="2025-01-02"),
                dict(event=due["event"], amount=1, day="2025-01-01"), dict(event=due["event"], amount=1, day="2025-01-09")):
        with pytest.raises(desk.DeskError):
            desk.dividend_paid(st, **bad)
    desk.dividend_paid(st, due["event"], due["amount"], "2025-01-02")
    assert reconcile.desk(st)["clean"] and desk.view(st)["accounting"]["due"] == []
    with pytest.raises(desk.DeskError, match="No dividend"):
        desk.dividend_paid(st, due["event"], due["amount"], "2025-01-02")
    assert pd.Timestamp(due["ex_date"]) == pd.Timestamp("2025-01-02")
