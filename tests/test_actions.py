"""Splits, bonuses and dividends counted once, everywhere. Made-up prices, numbers worked out by hand."""
import pandas as pd
import pytest

from tradeos.accounting import desk as accounts
from tradeos.accounting import ledger
from tradeos.accounting.book import replay
from tradeos.data import actions
from tradeos.data.bars import adjusted_bars
from tradeos.data.store import Store
from tradeos.paper import desk

from test_accounting import adds_up, same
from test_borrowed import add_days, st  # noqa: F401
from test_safety import holding


def nse(st, *rows):
    df = pd.DataFrame(rows, columns=["symbol", "ex_date", "kind", "value"])
    df["ex_date"] = pd.to_datetime(df["ex_date"])
    Store(st.data_dir).append_table("corporate_actions", df, ["symbol", "ex_date", "kind", "value"])


def upstox(st, *rows):
    df = pd.DataFrame(rows, columns=["symbol", "action", "date", "amount", "ratio"]).assign(details="{}")
    Store(st.data_dir).write_table("upstox_corp_actions", df)


def the_book(st):
    led = desk.load(st)
    return adds_up(replay(ledger.read(st, accounts.book_name(led))))


# ---- one list from two sources ---------------------------------------------------------------

def test_the_same_event_from_two_sources_counts_once(st):
    nse(st, ("BANKA", "2025-01-10", "dividend", 5), ("BANKA", "2025-01-10", "dividend", 2), ("BANKA", "2025-03-03", "bonus", 2))
    upstox(st, ("BANKA", "Dividend", "13 Jan 2025", 7.0, None), ("BANKA", "Bonus", "03 Mar 2025", None, "1:1"),
           ("ITA", "Split", "03 Mar 2025", None, "10:2"), ("ITB", "Split", "03 Mar 2025", None, "1:5"))
    a = actions.recorded(st)
    assert a[["symbol", "kind", "value", "problem"]].values.tolist() == [
        ["BANKA", "dividend", 7, ""], ["BANKA", "shares", 2, ""], ["ITA", "shares", 5, ""], ["ITB", "shares", 5, ""]]
    assert str(a["ex_date"].iloc[0].date()) == "2025-01-10" and a["source"].iloc[0] == "NSE and Upstox"


def test_what_is_unclear_is_shown_but_never_used(st):
    nse(st, ("BANKA", "2025-01-10", "dividend", 5))
    upstox(st, ("BANKA", "Dividend", "10 Jan 2025", 50.0, None), ("ITA", "Bonus", "10 Jan 2025", None, "one for one"),
           ("ITB", "Rights", "10 Jan 2025", None, "1:4"))
    a = actions.recorded(st)
    assert len(a) == 3 and (a["problem"] != "").all()
    assert actions.usable(st, "dividend").empty and actions.usable(st, "shares").empty


def test_a_changed_upstox_amount_replaces_the_old_one(st, tmp_path):
    import json
    from tradeos.rules.upstox_fundamentals import update_facts
    f = Store(st.data_dir).raw / "upstox" / "X" / "2025" / "corporate_actions.json"
    f.parent.mkdir(parents=True)

    def say(*items):
        f.write_text(json.dumps({"symbol": "BANKA", "endpoint": "corporate_actions", "body": {"data": [
            {"name": "Dividend", "expiry_date": d, "amount": x, "ratio": None, "event_details": [{"name": "t", "value": t}]} for d, x, t in items]}}))
        try:
            update_facts(st, [f])
        except KeyError:
            pytest.fail("the saved file could not be read")
        return actions.usable(st, "dividend")["value"].tolist()
    assert say(("10 Jan 2024", 1.0, "Final"), ("10 Jan 2025", 5.0, "Final"), ("10 Jan 2025", 5.0, "Special")) == [1.0, 10.0]
    assert say(("10 Jan 2025", 6.0, "Final")) == [1.0, 6.0]


# ---- prices ------------------------------------------------------------------------------------

