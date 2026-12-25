"""Rights, mergers and demergers entered by hand. Made-up companies, numbers worked out by hand."""
from decimal import Decimal as D

import pandas as pd
import pytest

from tradeos.accounting import ledger
from tradeos.accounting.ledger import Event, LedgerError
from tradeos.data import entered
from tradeos.paper import desk

from test_accounting import BUY, START, book, same
from test_actions import last_close, nse, readjust, report, statement
from test_borrowed import add_days, st  # noqa: F401
from test_safety import holding

SRC = {"source": "company letter"}


def lots(b):
    return {k: (x.symbol, float(x.qty), round(float(x.cost), 2)) for k, x in b.lots.items()}


# ---- the sum -------------------------------------------------------------------------------------

def test_rights_merger_and_demerger_by_hand(st):
    """100 shares cost 10,010. Rights 1 for 4 at 60: 25 more for 1,500. Demerger 1 for 1 with 30% of the cost.
    Merger 2 for 5 with Rs 3 a share: 125 shares become 50, and 375 in cash."""
    b = book(st, START, BUY, Event("rights", "2025-01-10", "r", "ACME", "A", qty="25", amount="1500.00"))
    assert lots(b) == {"A": ("ACME", 125, 11510)} and b.cash == D("88490.00")
    b = book(st, Event("demerger", "2025-02-10", "d", "ACME", "A", ratio="1", per_share="0.3", new_symbol="NEWCO", new_lot="A2"))
    assert lots(b) == {"A": ("ACME", 125, 8057), "A2": ("NEWCO", 125, 3453)}
    b = book(st, Event("merger", "2025-03-10", "m", "ACME", "A", ratio="0.4", amount="375.00", new_symbol="BIGCO"),
             Event("dividend", "2025-03-10", "v", "ACME", per_share="1"), Event("dividend", "2025-03-11", "w", "BIGCO", per_share="1"))
    assert lots(b)["A"] == ("BIGCO", 50, 8057) and b.realised == D("375") and b.receivable == D("175.00")
    for bad in (Event("demerger", "2025-04-01", "x", "BIGCO", "A", ratio="1", per_share="1.2", new_symbol="Z", new_lot="Z1"),
                Event("rights", "2025-04-01", "x", "ACME", "A", qty="1", amount="1.00")):       # that name is gone
        with pytest.raises(LedgerError):
            ledger.append(st, "t", [bad])


# ---- what may be entered ---------------------------------------------------------------------------

def test_an_entry_must_be_complete(st):
    ok = {"symbol": "banka", "kind": "demerger", "ex_date": "2025-01-02", "ratio": 1, "cost_pct": 40, "new_symbol": "NEWCO", **SRC}
    for bad in ({"kind": "gift"}, {"ex_date": "2 Jan"}, {"ratio": None}, {"ratio": -1}, {"ratio": float("nan")}, {"cost_pct": 100}, {"cost_pct": None},
                {"new_symbol": ""}, {"new_symbol": "BANKA"}, {"source": ""}, {"books": ["other"]}):
        with pytest.raises(entered.ActionError):
            entered.add(st, {**ok, **bad})
    r = entered.add(st, ok)
    assert r["symbol"] == "BANKA" and entered.load(st) == [r]
    with pytest.raises(entered.ActionError, match="already has"):
        entered.add(st, ok)
    entered.drop(st, r["id"])
    assert entered.load(st) == []


def test_your_entry_settles_what_the_lists_disagree_on(st):
    from tradeos.data import actions
    from test_actions import upstox
    nse(st, ("BANKA", "2025-01-10", "dividend", 5))
    upstox(st, ("BANKA", "Dividend", "10 Jan 2025", 50.0, None))
    assert actions.usable(st, "dividend").empty
    entered.add(st, {"symbol": "BANKA", "kind": "dividend", "ex_date": "2025-01-10", "amount": 5, **SRC})
    a = actions.usable(st, "dividend")
    assert a["value"].tolist() == [5] and a["source"].tolist() == ["you"]


# ---- the paper desk ----------------------------------------------------------------------------------

def worth(led):
    return led["equity"][-1]["equity"]


