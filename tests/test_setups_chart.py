"""Chart patterns (no look-ahead), rebuilt parameters, setup look-alikes, and their API."""
import json

import numpy as np
import pandas as pd
import pytest

from tradeos.config import load_settings
from tradeos.data.store import Store
from tradeos.journal.changes import add_card, what_changed
from tradeos.patterns import candles, chart, params, setups
from tradeos.patterns.history import History


@pytest.fixture()
def st(tmp_path):
    st = load_settings()
    st.raw["paths"] = {"data_dir": str(tmp_path / "data"), "reports_dir": str(tmp_path / "reports")}
    object.__setattr__(st, "root", tmp_path)
    return st


def path(*legs, start=100.0):
    """Closes along straight legs: path((10, 120), (8, 105)) = 10 bars up to 120, 8 down to 105."""
    out, last = [], start
    for n, to in legs:
        out += list(np.linspace(last, to, n + 1)[1:])
        last = to
    return np.array(out)


def bars(c, start="2021-01-01", vol=None):
    c = np.asarray(c, float)
    return pd.DataFrame({"date": pd.bdate_range(start, periods=len(c)), "open": c, "high": c * 1.003, "low": c * 0.997,
                         "close": c, "volume": vol if vol is not None else np.full(len(c), 1e6)})


DOUBLE_BOTTOM = path((20, 130), (15, 100), (10, 112), (15, 100.5), (12, 118), (10, 120))
HEAD_SHOULDERS = path((15, 110), (10, 120), (8, 112), (10, 132), (10, 112.5), (8, 121), (12, 104), (10, 100))


def test_double_bottom_fires_on_the_break_above_the_middle_high():
    b = bars(DOUBLE_BOTTOM)
    d = chart.detect_chart(b)
    days = np.flatnonzero(d["double_bottom"])
    assert len(days) == 1
    t = days[0]
    mid_high = b["high"].iloc[35:50].max()
    assert b["close"].iloc[t] > mid_high and b["close"].iloc[t - 1] <= mid_high
    assert not d["double_top"].any()


def test_head_and_shoulders_fires_below_the_neckline():
    d = chart.detect_chart(bars(HEAD_SHOULDERS))
    assert d["head_shoulders"].sum() == 1 and not d["inv_head_shoulders"].any()


@pytest.mark.parametrize("c", [DOUBLE_BOTTOM, HEAD_SHOULDERS])
def test_chart_patterns_never_use_future_bars(c):
    full = bars(c)
    whole = chart.detect_chart(full)
    for t in range(15, len(full)):
        part = chart.detect_chart(full.iloc[:t + 1].reset_index(drop=True))
        for pid in chart.CHART_PATTERNS:
            assert part[pid][t] == whole[pid][t], (pid, t)


def test_chart_patterns_join_the_candle_table_and_shapes():
    assert set(chart.CHART_PATTERNS) <= set(candles.PATTERNS) and "hammer" in candles.CANDLE_IDS
    assert candles.detect(bars(DOUBLE_BOTTOM))["double_bottom"].sum() == 1
    s = chart.shapes(bars(DOUBLE_BOTTOM))
    assert s[0]["pattern"] == "double_bottom" and len(s[0]["points"]) == 3 and len(s[0]["neckline"]) == 2


def test_params_frame_has_no_look_ahead_and_bools():
    rng = np.random.default_rng(0)
    b = bars(100 * np.exp(np.cumsum(rng.normal(0, 0.01, 300))), vol=1e6 * np.exp(rng.normal(0, 0.3, 300)))
    f = params.frame(b)
    g = params.frame(b.iloc[:250].reset_index(drop=True))
    pd.testing.assert_frame_equal(f.iloc[:250].reset_index(drop=True), g, check_dtype=False)
    d, row = params.params_on(f, b["date"].iloc[260])
    assert d == str(b["date"].iloc[260].date()) and isinstance(row["above_sma50"], bool) and "rsi14" in row


def test_what_changed_rebuilds_price_numbers_without_snapshots(st):
    Store(st.data_dir).write_ohlcv("ABC", bars(path((80, 100), (30, 100.5), (20, 125))), merge=False)
    w = what_changed(st, "ABC", "2021-05-20", "2021-06-25")
    fields = {c["field"]: c for c in w["changes"]}
    assert "ret_1m" in fields and fields["ret_1m"]["rebuilt"] and "rebuilt" in w["note"]


def walks(n_stocks=10, n=700, seed=2):
    """Random walks where 'volume jumps 2x+ and price rises 4%+ in 5 days' is followed by +6% over 10 days.
    Each stock does it on its own days: a move every stock makes together says nothing about the setup."""
    rng = np.random.default_rng(seed)
    prices, sector = {}, {}
    for i in range(n_stocks):
        c = 100 * np.exp(np.cumsum(rng.normal(0, 0.01, n)))
        v = 1e6 * np.exp(rng.normal(0, 0.2, n))
        for t in range(40 + 3 * i, n - 15, 37):
            v[t] *= 4
            c[t - 4:t + 1] *= np.linspace(1.0, 1.06, 5)
            c[t + 1:] *= 1.06
            c[t + 2:] *= 1.06
        prices[f"S{i}"] = bars(c, start="2019-01-01", vol=v)
        sector[f"S{i}"] = "A" if i < 5 else "B"
    return History(prices=prices, sector=sector, cutoff=pd.Timestamp("2021-06-01"), synthetic=True, notes=[])


