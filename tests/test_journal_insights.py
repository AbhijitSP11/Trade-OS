import numpy as np
import pandas as pd
import pytest

from tradeos.config import load_settings
from tradeos.data.store import Store
from tradeos.journal.changes import add_card, cards
from tradeos.journal.insights import agreement, calibration, latest_signals, quarterly_review, score_bands
from tradeos.journal.prove import replay_card, summarise
from tradeos.journal.store import Context, log_signal

D0 = "2026-01-02"


@pytest.fixture()
def st(tmp_path):
    st = load_settings()
    st.raw["paths"] = {"data_dir": str(tmp_path / "data"), "reports_dir": str(tmp_path / "reports")}
    object.__setattr__(st, "root", tmp_path)
    return st


def grade(i, conf, beat_correct, score=60.0, verdict="Watch", call="Buy", excess=1.0, horizon="3m", source="claude"):
    return {"signal_id": f"s{i}", "source": source, "symbol": f"S{i}", "date": D0, "call": call, "horizon": horizon,
            "status": "graded", "confidence": conf, "beat_forecast": True, "beat_correct": beat_correct,
            "rule_score": score, "rule_verdict": verdict, "return_pct": excess + 2, "excess_pct": excess,
            "call_correct": (excess > 0) if call == "Buy" else (excess < 0) if call == "Avoid" else None}


def test_calibration_flags_overconfidence():
    rows = [grade(i, 0.85, i < 5) for i in range(12)]             # says 85%, right 5 of 12
    c = calibration(pd.DataFrame(rows))
    assert c["graded"] == 12 and c["actual_pct"] == pytest.approx(500 / 12)
    assert c["verdict"].startswith("overconfident")
    assert [b["bucket"] for b in c["buckets"]] == ["80-90%"] and not c["buckets"][0]["too_few"]
    few = calibration(pd.DataFrame(rows[:3]))
    assert "too few" in few["verdict"]
    assert calibration(pd.DataFrame())["graded"] == 0


def test_score_bands_count_each_stock_day_once():
    rows = [grade(1, 0.6, True, score=80, verdict="Buy candidate", excess=5),
            {**grade(1, 0.6, True, score=80, verdict="Buy candidate", excess=5), "source": "youtube", "signal_id": "y1"},
            grade(2, 0.6, False, score=40, verdict="Not worth it", excess=-3)]
    b = {(x["horizon"], x["band"]): x for x in score_bands(pd.DataFrame(rows))["bands"]}
    assert b[("3m", "70-100")]["graded"] == 1 and b[("3m", "70-100")]["avg_excess_pct"] == 5
    assert b[("3m", "30-50")]["beat_pct"] == 0


def test_agreement_who_was_right():
    rows = [grade(1, 0.7, True, verdict="Buy candidate", call="Buy", excess=4),        # agree
            grade(2, 0.7, False, verdict="Not worth it", call="Buy", excess=-2),       # Claude Buy, rules Avoid: rules right
            grade(3, 0.7, True, verdict="Not worth it", call="Buy", excess=3)]         # Claude right
    a = agreement(pd.DataFrame(rows))
    g = {(x["claude"], x["rules"]): x for x in a["groups"]}
    assert g[("Buy", "Buy candidate")]["agree"] and not g[("Buy", "Not worth it")]["agree"]
    d = a["disagreements"][0]
    assert d["graded"] == 2 and d["claude_right_pct"] == 50 and d["rules_right_pct"] == 50


def test_latest_signal_for_watchlist(st):
    c = np.r_[100.0, np.linspace(100, 110, 20)]
    df = pd.DataFrame({"date": pd.bdate_range(D0, periods=len(c)), "symbol": "ABC", "open": c, "high": c * 1.01,
                       "low": c * 0.99, "close": c, "volume": 1e6})
    Store(st.data_dir).upsert_partitioned("eod", df, ["symbol", "date"])
    log_signal(st, {"symbol": "ABC", "call": "Buy", "entry": 100, "stop": 93, "target": 130,
                    "forecasts": {"3m": {"return_range": [5, 15], "beat_benchmark": True, "confidence": 0.7}}},
               Context(date=D0, price=100.0, rule_score=55, rule_verdict="Watch", rulebook="v1"))
    from tradeos.journal.grading import grade_all
    grade_all(st)
    s = latest_signals(st)["ABC"]
    assert s["call"] == "Buy" and s["target"] == 130 and s["status"] == "open" and s["return_pct"] == pytest.approx(10)
    assert s["rule_verdict_then"] == "Watch"
    q = quarterly_review(st)
    assert q["signals"] == 1 and q["graded"] == 0 and q["calibration"]["graded"] == 0