def test_demerger_on_the_paper_desk(st):
    """Bought at 100. It opens at 70 after giving one NEWCO share for each two held, with 30% of the cost."""
    pos = holding(st)
    add_days(st, [("BANKA", "2025-01-02", 70, 71, 69, 70)])
    before = worth(desk.load(st))
    assert desk.update(st)["ledger"]["positions"][0]["hold"]
    entered.add(st, {"symbol": "BANKA", "kind": "demerger", "ex_date": "2025-01-02", "ratio": 0.5, "cost_pct": 30, "new_symbol": "NEWCO", **SRC})
    led, b = desk.update(st)["ledger"], None
    led, b = same(st)
    old, new = led["positions"]
    assert "hold" not in old and old["status"] == "open" and old["qty"] == pos["qty"] and old["entry_price"] == pytest.approx(pos["entry_price"] * 0.7)
    assert old["stop"] == pytest.approx(pos["stop"] * 0.7, abs=1e-3) and old["checked_through"] == "2025-01-02"
    assert new["symbol"] == "NEWCO" and new["qty"] == int(pos["qty"] / 2) and new["entry_price"] == pytest.approx(pos["entry_price"] * 0.6)
    assert new["waiting_for"] == "2025-01-02"                              # it does not trade yet
    assert worth(led) == pytest.approx(before, abs=2)                      # 70 + half of 60 is 100
    assert float(sum(x.cost for x in b.held)) == pytest.approx(pos["qty"] * pos["entry_price"] + pos["buy_cost"], abs=60)   # one half share paid out at most
    add_days(st, [("NEWCO", "2025-01-02", 80, 81, 79, 80), ("BANKA", "2025-01-03", 70, 71, 69, 70), ("NEWCO", "2025-01-03", 80, 81, 79, 80)])
    led = desk.update(st)["ledger"]
    new = led["positions"][1]                                              # a first price is not a jump: it is over the target
    assert new["exit_reason"] == "target_gap" and new["exit_date"] == "2025-01-02" and new["exit_price"] == pytest.approx(80 * 0.999)
    desk.place_sell(st, old["id"])
    add_days(st, [("BANKA", "2025-01-06", 70, 71, 69, 70), ("NEWCO", "2025-01-06", 80, 81, 79, 80)])
    desk.update(st)
    led, b = same(st)
    assert not b.held and led["cash"] == pytest.approx(led["capital"] + sum(p["pnl"] for p in led["positions"]), abs=0.05)
    with pytest.raises(entered.ActionError, match="already used"):
        entered.drop(st, entered.load(st)[0]["id"])


def test_merger_on_the_paper_desk(st):
    """Two BIGCO shares for three held and Rs 10 a share. BIGCO trades at 135: 2/3 x 135 + 10 = 100."""
    pos = holding(st)
    desk.place_sell(st, pos["id"])
    desk.cancel(st, desk.load(st)["orders"][-1]["id"])
    entered.add(st, {"symbol": "BANKA", "kind": "merger", "ex_date": "2025-01-02", "ratio": 2 / 3, "amount": 10, "new_symbol": "BIGCO", **SRC})
    nse(st, ("BIGCO", "2025-01-03", "dividend", 3), ("BIGCO", "2025-01-01", "dividend", 90))
    add_days(st, [("BIGCO", d, 135, 136, 134, 135) for d in ("2025-01-02", "2025-01-03")])
    for _ in range(2):
        led = desk.update(st)["ledger"]
    led, b = same(st)
    p = led["positions"][0]
    assert p["symbol"] == "BIGCO" and p["qty"] == int(pos["qty"] * 2 / 3) and p["checked_through"] == "2025-01-03" and "hold" not in p
    assert p["stop"] == pytest.approx((pos["stop"] - 10) * 1.5, abs=1e-3)
    assert float(b.dividends) == 3 * p["qty"]                              # not the one from before it was held
    assert worth(led) == pytest.approx(1300000, abs=0.002 * 1300000)
    desk.place_sell(st, p["id"])
    add_days(st, [("BIGCO", "2025-01-06", 135, 136, 134, 135)])
    desk.update(st)
    led, b = same(st)
    assert led["cash"] == pytest.approx(led["capital"] + led["positions"][0]["pnl"], abs=0.05)


def test_rights_on_the_paper_desk(st):
    """One new share at 50 for each held: after a close of 100 the usual price is 75."""
    pos = holding(st)
    entered.add(st, {"symbol": "BANKA", "kind": "rights", "ex_date": "2025-01-02", "ratio": 1, "amount": 50, **SRC})
    add_days(st, [("BANKA", "2025-01-02", 75, 76, 74, 75)])
    desk.update(st)
    led, b = same(st)
    p = led["positions"][0]
    assert p["status"] == "open" and p["qty"] == 2 * pos["qty"] and p["entry_price"] == pytest.approx((pos["entry_price"] + 50) / 2)
    assert p["stop"] == pytest.approx(pos["stop"] * 0.75, abs=1e-3) and led["equity"][-1]["equity"] == pytest.approx(1300000, rel=0.002)


