"""The paper desk's stop checks: every session, in order, once. Made-up prices."""
import pandas as pd
import pytest

from tradeos.data import sessions
from tradeos.data.store import Store
from tradeos.paper import desk

from test_borrowed import add_days, st  # noqa: F401  (fixture: a small synthetic market)
from test_safety import holding


def market(st, *days):
    add_days(st, [("NIFTYBEES", d, 130, 130, 130, 130) for d in days])


def position(st):
    return desk.update(st)["ledger"]["positions"][0]


# ---- the calendar --------------------------------------------------------------------------

def test_calendar_matches_the_number_of_sessions_nse_held():
    cal = sessions.load()
    held = {2018: 246, 2019: 245, 2020: 252, 2021: 248, 2022: 248, 2023: 246, 2024: 249, 2025: 249}
    assert {y: len(cal.between(f"{y}-01-01", f"{y}-12-31")) for y in held} == held


def test_a_day_with_no_prices_for_any_stock_is_waited_for(st):
    holding(st)
    market(st, "2025-01-03")
    add_days(st, [("BANKA", "2025-01-03", 101, 102, 100, 101)])        # 2 January never arrived, for anyone
    pos = position(st)
    assert pos["status"] == "open" and pos["waiting_for"] == "2025-01-02" and pos["checked_through"] == "2025-01-01"
    add_days(st, [("BANKA", "2025-01-02", 99, 99, 79, 80)])
    pos = position(st)
    assert pos["status"] == "closed" and pos["exit_date"] == "2025-01-02" and pos["exit_reason"] == "stop"


def test_a_missing_day_makes_no_equity_row_up(st):
    holding(st)
    market(st, "2025-01-03")
    led = desk.update(st)["ledger"]
    assert [r["date"] for r in led["equity"]][-2:] == ["2025-01-01", "2025-01-03"] and led["processed_through"] == "2025-01-03"


def test_a_holiday_is_not_waited_for(st):
    st.raw["exits"] = {**st.raw["exits"], "time_exit_trading_days": 100}
    desk.place_buy(st, "BANKA")
    add_days(st, [("BANKA", "2025-01-01", 100, 101, 99.5, 100)])
    desk.update(st)
    days = [str(d) for d in sessions.load(st).between("2025-01-02", "2025-02-27")]
    assert "2025-02-26" not in days                                     # Mahashivratri
    add_days(st, [("BANKA", d, 100, 101, 99.5, 100) for d in days])
    pos = position(st)
    assert "waiting_for" not in pos and pos["checked_through"] == "2025-02-27"


def test_a_stray_price_on_a_closed_day_is_not_waited_for(st):
    holding(st)
    add_days(st, [(s, d, 100, 101, 99.5, 100) for s in ("BANKA", "NIFTYBEES") for d in ("2025-01-02", "2025-01-03")])
    market(st, "2025-01-04")                                            # a Saturday, for one other symbol only
    led = desk.update(st)["ledger"]
    assert "waiting_for" not in led["positions"][0] and led["equity"][-1]["date"] == "2025-01-03"
    add_days(st, [("BANKA", "2025-01-04", 100, 101, 80, 99)])           # but a price of its own on that day counts
    assert position(st)["exit_date"] == "2025-01-04"


def test_a_holiday_called_late_stops_the_wait(st):
    holding(st)
    add_days(st, [("BANKA", "2025-01-03", 101, 102, 100, 101)])
    assert position(st)["waiting_for"] == "2025-01-02"
    sessions.add(st, "2025-01-02", "closed", "National mourning")
    pos = position(st)
    assert "waiting_for" not in pos and pos["checked_through"] == "2025-01-03"


def test_confirming_no_trade_covers_a_day_no_stock_has(st):
    holding(st)
    add_days(st, [("BANKA", "2025-01-06", 101, 102, 100, 101)])
    pos = desk.confirm_no_trade(st, "BANKA")
    assert pos["no_trade"] == ["2025-01-02", "2025-01-03"] and pos["checked_through"] == "2025-01-06"


# ---- selling in order ----------------------------------------------------------------------

