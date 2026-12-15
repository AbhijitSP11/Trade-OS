import json
import time

import numpy as np
import pandas as pd
import pytest

from tradeos import runs
from tradeos.backtest.rulebook_test import (Inputs, _fund_at, information_coefficient, list_runs, month_ends,
                                            portfolio, read_run, replay)
from tradeos.config import load_settings
from tradeos.data.universe import StaticUniverse
from tradeos.rules.rulebook import parse_rulebook, rules_path

SIMPLE = """
[meta]
label = "t1"
[verdict]
buy_min = 60
watch_min = 30
[[score]]
id = "trend"
label = "Above the 50-day average"
field = "above_sma50"
op = "=="
value = true
points = 100
"""


@pytest.fixture()
def st(tmp_path):
    st = load_settings()
    st.raw["paths"] = {"data_dir": str(tmp_path / "data"), "reports_dir": str(tmp_path / "reports")}
    (tmp_path / "config").mkdir()
    real = rules_path(st)
    object.__setattr__(st, "root", tmp_path)
    (tmp_path / "config" / "rules.example.toml").write_text(real.read_text())
    return st


def bars(prices, start="2019-01-01"):
    d = pd.bdate_range(start, periods=len(prices))
    p = np.asarray(prices, float)
    return pd.DataFrame({"date": d, "open": p, "high": p * 1.01, "low": p * 0.99, "close": p, "volume": 1e6})


def test_month_ends_are_last_trading_days():
    d = pd.bdate_range("2020-01-01", "2020-03-31")
    me = month_ends(d, "2020-01-01", "2020-03-31")
    assert [x.strftime("%m-%d") for x in me] == ["01-31", "02-28", "03-31"]


def test_fundamentals_are_point_in_time():
    f = pd.DataFrame({"symbol": ["A", "A"], "fund_as_of": pd.to_datetime(["2020-01-10", "2020-06-10"]),
                      "roe": [10.0, 30.0]})
    assert _fund_at(f, pd.Timestamp("2020-03-31"))["A"]["roe"] == 10.0
    assert _fund_at(f, pd.Timestamp("2020-06-30"))["A"]["roe"] == 30.0
    assert _fund_at(f, pd.Timestamp("2019-12-31")) == {}


def test_replay_uses_only_past_bars_and_caps_outcomes_at_end():
    n = 700
    up = bars(np.linspace(100, 300, n))           # steady rise: always above its 50-day average
    down = bars(np.linspace(300, 100, n))         # steady fall: never above it
    inp = Inputs(prices={"UP": up, "DOWN": down}, universe=StaticUniverse(pd.DataFrame({"symbol": ["UP", "DOWN"], "industry": ["X", "Y"]})), bench=None,
                 fundamentals=pd.DataFrame(), notes=[])
    rb = parse_rulebook(SIMPLE, "t")
    end = up["date"].iloc[500]
    df = replay(rb, inp, up["date"].iloc[260], end)
    assert set(df["symbol"]) == {"UP", "DOWN"}
    assert (df[df.symbol == "UP"]["score"] == 100).all() and (df[df.symbol == "DOWN"]["score"] == 0).all()
    # no outcome may land after `end` (held-back period protection)
    last = df["date"].max()
    assert pd.isna(df.loc[df.date == last, "ret_3m"]).all()
    has_1y = df.dropna(subset=["ret_1y"]) if "ret_1y" in df else df.iloc[0:0]
    assert has_1y.empty  # 252 sessions after the first month-end is past `end`


def test_information_coefficient_sign():
    rows = []
    for m in range(3):
        for k in range(6):
            rows.append({"date": pd.Timestamp(2020, m + 1, 28), "score": k * 10, "ret_3m": k * 1.0 + m})
    ic = information_coefficient(pd.DataFrame(rows))
    assert ic["3m"]["mean"] == pytest.approx(1.0) and ic["3m"]["months"] == 3
    assert ic["6m"] is None


def test_portfolio_charges_turnover():
    p = {"A": bars(np.linspace(100, 110, 60)), "B": bars(np.linspace(100, 90, 60))}
    ends = month_ends(pd.DatetimeIndex(p["A"]["date"]), p["A"]["date"].iloc[0], p["A"]["date"].iloc[-1])
    df = pd.DataFrame([{"date": d, "symbol": s, "score": 90 if s == "A" else 10, "passes": True,
                        "disqualified": False} for d in ends for s in ("A", "B")])
    free = portfolio(df, p, None, 1, 0.0)
    costly = portfolio(df, p, None, 1, 0.01)
    assert free["curve"]["picks"].eq("A").all()
    assert costly["cagr_pct"] < free["cagr_pct"]


def test_demo_run_end_to_end(st):
    out = runs.rulebook_test(st, "2018-01-01", "2026-11-30", demo=True, compare_text=SIMPLE)
    s = json.loads((out / "summary.json").read_text())  # valid JSON (no NaN)
    assert s["end"] < "2025-07-01"  # stopped before the held-back period
    assert s["observations"] > 1000 and s["bands"] and s["verdicts"] and s["rules"]
    assert s["portfolio"]["months"] > 50
    assert s["compare"]["rulebook"] == "proposed"
    assert any("SYNTHETIC" in n for n in s["notes"])
    assert any("fundamentals.csv" in n for n in s["notes"])
    assert list_runs(st)[0]["id"] == out.name
    r = read_run(st, out.name)
    assert r["curve"] and "equity" in r["curve"][0]
    with pytest.raises(FileNotFoundError):
        read_run(st, "../x")
    v = pd.read_csv(st.reports_dir / "variants.csv")
    assert (v["strategy"] == "rulebook").any()


def test_bad_rulebook_is_setup_error(st):
    with pytest.raises(runs.SetupError):
        runs.rulebook_test(st, "2018-01-01", "2020-01-01", demo=True, rules_text="[[score]]\nid = 1")


def test_api_runs_in_background(st):
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient

    from tradeos.api import create_app
    c = TestClient(create_app(st))
    r = c.post("/api/rulebook-tests", json={"start": "2019-01-01", "end": "2022-12-31", "demo": True})
    assert r.status_code == 200
    for _ in range(300):
        s = c.get("/api/rulebook-tests/status").json()
        if not s["running"]:
            break
        time.sleep(0.2)
    assert s["error"] is None and s["id"]
    assert c.get("/api/rulebook-tests").json()[0]["id"] == s["id"]
    res = c.get(f"/api/rulebook-tests/{s['id']}").json()
    assert res["bands"] and res["curve"]
    assert c.get("/api/rulebook-tests/nope").status_code == 404
