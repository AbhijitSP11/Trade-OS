"""A split or bonus re-adjusts stored prices. Saved prices (journal, paper desk, radar) must follow."""
import numpy as np
import pandas as pd
import pytest

from tradeos.config import load_settings
from tradeos.data.bars import rebase_factor
from tradeos.data.store import Store
from tradeos.journal.grading import grade_all
from tradeos.journal.insights import latest_signals
from tradeos.journal.store import Context, log_signal, verify
from tradeos.paper import desk
from tradeos.screener import radar

D0 = "2026-01-02"


@pytest.fixture()
def st(tmp_path):
    st = load_settings()
    st.raw["paths"] = {"data_dir": str(tmp_path / "data"), "reports_dir": str(tmp_path / "reports")}
    object.__setattr__(st, "root", tmp_path)
    return st


def put(st, sym, closes, start=D0):
    c = np.asarray(closes, float)
    df = pd.DataFrame({"date": pd.bdate_range(start=start, periods=len(c)), "symbol": sym, "open": c,
                       "high": c * 1.001, "low": c * 0.999, "close": c, "volume": 1e6, "source": "UPSTOX"})
    Store(st.data_dir).upsert_partitioned("eod", df, ["symbol", "date"])


def test_rebase_factor_ignores_small_moves_and_missing_days():
    bars = pd.DataFrame({"date": pd.to_datetime([D0]), "close": [50.0]})
    assert rebase_factor(bars, D0, 100.0) == 0.5
    assert rebase_factor(bars, D0, 75.01) == 2 / 3           # paise rounding does not leak into quantities
    assert rebase_factor(bars, D0, 50.1) == 1.0
    assert rebase_factor(bars, "2026-01-05", 100.0) == 1.0


def test_bonus_does_not_grade_as_a_loss(st):
    put(st, "ABC", [100.0] * 10)
    log_signal(st, {"source": "claude", "symbol": "ABC", "call": "Buy", "entry": 100, "stop": 93, "target": 120},
               Context(date=D0, price=100.0, rule_score=1.0, rule_verdict="Watch", rulebook="v1"))
    put(st, "ABC", [50.0] * 10)          # 1:1 bonus: the whole history is re-adjusted
    g = grade_all(st).iloc[0]
    assert g["return_pct"] == pytest.approx(0) and g["first_hit"] == "neither"
    assert g["price"] == 100 and g["price_factor"] == 0.5 and verify(st) == []   # locked entry untouched
    shown = latest_signals(st)["ABC"]
    assert (shown["price"], shown["stop"], shown["target"]) == (50, 46.5, 60)


def bought(st):
    """A desk holding ABC at about 100, filled on the day after D0."""
    put(st, "ABC", [100.0])
    desk.load(st)
    assert desk.place_buy(st, "ABC")["status"] == "pending"
    put(st, "ABC", [100.0, 100.0])
    led = desk.update(st)["ledger"]
    return led, dict(led["positions"][0])


@pytest.mark.parametrize("factor", [0.5, 0.2, 10.0])
def test_desk_holds_then_restates_after_a_confirmed_split(st, factor):
    led, before = bought(st)
    equity = led["equity"][-1]["equity"]
    put(st, "ABC", [100 * factor] * 3)   # history re-adjusted, plus one new flat day
    r = desk.update(st)
    pos = r["ledger"]["positions"][0]
    assert pos["status"] == "open" and r["processed"] == 1 and pos["hold"]["factor"] == pytest.approx(factor)
    assert (pos["qty"], pos["stop"], pos["entry_price"]) == (before["qty"], before["stop"], before["entry_price"])
    assert r["ledger"]["equity"][-1]["equity"] == pytest.approx(equity, abs=1)
    assert [e["kind"] for e in r["events"]] == ["hold"]
    assert desk.update(st)["events"] == []                    # one alert, not one a run

    with pytest.raises(desk.DeskError):
        desk.resolve(st, "ABC", "split", 3.0, "2026-01-06")   # not the change seen in the prices
    pos = desk.resolve(st, "ABC", "split", 1 / factor, "2026-01-06")
    assert pos["status"] == "open" and "hold" not in pos
    assert pos["qty"] == pytest.approx(before["qty"] / factor, abs=1)
    assert pos["stop"] == pytest.approx(before["stop"] * factor, rel=1e-4)
    assert pos["entry_price"] == pytest.approx(before["entry_price"] * factor, rel=1e-4)
    assert pos["checked_through"] == desk.load(st)["processed_through"]   # missed sessions were checked
    assert desk.update(st)["events"] == []


