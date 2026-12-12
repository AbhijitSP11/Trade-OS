"""Deterministic risk rules. Pure functions, no I/O, no AI/LLM involvement.

The same functions will gate paper-trading orders in a later chunk, so the backtest and
the live paper loop cannot drift apart.
"""
from __future__ import annotations

import math
from dataclasses import dataclass


@dataclass(frozen=True)
class RiskConfig:
    max_positions: int = 5
    max_sector_weight: float = 0.30
    max_position_weight: float = 0.20
    target_pct: float = 0.20
    stop_pct: float = 0.07
    time_exit_days: int = 40

    @classmethod
    def from_settings(cls, portfolio: dict, exits: dict) -> "RiskConfig":
        return cls(
            max_positions=int(portfolio["max_positions"]),
            max_sector_weight=float(portfolio["max_sector_weight"]),
            max_position_weight=float(portfolio.get("max_position_weight", 1.0 / portfolio["max_positions"])),
            target_pct=float(exits["target_pct"]),
            stop_pct=float(exits["stop_pct"]),
            time_exit_days=int(exits["time_exit_trading_days"]),
        )


def target_allocation(equity: float, cfg: RiskConfig) -> float:
    """Rupees to put in one new position: equal weight, capped by max_position_weight."""
    return equity * min(1.0 / cfg.max_positions, cfg.max_position_weight)


def share_quantity(allocation: float, price: float, cash: float, cost_rate: float) -> int:
    """Whole shares affordable within both the allocation and the available cash (incl. costs)."""
    if price <= 0:
        return 0
    budget = min(allocation, cash) / (1.0 + cost_rate)
    return max(0, math.floor(budget / price))


def sector_ok(sector: str, new_value: float, sector_values: dict[str, float], equity: float, cfg: RiskConfig) -> bool:
    if equity <= 0:
        return False
    return (sector_values.get(sector, 0.0) + new_value) / equity <= cfg.max_sector_weight + 1e-9


def exit_levels(entry_price: float, cfg: RiskConfig) -> tuple[float, float]:
    """(stop, target) from the actual fill price."""
    return entry_price * (1 - cfg.stop_pct), entry_price * (1 + cfg.target_pct)


@dataclass(frozen=True)
class ExitDecision:
    reason: str      # stop, stop_gap, target, target_gap, time, data_end
    price: float


def check_exit(
    open_: float,
    high: float,
    low: float,
    close: float,
    stop: float,
    target: float,
    days_held: int,
    cfg: RiskConfig,
    entered_today: bool = False,
    same_bar_priority: str = "stop",
    gap_fill_at_open: bool = True,
) -> ExitDecision | None:
    """Decide one day's exit. Order: gap at open, intraday stop/target, then time exit at close.

    Gap-through-stop: if the stock opens below the stop, a stop order fills at the open,
    not at the stop price. On the entry day the open is our fill, so gaps do not apply.
    When a day's range covers both stop and target we cannot know which came first from
    daily bars, so by default we assume the stop (the pessimistic choice).
    """
    if not entered_today and gap_fill_at_open:
        if open_ <= stop:
            return ExitDecision("stop_gap", open_)
        if open_ >= target:
            return ExitDecision("target_gap", open_)
    hit_stop = low <= stop
    hit_target = high >= target
    if hit_stop and hit_target:
        return ExitDecision("stop", stop) if same_bar_priority == "stop" else ExitDecision("target", target)
    if hit_stop:
        return ExitDecision("stop", stop)
    if hit_target:
        return ExitDecision("target", target)
    if days_held >= cfg.time_exit_days:
        return ExitDecision("time", close)
    return None