def _trend_prices(n_stocks=12, n=900, seed=3):
    """Stocks whose volume jumps (the card's trigger) right before a steady rise."""
    rng = np.random.default_rng(seed)
    out = {}
    for k in range(n_stocks):
        r = rng.normal(-0.0006, 0.01, n)                 # drifting down on ordinary days
        v = np.full(n, 1e6)
        for t in range(120, n - 70, 90):
            v[t] = 5e6                                   # volume spike...
            r[t + 1:t + 64] += 0.15 / 63                 # ...then about +15% over the next 63 sessions
        c = 100 * np.exp(np.cumsum(r))
        out[f"T{k:02d}"] = pd.DataFrame({"date": pd.bdate_range("2018-01-01", periods=n), "open": c, "high": c * 1.01,
                                         "low": c * 0.99, "close": c, "volume": v})
    return out


def test_prove_card_finds_edge_and_skips_source_stock():
    card = {"id": "vol", "name": "Volume spike", "window_sessions": 5, "from_signal": "2020-01-01-claude-T00-1",
            "conditions": [{"field": "volume_ratio", "change": "above", "value": 3}]}
    prices = _trend_prices()
    panel = replay_card(card, prices, None, "2018-01-01", "2030-01-01", step=1)
    assert "T00" not in set(panel["symbol"])                          # the stock it came from is left out
    m = panel[panel["match"] == True]  # noqa: E712
    assert len(m) >= 30
    res = summarise(panel, card, {"volume_ratio"})
    h = res["horizons"]["63d"]
    assert h["avg_excess"] > h["base_avg_excess"] and res["verdict"] in ("proven", "weak")
    unt = summarise(panel, {**card, "conditions": [{"field": "pledge_pct", "change": "below", "value": 5}]}, {"volume_ratio"})
    assert unt["verdict"] == "untestable" and unt["untestable_fields"] == ["pledge_pct"]


def test_proof_saved_on_card(st, monkeypatch):
    from tradeos.journal import prove as P
    add_card(st, {"id": "vol", "name": "Volume spike", "window_sessions": 5,
                  "conditions": [{"field": "volume_ratio", "change": "above", "value": 3}]})
    P._save_proof(st, "vol", {"proven": True, "verdict": "proven", "reason": "ok", "matches": 40})
    c = cards(st)[0]
    assert c["proven"] and c["proof"]["verdict"] == "proven" and c["proof"]["matches"] == 40


def test_api_insights_and_prove(st):
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient
    from tradeos.api import create_app
    c = TestClient(create_app(st))
    r = c.get("/api/journal/insights").json()
    assert r["calibration"]["graded"] == 0 and r["score_bands"] == {"bands": [], "verdicts": []}
    add_card(st, {"id": "vol", "name": "Volume spike", "window_sessions": 5,
                  "conditions": [{"field": "volume_ratio", "change": "above", "value": 3}]})
    assert c.post("/api/patterns/vol/prove").json()["running"]
    import time
    for _ in range(600):  # a busy machine can take more than 10 s
        s = c.get("/api/patterns/prove/status").json()
        if not s["running"]:
            break
        time.sleep(0.1)
    assert not s["running"] and (s["error"] or s["result"]["verdict"] in ("no data", "untestable", "too few"))


def test_rule_verdicts_on_watched_stocks_are_graded(tmp_path):
    from tradeos.config import load_settings
    from tradeos.data.store import Store
    from tradeos.journal.grading import grade_rule_verdicts
    from tradeos.journal.insights import with_rule_verdicts
    st = load_settings()
    st.raw["paths"] = {"data_dir": str(tmp_path / "data"), "reports_dir": str(tmp_path / "reports")}
    store = Store(st.data_dir)
    assert grade_rule_verdicts(st).empty and score_bands(with_rule_verdicts(st, pd.DataFrame()))["bands"] == []
    days = pd.bdate_range("2025-01-01", periods=300)
    close = [100 * 1.001 ** i for i in range(300)]
    store.upsert_partitioned("eod", pd.DataFrame({"date": days, "symbol": "ABC", "open": close, "high": close,
                                                  "low": close, "close": close, "volume": 1e6}), ["symbol", "date"])
    store.upsert_partitioned("watchlist_daily", pd.DataFrame(
        {"date": days[:45], "entry_id": "e1", "symbol": "ABC", "close": close[:45], "score": 80.0,
         "verdict": "Buy candidate", "rulebook": "v1"}), ["date", "entry_id"])
    g = grade_rule_verdicts(st)
    months = days[:45].to_period("M").nunique()
    assert len(g) == months * 3 and set(g["source"]) == {"rules"}
    band = score_bands(g)["bands"][0]
    assert band["band"] == "70-100" and band["graded"] == months
