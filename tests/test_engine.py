import pandas as pd
import pytest

from tradeos.backtest.costs import CostModel
from tradeos.backtest.engine import Backtester, ExecConfig
from tradeos.backtest.strategy import ScreenConfig
from tradeos.data.universe import StaticUniverse
from tradeos.risk.rules import RiskConfig

DATES = pd.bdate_range("2024-01-01", periods=10)


def bars(opens, closes=None, lows=None, highs=None):
    closes = closes or opens
    lows = lows or [min(o, c) * 0.995 for o, c in zip(opens, closes)]
    highs = highs or [max(o, c) * 1.005 for o, c in zip(opens, closes)]
    n = len(opens)
    return pd.DataFrame({"date": DATES[:n], "open": opens, "high": highs, "low": lows,
                         "close": closes, "volume": [1_000_000] * n})


def run(prices, signal_days, risk=None, slippage=0.0, divs=None):
    uni = StaticUniverse(pd.DataFrame({"symbol": ["A", "B", "C"],
                                       "industry": ["IT", "IT", "FIN"]}))
    bt = Backtester(prices, uni, risk or RiskConfig(), ScreenConfig(), CostModel(),
                    ExecConfig(slippage_bps=slippage), 1_000_000, dividends=divs)
    for sym in bt.signals:
        s = pd.DataFrame({"signal": False, "score": 1.0}, index=bt.bars[sym].index)
        for d in signal_days.get(sym, []):
            s.loc[DATES[d], "signal"] = True
        bt.signals[sym] = s
    return bt.run(DATES[0], DATES[-1])


def test_gap_through_stop_exits_at_open_price():
    a = bars([100, 100, 101, 90, 90, 90, 90, 90, 90, 90])
    res = run({"A": a}, {"A": [0]})
    t = res.trades.iloc[0]
    assert t["entry_date"] == DATES[1].date() and t["entry_price"] == 100
    assert t["exit_reason"] == "stop_gap" and t["exit_price"] == 90  # not the 93 stop


def test_sector_cap_blocks_second_it_stock():
    flat = bars([100] * 10)
    res = run({"A": flat, "B": flat, "C": flat}, {"A": [0], "B": [0], "C": [0]})
    assert set(res.trades["symbol"]) == {"A", "C"}
    assert "sector_cap" in set(res.skipped["reason"])


def test_time_exit_after_40_days_and_data_end():
    risk = RiskConfig(time_exit_days=3)
    flat = bars([100] * 10)
    short = bars([100] * 5)  # stops trading after day 4
    res = run({"A": flat, "C": short}, {"A": [0], "C": [0]}, risk=risk)
    ta = res.trades.set_index("symbol").loc["A"]
    assert ta["exit_reason"] == "time" and ta["days_held"] == 3
    tc = res.trades.set_index("symbol").loc["C"]
    assert tc["exit_reason"] in ("time", "data_end")


def test_data_end_exit():
    short = bars([100] * 5)
    res = run({"C": short, "A": bars([100] * 10)}, {"C": [2]})
    tc = res.trades.set_index("symbol").loc["C"]
    assert tc["exit_reason"] == "data_end"


def test_costs_and_dividends_flow_into_pnl():
    a = bars([100] * 10)
    divs = pd.DataFrame({"symbol": ["A"], "ex_date": [DATES[4]], "kind": ["dividend"], "value": [2.0]})
    res = run({"A": a}, {"A": [0]}, risk=RiskConfig(time_exit_days=5), divs=divs)
    t = res.trades.iloc[0]
    qty = t["qty"]
    assert t["dividends"] == pytest.approx(2.0 * qty)
    assert t["pnl"] == pytest.approx(2.0 * qty - t["costs"], abs=0.05)
    assert res.equity["equity"].iloc[-1] == pytest.approx(1_000_000 + t["pnl"], abs=0.05)


def test_target_hit_intraday():
    a = bars([100, 100, 105, 110], highs=[101, 101, 121, 111])
    res = run({"A": a}, {"A": [0]})
    t = res.trades.iloc[0]
    assert t["exit_reason"] == "target" and t["exit_price"] == pytest.approx(120)
