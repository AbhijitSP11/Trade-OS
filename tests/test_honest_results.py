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


# ---- held-back dates and overlapping outcomes ------------------------------------------------

def many_stocks(st, stocks=8, last="2025-12-31", jump=None):
    """Flat prices, except a jump on one date that only someone who looked ahead could know of."""
    dates = pd.bdate_range("2023-01-02", last)
    rng = np.random.default_rng(4)
    frames = []
    for i in range(stocks):
        c = 100 * np.cumprod(1 + rng.normal(0, 0.012, len(dates)))
        if jump:
            c = np.where(dates >= jump, c * 2, c)
        frames.append(pd.DataFrame({"date": dates, "symbol": f"S{i}", "open": c, "high": c * 1.01, "low": c * 0.99,
                                    "close": c, "volume": 1e6}))
    Store(st.data_dir).upsert_partitioned("eod", pd.concat(frames, ignore_index=True), ["symbol", "date"])


def test_the_explorer_never_reads_a_held_back_price(st):
    """Events stop at the holdout, so their results must too: a 60-session result reaches 3 months further."""
    from tradeos.explore.behaviour import explore
    many_stocks(st, jump="2025-07-01")                            # every stock doubles on the first held-back day
    any_day = [{"field": "day_pct", "op": ">=", "value": -100}]
    r = explore(st, any_day, cooldown=0)
    assert r["end"] < "2025-07-01"
    for s in r["summary"]:
        assert abs(s["event_mean"]) < 3 and abs(s["base_mean"]) < 3, s
    assert max(h["to"] for h in r["histogram"] if h["count"]) < 40 and r["first_hit"]["open"] > 0
    opened = explore(st, any_day, cooldown=0, include_holdout=True)
    assert opened["end"] > "2025-07-01" and opened["summary"][-1]["event_mean"] > 5


def test_month_averages_leave_the_held_back_months_out(st):
    from tradeos.explore.compare import seasonality
    many_stocks(st, stocks=1, jump="2025-07-01")
    july = next(m for m in seasonality(st, symbol="S0")["months"] if m["month"] == "Jul")
    assert july["years"] == 2 and july["best"] < 30              # 2023 and 2024, not the doubling in 2025


def crowd(seed, stocks=40, days=700, common=0.012, own=0.008):
    """Random walks that share a market, as real stocks do."""
    rng = np.random.default_rng(seed)
    dates, market = pd.bdate_range("2021-01-04", periods=days), rng.normal(0, common, days)
    out = {}
    for i in range(stocks):
        c = 100 * np.cumprod(1 + market + rng.normal(0, own, days))
        out[f"S{i}"] = pd.DataFrame({"date": dates, "open": c, "high": c, "low": c, "close": c, "volume": 1e6})
    return out


def test_stocks_moving_together_are_not_separate_proof(monkeypatch):
    """A made-up signal that fires for most stocks on the same random days means nothing. Counting each
    stock as its own evidence would call it proven far more often than the 5% a t of 2 allows."""
    from tradeos.patterns import candles
    wrong = 0
    for seed in range(40):
        prices = crowd(seed)
        dates = next(iter(prices.values()))["date"]
        rng = np.random.default_rng(1000 + seed)
        fires = set(dates[rng.random(len(dates)) < 0.03])
        monkeypatch.setattr(candles, "detect", lambda p, fires=fires: _only(p, fires))
        ev = candles.events(prices)
        row = next(r for r in candles.pattern_stats(ev, pd.Timestamp("2030-01-01")) if r["id"] == "hammer")
        wrong += abs(row["find_t"] or 0) >= 2
    assert wrong <= 6, f"{wrong} of 40 random signals looked proven"


def _only(p, fires):
    from tradeos.patterns.candles import PATTERNS
    d = pd.DataFrame({k: np.zeros(len(p), bool) for k in PATTERNS})
    d.insert(0, "date", p["date"].to_numpy())
    d["hammer"] = d["date"].isin(fires).to_numpy()
    return d


def test_a_sector_move_that_lasts_days_is_one_event():
    from tradeos.links.sectors import FOLLOW, Z, apart, lead_lag, zscores
    rng = np.random.default_rng(5)
    dates = pd.bdate_range("2021-01-04", periods=600)
    ex = pd.DataFrame(rng.normal(0, 1, (600, 3)), index=dates, columns=["Banks", "IT", "Pharma"])
    for start in range(80, 560, 30):
        ex.iloc[start:start + 3, 0] = 5.0                        # three strong days in a row
    z = zscores(ex)["Banks"]
    all_days = z[z.abs() >= Z].dropna()
    events = apart(all_days, ex.index)
    gaps = np.diff(ex.index.get_indexer(events.index))
    assert len(events) < len(all_days) and gaps.min() >= FOLLOW
    link = next(r for r in lead_lag(ex, pd.Timestamp("2030-01-01")) if (r["leader"], r["follower"]) == ("Banks", "IT"))
    assert link["all_n"] <= len(events)
