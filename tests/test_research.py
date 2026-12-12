import json

import numpy as np
import pandas as pd
import pytest

from tradeos import runs
from tradeos.backtest.metrics import drawdown_durations, kelly, summarize
from tradeos.backtest.strategies import STRATEGIES, compute_strategy_signals
from tradeos.backtest.strategy import ScreenConfig
from tradeos.config import load_settings
from tradeos.research import checklist, clip_to_holdout, read_variants, walk_forward, windows

BASE = ScreenConfig(min_avg_traded_value_cr=0.0, min_price=0.0)


@pytest.fixture()
def st(tmp_path):
    st = load_settings()
    st.raw["paths"] = {"data_dir": str(tmp_path / "data"), "reports_dir": str(tmp_path / "reports")}
    st.raw["research"] = {"holdout_start": "2025-07-01", "train_years": 2, "test_months": 6, "min_trades": 30}
    object.__setattr__(st, "root", tmp_path)
    return st


def panel(n=400, k=12, seed=1):
    rng = np.random.default_rng(seed)
    dates = pd.bdate_range("2022-01-03", periods=n)
    out = {}
    for i in range(k):
        vol = 0.005 + 0.003 * i
        c = 100 * np.exp(np.cumsum(rng.normal(0.0004 * (i - 5), vol, n)))
        out[f"S{i:02d}"] = pd.DataFrame({"date": dates, "open": c, "high": c * 1.01, "low": c * 0.99, "close": c,
                                         "volume": np.full(n, 1e6)})
    return out


@pytest.mark.parametrize("sid", [s.id for s in STRATEGIES])
def test_signals_use_no_future_data(sid):
    prices = panel()
    full = compute_strategy_signals(sid, {}, prices, BASE)
    cut_day = prices["S00"]["date"].iloc[320]
    cut = {s: df[df["date"] <= cut_day] for s, df in prices.items()}
    part = compute_strategy_signals(sid, {}, cut, BASE)
    for s in prices:
        a = full[s].loc[:cut_day]
        b = part[s].loc[:cut_day]
        assert (a["signal"] == b["signal"]).all(), f"{sid} {s}: signal changed when future bars were removed"


def test_cross_sectional_picks_top_and_low_vol_picks_calm():
    prices = panel()
    day = prices["S00"]["date"].iloc[-1]
    xs = compute_strategy_signals("xs_momentum", {"lookback": 126, "top_fraction": 0.2}, prices, BASE)
    picked = [s for s in prices if xs[s].loc[day, "signal"]]
    mom = {s: prices[s]["close"].iloc[-1 - 21] / prices[s]["close"].iloc[-1 - 126] for s in prices}
    best = sorted(mom, key=mom.get, reverse=True)[: len(picked)]
    assert 1 <= len(picked) <= 3 and set(picked) == set(best)
    lv = compute_strategy_signals("low_vol", {"window": 60, "bottom_fraction": 0.2}, prices, BASE)
    calm = {s for s in prices if lv[s].loc[day, "signal"]}
    assert calm <= {"S00", "S01", "S02"}        # the lowest-volatility names, if above their 200-day


def test_ts_momentum_needs_history():
    prices = panel()
    ts = compute_strategy_signals("ts_momentum", {"lookback": 252, "min_return": 0.0}, prices, BASE)
    assert not ts["S11"]["signal"].iloc[:252].any()


def test_holdout_clip(st):
    s, e, note = clip_to_holdout(st, "2020-01-01", "2026-12-01", use_holdout=False)
    assert str(e.date()) == "2025-06-30" and "held back" in note
    assert clip_to_holdout(st, "2020-01-01", "2026-12-01", use_holdout=True)[1] == pd.Timestamp("2026-12-01")
    with pytest.raises(ValueError):
        clip_to_holdout(st, "2025-08-01", "2026-12-01", use_holdout=False)


def test_windows_roll_until_end():
    w = windows(pd.Timestamp("2018-01-01"), pd.Timestamp("2021-06-30"), 2, 6)
    assert [str(x["test_start"].date()) for x in w] == ["2020-01-01", "2020-07-01", "2021-01-01"]
    assert all(x["train_end"] < x["test_start"] for x in w)


def eq_from_returns(dates, r):
    return pd.DataFrame({"date": dates, "equity": 100 * np.cumprod(1 + np.asarray(r))})


