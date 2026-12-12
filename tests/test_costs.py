import pytest

from tradeos.backtest.costs import CostModel


def test_delivery_costs_match_dhan_rates():
    c = CostModel()
    t = 100_000.0
    exch, sebi, ipft = t * 0.000030699, t * 0.000001, t * 0.000000001
    gst = (exch + sebi + ipft) * 0.18
    assert c.buy(t) == pytest.approx(t * 0.001 + exch + sebi + ipft + gst + t * 0.00015)
    assert c.sell(t) == pytest.approx(t * 0.001 + exch + sebi + ipft + gst + 12.5 * 1.18)
    # Round trip on Rs 1 lakh is roughly Rs 230-250.
    assert 220 < c.buy(t) + c.sell(t) < 260
