"""TradingView-style screener fields (screener/extra.py) and the filter rules (field vs field, crosses)."""
import numpy as np
import pandas as pd
import pytest

from tradeos.screener.custom import ScreenError, check
from tradeos.screener.engine import apply, condition_mask
from tradeos.screener.extra import add_relative_strength, extra_fields


def bars(closes, start="2021-01-01"):
    c = np.asarray(closes, float)
    return pd.DataFrame({"date": pd.bdate_range(start, periods=len(c)), "open": c, "high": c * 1.01,
                         "low": c * 0.99, "close": c, "volume": np.full(len(c), 1e6)})


def test_extra_fields_uptrend():
    rng = np.random.default_rng(3)
    c = np.linspace(100, 300, 1300) * (1 + rng.normal(0, 0.004, 1300))
    f = extra_fields(bars(c))
    assert f["sma5"] == pytest.approx(c[-5:].mean())
    assert f["ema200"] < f["ema20"] < c[-1] * 1.05
    assert f["supertrend_up"] is True and f["supertrend"] < c[-1]
    assert 0 <= f["stoch_k"] <= 100 and 0 <= f["mfi14"] <= 100 and -100 <= f["williams_r"] <= 0
    assert f["adx14"] > 0 and f["plus_di"] > f["minus_di"]
    assert f["ret_3y"] > 0 and (f["ret_5y"] is None or f["ret_5y"] > 0)
    assert f["history_years"] == pytest.approx(1300 / 252, abs=0.2)
    assert f["from_ath_pct"] <= 0 and f["p_close"] == pytest.approx(c[-2])


def test_streaks_and_narrow_range():
    c = list(np.linspace(100, 120, 300)) + [119, 118, 117]
    f = extra_fields(bars(c))
    assert f["down_streak"] == 3 and f["up_streak"] == 0


def test_relative_strength_rating():
    df = pd.DataFrame({"symbol": ["A", "B", "C"], "ret_3m": [30.0, 0.0, -10.0], "ret_6m": [40.0, 5.0, -15.0],
                       "ret_1y": [60.0, 10.0, -20.0]})
    out = add_relative_strength(df, {"ret_3m": 5.0, "ret_6m": 8.0, "ret_1y": 12.0})
    assert out["rs_3m"].tolist() == [25.0, -5.0, -15.0]
    assert out["rs_rating"].iloc[0] > out["rs_rating"].iloc[1] > out["rs_rating"].iloc[2]


def test_condition_mask_field_vs_field_and_crosses():
    df = pd.DataFrame({"symbol": ["X", "Y", "Z"], "close": [105.0, 95.0, 110.0], "p_close": [99.0, 101.0, 108.0],
                       "ema20": [100.0, 100.0, 100.0], "p_ema20": [100.0, 100.0, 100.0], "rsi14": [60.0, 40.0, None]})
    assert condition_mask(df, "close", ">", "ema20").tolist() == [True, False, True]
    assert apply(df, [("close", "crosses_above", "ema20")])["symbol"].tolist() == ["X"]
    assert apply(df, [("close", "crosses_below", "ema20")])["symbol"].tolist() == ["Y"]
    assert apply(df, [("close", "crosses_above", 104.0)])["symbol"].tolist() == ["X"]
    assert apply(df, [("rsi14", "<", 50)])["symbol"].tolist() == ["Y"]          # missing RSI never passes
    assert condition_mask(df, "nope", ">", 1).sum() == 0


def test_check_rules():
    ok = check({"id": "ema_cross", "label": "EMA cross", "conditions": [
        {"field": "close", "op": "crosses_above", "value": "ema20"}, {"field": "adx14", "op": ">", "value": 25},
        {"field": "supertrend_up", "op": "==", "value": True}]})
    assert ok.conditions[0] == ("close", "crosses_above", "ema20")
    for bad in ({"field": "supertrend_up", "op": ">=", "value": 1},           # yes/no needs ==
                {"field": "rsi14", "op": "==", "value": 50},                   # number needs a comparison
                {"field": "close", "op": ">", "value": "trend"},               # not a number field
                {"field": "adx14", "op": "crosses_above", "value": 25}):       # ADX can't cross
        with pytest.raises(ScreenError):
            check({"id": "bad_one", "label": "Bad", "conditions": [bad]})
