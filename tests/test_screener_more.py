"""Weekly, candle, delivery and company-number screener fields (screener/more.py)."""
import numpy as np
import pandas as pd
import pytest

from tradeos.screener.custom import FIELDS, TODAY_ONLY, check
from tradeos.screener.more import add_fundamentals, candle_fields, delivery_fields, weekly_fields


def bars(closes, deliv=None):
    c = np.asarray(closes, float)
    df = pd.DataFrame({"date": pd.bdate_range("2023-01-02", periods=len(c)), "open": c * 0.995, "high": c * 1.01,
                       "low": c * 0.985, "close": c, "volume": np.full(len(c), 1e6)})
    if deliv is not None:
        df["deliv_pct"] = deliv
    return df


def test_weekly_uptrend():
    c = np.linspace(100, 250, 400)
    w = weekly_fields(bars(c))
    assert w["w_above_sma30"] is True and w["w_sma30_rising"] is True and w["w_breakout_52"] is True
    assert w["w_rsi14"] > 70 and w["w_close"] == pytest.approx(c[-1]) and w["w_sma10"] > w["w_sma30"]
    short = weekly_fields(bars(c[:60]))                      # 12 weeks: no 30-week average yet
    assert short["w_sma30"] is None and short["w_above_sma30"] is None and short["w_ret_4w"] is not None


def test_candle_fields_gap_up():
    c = list(np.linspace(100, 110, 59))
    b = bars(c + [118])
    b.loc[b.index[-1], "open"] = 116.0                       # opens 2%+ above the previous high
    f = candle_fields(b)
    assert f["cdl_gap_up"] is True and f["cdl_bullish_any"] is True and f["cdl_gap_down"] is False
    assert candle_fields(bars([100] * 10))["cdl_doji"] is None


def test_delivery_fields():
    d = [40.0] * 30 + [80.0]
    f = delivery_fields(bars(np.linspace(100, 110, 31), deliv=d))
    assert f["deliv_pct"] == 80.0 and f["deliv_pct_avg20"] == 40.0 and f["deliv_ratio"] == 2.0
    assert delivery_fields(bars(np.linspace(100, 110, 31)))["deliv_pct"] is None   # Upstox rows: no delivery


def test_fundamentals_join(tmp_path, monkeypatch):
    import tradeos.rules.fundamentals as fm
    monkeypatch.setattr(fm, "load_fundamentals", lambda st: pd.DataFrame(
        {"symbol": ["A"], "fund_as_of": ["2026-11-14"], "roe": [22.0], "pe": [18.0]}))
    df = add_fundamentals(pd.DataFrame({"symbol": ["A", "B"], "close": [1.0, 2.0]}), None)
    assert df.set_index("symbol").loc["A", "roe"] == 22.0 and df.set_index("symbol").loc["B", "roe"] is None
    assert "debt_equity" in df and df["fund_as_of"].iloc[0] == "2026-11-14"


def test_new_fields_checked_and_today_only():
    assert FIELDS["cdl_hammer"][0] == "bool" and FIELDS["roe"][0] == "num" and FIELDS["w_rsi14"][0] == "num"
    assert {"roe", "w_rsi14", "cdl_hammer", "deliv_pct"} <= TODAY_ONLY
    p = check({"id": "quality_stage2", "label": "Quality in stage 2", "conditions": [
        {"field": "roe", "op": ">=", "value": 15}, {"field": "w_above_sma30", "op": "==", "value": True},
        {"field": "deliv_ratio", "op": ">", "value": 1.5}, {"field": "cdl_bullish_any", "op": "==", "value": True}]})
    assert len(p.conditions) == 4
