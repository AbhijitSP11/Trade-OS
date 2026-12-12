import numpy as np
import pandas as pd
import pytest

from tradeos.config import load_settings
from tradeos.data.store import Store
from tradeos.screener.radar import find_setups, follow_up, run_radar, summarize_history
from tradeos.screener.sectors import sector_detail, sector_map, series_returns

END = "2026-12-11"


def frame(sym, closes, vol=3e6, end=END):
    c = np.asarray(closes, float)
    return pd.DataFrame({"date": pd.bdate_range(end=end, periods=len(c)), "symbol": sym, "open": c, "high": c * 1.005,
                         "low": c * 0.995, "close": c, "volume": np.full(len(c), vol)})


@pytest.fixture()
def st(tmp_path):
    st = load_settings()
    st.raw["paths"] = {"data_dir": str(tmp_path / "data"), "reports_dir": str(tmp_path / "reports")}
    object.__setattr__(st, "root", tmp_path)
    n = 300
    frames = [
        frame("BANKA", np.linspace(100, 160, n)), frame("BANKB", np.linspace(100, 150, n)),   # strong sector
        frame("ITA", np.linspace(100, 80, n)), frame("ITB", np.linspace(100, 70, n)),          # weak sector
        frame("NIFTYBEES", np.linspace(100, 110, n)),                                         # benchmark ETF
    ]
    store = Store(st.data_dir)
    store.upsert_partitioned("eod", pd.concat(frames, ignore_index=True), ["symbol", "date"])
    (store.manual / "ind_nifty500list.csv").write_text(
        "Company Name,Industry,Symbol,Series,ISIN Code\n"
        "Bank A,Financial Services,BANKA,EQ,X1\nBank B,Financial Services,BANKB,EQ,X2\n"
        "IT A,Information Technology,ITA,EQ,X3\nIT B,Information Technology,ITB,EQ,X4\n")
    return st


def test_series_returns_uses_same_sessions():
    dates = pd.bdate_range(end=END, periods=70)
    s = pd.Series(np.arange(100, 170, dtype=float), index=dates)
    r = series_returns(s, dates)
    assert r["1d"] == pytest.approx((169 / 168 - 1) * 100)
    assert r["3m"] == pytest.approx((169 / 106 - 1) * 100)


def test_sector_map_ranks_against_nifty_etf(st):
    m = sector_map(st)
    assert m["date"] == END and "NIFTYBEES" in m["benchmark"]["name"]
    secs = [r["sector"] for r in m["sectors"]]
    assert secs == ["Financial Services", "Information Technology"]           # ETF is not a sector
    fin, it = m["sectors"]
    assert fin["rel_3m"] > 0 > it["rel_3m"] and fin["above_sma50_pct"] == 100 and it["above_sma50_pct"] == 0
    assert fin["best_1m"]["symbol"] == "BANKA" and fin["rank_overall"] == 1


def test_sector_detail_index_and_benchmark(st):
    d = sector_detail(st, "Information Technology")
    assert set(d["stocks"]["symbol"]) == {"ITA", "ITB"}
    s = d["series"]
    assert s["sector"].iloc[0] == pytest.approx(100) and s["sector"].iloc[-1] < 100 < s["benchmark"].iloc[-1]
    assert sector_detail(st, "Nope") is None


def row(**kw):
    base = {"date": END, "symbol": "X", "company": "", "sector": "S", "close": 98.0, "day_high": 99.0, "low_5": 95.0,
            "low_10": 94.0, "high_10": 100.0, "range_10_pct": 6.4, "prior_high_55": 100.0, "above_sma50": True,
            "above_sma200": True, "sma200_rising": True, "from_52w_high_pct": -2.0, "sma20": 97.0, "sma50": 95.0,
            "rsi14": 60.0, "rsi14_prev": 58.0, "traded_value_cr": 50.0, "in_nifty500": True, "in_portfolio": False,
            "trend": "Uptrend"}
    base.update(kw)
    return base


def test_breakout_watch_levels():
    s = find_setups(pd.DataFrame([row()]), stop_pct=0.07, target_pct=0.20)
    b = s[s["setup"] == "breakout_watch"].iloc[0]
    assert b["trigger"] == 100 and b["stop"] == 94 and b["target"] == 120
    assert b["risk_pct"] == pytest.approx(6.0) and b["reward_risk"] == pytest.approx(20 / 6)


def test_stop_capped_at_configured_pct_and_filters():
    s = find_setups(pd.DataFrame([row(low_10=80.0, range_10_pct=11.0)]), 0.07, 0.20)
    assert s[s["setup"] == "breakout_watch"].iloc[0]["stop"] == 93.0           # 100 * (1 - 7%), not the 80 low
    assert find_setups(pd.DataFrame([row(traded_value_cr=2.0)]), 0.07, 0.2).empty   # illiquid
    assert find_setups(pd.DataFrame([row(above_sma200=False, rsi14_prev=50)]), 0.07, 0.2).empty


def test_pullback_and_rsi_turn():
    s = find_setups(pd.DataFrame([row(close=96.0, rsi14=45.0, rsi14_prev=33.0, prior_high_55=110.0, range_10_pct=9)]), 0.07, 0.2)
    assert set(s["setup"]) == {"pullback", "rsi_turn"}
    assert (s["trigger"] == 99.0).all()


def bars_after(rows):
    return pd.DataFrame(rows, columns=["open", "high", "low", "close"])


def test_follow_up_outcomes():
    setup = {"trigger": 100.0, "stop": 94.0, "target": 120.0}
    assert follow_up(setup, bars_after([[98, 99, 97, 98]] * 5))["status"] == "Expired"
    assert follow_up(setup, bars_after([[98, 99, 97, 98]] * 2))["status"] == "Waiting"
    hit = follow_up(setup, bars_after([[99, 101, 98, 100], [105, 121, 104, 119]]))
    assert hit["status"] == "Target hit" and hit["result_pct"] == pytest.approx(20)
    stop = follow_up(setup, bars_after([[99, 101, 98, 100], [95, 96, 90, 91]]))
    assert stop["status"] == "Stopped" and stop["result_pct"] == pytest.approx(-6)
    gap = follow_up(setup, bars_after([[103, 104, 102, 103]]))
    assert gap["status"] == "Triggered" and gap["result_pct"] == pytest.approx(0)       # entry at the gap open
    both = follow_up(setup, bars_after([[99, 125, 90, 100]]))
    assert both["status"] == "Stopped"                                                   # cautious reading


def test_radar_saves_and_follows_up(st):
    res = run_radar(st)
    assert res["date"] == END and res["history"].empty
    store = Store(st.data_dir)
    old = pd.DataFrame([{"date": "2026-12-01", "symbol": "BANKA", "company": "", "setup": "breakout_watch",
                         "setup_label": "Breakout watch", "trigger": 1.0, "stop": 0.5, "target": 1.2}])
    old.to_parquet(store.store / "radar" / "2026-12-01.parquet", index=False)
    hist = run_radar(st)["history"]
    assert hist.iloc[0]["status"] == "Target hit"
    assert summarize_history(hist)[0]["target_hit"] == 1


def test_api(st):
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient
    from tradeos.api import create_app
    c = TestClient(create_app(st))
    m = c.get("/api/sectors").json()
    assert len(m["sectors"]) == 2 and m["benchmark"]["returns"]["1m"] is not None
    d = c.get("/api/sectors/Financial Services").json()
    assert len(d["stocks"]) == 2 and len(d["series"]) == 64
    assert c.get("/api/sectors/Nope").status_code == 404
    r = c.get("/api/radar").json()
    assert r["date"] == END and len(r["setup_types"]) == 4
