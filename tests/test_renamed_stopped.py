"""Shares that change symbol or ISIN, stop trading, or are delisted. All names and ISINs are made up."""
import gzip
import json
from datetime import date

import pandas as pd
import pytest

from tradeos.accounting import desk as accounts
from tradeos.accounting import ledger
from tradeos.data import instruments, sessions
from tradeos.data.bars import adjusted_bars
from tradeos.data.store import Store
from tradeos.paper import desk

from test_accounting import same
from test_borrowed import add_days, st  # noqa: F401
from test_safety import holding


def listed(st, day, **symbols):
    instruments.record(st, pd.DataFrame([{"symbol": s, "isin": i, "name": s} for s, i in symbols.items()]), date.fromisoformat(day))


def test_the_list_from_upstox_is_read(st, monkeypatch):
    rows = [{"segment": "NSE_EQ", "isin": f"INE{i:04d}01010", "trading_symbol": f"S{i}", "name": "x"} for i in range(1200)]
    raw = rows + [{"segment": "NSE_FO", "trading_symbol": "S1FUT"}, {"segment": "NSE_INDEX", "trading_symbol": "NIFTY"}]
    monkeypatch.setattr(instruments, "download", lambda: gzip.compress(json.dumps(raw).encode()))
    assert instruments.refresh(st, date(2025, 1, 1)) == "1200 shares listed" and len(instruments.listed_now(st)) == 1200
    assert instruments.refresh(st, date(2025, 1, 1)) == "up to date"
    monkeypatch.setattr(instruments, "download", lambda: b"[]")
    assert "only 0" in instruments.refresh(st, date(2025, 1, 2)) and len(instruments.listed_now(st)) == 1200   # the good list stays


def test_a_new_name_is_followed_only_when_it_is_certain(st):
    listed(st, "2025-01-01", OLDA="INE000A01011", OLDB="INE000B01012", OLDC="INE000C01013")
    listed(st, "2025-02-01", NEWA="INE000A01029", OLDB="INE999Z01012", NEWC="IN9000C01013")
    assert instruments.renames(st) == {"OLDA": "NEWA"}      # B's symbol went to another company, C's new line is another kind of share
    from tradeos.rules.upstox_fundamentals import isin_map
    m = isin_map(st)
    assert m["OLDA"] == m["NEWA"] == "INE000A01029" and m["OLDB"] == "INE999Z01012"


def test_a_split_that_changes_the_isin_keeps_the_price_feed(st):
    from tradeos.rules.upstox_fundamentals import isin_map
    Store(st.data_dir).write_table("equity_list", pd.DataFrame({"symbol": ["BANKA"], "company": ["Bank A"], "isin": ["INE000A01011"], "series": ["EQ"]}))
    assert isin_map(st)["BANKA"] == "INE000A01011"
    listed(st, "2025-01-02", BANKA="INE000A01029")
    assert isin_map(st)["BANKA"] == "INE000A01029"


def test_a_short_history_under_a_new_isin_does_not_wipe_the_old_one(st):
    """The new ISIN's prices start a week before the split day, already restated; the old days are put on that scale."""
    from tradeos.data.upstox_eod import fetch_eod

    class Client:
        def request(self, url, params=None, label=""):
            days = pd.bdate_range("2024-12-24", "2025-01-01")
            return 200, {"status": "success", "data": {"candles": [[f"{d.date()}T00:00:00+05:30", 10, 10, 10, 10, 100, 0] for d in days][::-1]}}
    before = adjusted_bars(st, symbols=["BANKA"]).set_index("date")["close"]
    listed(st, "2025-01-01", BANKA="INE000A01029")
    add_days(st, [("BANKA", str(d.date()), 100, 100, 100, 100) for d in pd.bdate_range("2024-12-24", "2024-12-31")])
    r = fetch_eod(st, Store(st.data_dir), ["BANKA"], date(2025, 1, 1), date(2025, 1, 1), date(2022, 1, 1), client=Client(), echo=None)
    after = adjusted_bars(st, symbols=["BANKA"]).set_index("date")["close"]
    assert r["readjusted"] == ["BANKA"] and len(after) == len(before) + 1
    assert after.iloc[0] == pytest.approx(before.iloc[0] / 10) and after.iloc[-1] == 10


def test_a_new_isin_is_not_a_sale_and_a_purchase():
    from tradeos.portfolio.research import changes
    prev = pd.DataFrame({"isin": ["INE000A01011", "INE000B01012", "INE000C01013"], "qty": [10, 5, 7], "name": list("ABC")})
    cur = pd.DataFrame({"isin": ["INE000A01029", "INE000B01012", "INE000D01014"], "qty": [50, 5, 1], "name": list("ABD")})
    c = {x["name"]: (x["kind"], x["qty_before"], x["qty_after"]) for x in changes(prev, cur)}
    assert c == {"A": ("new ISIN", 10, 50), "C": ("sold", 7, 0), "D": ("new", 0, 1)}


def test_a_statement_with_the_old_isin_still_finds_its_stock(st):
    from tradeos.portfolio.research import match_symbols
    Store(st.data_dir).write_table("equity_list", pd.DataFrame({"symbol": ["BANKA"], "company": ["Renamed Bank"], "isin": ["INE000A01029"]}))
    h = match_symbols(pd.DataFrame({"isin": ["INE000A01011"], "name": ["Bank A Ltd"], "qty": [1]}), Store(st.data_dir))
    assert h["symbol"].tolist() == ["BANKA"]


