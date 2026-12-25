import numpy as np
import pandas as pd
import pytest

from test_patterns_links import planted_sectors
from tradeos.links import correlation as lc
from tradeos.links import leadlag as ll
from tradeos.links import ripple as rp
from tradeos.links import sectors as ls

CUT = pd.Timestamp("2025-01-01")


def _setup(lag=True, seed=3):
    prices, sector = planted_sectors(lag=lag, seed=seed)
    ex, _ = ls.sector_returns(prices, sector)
    wide = lc.stock_excess(prices)
    return prices, sector, ex, wide


def test_backtest_activates_planted_pattern_and_names_follower_stocks():
    _, sector, ex, wide = _setup()
    pats = rp.backtest(ex, ls.lead_lag(ex, CUT), CUT, None, wide, sector)
    ab = next(p for p in pats if p["id"] == "A>B")
    assert ab["status"] == "active" and not ab["reasons"]
    assert ab["hit_pct"] > 70 and ab["events"] >= 20 and len(ab["path"]) == 5
    assert ab["stocks"] and all(s["symbol"].startswith("B") for s in ab["stocks"])
    assert pd.Timestamp(ab["period"]["to"]) < CUT


def test_echo_of_a_stronger_leader_does_not_alert():
    # net of the market, every other sector mirrors A's jumps, so some look like leaders of B
    _, sector, ex, wide = _setup(seed=4)                            # a sample where one gets as far as the last check
    pats = rp.backtest(ex, ls.lead_lag(ex, CUT), CUT, None, wide, sector)
    active = [p for p in pats if p["status"] == "active"]
    assert [p["id"] for p in active] == ["A>B"]
    echoes = [p for p in pats if p["reasons"] and "echo of A" in p["reasons"][0]]
    assert echoes


def test_no_planted_link_means_no_active_pattern():
    _, sector, ex, wide = _setup(lag=False)
    pats = rp.backtest(ex, ls.lead_lag(ex, CUT), CUT, None, wide, sector)
    assert not [p for p in pats if p["status"] == "active"]
    assert all(p["reasons"] for p in pats)


def test_stricter_rules_switch_a_pattern_off():
    _, sector, ex, wide = _setup()
    cfg = {**rp.DEFAULTS, "min_events": 10_000}
    pats = rp.backtest(ex, ls.lead_lag(ex, CUT), CUT, cfg, wide, sector)
    ab = next(p for p in pats if p["id"] == "A>B")
    assert ab["status"] == "not active" and "past events" in ab["reasons"][0]


def test_current_alerts_only_from_active_patterns():
    _, sector, ex, wide = _setup()
    pats = rp.backtest(ex, ls.lead_lag(ex, CUT), CUT, None, wide, sector)
    day = ls.zscores(ex)["A"].abs().idxmax()
    cur = rp.current(ex, pats, day)
    fired = {a["pattern"]: a for a in cur["alerts"]}
    assert "A>B" in fired and set(fired) <= {p["id"] for p in pats if p["status"] == "active"}
    assert rp.current(ex, [{**p, "status": "not active", "reasons": ["off"]} for p in pats], day)["alerts"] == []
    a = fired["A>B"]
    assert a["expect"] == ("up" if a["direction"] == "up" else "down")
    item = rp.inbox_items(cur["alerts"])[0]
    assert item["source"] == "ripple" and "Played out" in item["detail"]


def test_live_log_grades_and_pauses(tmp_path):
    from tradeos.config import load_settings
    st = load_settings()
    st.raw["paths"] = {"data_dir": str(tmp_path / "data"), "reports_dir": str(tmp_path / "reports")}
    object.__setattr__(st, "root", tmp_path)
    dates = pd.bdate_range("2026-01-01", periods=40)
    ex = pd.DataFrame({"A": 0.0, "B": -1.0}, index=dates)          # B keeps falling
    alerts = [{"id": f"ripple:A>B:{d.date()}", "pattern": "A>B", "date": str(d.date()), "leader": "A",
               "direction": "up", "follower": "B", "kind": "follows", "expect": "up", "expected_pct": 1.0}
              for d in dates[:10]]
    log = rp.record(st, alerts, ex)
    assert len(log) == 10 and all(r["hit"] is False for r in log)
    assert len(rp.record(st, alerts, ex)) == 10                     # logged once
    pats = [{"id": "A>B", "status": "active", "reasons": []}]
    rp.apply_live(pats, rp.read_log(st), rp.DEFAULTS)
    assert pats[0]["status"] == "paused" and pats[0]["live"]["graded"] == 10