def test_history_is_put_on_the_new_scale_on_the_ex_date_only_when_the_open_agrees(st):
    before = adjusted_bars(st, symbols=["BANKA"])["close"].iloc[-1]
    add_days(st, [("BANKA", "2025-01-01", before / 2, before / 2, before / 2, before / 2)])
    assert adjusted_bars(st, symbols=["BANKA"])["close"].iloc[-2] == before           # not listed: nothing is touched
    nse(st, ("BANKA", "2025-01-01", "bonus", 2))
    b = adjusted_bars(st, symbols=["BANKA"])
    assert b["close"].iloc[-2] == pytest.approx(before / 2) and b["volume"].iloc[-2] == 6e6
    store = Store(st.data_dir)                                                        # next day Upstox restates it itself
    h = store.read_partitioned("eod", symbols=["BANKA"])
    old = h["date"] < "2025-01-01"
    h.loc[old, ["open", "high", "low", "close"]] /= 2
    store.upsert_partitioned("eod", h, ["symbol", "date"])
    assert adjusted_bars(st, symbols=["BANKA"])["close"].iloc[-2] == pytest.approx(before / 2)


def test_a_backtest_dividend_is_per_adjusted_share(st):
    """Rs 20 before a 1:10 split is Rs 2 on each share as counted today; after it, it is what it says."""
    nse(st, ("BANKA", "2024-02-01", "dividend", 20), ("BANKA", "2024-06-03", "split", 10), ("BANKA", "2024-09-02", "dividend", 3))
    assert actions.dividends_on_adjusted(st)["value"].tolist() == [2, 3]


# ---- the paper desk ------------------------------------------------------------------------------

def test_a_listed_bonus_is_applied_once_without_asking(st):
    pos = holding(st)
    nse(st, ("BANKA", "2025-01-02", "bonus", 2))
    add_days(st, [("BANKA", "2025-01-02", 50, 51, 49.5, 50.5)])
    for _ in range(3):
        led, b = desk.update(st)["ledger"], None
        led, b = same(st)
        p = led["positions"][0]
        assert p["status"] == "open" and p["qty"] == 2 * pos["qty"] and "hold" not in p
        assert p["stop"] == pytest.approx(pos["stop"] / 2, abs=1e-3)
    assert len(p["actions"]) == 1 and led["equity"][-1]["equity"] == pytest.approx(1300000, rel=0.01)


def test_a_listed_bonus_the_prices_do_not_show_waits_for_you(st):
    pos = holding(st)
    nse(st, ("BANKA", "2025-01-02", "bonus", 2))
    add_days(st, [("BANKA", "2025-01-02", 100, 101, 99, 100)])
    p = desk.update(st)["ledger"]["positions"][0]
    assert p["hold"] and p["qty"] == pos["qty"]
    desk.resolve(st, p["id"], "real")
    p = desk.update(st)["ledger"]["positions"][0]
    assert "hold" not in p and p["qty"] == pos["qty"] and p["checked_through"] == "2025-01-02"


def test_a_small_bonus_does_not_trigger_the_stop(st):
    """1:10 bonus: the price opens 9% lower, under the 10% that counts as a jump, and falls through the old stop."""
    pos = holding(st)
    nse(st, ("BANKA", "2025-01-02", "bonus", 1.1))
    add_days(st, [("BANKA", "2025-01-02", 91, 92, 90, 91)])
    p = desk.update(st)["ledger"]["positions"][0]
    assert p["status"] == "open" and p["hold"]
    add_days(st, [("BANKA", "2025-01-01", 100 / 1.1, 101 / 1.1, 99.5 / 1.1, 100 / 1.1), ("BANKA", "2025-01-03", 91, 92, 90, 91)])
    led = desk.update(st)["ledger"]                                                    # the history now shows the exact ratio
    p = led["positions"][0]
    assert "hold" not in p and p["status"] == "open" and p["qty"] == int(pos["qty"] * 1.1 + 1e-6)
    same(st)


def test_dividend_goes_to_shares_held_before_the_ex_date(st):
    pos = holding(st)                                                                  # bought at the open of 1 January
    nse(st, ("BANKA", "2025-01-01", "dividend", 9), ("BANKA", "2025-01-03", "dividend", 2), ("BANKA", "2025-01-10", "dividend", 7))
    add_days(st, [("BANKA", "2025-01-02", 100, 101, 99, 100)])
    desk.update(st)
    assert the_book(st).dividends == 0
    desk.place_sell(st, pos["id"])
    add_days(st, [("BANKA", "2025-01-03", 98, 99, 97, 98)])                            # sold at the open of the ex-date: still entitled
    desk.update(st)
    b = the_book(st)
    assert float(b.receivable) == 2 * pos["qty"] and not b.held
    desk.update(st)
    assert the_book(st) == b