@pytest.mark.parametrize("low, reason, exit_day", [(79, "stop", "2025-01-02"), (99, "manual", "2025-01-03")])
def test_your_sale_does_not_overtake_an_unchecked_day(st, low, reason, exit_day):
    pos = holding(st)
    market(st, "2025-01-02")
    desk.update(st)
    order = desk.place_sell(st, pos["id"])
    market(st, "2025-01-03")
    add_days(st, [("BANKA", "2025-01-03", 101, 102, 100, 101)])
    assert position(st)["status"] == "open"                             # was it stopped out on the 2nd? unknown
    assert "2025-01-02" in desk.load(st)["orders"][-1]["reason"]
    add_days(st, [("BANKA", "2025-01-02", 100, 101, low, 100)])
    led = desk.update(st)["ledger"]
    sold = led["positions"][0]
    assert (sold["exit_reason"], sold["exit_date"], sold["recorded_late"]) == (reason, exit_day, True)
    status = next(o for o in led["orders"] if o["id"] == order["id"])["status"]
    assert status == ("filled" if reason == "manual" else "cancelled")


def test_a_held_position_is_sold_only_once_its_quantity_is_known(st):
    pos = holding(st)
    add_days(st, [("BANKA", "2024-12-31", 50, 50, 50, 50), ("BANKA", "2025-01-01", 50, 50, 50, 50)])
    assert position(st)["hold"]
    order = desk.place_sell(st, pos["id"])
    add_days(st, [("BANKA", "2025-01-02", 51, 51, 51, 51)])
    assert position(st)["status"] == "open"                             # selling the old quantity would book a false -50%
    desk.resolve(st, "BANKA", "split", 2, "2025-01-02")
    sold = desk.load(st)["positions"][0]
    assert sold["status"] == "closed" and sold["exit_reason"] == "manual" and sold["qty"] == 2 * pos["qty"]
    assert sold["pnl_pct"] == pytest.approx(1.5, abs=0.5)
    assert next(o for o in desk.load(st)["orders"] if o["id"] == order["id"])["status"] == "filled"


# ---- prices that cannot be trusted, or change ----------------------------------------------

@pytest.mark.parametrize("bar", [(100, 101, float("nan"), 100), (100, 101, 0, 100), (100, 99, 98, 100), (100, 101, 100.5, 100)])
def test_an_unusable_price_counts_as_missing(st, bar):
    holding(st)
    add_days(st, [("BANKA", "2025-01-02", *bar)])
    pos = position(st)
    assert pos["status"] == "open" and pos["waiting_for"] == "2025-01-02"
    add_days(st, [("BANKA", "2025-01-02", 100, 101, 99, 100)])
    assert position(st)["checked_through"] == "2025-01-02"


def test_the_final_price_of_the_last_day_is_checked_again(st):
    pos = holding(st)
    add_days(st, [("BANKA", "2025-01-02", 99, 99, pos["stop"] + 0.5, 95)])      # an early reading of the day
    assert position(st)["status"] == "open"
    add_days(st, [("BANKA", "2025-01-02", 99, 99, pos["stop"] - 0.5, 95)])      # the final one is lower
    r = desk.update(st)
    sold = r["ledger"]["positions"][0]
    assert sold["status"] == "closed" and sold["exit_date"] == "2025-01-02" and sold["exit_reason"] == "stop"
    assert sold["days_held"] == 2 and sold["recorded_late"]
    assert r["ledger"]["equity"][-1]["positions"] == 0


def test_a_same_evening_close_may_move_a_little_without_a_hold(st, monkeypatch):
    holding(st)
    evening = lambda d: pd.Timestamp(f"{d} 19:45", tz="Asia/Kolkata").to_pydatetime()  # noqa: E731
    monkeypatch.setattr(sessions, "now_ist", lambda: evening("2025-01-02"))
    add_days(st, [("BANKA", "2025-01-02", 99, 100, 97, 98)])
    desk.update(st)
    monkeypatch.setattr(sessions, "now_ist", lambda: evening("2025-01-03"))
    add_days(st, [("BANKA", "2025-01-02", 99, 100, 97, 99.2)])                  # the exchange's close, 1.2% higher
    pos = position(st)
    assert "hold" not in pos and pos["last_close"] == 99.2
    add_days(st, [("BANKA", "2025-01-02", 99, 100, 97, 98)])                    # days later the same change is not final
    monkeypatch.setattr(sessions, "now_ist", lambda: evening("2025-01-06"))
    assert position(st)["hold"]


def test_a_price_that_arrives_after_its_day_updates_that_days_value(st):
    pos = holding(st)
    market(st, "2025-01-02")
    desk.update(st)
    add_days(st, [("BANKA", "2025-01-02", 104, 106, 103, 105)])
    led = desk.update(st)["ledger"]
    assert led["equity"][-1]["equity"] == pytest.approx(led["cash"] + pos["qty"] * 105, abs=0.01)
