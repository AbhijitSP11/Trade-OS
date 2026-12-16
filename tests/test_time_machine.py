"""Time Machine replays and risk-based position sizing."""
import numpy as np
import pandas as pd
import pytest

from tradeos.config import load_settings
from tradeos.explore import timemachine as tm
from tradeos.risk.rules import RiskConfig, loss_at_stop, share_quantity, size_mode, target_allocation


def bars_from_closes(closes, sym="X", wiggle=0.01):
    c = np.asarray(closes, float)
    d = pd.bdate_range(end="2024-12-31", periods=len(c))
    return pd.DataFrame({"date": d, "symbol": sym, "open": c, "high": c * (1 + wiggle), "low": c * (1 - wiggle),
                         "close": c, "volume": 1e6})


@pytest.fixture()
def st(tmp_path):
    st = load_settings()
    st.raw["paths"] = {"data_dir": str(tmp_path / "data"), "reports_dir": str(tmp_path / "reports")}
    object.__setattr__(st, "root", tmp_path)
    return st


def test_simulate_rules_gap_both_and_time():
    # one ratio row repeated: every replay sees the same day
    gap_down = np.array([[0.90, 0.95, 0.88, 0.93]])
    s = tm.simulate(np.repeat(gap_down, 10, axis=0), 100, 0.07, 0.20, 5, runs=1000)
    assert (s["outcome"] == "stop").all() and np.allclose(s["exit"], 90) and (s["days"] == 1).all()
    both = np.array([[1.0, 1.25, 0.90, 1.0]])           # touches stop and target on one day -> stop
    s = tm.simulate(np.repeat(both, 10, axis=0), 100, 0.07, 0.20, 5, runs=1000)
    assert (s["outcome"] == "stop").all() and np.allclose(s["exit"], 93)
    flat = np.array([[1.0, 1.01, 0.99, 1.0]])
    s = tm.simulate(np.repeat(flat, 10, axis=0), 100, 0.07, 0.20, 5, runs=1000)
    assert (s["outcome"] == "time").all() and (s["days"] == 5).all()
    up = np.array([[1.0, 1.05, 0.99, 1.04]])             # target 120 reached on day 5 (1.04**4 * 1.05)
    s = tm.simulate(np.repeat(up, 10, axis=0), 100, 0.07, 0.20, 10, runs=1000)
    assert (s["outcome"] == "target").all() and np.allclose(s["exit"], 120) and (s["days"] == 5).all()


def test_run_is_reproducible_odds_sum_and_verdict(st):
    rng = np.random.default_rng(3)
    b = bars_from_closes(100 * np.cumprod(1 + rng.normal(0.0005, 0.02, 900)))
    r1 = tm.run(st, "X", bars=b, runs=5000)
    r2 = tm.run(st, "X", bars=b, runs=5000)
    assert r1["odds"] == r2["odds"]
    o = r1["odds"]
    assert o["target_first_pct"] + o["stop_first_pct"] + o["neither_pct"] == pytest.approx(100, abs=0.2)
    assert r1["breakeven_win_pct"] == pytest.approx(7 / 27 * 100, abs=0.1)
    assert len(r1["fan"]) == r1["horizon"] and r1["fan"][0]["p5"] <= r1["fan"][0]["p95"]
    assert sum(h["count"] for h in r1["r_histogram"]) == 5000
    assert r1["history"]["tries"] > 0 and r1["entry"] == r1["last_close"]


def test_run_strong_trend_reads_in_favour_and_as_of_uses_only_past(st):
    b = bars_from_closes(100 * 1.01 ** np.arange(400), wiggle=0.005)    # steady +1% a day
    r = tm.run(st, "X", bars=b, runs=2000)
    assert r["odds"]["target_first_pct"] > 95 and r["verdict"]["label"] == "strongly in favour"
    past = tm.run(st, "X", bars=b, runs=2000, as_of=str(b["date"].iloc[300].date()))
    assert past["as_of"] == str(b["date"].iloc[300].date())
    assert past["last_close"] == pytest.approx(b["close"].iloc[300], abs=0.01)


def test_run_refuses_short_history_and_bad_inputs(st):
    b = bars_from_closes(np.linspace(100, 110, 50))
    with pytest.raises(tm.TimeMachineError, match="at least"):
        tm.run(st, "X", bars=b)
    with pytest.raises(tm.TimeMachineError):
        tm.run(st, "X", bars=b, stop_pct=0)
    with pytest.raises(tm.TimeMachineError, match="no stored prices"):
        tm.run(st, "NOPE")


def test_verdict_bands():
    assert tm.verdict(28, 25.9)["label"] == "close to break-even"
    assert tm.verdict(35, 25.9)["label"] == "leans in favour"
    assert tm.verdict(15, 25.9)["label"] == "leans against"
    assert tm.verdict(50, 25.9)["label"] == "strongly in favour"
    assert tm.verdict(None, 25.9)["label"] == "no decided trades"


def test_risk_sizing():
    eq = RiskConfig()
    assert target_allocation(1_300_000, eq) == pytest.approx(260_000)
    risk = RiskConfig(size_mode="risk", risk_per_trade_pct=0.01, stop_pct=0.07)
    alloc = target_allocation(1_300_000, risk)
    assert alloc == pytest.approx(1_300_000 * 0.01 / 0.07)
    qty = share_quantity(alloc, 1000, 1_300_000, 0)
    assert loss_at_stop(qty, 1000, risk) <= 13_000 + 1e-6
    tight = RiskConfig(size_mode="risk", risk_per_trade_pct=0.02, stop_pct=0.03)   # would be 67%: capped at 20%
    assert target_allocation(1_000_000, tight) == pytest.approx(200_000)
    assert size_mode({"position_size_mode": "Risk"}) == "risk"
    with pytest.raises(ValueError):
        size_mode({"position_size_mode": "kelly"})
    cfg = RiskConfig.from_settings({"max_positions": 5, "max_sector_weight": 0.3, "position_size_mode": "risk",
                                    "risk_per_trade_pct": 0.015},
                                   {"target_pct": 0.2, "stop_pct": 0.07, "time_exit_trading_days": 40})
    assert cfg.size_mode == "risk" and cfg.risk_per_trade_pct == 0.015