def test_a_dividend_listed_late_or_corrected(st):
    pos = holding(st)
    add_days(st, [("BANKA", "2025-01-02", 100, 101, 99, 100)])
    desk.update(st)
    upstox(st, ("BANKA", "Dividend", "02 Jan 2025", 3.0, None))
    desk.update(st)
    assert float(the_book(st).dividends) == 3 * pos["qty"]
    upstox(st, ("BANKA", "Dividend", "02 Jan 2025", 4.0, None))
    name = accounts.book_name(desk.load(st))
    assert accounts.sync(st, desk.load(st))["conflicts"]                                # never overwritten
    assert float(the_book(st).dividends) == 3 * pos["qty"]
    wrong = next(e for e in ledger.read(st, name) if e.type == "dividend")
    ledger.reverse(st, name, wrong.id, "the amount was corrected")
    for _ in range(2):
        desk.update(st)
        assert float(the_book(st).dividends) == 4 * pos["qty"]


def test_a_bonus_listed_after_a_false_stop_is_pointed_out(st):
    holding(st)
    add_days(st, [("BANKA", "2025-01-02", 91, 92, 90, 91)])
    p = desk.update(st)["ledger"]["positions"][0]
    assert p["status"] == "closed"                                                      # nobody knew
    nse(st, ("BANKA", "2025-01-02", "bonus", 1.1))
    for _ in range(2):
        led = desk.update(st)["ledger"]
    assert len([e for e in led["events"] if e["kind"] == "review" and "listed for 2025-01-02" in e["text"]]) == 1


# ---- portfolio, tracking, watchlist and price alerts ----------------------------------------------

def statement(st, *holdings, day="31-12-2024"):
    from test_portfolio import csv, statement_rows
    from tradeos.portfolio.research import save_statement
    from tradeos.portfolio.statement import parse_statement
    Store(st.data_dir).write_table("equity_list", pd.DataFrame(
        [("BANKA", "Bank A", "INE000A01011"), ("BANKB", "Bank B", "INE000B01012")], columns=["symbol", "company", "isin"]))
    raw = csv(statement_rows(day, [list(h) for h in holdings]))
    save_statement(st, parse_statement(raw, "h.csv"), raw, "h.csv")


def report(st):
    from tradeos.portfolio.research import portfolio_report
    return portfolio_report(st)["holdings"].set_index("symbol").loc["BANKA"]


def last_close(st, sym="BANKA"):
    return float(adjusted_bars(st, symbols=[sym])["close"].iloc[-1])


def readjust(st, sym, before, ratio):
    store = Store(st.data_dir)
    h = store.read_partitioned("eod", symbols=[sym])
    h.loc[h["date"] < before, ["open", "high", "low", "close"]] /= ratio
    store.upsert_partitioned("eod", h, ["symbol", "date"])


@pytest.mark.parametrize("restated", [False, True])      # the ex-date evening, and once Upstox has restated the history
def test_portfolio_after_a_bonus_and_a_dividend(st, restated):
    c = last_close(st)
    statement(st, ["Bank A", "INE000A01011", 10, 100, 1000, c, 10 * c, 10 * c - 1000])
    nse(st, ("BANKA", "2025-01-01", "bonus", 2), ("BANKA", "2025-01-02", "dividend", 3), ("BANKA", "2024-12-02", "dividend", 50))
    add_days(st, [("BANKA", "2025-01-01", c / 2, c / 2, c / 2, c / 2), ("BANKA", "2025-01-02", c / 2, c / 2, c / 2, c / 2)])
    if restated:
        readjust(st, "BANKA", "2025-01-01", 2)
    r = report(st)
    assert (r["qty"], r["statement_qty"], r["avg_price"], r["cost"], r["dividends_since"]) == (20, 10, 50, 1000, 60)
    assert r["value"] == pytest.approx(10 * c) and abs(r["day_change"]) < 1e-6
    assert any("10 shares became 20" in f for f in r["flags"])
    from tradeos.portfolio.tracking import _holdings
    assert _holdings(st)["BANKA"] == {"qty": 20, "avg_price": 50}


