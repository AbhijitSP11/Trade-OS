"""Buy verdict on the Stock lookup page: chart verdict, trade plan and your buy rules."""
import numpy as np
import pandas as pd
import pytest

from tradeos import verdict
from tradeos.config import load_settings
from tradeos.data.store import Store


def series(symbol, n=420, drift=0.002, seed=0):
    rng = np.random.default_rng(seed)
    c = 100 * np.exp(np.cumsum(drift + rng.normal(0, 0.01, n)))
    d = pd.bdate_range(end="2026-12-16", periods=n)
    return pd.DataFrame({"date": d, "symbol": symbol, "series": "EQ", "prev_close": c, "open": c * 0.998,
                         "high": c * 1.01, "low": c * 0.99, "close": c, "volume": 2e6, "deliv_pct": 45.0, "source": "NSE"})


@pytest.fixture()
def st(tmp_path):
    st = load_settings()
    st.raw["paths"] = {"data_dir": str(tmp_path / "data"), "reports_dir": str(tmp_path / "reports")}
    object.__setattr__(st, "root", tmp_path)
    Store(st.data_dir).upsert_partitioned("eod", pd.concat([series("UPCO"), series("DOWNCO", drift=-0.002, seed=1)]),
                                          ["symbol", "date"])
    return st


def test_uptrend_reads_buy_and_downtrend_reads_sell(st):
    up = verdict.chart_verdict(st, "UPCO")
    down = verdict.chart_verdict(st, "DOWNCO")
    assert up["score"] > 20 and up["verdict"] in ("buy", "strong_buy")
    assert down["score"] < -20 and down["verdict"] in ("sell", "strong_sell")
    assert {c["group"] for c in up["checks"]} >= {"Trend", "Momentum", "Levels"}
    p = up["plan"]
    assert p["stop"] < p["entry"] < p["target_2"]
    assert p["stop_pct"] <= 7.01                            # never further than the stop in settings
    assert up["history"] is None or up["history"]["all"]["n"] >= 20


def test_score_skips_missing_fields_and_bands():
    assert verdict.score_of(verdict.chart_checks({})) is None
    assert verdict.band(None)[0] == "none"
    assert verdict.band(60)[0] == "strong_buy" and verdict.band(0)[0] == "wait" and verdict.band(-60)[0] == "strong_sell"


def test_pattern_against_its_record_is_not_counted():
    dates = ["2026-12-14", "2026-12-15", "2026-12-16"]
    marks = [{"date": "2026-12-16", "pattern": "hammer", "label": "Hammer", "direction": "bullish", "kind": "candle"},
             {"date": "2026-12-15", "pattern": "bull_flag", "label": "Bull flag", "direction": "bullish", "kind": "chart"}]
    track = [{"pattern": "hammer", "all_edge_10": -0.4, "holds_up": False},
             {"pattern": "bull_flag", "all_edge_10": 0.8, "holds_up": True}]
    out = {c["pattern"]: c for c in verdict.pattern_checks(marks, track, "2026-12-16", dates)}
    assert out["hammer"]["points"] == 0
    assert out["bull_flag"]["points"] == 4                   # chart pattern 2, doubled for a proven record


def test_rules_percent_must_pass_and_gaps(st):
    row = verdict.stock_row(st, "UPCO")
    rs = verdict.check_set({"id": "mine", "label": "Mine", "buy_at": 60, "rules": [
        {"field": "above_sma200", "op": "==", "value": True, "weight": 2, "must": True},
        {"field": "rsi14", "op": "<=", "value": 1, "weight": 1},
        {"field": "close", "op": ">", "value": "sma50", "weight": 1}]})
    v = verdict.rule_verdict(row, rs)
    assert v["percent"] == 75.0 and v["verdict"] == "buy"
    rsi_rule = next(r for r in v["rules"] if r["field"] == "rsi14")
    assert rsi_rule["status"] == "fail" and rsi_rule["gap"] < 0     # RSI has to fall to pass
    rs["rules"][0]["value"] = False                                 # must-pass now fails
    v = verdict.rule_verdict(row, rs)
    assert v["verdict"] == "wait" and "must-pass" in v["reason"]


def test_rule_set_validation_and_save(st):
    with pytest.raises(verdict.RuleError) as e:
        verdict.check_set({"id": "x!", "buy_at": 0, "rules": [{"field": "nope", "op": ">=", "value": 1}]})
    assert "id" in str(e.value) and "buy_at" in str(e.value) and "unknown field" in str(e.value)
    saved = verdict.save_set(st, {"id": "dip", "label": "Dip", "buy_at": 80,
                                  "rules": [{"field": "rsi14", "op": "<=", "value": 40, "weight": 2}]})
    assert saved["rules"][0]["weight"] == 2
    ids = [s["id"] for s in verdict.rule_sets(st)]
    assert ids[0] == "dip" and "starter_pullback" in ids
    with pytest.raises(verdict.RuleError):
        verdict.save_set(st, {**verdict.STARTERS[0]})
    assert verdict.drop_set(st, "dip") and not verdict.drop_set(st, "dip")


def test_api_verdict(st):
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient

    from tradeos.api import create_app
    c = TestClient(create_app(st))
    v = c.get("/api/verdict/UPCO").json()
    assert v["chart"]["label"] and v["rules"]["set"]["id"] == "starter_pullback" and v["sets"]
    assert c.get("/api/verdict/UPCO?rules=starter_breakout").json()["rules"]["set"]["id"] == "starter_breakout"
    assert c.get("/api/verdict/NOPE").status_code == 404
    draft = {"label": "Draft", "buy_at": 100, "rules": [{"field": "above_sma50", "op": "==", "value": True}]}
    r = c.post("/api/verdict/check", json={"symbol": "UPCO", "draft": draft}).json()
    assert r["total"] == 1 and r["percent"] in (0, 100)
    bad = {"symbol": "UPCO", "draft": {**draft, "rules": [{"field": "rsi14", "op": "==", "value": True}]}}
    assert c.post("/api/verdict/check", json=bad).status_code == 400
    assert c.post("/api/buy-rules", json={"id": "mine", "label": "Mine", "buy_at": 70, "rules": draft["rules"]}).status_code == 200
    assert c.get("/api/buy-rules").json()[0]["id"] == "mine"
    assert c.post("/api/buy-rules/mine/drop").json()["ok"]