def test_derive_draft_setup_from_changes():
    ch = [{"field": "above_sma50", "before": False, "after": True, "change": "flip_true"},
          {"field": "roe", "before": 10, "after": 20, "change": "rise", "change_pct": 100.0},
          {"field": "volume_ratio", "before": 1.0, "after": 3.0, "change": "rise", "change_pct": 200.0},
          {"field": "atr_pct", "before": 2.0, "after": 1.0, "change": "fall", "change_pct": -50.0}]
    s = setups.derive(ch, 200)
    assert s["window_sessions"] == 60 and [c["field"] for c in s["conditions"]] == ["above_sma50", "volume_ratio", "atr_pct"]
    assert s["conditions"][1] == {"field": "volume_ratio", "change": "rise_by", "value": 1.0}
    with pytest.raises(setups.SetupError):
        setups.derive([ch[1]], 10)


def test_scan_finds_planted_setup_and_its_edge(st):
    h = walks()
    setup = {"name": "vol wake", "window_sessions": 5,
             "conditions": [{"field": "volume_ratio", "change": "above", "value": 2.5},
                            {"field": "ret_1w", "change": "above", "value": 4}]}
    r = setups.scan(h, setup, st)
    hist = r["history"]
    assert hist["n"] > 20 and hist["edge_10"] > 1.0 and hist["holds_up"] and hist["direction"] == "up"
    assert pd.Timestamp(hist["to"]) < h.cutoff
    # today's matches: the last bar of every walk is not a planted day, so plant one in S3
    p = h.prices["S3"].copy()
    p.loc[p.index[-1], "volume"] *= 10
    p.loc[p.index[-5:], "close"] *= np.linspace(1.0, 1.08, 5)
    h.prices["S3"] = p
    r = setups.scan(h, setup, st)
    assert [m["symbol"] for m in r["matches"]] == ["S3"] and r["matches"][0]["now"]["volume_ratio"] > 2.5


def test_closest_ranks_nearest_change_first_and_excludes_source(st):
    h = walks()
    setup = {"name": "x", "window_sessions": 10, "conditions": [{"field": "ret_1w", "change": "rise_by", "value": 1}]}
    target = {"ret_1w": float(params.frame(h.prices["S4"])["ret_1w"].diff(10).iloc[-1])}
    r = setups.scan(h, setup, st, target=target, exclude="S1")
    syms = [c["symbol"] for c in r["closest"]]
    assert syms[0] == "S4" and "S1" not in syms


def test_api_setups_and_stock_patterns(st):
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient

    from tradeos.api import create_app
    c = TestClient(create_app(st))
    r = c.get("/api/patterns/stock/SYN003?demo=true&bars=250").json()
    assert {"marks", "shapes", "track"} <= set(r) and r["track"] and "all_edge_10" in r["track"][0]
    ev = c.get("/api/setups/event?symbol=SYN003&start=2026-02-24&end=2026-03-16&demo=true")
    assert ev.status_code == 200, ev.text
    e = ev.json()
    assert e["source"]["symbol"] == "SYN003" and e["setup"]["conditions"] and "matches" in e and e["history"]["n"] >= 0
    assert all(m["symbol"] != "SYN003" for m in e["closest"])
    s = c.post("/api/setups/scan", json={"setup": e["setup"], "demo": True})
    assert s.status_code == 200 and s.json()["setup"]["window_sessions"] == e["setup"]["window_sessions"]
    assert c.post("/api/setups/scan", json={"setup": {"name": "x", "conditions": []}, "demo": True}).status_code == 400
    assert c.post("/api/setups/save", json={"setup": e["setup"], "save_id": "like-syn3"}).json()["id"] == "like-syn3"
    assert [x["id"] for x in c.get("/api/setups/cards").json()] == ["like-syn3"]
    assert c.get("/api/setups/card/like-syn3?demo=true").json()["card"]["id"] == "like-syn3"
    assert c.get("/api/setups/card/nope?demo=true").status_code == 404
    assert c.get("/api/setups/event?symbol=NOPE&start=2026-02-24&end=2026-03-16&demo=true").status_code == 404


def test_cards_match_any_snapshotted_stock(st):
    from tradeos.journal.changes import match_patterns
    add_card(st, {"id": "rsi", "name": "RSI up", "window_sessions": 2, "conditions": [{"field": "rsi14", "change": "rise_by", "value": 10}]})
    days = pd.bdate_range("2026-03-02", periods=3)
    rows = [{"date": d, "symbol": "NOTWATCHED", "params": json.dumps({"rsi14": 40 + 10 * i})} for i, d in enumerate(days)]
    Store(st.data_dir).upsert_partitioned("snapshots", pd.DataFrame(rows), ["date", "symbol"])
    m = match_patterns(st)
    assert m[0]["symbol"] == "NOTWATCHED" and m[0]["watched"] is False
