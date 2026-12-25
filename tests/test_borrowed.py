"""Paper desk, alerts, breadth and heatmap, explorer, seasonality, compare, replay, Monte Carlo, saved screens."""
import random

import numpy as np
import pandas as pd
import pytest

from tradeos.config import load_settings
from tradeos.data.store import Store

END = "2024-12-31"
N = 700


def frame(sym, closes, end=END, vol=3e6, start=None):
    c = np.asarray(closes, float)
    dates = pd.bdate_range(start=start, periods=len(c)) if start else pd.bdate_range(end=end, periods=len(c))
    return pd.DataFrame({"date": dates, "symbol": sym, "open": c, "high": c * 1.01, "low": c * 0.99, "close": c,
                         "volume": np.full(len(c), vol), "source": "UPSTOX"})


@pytest.fixture()
def st(tmp_path):
    st = load_settings()
    st.raw["paths"] = {"data_dir": str(tmp_path / "data"), "reports_dir": str(tmp_path / "reports")}
    st.raw["research"] = {**st.raw.get("research", {}), "holdout_start": "2030-01-01"}
    object.__setattr__(st, "root", tmp_path)
    rng = np.random.default_rng(1)
    frames = [
        frame("BANKA", 100 * np.cumprod(1 + rng.normal(0.001, 0.015, N))),
        frame("BANKB", 100 * np.cumprod(1 + rng.normal(0.0005, 0.015, N))),
        frame("ITA", 100 * np.cumprod(1 + rng.normal(-0.0005, 0.02, N))),
        frame("ITB", 100 * np.cumprod(1 + rng.normal(0.0, 0.02, N))),
        frame("NIFTYBEES", np.linspace(100, 130, N)),
    ]
    store = Store(st.data_dir)
    store.upsert_partitioned("eod", pd.concat(frames, ignore_index=True), ["symbol", "date"])
    (store.manual / "ind_nifty500list.csv").write_text(
        "Company Name,Industry,Symbol,Series,ISIN Code\n"
        "Bank A,Financial Services,BANKA,EQ,X1\nBank B,Financial Services,BANKB,EQ,X2\n"
        "IT A,Information Technology,ITA,EQ,X3\nIT B,Information Technology,ITB,EQ,X4\n")
    return st


def add_days(st, rows, source="UPSTOX"):
    """rows: list of (symbol, date, open, high, low, close)."""
    df = pd.DataFrame(rows, columns=["symbol", "date", "open", "high", "low", "close"])
    df["date"] = pd.to_datetime(df["date"])
    df["volume"], df["source"] = 3e6, source
    Store(st.data_dir).upsert_partitioned("eod", df, ["symbol", "date"])


# ---- paper desk ---------------------------------------------------------------------------

def test_desk_buy_fills_next_open_then_stops_out(st):
    from tradeos.paper import desk
    o = desk.place_buy(st, "BANKA", source="radar", note="test")
    assert o["status"] == "pending" and o["preview"]["ok"] and o["placed"] == END
    nxt, nxt2 = "2025-01-01", "2025-01-02"
    add_days(st, [("BANKA", nxt, 200, 202, 199, 201), ("BANKA", nxt2, 201, 201, 150, 160),
                  ("NIFTYBEES", nxt, 130, 130, 130, 130), ("NIFTYBEES", nxt2, 131, 131, 131, 131)])
    r = desk.update(st)
    led = r["ledger"]
    pos = led["positions"][0]
    assert pos["entry_date"] == nxt and pos["entry_price"] == pytest.approx(200 * 1.001)
    assert pos["status"] == "closed" and pos["exit_reason"] == "stop" and pos["exit_date"] == nxt2
    assert pos["exit_price"] == pytest.approx(pos["stop"] * 0.999, rel=1e-6) and pos["pnl"] < 0
    assert pos["qty"] * 200 <= 1300000 * 0.2 + 1
    assert {e["kind"] for e in r["events"]} == {"fill", "exit"}
    v = desk.view(st)
    assert v["stats"]["trades"] == 1 and v["positions"] == [] and v["equity"] < 1300000
    assert v["benchmark_return_pct"] is not None
    assert desk.update(st)["processed"] == 0          # idempotent


