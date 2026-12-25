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


# ---- an overnight jump that may not be real --------------------------------------------------

def test_the_evening_of_a_split_does_not_sell_at_a_false_loss(st):
    """On the ex-date the new price is halved, while the stored history is only re-adjusted later."""
    before = holding(st)
    add_days(st, [("BANKA", "2025-01-02", 50.5, 51, 50, 50.4)])
    pos = position(st)
    assert pos["status"] == "open" and pos["hold"]["kind"] == "jump" and pos["qty"] == before["qty"]
    assert desk.update(st)["events"] == []                              # said once
    with pytest.raises(desk.DeskError, match="ratio"):
        desk.resolve(st, "BANKA", "split", 5, "2025-01-02")
    with pytest.raises(desk.DeskError, match="ex-date"):
        desk.resolve(st, "BANKA", "split", 2, "2025-01-03")
    pos = desk.resolve(st, "BANKA", "split", 2, "2025-01-02")
    assert pos["status"] == "open" and "hold" not in pos and pos["checked_through"] == "2025-01-02"
    assert pos["qty"] == 2 * before["qty"] and pos["stop"] == pytest.approx(before["stop"] / 2, abs=0.01)
    add_days(st, [("BANKA", "2024-12-31", 50, 50, 50, 50), ("BANKA", "2025-01-01", 50, 50.5, 49.75, 50)])
    pos = position(st)                                                  # the history follows: nothing is applied twice
    assert "hold" not in pos and pos["qty"] == 2 * before["qty"]


def test_a_jump_becomes_exact_once_the_history_is_adjusted(st):
    before = holding(st)
    add_days(st, [("BANKA", "2025-01-02", 52, 53, 51, 52)])
    assert position(st)["hold"]["kind"] == "jump"
    add_days(st, [("BANKA", "2024-12-31", 50, 50, 50, 50), ("BANKA", "2025-01-01", 50, 50.5, 49.75, 50)])
    hold = position(st)["hold"]
    assert "kind" not in hold and hold["factor"] == 0.5
    assert desk.resolve(st, "BANKA", "split", 2, "2025-01-02")["qty"] == 2 * before["qty"]


def test_a_real_crash_is_booked_on_its_own_day_at_the_open(st):
    holding(st)
    add_days(st, [("BANKA", "2025-01-02", 60, 62, 55, 58), ("BANKA", "2025-01-03", 58, 70, 57, 69)])
    assert position(st)["hold"]["kind"] == "jump"
    sold = desk.resolve(st, "BANKA", "real")
    assert sold["status"] == "closed" and sold["exit_date"] == "2025-01-02" and sold["exit_reason"] == "stop_gap"
    assert sold["exit_price"] == pytest.approx(60 * 0.999)


@pytest.mark.parametrize("open_, held, status", [(91, False, "closed"), (90, True, "open"), (88, True, "open"),
                                                  (119, False, "open"), (121, True, "open")])
def test_only_large_jumps_are_held(st, open_, held, status):
    holding(st)
    add_days(st, [("BANKA", "2025-01-02", open_, open_ + 0.5, open_ - 1, open_)])
    pos = position(st)
    assert bool(pos.get("hold")) is held and pos["status"] == status


def test_your_sale_waits_on_the_day_of_the_jump(st):
    pos = holding(st)
    desk.place_sell(st, pos["id"])
    add_days(st, [("BANKA", "2025-01-02", 50, 51, 49, 50)])
    assert position(st)["status"] == "open"
    sold = desk.resolve(st, "BANKA", "split", 2, "2025-01-02")
    assert sold["exit_reason"] == "manual" and sold["qty"] == 2 * pos["qty"] and sold["pnl_pct"] > -1


def test_a_wrong_price_that_is_corrected_lifts_the_hold(st):
    holding(st)
    add_days(st, [("BANKA", "2025-01-02", 10.1, 101, 10, 100)])         # a misplaced decimal
    assert position(st)["hold"]
    add_days(st, [("BANKA", "2025-01-02", 101, 101, 99, 100)])
    pos = position(st)
    assert "hold" not in pos and pos["status"] == "open" and pos["checked_through"] == "2025-01-02"


def test_a_jump_after_days_without_trading_is_held_too(st):
    before = holding(st)
    market(st, "2025-01-02", "2025-01-03")
    add_days(st, [("BANKA", "2025-01-06", 50, 51, 49, 50), ("BANKA", "2025-01-07", 50, 51, 49, 50.5)])
    pos = position(st)
    assert pos["waiting_for"] == "2025-01-02" and pos["last_close"] == 100   # half price may be a split, so not a loss yet
    pos = desk.confirm_no_trade(st, "BANKA")
    assert pos["hold"]["kind"] == "jump" and pos["hold"]["recorded_close"] == 100
    pos = desk.resolve(st, "BANKA", "split", 2, "2025-01-03")           # the ex-date fell while it was not trading
    assert pos["status"] == "open" and pos["qty"] == 2 * before["qty"] and pos["checked_through"] == "2025-01-07"
    assert pos["last_close"] == 50.5


def test_real_is_only_for_a_jump(st):
    holding(st)
    add_days(st, [("BANKA", "2024-12-31", 50, 50, 50, 50), ("BANKA", "2025-01-01", 50, 50, 50, 50)])
    position(st)
    with pytest.raises(desk.DeskError):
        desk.resolve(st, "BANKA", "real")
    assert desk.load(st)["positions"][0]["hold"]
