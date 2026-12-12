import pytest

from tradeos.risk.rules import RiskConfig, check_exit, exit_levels, sector_ok, share_quantity, target_allocation

CFG = RiskConfig()


def test_exit_levels():
    stop, target = exit_levels(100.0, CFG)
    assert stop == pytest.approx(93.0) and target == pytest.approx(120.0)


def test_gap_through_stop_fills_at_open_not_stop():
    d = check_exit(85, 90, 84, 88, stop=93, target=120, days_held=3, cfg=CFG)
    assert d.reason == "stop_gap" and d.price == 85


def test_gap_above_target_fills_at_open():
    d = check_exit(125, 126, 121, 122, stop=93, target=120, days_held=3, cfg=CFG)
    assert d.reason == "target_gap" and d.price == 125


def test_same_bar_both_hit_assumes_stop():
    d = check_exit(100, 121, 92, 110, stop=93, target=120, days_held=3, cfg=CFG)
    assert d.reason == "stop" and d.price == 93
    d2 = check_exit(100, 121, 92, 110, stop=93, target=120, days_held=3, cfg=CFG, same_bar_priority="target")
    assert d2.reason == "target"


def test_no_gap_rule_on_entry_day():
    # On the entry day the open is our own fill, so an open below stop cannot happen;
    # intraday check still applies.
    d = check_exit(100, 101, 92, 95, stop=93, target=120, days_held=1, cfg=CFG, entered_today=True)
    assert d.reason == "stop"


def test_time_exit_at_close_on_day_40():
    assert check_exit(100, 101, 99, 100.5, 93, 120, days_held=39, cfg=CFG) is None
    d = check_exit(100, 101, 99, 100.5, 93, 120, days_held=40, cfg=CFG)
    assert d.reason == "time" and d.price == 100.5


def test_sizing_and_sector_cap():
    assert target_allocation(1_300_000, CFG) == pytest.approx(260_000)
    assert share_quantity(260_000, 1000, 1_000_000, 0.0012) == 259
    assert share_quantity(260_000, 1000, 100_000, 0.0012) == 99  # cash-limited
    assert sector_ok("IT", 100_000, {"IT": 280_000}, 1_300_000, CFG)        # 29.2%
    assert not sector_ok("IT", 150_000, {"IT": 280_000}, 1_300_000, CFG)    # 33%