def test_rolling_matrices_and_pair_series():
    _, sector, ex, wide = _setup()
    m = lc.matrices(ex)
    assert sorted(m["sectors"]) == sorted(ex.columns)
    assert [w["sessions"] for w in m["windows"]] == [60, 120, 250]
    w = m["windows"][2]
    n = len(m["sectors"])
    assert len(w["matrix"]) == n and w["prior"] is not None and w["biggest_changes"]
    i, j = m["sectors"].index("A"), m["sectors"].index("B")
    assert w["matrix"][i][j] == w["matrix"][j][i]
    s = lc.pair_series(ex, "A", "C", 60)
    assert s and all(-1 <= x["corr"] <= 1 for x in s)
    with pytest.raises(KeyError):
        lc.pair_series(ex, "A", "NOPE")


def test_cohesion_and_stock_matrix():
    prices, sector, _, wide = _setup()
    rows = lc.cohesion(wide, sector)
    a = next(r for r in rows if r["sector"] == "A")
    c = next(r for r in rows if r["sector"] == "C")
    assert a["avg_corr_250"] > c["avg_corr_250"]                     # A's stocks share one shock
    syms = lc.members(prices, sector, "A")
    sm = lc.stock_matrix(wide, syms)
    assert sorted(sm["stocks"]) == sorted(syms) and sm["avg_corr"] > 0.2


def test_lag_profile_peaks_at_one_day_and_leader_board():
    _, _, ex, _ = _setup()
    prof = ll.lag_profile(ex, "A", "B", CUT)
    best = max(prof["lags"], key=lambda r: abs(r["corr"] or 0))
    assert best["lag"] == 1 and best["significant"]
    board = ll.leader_board(ex, ls.lead_lag(ex, CUT), CUT)
    top = board[0]
    assert top["sector"] == "A" and "B" in top["leads"] and top["role"] == "leader"
    assert next(r for r in board if r["sector"] == "B")["role"] == "follower"


def test_first_movers_inside_a_mixed_group():
    _, _, _, wide = _setup()
    syms = [f"A{i}" for i in range(4)] + [f"B{i}" for i in range(4)]
    rows = {r["symbol"]: r["role"] for r in ll.first_movers(wide, syms, CUT)}
    assert all(rows[f"A{i}"] == "moves first" for i in range(4))
    assert all(rows[f"B{i}"] == "follows" for i in range(4))


def test_api_sector_links_demo(tmp_path):
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient

    from tradeos.api import create_app
    from tradeos.config import load_settings
    st = load_settings()
    st.raw["paths"] = {"data_dir": str(tmp_path / "data"), "reports_dir": str(tmp_path / "reports")}
    object.__setattr__(st, "root", tmp_path)
    c = TestClient(create_app(st))
    o = c.get("/api/links?demo=true").json()
    assert o["rolling"]["windows"] and o["cohesion"] and o["leaders"] and "patterns" in o and "alerts" in o["today"]
    sec = o["cohesion"][0]["sector"]
    d = c.get("/api/links/sector", params={"name": sec, "demo": "true"}).json()
    assert d["matrix"]["stocks"] and "first_movers" in d
    assert c.get("/api/links/sector", params={"name": "Nope", "demo": "true"}).status_code == 404
    a, b = o["rolling"]["sectors"][:2]
    p = c.get("/api/links/pair", params={"a": a, "b": b, "demo": "true"}).json()
    assert p["series"] and len(p["a_leads_b"]["lags"]) == 11
    assert c.get("/api/links/pair", params={"a": a, "b": b, "demo": "true", "window": 7}).status_code == 400
