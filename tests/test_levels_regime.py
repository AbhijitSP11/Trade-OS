"""Support/resistance levels and the market mood gate."""
import numpy as np
import pandas as pd
import pytest

from tradeos.config import load_settings
from tradeos.market import regime
from tradeos.screener.levels import find_levels, level_fields, swings


def bars_from(highs, lows, closes):
    d = pd.bdate_range(end="2024-12-31", periods=len(closes))
    return pd.DataFrame({"date": d, "open": closes, "high": highs, "low": lows, "close": closes, "volume": 1e6})


def zigzag(n_cycles=6, lo=100.0, hi=120.0, step=1.0):
    """Price bouncing between lo and hi: clear support at lo and resistance at hi."""
    up = np.arange(lo, hi, step)
    down = np.arange(hi, lo, -step)
    c = np.concatenate([np.concatenate([up, down]) for _ in range(n_cycles)] + [np.arange(lo, lo + 2.5, step)])
    return bars_from(c + 0.5, c - 0.5, c)


def test_swings_and_levels_find_the_range():
    b = zigzag()
    sw = swings(b)
    assert {"high", "low"} <= set(sw["kind"])
    lv = find_levels(b)
    assert lv["support"]["price"] == pytest.approx(99.5, abs=0.6)
    assert lv["resistance"]["price"] == pytest.approx(120.5, abs=1.2)
    assert lv["support"]["touches"] >= 4 and lv["support"]["kind"] == "support"
    f = level_fields(b)
    assert f["near_support"] is True and f["near_resistance"] is False
    assert f["level_stop_pct"] == pytest.approx(f["support_dist_pct"] + 0.5)


def test_levels_do_not_look_ahead():
    b = zigzag()
    cut = b.iloc[:-3]                                       # a swing needs 5 later bars to be confirmed
    sw = swings(cut)
    assert sw["pos"].max() <= len(cut) - 1 - 5


def test_short_history_gives_no_levels():
    b = zigzag().iloc[:8]
    assert find_levels(b)["levels"] == [] and level_fields(b)["near_support"] is False


def test_mood_and_gate_rules():
    assert regime._mood(True, True) == "good" and regime._mood(True, False) == "caution"
    assert regime._mood(False, False) == "weak" and regime._mood(None, None) == "unknown"
    assert regime._mood(None, True) == "good"
    assert not regime.blocks("weak", "off")
    assert regime.blocks("weak", "weak") and not regime.blocks("caution", "weak")
    assert regime.blocks("caution", "caution") and not regime.blocks("good", "caution")
    assert not regime.blocks("unknown", "caution")


def test_compute_breadth_and_index():
    d = pd.bdate_range(end="2024-12-31", periods=400)
    rising = pd.Series(np.linspace(100, 200, 400), index=d)
    falling = pd.Series(np.linspace(200, 100, 400), index=d)
    closes = pd.DataFrame({f"U{i}": rising for i in range(15)} | {f"D{i}": falling for i in range(10)})
    t = regime.compute(closes, rising, breadth_min=50)
    last = t.iloc[-1]
    assert last["above_200d_pct"] == pytest.approx(60.0) and last["index_up"] and last["mood"] == "good"
    t2 = regime.compute(closes, falling, breadth_min=70)
    assert t2.iloc[-1]["mood"] == "weak"
    assert t.iloc[0]["mood"] == "unknown"                    # no 200-day average yet
    m = regime.compute(closes, rising, members=lambda day: frozenset(f"D{i}" for i in range(10)) | {f"U{i}" for i in range(15)})
    assert m.iloc[-1]["above_200d_pct"] == pytest.approx(60.0)


def test_gate_blocks_backtest_entries_and_test_runs(tmp_path):
    st = load_settings()
    st.raw["paths"] = {"data_dir": str(tmp_path / "data"), "reports_dir": str(tmp_path / "reports")}
    object.__setattr__(st, "root", tmp_path)
    r = regime.test_gates(st, start="2019-01-01", end="2023-12-31", demo=True)
    rows = {x["gate"]: x for x in r["rows"]}
    assert rows["off"]["blocked_evenings"] == 0
    assert rows["caution"]["blocked_evenings"] >= rows["weak"]["blocked_evenings"] > 0
    assert rows["caution"]["trades"] <= rows["off"]["trades"]
    assert regime.last_test(st)["rows"][0]["gate"] == "off"
    st.raw["regime"] = {"gate": "nope"}
    with pytest.raises(ValueError):
        regime.config(st)


def test_desk_shows_mood_check_only_when_gate_on(tmp_path, monkeypatch):
    from tradeos.paper import desk
    st = load_settings()
    st.raw["regime"] = {"gate": "off"}
    assert desk._mood_check(st) is None
    st.raw["regime"] = {"gate": "weak"}
    monkeypatch.setattr(regime, "today", lambda st, sessions=5: {"blocked": True, "mood": "weak", "date": "2024-12-31"})
    c = desk._mood_check(st)
    assert c["ok"] is False and "weak" in c["detail"]