def test_a_small_price_correction_holds_and_changes_nothing(st):
    led, before = bought(st)
    put(st, "ABC", [99.2, 99.2])                              # 0.8% restatement
    pos = desk.update(st)["ledger"]["positions"][0]
    assert pos["hold"] and (pos["qty"], pos["stop"]) == (before["qty"], before["stop"])
    pos = desk.resolve(st, "ABC", "correction")
    assert "hold" not in pos and (pos["qty"], pos["stop"]) == (before["qty"], before["stop"])
    assert pos["last_close"] == pytest.approx(99.2) and desk.update(st)["events"] == []


def test_desk_holds_an_old_ledger_without_a_new_day(st):
    led, before = bought(st)
    del led["positions"][0]["last_close_date"]           # a ledger written before these fields
    del led["positions"][0]["checked_through"]
    desk.save(st, led)
    put(st, "ABC", [50.0, 50.0])
    assert desk.update(st)["processed"] == 0
    pos = desk.load(st)["positions"][0]
    assert pos["hold"] and pos["qty"] == before["qty"]


def test_desk_pays_a_fraction_of_a_share_in_cash(st):
    led, before = bought(st)
    f = 0.75                                             # 1:3 bonus
    put(st, "ABC", [75.0, 75.0])
    desk.update(st)
    pos = desk.resolve(st, "ABC", "split", 4 / 3, "2026-01-06")
    after = desk.load(st)
    assert pos["qty"] == int(before["qty"] / f) and pos["adjust_pnl"] is not None
    assert after["cash"] + pos["qty"] * pos["last_close"] == pytest.approx(led["cash"] + before["qty"] * 100, abs=1)


def test_desk_holds_when_the_validation_split_factor_changes(st):
    """NSE prices are stored raw; validation records the factor instead of rewriting them."""
    _, before = bought(st)
    days = pd.bdate_range(start=D0, periods=3)
    put(st, "ABC", [100.0, 100.0, 50.0])
    Store(st.data_dir).upsert_partitioned("eod_validated", pd.DataFrame(
        {"date": days, "symbol": "ABC", "status": "VERIFIED", "split_factor": [2.0, 2.0, 1.0]}), ["symbol", "date"])
    pos = desk.update(st)["ledger"]["positions"][0]
    assert pos["status"] == "open" and pos["hold"] and pos["qty"] == before["qty"]
    pos = desk.resolve(st, "ABC", "split", 2, str(days[2].date()))
    assert pos["status"] == "open" and pos["qty"] == before["qty"] * 2


def test_radar_follow_up_moves_levels_with_the_prices(st):
    store = Store(st.data_dir)
    radar.save(store, pd.DataFrame([{"date": D0, "symbol": "ABC", "company": "", "setup": "s", "setup_label": "S",
                                     "close": 100.0, "trigger": 102.0, "stop": 95.0, "target": 120.0}]))
    bars = pd.DataFrame({"date": pd.bdate_range(start=D0, periods=3), "symbol": "ABC", "open": [50, 50, 51.5],
                         "high": [50, 50.5, 52], "low": [50, 49.5, 51], "close": [50, 50, 51.5]})
    row = radar.history(store, bars, "2026-02-01").iloc[0]
    assert row["status"] == "Triggered" and row["trigger"] == 51 and row["stop"] == 47.5