def test_an_entry_waits_until_the_days_before_it_are_checked(st):
    pos = holding(st)
    entered.add(st, {"symbol": "BANKA", "kind": "demerger", "ex_date": "2025-01-03", "ratio": 1, "cost_pct": 50, "new_symbol": "NEWCO", **SRC})
    add_days(st, [("BANKA", "2025-01-03", 50, 51, 49, 50), ("NIFTYBEES", "2025-01-02", 130, 130, 130, 130)])
    led = desk.update(st)["ledger"]
    assert led["positions"][0]["waiting_for"] == "2025-01-02" and led["positions"][0]["qty"] == pos["qty"] and len(led["positions"]) == 1
    add_days(st, [("BANKA", "2025-01-02", 100, 101, 99, 100)])               # both days are checked in one run
    desk.update(st)
    led, _ = same(st)
    assert len(led["positions"]) == 2 and led["positions"][0]["checked_through"] == "2025-01-03" and led["positions"][0]["status"] == "open"


# ---- the portfolio and the warning ----------------------------------------------------------------------

def test_portfolio_after_a_demerger(st):
    c = last_close(st)
    statement(st, ["Bank A", "INE000A01011", 10, 100, 1000, c, 10 * c, 10 * c - 1000])
    add_days(st, [("BANKA", "2025-01-01", c * 0.6, c * 0.6, c * 0.6, c * 0.6)])
    from tradeos.alerts.inbox import _unexplained_drops
    from tradeos.portfolio.research import portfolio_report
    assert any("40% lower on 2025-01-01" in f for f in report(st)["flags"])
    entered.add(st, {"symbol": "BANKA", "kind": "demerger", "ex_date": "2025-01-01", "ratio": 2, "cost_pct": 40, "new_symbol": "NEWCO", **SRC})
    for restated in (False, True):       # Upstox may restate the history for it, or not
        if restated:
            readjust(st, "BANKA", "2025-01-01", 1 / 0.6)
        h = portfolio_report(st)["holdings"].set_index("symbol")
        assert (h.loc["BANKA", "qty"], h.loc["BANKA", "cost"], h.loc["NEWCO", "qty"], h.loc["NEWCO", "cost"]) == (10, 600, 20, 400)
        assert h.loc["BANKA", "value"] == pytest.approx(6 * c) and h.loc["NEWCO", "pnl"] is None
        assert not any("lower on" in f for f in h.loc["BANKA", "flags"]) and any("Not priced yet" in f for f in h.loc["NEWCO", "flags"])
    assert _unexplained_drops(st) == []


def test_a_drop_with_nothing_listed_reaches_the_inbox(st, monkeypatch):
    from tradeos.alerts import inbox
    holding(st)
    add_days(st, [("BANKA", "2025-01-02", 88, 89, 87, 88)])
    monkeypatch.setattr(pd.Timestamp, "today", classmethod(lambda cls: pd.Timestamp("2025-01-03")))
    desk.update(st)
    assert [i["title"] for i in inbox._unexplained_drops(st)] == ["BANKA opened 12% lower and nothing is listed for it"]
    entered.add(st, {"symbol": "BANKA", "kind": "real", "ex_date": "2025-01-02", "source": "results were bad"})
    assert inbox._unexplained_drops(st) == []
    p = desk.update(st)["ledger"]["positions"][0]
    assert "hold" not in p and p["status"] == "closed"                      # and the stop is then checked at the real price


def test_actions_over_the_api(st):
    from fastapi.testclient import TestClient
    from tradeos.api import create_app
    c = TestClient(create_app(st), base_url="http://127.0.0.1")
    assert c.post("/api/actions", json={"symbol": "BANKA", "kind": "rights", "ex_date": "2025-01-02", "source": "x y z"}).status_code == 400
    r = c.post("/api/actions", json={"symbol": "BANKA", "kind": "dividend", "ex_date": "2025-01-02", "amount": 2, "source": "x y z"})
    assert r.status_code == 200
    d = c.get("/api/actions?symbols=BANKA").json()
    assert d["listed"][0]["source"] == "you" and d["entered"][0]["id"] == r.json()["id"]
    assert c.post(f"/api/actions/{r.json()['id']}/drop").status_code == 200 and c.get("/api/actions").json()["entered"] == []
