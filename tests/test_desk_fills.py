"""A paper order fills at the next open that has not happened yet, or not at all. Made-up prices.

The fixture's market ends on 2024-12-31 (a Tuesday); 1, 2, 3 and 6 January 2025 are sessions."""
import pandas as pd
import pytest

from tradeos.data import sessions
from tradeos.paper import desk

from test_borrowed import add_days, st  # noqa: F401  (fixture: a small synthetic market)
from test_safety import holding


def market(st, *days):
    add_days(st, [("NIFTYBEES", d, 130, 130, 130, 130) for d in days])


def day(sym, d, open_, close=None):
    close = close or open_
    return (sym, d, open_, max(open_, close) * 1.005, min(open_, close) * 0.995, close)


def orders(st):
    return desk.update(st)["ledger"]["orders"]


@pytest.mark.parametrize("placed, fills_on", [
    ("2025-01-01 08:59", "2025-01-01"),     # before the opening session starts
    ("2025-01-01 09:00", "2025-01-02"),     # the opening price is already forming in public
    ("2025-01-01 11:00", "2025-01-02"),
    ("2025-01-01 20:00", "2025-01-02"),
    ("2025-01-03 20:00", "2025-01-06"),     # over a weekend
])
def test_an_order_fills_at_the_first_open_after_it_was_placed(st, desk_clock, placed, fills_on):
    bars = [day("BANKA", d, p) for d, p in (("2025-01-01", 101), ("2025-01-02", 102), ("2025-01-03", 103), ("2025-01-06", 106))]
    desk_clock(placed)
    known = [b for b in bars if b[1] < placed[:10]]
    if known:
        add_days(st, known)
    o = desk.place_buy(st, "BANKA")
    assert o["fills_on"] == fills_on and o["placed_at"].startswith(placed.replace(" ", "T"))
    desk_clock("2025-01-06 20:00")
    add_days(st, bars)
    got = orders(st)[0]
    want = {"2025-01-01": 101, "2025-01-02": 102, "2025-01-06": 106}[fills_on]
    assert got["status"] == "filled" and got["fill_date"] == fills_on and got["fill_price"] == pytest.approx(want * 1.001)


def test_your_sale_does_not_fill_at_an_open_already_past(st, desk_clock):
    pos = holding(st)
    desk_clock("2025-01-02 20:00")                           # today's prices are not stored yet
    o = desk.place_sell(st, pos["id"])
    assert o["fills_on"] == "2025-01-03"
    add_days(st, [day("BANKA", "2025-01-02", 110), day("BANKA", "2025-01-03", 105)])
    desk_clock("2025-01-03 20:00")
    p = desk.update(st)["ledger"]["positions"][0]
    assert p["exit_date"] == "2025-01-03" and p["exit_price"] == pytest.approx(105 * 0.999)


def test_a_late_price_fills_the_buy_at_its_own_open(st, desk_clock):
    desk.place_buy(st, "BANKA")
    market(st, "2025-01-01", "2025-01-02")
    add_days(st, [day("BANKA", "2025-01-02", 140)])           # the fill day itself is missing for this stock
    o = orders(st)[0]
    assert o["status"] == "pending" and o["waiting_for"] == "2025-01-01"
    add_days(st, [("BANKA", "2025-01-01", 100, 101, 80, 90)])
    led = desk.update(st)["ledger"]
    p = led["positions"][0]
    assert led["orders"][0]["fill_date"] == "2025-01-01" and p["entry_price"] == pytest.approx(100.1)
    assert p["recorded_late"] and p["exit_date"] == "2025-01-01" and p["exit_reason"] == "stop"   # that day's low counts too
    assert "waiting_for" not in led["orders"][0]
    assert led["equity"][-1]["equity"] == pytest.approx(led["cash"], abs=0.01)