def test_desk_gates_reject_duplicates_and_max_positions(st):
    from tradeos.paper import desk
    st.raw["portfolio"] = {**st.raw["portfolio"], "max_positions": 2, "max_sector_weight": 1.0}
    assert desk.place_buy(st, "BANKA")["status"] == "pending"
    dup = desk.place_buy(st, "BANKA")
    assert dup["status"] == "rejected" and "Not already held" in dup["reason"]
    assert desk.place_buy(st, "ITA")["status"] == "pending"
    third = desk.place_buy(st, "ITB")
    assert third["status"] == "rejected" and "At most 2 positions" in third["reason"]
    assert desk.place_buy(st, "NOPE")["status"] == "rejected"
    c = desk.cancel(st, desk.load(st)["orders"][0]["id"])
    assert c["status"] == "cancelled"


def test_desk_sector_cap_and_manual_sell(st):
    from tradeos.paper import desk
    st.raw["portfolio"] = {**st.raw["portfolio"], "max_sector_weight": 0.30}
    assert desk.place_buy(st, "BANKA")["status"] == "pending"
    second = desk.place_buy(st, "BANKB")
    assert second["status"] == "rejected" and "Sector" in second["reason"]
    add_days(st, [("BANKA", "2025-01-01", 100, 101, 99.5, 100.5)])
    desk.update(st)
    desk.place_sell(st, "BANKA")
    add_days(st, [("BANKA", "2025-01-02", 102, 103, 101, 102)])
    led = desk.update(st)["ledger"]
    p = led["positions"][0]
    assert p["exit_reason"] == "manual" and p["exit_price"] == pytest.approx(102 * 0.999)


# ---- alerts --------------------------------------------------------------------------------

def test_alerts_price_cross_and_screen_enter_and_dedupe(st):
    from tradeos.alerts import inbox
    from tradeos.screener.engine import cached_screen
    last = cached_screen(st).set_index("symbol").loc["BANKA", "close"]
    with pytest.raises(inbox.AlertError):
        inbox.add_rule(st, {"kind": "price_above", "symbol": "BANKA"})
    inbox.add_rule(st, {"kind": "price_above", "symbol": "BANKA", "level": float(last) * 1.05})
    inbox.add_rule(st, {"kind": "move", "symbol": "ITA", "pct": 0.01})
    inbox.add_rule(st, {"kind": "screen_enter", "screen": "oversold"})
    r = inbox.run(st, notify=False)
    titles = [i["title"] for i in r["new"]]
    assert any("ITA moved" in t for t in titles) and not any("BANKA" in t for t in titles)
    assert inbox.run(st, notify=False)["new"] == []                 # same day: nothing twice
    add_days(st, [(s, "2025-01-01", c, c, c, c) for s, c in
                  [("BANKA", float(last) * 1.10), ("BANKB", 100), ("ITA", 100), ("ITB", 100), ("NIFTYBEES", 130)]])
    from tradeos.screener.engine import cached_screen as cs
    cs(st, force=True)
    r2 = inbox.run(st, notify=False)
    assert any("BANKA closed at or above" in i["title"] for i in r2["new"])
    assert inbox.mark_read(st) == r2["unread"]


def test_alerts_pick_up_paper_events(st):
    from tradeos.alerts import inbox
    from tradeos.paper import desk
    desk.place_buy(st, "ITB")
    add_days(st, [("ITB", "2025-01-01", 50, 51, 49, 50)])
    desk.update(st)
    new = inbox.run(st, notify=False)["new"]
    assert any(i["source"] == "paper" and "Paper bought" in i["title"] for i in new)


# ---- breadth, heatmap -----------------------------------------------------------------------

def test_breadth_and_heatmap(st):
    from tradeos.market.breadth import breadth, heatmap
    b = breadth(st)
    assert b["universe"] == 4 and b["date"] == END and len(b["series"]) == 250
    t = b["today"]
    assert t["advancers"] + t["decliners"] + t["unchanged"] == 4 and 0 <= t["above_200d_pct"] <= 100
    assert "NIFTYBEES" not in {m["symbol"] for m in b["movers"]["gainers"]}
    h = heatmap(st, "1m")
    assert {s["sector"] for s in h["sectors"]} == {"Financial Services", "Information Technology"}
    assert sum(len(s["stocks"]) for s in h["sectors"]) == 4


