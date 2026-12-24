"""Test results must not look better than they are: benchmark, overlap, survivorship, holdout."""
import numpy as np
import pandas as pd
import pytest

from tradeos.backtest import rulebook_test
from tradeos.backtest.metrics import summarize
from tradeos.config import load_settings
from tradeos.data.store import Store
from tradeos.explore import timemachine
from tradeos.research import checklist
from tradeos.verdict import score_history


@pytest.fixture()
def st(tmp_path):
    st = load_settings()
    st.raw["paths"] = {"data_dir": str(tmp_path / "data"), "reports_dir": str(tmp_path / "reports")}
    st.raw["research"] = {**st.raw.get("research", {}), "holdout_start": "2025-07-01"}
    object.__setattr__(st, "root", tmp_path)
    return st


def item(st, summary, key, params=None):
    items = checklist(st, summary, pd.DataFrame(), {"params": params or {}})
    return next(i for i in items if i["id"] == key)


def test_following_a_rising_index_is_not_skill(st):
    rng = np.random.default_rng(0)
    dates = pd.bdate_range("2020-01-01", periods=750)
    index = 100 * np.cumprod(1 + rng.normal(0.002, 0.01, len(dates)))
    equity = pd.DataFrame({"date": dates, "equity": index * (1 + rng.normal(0, 0.001, len(dates))), "invested": index})
    s = summarize(equity, pd.DataFrame(), pd.DataFrame({"date": dates, "tri": index}))
    assert s["t_stat"] > 2 and abs(s["excess_t_stat"]) < 2
    assert item(st, s, "t_stat")["status"] == "warn"
    no_bench = summarize(equity, pd.DataFrame())
    assert item(st, no_bench, "t_stat")["status"] == "warn"


def test_overlapping_months_shrink_the_rulebook_t_stat():
    rng = np.random.default_rng(1)
    dates = pd.Series(np.repeat(pd.date_range("2020-01-31", periods=24, freq="ME"), 10))
    passed = pd.Series(np.tile([True] * 5 + [False] * 5, 24))
    values = pd.Series(rng.normal(0, 5, 240) + np.where(passed, 1.0, 0.0))
    one_month = rulebook_test._tstat(dates, values, passed, ~passed, 21)
    three_months = rulebook_test._tstat(dates, values, passed, ~passed, 63)
    assert three_months == pytest.approx(one_month / np.sqrt(3))


def test_empty_changes_file_fails_the_survivorship_check(st):
    run = {"universe": "pit", "start": "2019-01-01", "end": "2024-01-01"}
    for n, status in [(0, "fail"), (2, "warn"), (10, "pass")]:
        assert item(st, {}, "universe", {**run, "index_changes": n})["status"] == status


def test_track_records_stop_before_the_holdout(st):
    c = 100 * np.cumprod(1 + np.random.default_rng(2).normal(0.0005, 0.015, 900))
    dates = pd.bdate_range("2023-01-02", periods=len(c))
    assert dates[-1] > pd.Timestamp("2026-01-01")
    Store(st.data_dir).upsert_partitioned("eod", pd.DataFrame(
        {"date": dates, "symbol": "ABC", "open": c, "high": c * 1.01, "low": c * 0.99, "close": c, "volume": 1e6}),
        ["symbol", "date"])
    assert score_history(st, "ABC")["to"] < "2025-07-01"
    r = timemachine.run(st, "ABC", runs=1000)
    assert r["history"]["to"] < "2025-07-01" and r["as_of"] > "2026-01-01"
    assert any("held back" in n for n in r["notes"])