def test_portfolio_does_not_guess_an_unlisted_split(st):
    c = last_close(st)
    statement(st, ["Bank A", "INE000A01011", 10, 100, 1000, c, 10 * c, 10 * c - 1000])
    add_days(st, [("BANKA", "2025-01-01", c / 2, c / 2, c / 2, c / 2)])
    readjust(st, "BANKA", "2025-01-01", 2)
    r = report(st)
    assert r["qty"] == 10 and r["value"] == pytest.approx(10 * c) and r["price_date"] == "2024-12-31"
    assert any("no listed split or bonus explains it" in f for f in r["flags"])


def test_change_since_tracking_began_survives_a_split(st):
    from tradeos.portfolio.tracking import _since_close
    old = pd.DataFrame({"symbol": ["BANKA"], "date": [pd.Timestamp("2024-12-31")], "close": [last_close(st)]})
    readjust(st, "BANKA", "2025-01-01", 5)
    assert _since_close(old, adjusted_bars(st, symbols=["BANKA"]), "BANKA", "2024-12-31") == pytest.approx(old["close"][0] / 5, rel=1e-3)


def test_watchlist_change_survives_a_bonus(st):
    import shutil
    from tradeos.config import load_settings
    from tradeos.rules import watchlist
    (st.root / "config").mkdir()
    shutil.copy(load_settings().root / "config" / "rules.example.toml", st.root / "config")
    store, c = Store(st.data_dir), last_close(st)
    e = watchlist._new_entry("BANKA", "manual", "2024-12-31", c, watchlist.load_rulebook(st))
    store.write_table(watchlist.TABLE, pd.DataFrame([e])[watchlist.COLUMNS])
    nse(st, ("BANKA", "2025-01-01", "bonus", 2))
    add_days(st, [("BANKA", "2025-01-01", c / 2, c / 2, c / 2, c / 2)])
    store.upsert_partitioned(watchlist.DAILY, pd.DataFrame([{"date": pd.Timestamp("2025-01-01"), "entry_id": e["entry_id"], "symbol": "BANKA",
                                                             "close": c / 2, "score": 50.0, "verdict": "Watch"}]), ["date", "entry_id"])
    r = watchlist.watchlist_view(st)["active"][0]
    assert r["since_added_pct"] == pytest.approx(0, abs=1e-6) and r["added_price"] == c


def test_price_alert_moves_with_a_split(st):
    from tradeos.alerts import inbox
    c = last_close(st)
    rule = inbox.add_rule(st, {"kind": "price_below", "symbol": "BANKA", "level": c * 0.8})
    rule.update(ref_date="2024-12-31", ref_close=c)
    inbox._write(inbox._rules_path(st), [rule])
    nse(st, ("BANKA", "2025-01-01", "bonus", 2))
    add_days(st, [("BANKA", "2025-01-01", c / 2, c / 2, c / 2, c / 2)])

    def fired(close, day):
        return inbox.user_alerts(st, pd.DataFrame([{"date": "2025-01-01", "symbol": "BANKA", "close": close, "day_pct": day}]))
    assert fired(c / 2, 0.0) == []                       # half the price is not a fall
    hit = fired(c * 0.39, -22.0)
    assert len(hit) == 1 and f"{c * 0.4:,.2f}" in hit[0]["title"]
    assert inbox.rules(st)[0]["level"] == c * 0.8        # what you typed is kept


def test_journal_does_not_grade_a_split_evening_as_a_stop(st):
    from tradeos.journal.grading import bars_since, grade_one
    c = last_close(st)
    sig = {"signal_id": "x", "source": "you", "symbol": "BANKA", "call": "Buy", "date": "2024-12-31", "price": c, "stop": c * 0.93,
           "target": c * 1.2, "horizons": ["3m"]}
    add_days(st, [("BANKA", "2025-01-01", c, c, c, c), ("BANKA", "2025-01-02", c / 2, c / 2, c / 2, c / 2)])
    r = grade_one(sig, bars_since(st, ["BANKA"], "2024-12-20"), None)[0]
    assert r["first_hit"] == "neither" and r["return_pct"] == pytest.approx(0)          # not listed yet: that day waits
    add_days(st, [("BANKA", "2025-01-03", c / 2, c / 2, c / 2, c / 2)])
    assert grade_one(sig, bars_since(st, ["BANKA"], "2024-12-20"), None)[0]["first_hit"] == "stop"   # a real fall is graded a day later