def test_a_late_fill_uses_only_the_cash_there_was(st, desk_clock):
    st.raw["portfolio"] = {**st.raw["portfolio"], "max_positions": 2, "position_size_mode": "equal", "max_sector_weight": 1.0}
    st.raw["portfolio"].pop("position_pct", None)
    desk.place_buy(st, "BANKA")
    desk.place_buy(st, "ITA")
    add_days(st, [day("ITA", "2025-01-01", 100)])
    desk.update(st)
    cash = desk.load(st)["cash"]
    add_days(st, [("ITA", "2025-01-02", 100, 125, 99.5, 118)])     # the target: cash comes back a day later
    desk.update(st)
    assert desk.load(st)["cash"] > cash
    add_days(st, [day("BANKA", "2025-01-01", 100), day("BANKA", "2025-01-02", 100)])
    p = next(p for p in desk.update(st)["ledger"]["positions"] if p["symbol"] == "BANKA")
    assert p["qty"] * p["entry_price"] + p["buy_cost"] <= cash


def test_a_buy_is_given_up_when_its_price_never_comes(st):
    desk.place_buy(st, "BANKA")
    days = [str(d) for d in sessions.load(st).between("2025-01-01", "2025-01-07")]
    assert len(days) == 5
    market(st, *days[:4])
    assert orders(st)[0]["status"] == "pending"
    market(st, days[4])
    o = orders(st)[0]
    assert o["status"] == "rejected" and "2025-01-01" in o["reason"]


def test_a_fill_day_that_turned_out_closed_moves_on(st):
    desk.place_buy(st, "BANKA")
    sessions.add(st, "2025-01-01", "closed", "Announced late")
    add_days(st, [day("BANKA", "2025-01-02", 104)])
    o = orders(st)[0]
    assert o["status"] == "filled" and o["fill_date"] == "2025-01-02"


def test_no_buy_on_prices_that_are_days_old(st, desk_clock):
    desk_clock("2025-01-01 20:00")
    assert desk.preview_buy(st, "BANKA")["ok"]                # today's close can take until tomorrow morning
    desk_clock("2025-01-02 20:00")
    o = desk.place_buy(st, "BANKA")
    assert o["status"] == "rejected" and "up to date" in o["reason"]


def test_todays_candle_is_not_used_before_the_close(st, desk_clock):
    pos = holding(st)
    add_days(st, [("BANKA", "2025-01-02", 100, 100, 50, 60)])
    desk_clock("2025-01-02 11:00")
    assert desk.update(st)["ledger"]["positions"][0]["checked_through"] == "2025-01-01"
    desk_clock("2025-01-02 15:36")
    assert desk.update(st)["ledger"]["positions"][0]["status"] == "closed" and pos["status"] == "open"


def test_the_desk_uses_upstox_prices_only(st):
    """NSE's terms do not allow its data for simulated trading."""
    add_days(st, [(s, "2025-01-01", 100, 101, 99, 100) for s in ("BANKA", "NIFTYBEES")], source="NSE")
    assert not desk.preview_buy(st, "BANKA")["checks"][0]["ok"] or desk.load(st)["processed_through"] == "2024-12-31"
    desk.place_buy(st, "BANKA", ignore_stale=True)
    add_days(st, [(s, "2025-01-02", 100, 101, 99, 100) for s in ("BANKA", "NIFTYBEES")], source="NSE")
    led = desk.update(st)["ledger"]
    assert led["positions"] == [] and led["processed_through"] == "2024-12-31"


def test_a_desk_with_only_nse_prices_says_what_it_needs(tmp_path):
    from tradeos.config import load_settings
    new = load_settings()
    new.raw["paths"] = {"data_dir": str(tmp_path / "data"), "reports_dir": str(tmp_path / "reports")}
    object.__setattr__(new, "root", tmp_path)
    add_days(new, [("BANKA", str(d.date()), 100, 101, 99, 100) for d in pd.bdate_range("2024-12-02", periods=20)], source="NSE")
    with pytest.raises(desk.DeskError, match="Upstox"):
        desk.view(new)


def test_an_order_from_before_fill_days_were_kept(st, desk_clock):
    desk_clock("2025-01-01 11:00")
    desk.place_buy(st, "BANKA", ignore_stale=True)
    led = desk.load(st)
    for o in led["orders"]:
        o.pop("fills_on", None)
        o["placed_at"] = "2025-01-01T11:00:00"
    desk.save(st, led)
    desk_clock("2025-01-02 20:00")
    add_days(st, [day("BANKA", "2025-01-01", 101), day("BANKA", "2025-01-02", 102)])
    assert orders(st)[0]["fill_date"] == "2025-01-02"