# ---- explorer, seasonality, compare ---------------------------------------------------------

def test_explore_counts_events_with_baseline_and_cooldown(st):
    from tradeos.explore.behaviour import ExploreError, explore
    with pytest.raises(ExploreError):
        explore(st, [{"field": "nope", "op": ">=", "value": 1}])
    r = explore(st, [{"field": "day_pct", "op": "<=", "value": -1.5}], cooldown=0)
    r10 = explore(st, [{"field": "day_pct", "op": "<=", "value": -1.5}], cooldown=10)
    assert r["events"] > r10["events"] > 0 and r["matches_before_cooldown"] == r["events"]
    s20 = next(s for s in r["summary"] if s["horizon"] == 20)
    assert s20["base_n"] > s20["event_n"] and s20["edge"] == pytest.approx(s20["event_mean"] - s20["base_mean"])
    assert sum(r["first_hit"][k] for k in ("target", "stop", "neither", "open")) <= r["events"]
    st.raw["research"]["holdout_start"] = "2024-01-01"
    clipped = explore(st, [{"field": "day_pct", "op": "<=", "value": -1.5}], cooldown=0)
    assert clipped["end"] == "2023-12-29" and clipped["events"] < r["events"]
    assert (st.reports_dir / "variants.csv").read_text().count("explore") >= 3


def test_seasonality_and_compare(st):
    from tradeos.explore.compare import CompareError, compare, seasonality
    s = seasonality(st)
    assert s["label"].startswith("Nifty 50") and len(s["months"]) == 12 and s["years"][-1]["year"] == 2024
    sec = seasonality(st, sector="Financial Services")
    assert "median stock" in sec["label"]
    c = compare(st, ["BANKA", "ITA"], "1y")
    assert [r["symbol"] for r in c["rows"]] == ["BANKA", "ITA"]
    assert c["series"][0]["BANKA"] == pytest.approx(100) and c["benchmark"] == "NIFTYBEES"
    assert c["correlation"][0]["BANKA"] == pytest.approx(1.0)
    with pytest.raises(CompareError):
        compare(st, ["A", "B", "C", "D", "E", "F"])
    with pytest.raises(CompareError):
        compare(st, ["NOPE"])


# ---- replay -------------------------------------------------------------------------------

def test_replay_hand_blind_step_call_and_scorecard(st):
    from tradeos.practice import replay
    h = replay.deal(st, rng=random.Random(3))
    assert "symbol" not in h and all(b["date"] is None for b in h["bars"]) and h["bars"][-1]["close"] == pytest.approx(100)
    assert not any(b["future"] for b in h["bars"])
    h2 = replay.step(st, h["id"], 5)
    assert h2["steps"] == 5
    done = replay.call(st, h["id"], "buy")
    assert done["status"] == "revealed" and done["symbol"] in {"BANKA", "BANKB", "ITA", "ITB"}
    assert any(b["future"] for b in done["bars"]) and done["result"]["outcome"] in ("stop", "stop_gap", "target", "target_gap", "time")
    with pytest.raises(replay.ReplayError):
        replay.call(st, h["id"], "buy")
    sc = replay.scorecard(st)
    assert sc["hands"] == 1 and sc["skill_pct"] == pytest.approx(0)


# ---- Monte Carlo, saved screens -------------------------------------------------------------

def test_monte_carlo_is_reproducible_and_sane():
    from tradeos.backtest.montecarlo import monte_carlo
    rng = np.random.default_rng(0)
    t = pd.DataFrame({"return_pct": rng.normal(3, 8, 60), "entry_date": range(60), "exit_date": range(60)})
    a, b = monte_carlo(t, 5), monte_carlo(t, 5)
    assert a == b and a["trades"] == 60
    assert a["reshuffle_drawdown"]["p5"] <= a["reshuffle_drawdown"]["p50"] <= 0
    assert a["bootstrap_return"]["p5"] < a["actual"]["return_pct"] < a["bootstrap_return"]["p95"]
    assert monte_carlo(t.head(3), 5)["trades"] == 3


