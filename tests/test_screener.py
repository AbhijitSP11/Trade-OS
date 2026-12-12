import numpy as np
import pandas as pd
import pytest

from tradeos.config import load_settings
from tradeos.data.store import Store
from tradeos.screener.engine import PRESET_BY_ID, apply, cached_screen, latest_snapshot
from tradeos.screener.indicators import crossed_above, days_since, macd, rsi


def test_rsi_bounds_and_known_values():
    up = pd.Series(np.arange(1, 40, dtype=float))
    assert rsi(up).iloc[-1] == 100.0
    down = pd.Series(np.arange(40, 1, -1, dtype=float))
    assert rsi(down).iloc[-1] == pytest.approx(0.0)
    flat_noise = pd.Series([10, 11] * 20, dtype=float)
    assert 40 < rsi(flat_noise).iloc[-1] < 60


def test_macd_and_cross_helpers():
    c = pd.Series(np.r_[np.linspace(100, 80, 40), np.linspace(80, 110, 40)])
    line, sig, hist = macd(c)
    assert hist.iloc[-1] > 0 and hist.iloc[39] < 0
    flag = crossed_above(line, sig)
    assert flag.sum() >= 1 and days_since(flag) is not None
    assert days_since(pd.Series([False, False])) is None


def bars(closes, vol_last=None):
    c = np.asarray(closes, float)
    v = np.full(len(c), 1e6)
    if vol_last:
        v[-1] = vol_last
    return pd.DataFrame({"date": pd.bdate_range("2025-01-01", periods=len(c)), "open": c, "high": c * 1.01,
                         "low": c * 0.99, "close": c, "volume": v})


def test_snapshot_breakout_and_trend():
    c = list(np.linspace(100, 150, 260)) + [170]          # steady uptrend, then a jump to a new high
    s = latest_snapshot(bars(c, vol_last=3e6))
    assert s["breakout_55"] and s["above_sma200"] and s["sma200_rising"]
    assert s["volume_ratio"] == pytest.approx(3.0) and s["from_52w_high_pct"] <= 0
    assert latest_snapshot(bars([100] * 10)) is None     # too short


def test_golden_cross_detected():
    c = list(np.linspace(200, 100, 220)) + list(np.linspace(100, 260, 120))
    s = latest_snapshot(bars(c))
    assert s["golden_cross_days"] is not None and s["death_cross_days"] is None  # 50 was never above 200 before


@pytest.fixture()
def st(tmp_path):
    st = load_settings()
    st.raw["paths"] = {"data_dir": str(tmp_path / "data"), "reports_dir": str(tmp_path / "reports")}
    object.__setattr__(st, "root", tmp_path)
    frames = []
    for sym, closes, vol in (("UPCO", list(np.linspace(100, 150, 260)) + [170], 3e7),
                             ("DOWNCO", list(np.linspace(150, 90, 261)), 1e6),
                             ("GONE", list(np.linspace(50, 60, 200)), 1e6)):
        b = bars(closes, vol)
        b["date"] = pd.bdate_range(end="2026-12-11", periods=len(b))
        if sym == "GONE":
            b["date"] = b["date"] - pd.Timedelta(days=30)   # stopped trading
        b["symbol"] = sym
        b["volume"] = b["volume"] * 10
        frames.append(b)
    Store(st.data_dir).upsert_partitioned("eod", pd.concat(frames, ignore_index=True), ["symbol", "date"])
    return st


def test_screen_and_presets(st):
    df = cached_screen(st)
    assert set(df["symbol"]) == {"UPCO", "DOWNCO"} and df["date"].iloc[0] == "2026-12-11"
    hits = apply(df, PRESET_BY_ID["breakout"].conditions)
    assert hits["symbol"].tolist() == ["UPCO"]
    assert df.set_index("symbol").loc["DOWNCO", "trend"] == "Downtrend"
    assert cached_screen(st)["symbol"].tolist() == df["symbol"].tolist()   # served from cache


def test_screener_api(st):
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient
    from tradeos.api import create_app
    r = TestClient(create_app(st)).get("/api/screener").json()
    assert r["date"] == "2026-12-11" and len(r["rows"]) == 2 and any(p["id"] == "breakout" for p in r["presets"])