def test_held_stocks_are_always_asked_for(st):
    from tradeos.rules.upstox_fundamentals import default_targets
    (Store(st.data_dir).manual / "ind_nifty500list.csv").unlink()
    holding(st)
    assert default_targets(st) == ["BANKA"]


def test_a_renamed_holding_stays_one_position(st):
    holding(st)
    listed(st, "2025-01-01", BANKA="INE000A01011")
    listed(st, "2025-01-02", BANKX="INE000A01011")
    row = ("2025-01-02", 100, 101, 99, 100)
    add_days(st, [("BANKA", *row), ("BANKX", *row)])          # the old name's feed goes on, by ISIN
    for _ in range(2):
        led = desk.update(st)["ledger"]
    p = led["positions"][0]
    assert p["renamed_to"] == "BANKX" and p["checked_through"] == "2025-01-02" and len(led["positions"]) == 1
    assert len([e for e in led["events"] if e["kind"] == "renamed"]) == 1
    same(st)
    assert not [c for c in desk.preview_buy(st, "BANKX")["checks"] if c["check"].startswith("Not already")][0]["ok"]
    everything = set(adjusted_bars(st)["symbol"])
    from test_actions import nse
    nse(st, ("BANKX", "2025-01-03", "dividend", 2), ("BANKA", "2025-01-03", "dividend", 2))      # listed under both names
    row = ("2025-01-03", 100, 101, 99, 100)
    add_days(st, [("BANKA", *row), ("BANKX", *row)])
    desk.update(st)
    assert float(same(st)[1].dividends) == 2 * p["qty"]
    assert "BANKX" in everything and "BANKA" not in everything      # one company is not counted twice


def trading_days(st, n, start="2025-01-02"):
    return [pd.Timestamp(d) for d in sessions.load(st).between(start, "2025-12-31")][:n]      # with Budget Saturday, 1 February


def others(st, n, start="2025-01-02"):
    days = trading_days(st, n, start)
    add_days(st, [(s, str(d.date()), 100, 100, 100, 100) for d in days for s in ("BANKB", "NIFTYBEES")])
    return str(days[-1].date())


def test_a_stock_that_stopped_trading_frees_its_slot_but_is_never_sold(st):
    pos = holding(st)
    others(st, 15)
    p = desk.update(st)["ledger"]["positions"][0]
    assert "stopped_since" not in p
    last = others(st, 15, "2025-01-23")
    v = desk.view(st)
    p = v["positions"][0]
    assert p["stopped_since"] == "2025-01-01" and p["status"] == "open" and p["value"] == 100 * pos["qty"]
    assert p["if_nothing"] == -p["value"] and p["if_half"] == -p["value"] / 2
    checks = {c["check"]: c for c in desk.preview_buy(st, "BANKB")["checks"]}
    assert checks["Every held stock is priced and checked"]["ok"] and checks["At most 5 positions"]["detail"].startswith("0 ")
    assert len([e for e in desk.load(st)["events"] if e["kind"] == "stopped"]) == 1
    same(st)
    for bad in (dict(price=-1, day=last, why="x y z"), dict(price=1, day="2025-01-01", why="x y z"), dict(price=1, day=last, why=" "),
                dict(price=float("nan"), day=last, why="x y z"), dict(price=1, day="2031-01-01", why="x y z")):
        with pytest.raises(desk.DeskError):
            desk.settle(st, pos["id"], **bad)
    done = desk.settle(st, pos["id"], 40.0, last, "delisting offer")
    assert done["status"] == "closed" and done["pnl"] == pytest.approx(pos["qty"] * (40 - pos["entry_price"]) - pos["buy_cost"], abs=0.01)
    led, b = same(st)
    assert ledger.read(st, accounts.book_name(led))[-1].type == "settlement" and led["equity"][-1]["positions"] == 0


def test_trading_again_takes_the_slot_back(st):
    pos = holding(st)
    others(st, 25)
    assert desk.update(st)["ledger"]["positions"][0]["stopped_since"]
    add_days(st, [("BANKA", str(d.date()), 100, 100, 100, 100) for d in trading_days(st, 25)])
    p = desk.update(st)["ledger"]["positions"][0]
    assert (p.get("stopped_since"), p.get("waiting_for"), p["status"]) == (None, None, "open")
    with pytest.raises(desk.DeskError, match="still has prices"):
        desk.settle(st, pos["id"], 0, "2025-01-10", "x y z")


def test_a_call_on_a_delisted_stock_is_counted_not_forgotten(st):
    from tradeos.journal.grading import bars_since, grade_one, scorecard
    sig = {"signal_id": "x", "source": "you", "symbol": "BANKA", "call": "Buy", "date": "2024-12-31", "price": 100.0, "horizons": ["3m"]}
    others(st, 30)
    b = bars_since(st, ["BANKA", "NIFTYBEES"], "2024-12-01")
    days = b.loc[b["symbol"] == "NIFTYBEES", "date"]
    row = grade_one(sig, b[b["symbol"] == "BANKA"], None, days)[0]
    assert row["status"] == "stopped"
    ok = {**row, "status": "graded", "return_pct": 1.0, "excess_pct": 1.0}
    assert scorecard(pd.DataFrame([row, ok]))[0]["stopped"] == 1