def test_walk_forward_chooses_on_train_only():
    dates = pd.bdate_range("2018-01-01", "2020-12-31")
    n = len(dates)
    rng = np.random.default_rng(0)
    first = dates < pd.Timestamp("2020-01-01")
    # A is good in the training years and bad after; B the reverse. Walk-forward must pick A
    # for the 2020 window (it cannot see 2020) and so get A's poor 2020.
    ra = np.where(first, 0.002, -0.002) + rng.normal(0, 0.001, n)
    rb = np.where(first, -0.002, 0.002) + rng.normal(0, 0.001, n)
    runs_ = [{"params": {"v": "A"}, "equity": eq_from_returns(dates, ra), "trades": pd.DataFrame()},
             {"params": {"v": "B"}, "equity": eq_from_returns(dates, rb), "trades": pd.DataFrame()}]
    wf = walk_forward(runs_, windows(pd.Timestamp("2018-01-01"), pd.Timestamp("2020-12-31"), 2, 6))
    assert [w["chosen"] for w in wf["windows"]] == ["v=A", "v=A"]
    assert wf["oos"]["total_return_pct"] < 0 and wf["oos"]["efficiency"] < 0


def test_drawdown_duration_and_kelly():
    d = pd.bdate_range("2024-01-01", periods=8)
    assert drawdown_durations(pd.Series([1, 2, 1.5, 1.8, 2.1, 2.0, 2.2, 2.1]), d) == (2, 3, False)
    assert drawdown_durations(pd.Series([1, 2, 1.9, 1.8, 1.7, 1.6, 1.5, 1.4]), d)[2] is True
    k = kelly(pd.DataFrame({"return_pct": [20, 20, -7, -7]}))
    assert k["kelly_fraction"] == pytest.approx(0.5 - 0.5 / (20 / 7), abs=1e-3)


def test_checklist_flags_same_day_fill(st):
    trades = pd.DataFrame({"signal_date": ["2024-01-02"], "entry_date": ["2024-01-02"], "costs": [10.0],
                           "return_pct": [1.0], "pnl": [10.0], "days_held": [3], "dividends": [0.0],
                           "exit_reason": ["time"], "entry_price": [100.0], "exit_price": [101.0], "qty": [10]})
    eq = pd.DataFrame({"date": pd.bdate_range("2024-01-01", periods=5), "equity": [100, 101, 102, 101, 103.0],
                       "invested": [0.0] * 5})
    summ = summarize(eq, trades, slippage_bps=10)
    items = {i["id"]: i for i in checklist(st, summ, trades, {"params": {"universe": "current"},
                                                              "settings": {"execution": {"slippage_bps": 10}}})}
    assert items["next_bar"]["status"] == "fail" and items["universe"]["status"] == "fail"
    assert items["sample"]["status"] == "warn" and items["costs"]["status"] == "pass"


def test_demo_run_logs_variant_and_writes_checklist(st):
    out = runs.run_demo(st, "2018-01-01", "2026-11-30", strategy="low_vol")
    items = json.loads((out / "checklist.json").read_text())
    assert {i["id"]: i["status"] for i in items}["next_bar"] == "pass"
    assert json.loads((out / "summary.json").read_text())["end"] <= "2025-06-30"   # held back
    v = read_variants(st)
    assert len(v) == 1 and v.iloc[0]["strategy"] == "low_vol"


def test_compare_api(st):
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient
    from tradeos.api import create_app
    out = runs.compare(st, "2018-01-01", "2026-11-30", demo=True, use_holdout=True, strategies=["low_vol"], progress=lambda m: None)
    c = TestClient(create_app(st))
    r = c.get(f"/api/reports/{out.name}").json()
    s = r["strategies"][0]
    assert r["kind"] == "compare" and len(s["variants"]) == 4 and s["walk_forward"]["oos"]["trades"] > 0
    assert s["holdout"]["start"] >= "2025-07-01"
    cur = c.get(f"/api/reports/{out.name}/curves").json()
    assert cur["in_sample"][0]["low_vol"] == 100 and cur["oos"]
    assert any(x["kind"] == "compare" for x in c.get("/api/reports").json())
    assert c.get("/api/strategies").json()["research"]["holdout_start"] == "2025-07-01"