def test_saved_screens_validate_and_run(st):
    from tradeos.screener import custom
    with pytest.raises(custom.ScreenError) as e:
        custom.save(st, {"id": "Bad Id", "label": "", "conditions": [{"field": "rsi", "op": ">", "value": "x"}]})
    assert "id" in str(e.value) and "unknown field" in str(e.value)
    with pytest.raises(custom.ScreenError):
        custom.save(st, {"id": "breakout", "label": "x", "conditions": [{"field": "rsi14", "op": "<=", "value": 30}]})
    p = custom.save(st, {"id": "any_up", "label": "Any up", "conditions": [
        {"field": "close", "op": ">=", "value": 0}, {"field": "in_nifty500", "op": "==", "value": True}]})
    assert custom.find(st, "any_up") == p and custom.find(st, "breakout") is not None
    from tradeos.screener.engine import apply, cached_screen
    assert set(apply(cached_screen(st), p.conditions)["symbol"]) == {"BANKA", "BANKB", "ITA", "ITB"}
    assert custom.drop(st, "any_up") and custom.find(st, "any_up") is None


# ---- API ----------------------------------------------------------------------------------

def test_api_endpoints(st):
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient
    from tradeos.api import create_app
    c = TestClient(create_app(st))
    assert c.get("/api/paper").json()["equity"] == 1300000
    assert c.get("/api/paper/preview/BANKA").json()["ok"] is True
    assert c.post("/api/paper/buy", json={"symbol": "BANKA"}).json()["status"] == "pending"
    assert c.post("/api/alerts", json={"kind": "move", "symbol": "ITA", "pct": 0.01}).status_code == 200
    assert c.post("/api/alerts", json={"kind": "nope"}).status_code == 400
    assert c.post("/api/inbox/check").json()["new"] >= 1
    assert c.get("/api/inbox").json()["unread"] >= 1
    assert c.get("/api/breadth").json()["universe"] == 4
    assert c.get("/api/heatmap?period=1w").json()["sectors"]
    r = c.post("/api/explore", json={"conditions": [{"field": "day_pct", "op": "<=", "value": -2}]})
    assert r.status_code == 200 and r.json()["events"] > 0
    tmr = c.post("/api/time-machine", json={"symbol": "BANKA", "stop_pct": 0.05, "target_pct": 0.1, "horizon": 20})
    assert tmr.status_code == 200 and tmr.json()["runs"] == 10000 and tmr.json()["horizon"] == 20
    assert c.post("/api/time-machine", json={"symbol": "NOPE"}).status_code == 400
    assert "est_loss_at_stop" in c.get("/api/paper/preview/BANKB").json()
    assert c.post("/api/explore", json={"conditions": [{"field": "x", "op": "<=", "value": 1}]}).status_code == 400
    assert len(c.get("/api/seasonality?symbol=BANKA").json()["months"]) == 12
    assert c.get("/api/compare-stocks?symbols=BANKA,ITA").json()["rows"][0]["symbol"] == "BANKA"
    h = c.post("/api/replay/deal", json={"blind": True}).json()
    assert c.post(f"/api/replay/{h['id']}/step", json={"n": 2}).json()["steps"] == 2
    assert c.post(f"/api/replay/{h['id']}/call", json={"action": "avoid"}).json()["status"] == "revealed"
    assert c.get("/api/replay").json()["scorecard"]["hands"] == 1
    s = c.post("/api/screens", json={"id": "mine", "label": "Mine", "conditions": [
        {"field": "above_sma200", "op": "==", "value": True}, {"field": "rsi14", "op": "<=", "value": 60}]})
    assert s.status_code == 200 and s.json()["conditions"][0]["value"] is True
    assert any(p["id"] == "mine" and p["custom"] for p in c.get("/api/screener").json()["presets"])
    assert c.post("/api/screens/mine/drop").json()["ok"]
    d = c.post("/api/backtests", json={"start": "2022-01-01", "end": "2023-06-30", "demo": True}).json()
    mc = c.get(f"/api/reports/{d['id']}/montecarlo").json()
    assert mc["trades"] >= 0
