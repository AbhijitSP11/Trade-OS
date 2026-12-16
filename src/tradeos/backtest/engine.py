"""Event-driven daily swing backtester.

Timeline for each trading day T:
  1. Credit cash dividends whose ex-date is T on shares held at T-1 close.
  2. Fill entries queued from T-1's signals at T's open (+slippage, +costs). Size and
     sector cap use equity at T-1 close. Stops/targets are set from the actual fill.
  3. Check exits for every open position on T's bar: gap through stop/target at the open,
     then intraday stop/target, then the 40-trading-day time exit at the close.
  4. Mark to market at T's close.
  5. Screen point-in-time index members on T's close; queue the best candidates for T+1
     (skipped on evenings the market mood gate blocks, if one is set).

All rule decisions go through tradeos.risk.rules so paper trading can reuse them.
No orders are sent anywhere: this is simulation only.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from ..risk.rules import RiskConfig, check_exit, exit_levels, sector_ok, share_quantity, target_allocation
from .costs import CostModel
from .strategy import ScreenConfig, compute_signals


@dataclass
class ExecConfig:
    slippage_bps: float = 10.0
    gap_fill_at_open: bool = True
    same_bar_priority: str = "stop"

    @classmethod
    def from_settings(cls, execution: dict) -> "ExecConfig":
        return cls(
            slippage_bps=float(execution["slippage_bps"]),
            gap_fill_at_open=bool(execution["gap_fill_at_open"]),
            same_bar_priority=str(execution["same_bar_priority"]),
        )


@dataclass
class Position:
    symbol: str
    sector: str
    entry_date: pd.Timestamp
    entry_price: float
    qty: int
    stop: float
    target: float
    entry_cost: float
    signal_date: pd.Timestamp
    days_held: int = 0
    dividends: float = 0.0
    last_close: float = 0.0


@dataclass
class BacktestResult:
    equity: pd.DataFrame
    trades: pd.DataFrame
    skipped: pd.DataFrame
    config: dict = field(default_factory=dict)


class Backtester:
    def __init__(
        self,
        prices: dict[str, pd.DataFrame],
        universe,
        risk: RiskConfig,
        screen: ScreenConfig,
        costs: CostModel,
        execution: ExecConfig,
        starting_capital: float,
        dividends: pd.DataFrame | None = None,
        signals: dict[str, pd.DataFrame] | None = None,
        entry_block: set[pd.Timestamp] | None = None,
    ) -> None:
        self.risk = risk
        self.entry_block = entry_block or set()   # evenings when no new entries are queued (market mood gate)
        self.screen = screen
        self.costs = costs
        self.exe = execution
        self.capital = float(starting_capital)
        self.universe = universe
        self.slip = execution.slippage_bps / 10_000
        # Per-symbol bars indexed by date, and signals.
        self.bars: dict[str, pd.DataFrame] = {}
        self.signals: dict[str, pd.DataFrame] = {}
        self.last_bar: dict[str, pd.Timestamp] = {}
        for sym, df in prices.items():
            if df is None or df.empty:
                continue
            d = df.sort_values("date").set_index("date")
            self.bars[sym] = d
            self.signals[sym] = signals[sym] if signals is not None and sym in signals else compute_signals(df, screen)
            self.last_bar[sym] = d.index.max()
        self.div: dict[tuple[str, pd.Timestamp], float] = {}
        if dividends is not None and not dividends.empty:
            dv = dividends[dividends["kind"] == "dividend"]
            for _, r in dv.iterrows():
                key = (r["symbol"], pd.Timestamp(r["ex_date"]))
                self.div[key] = self.div.get(key, 0.0) + float(r["value"])

    # --------------------------------------------------------------------------
    def run(self, start: str | pd.Timestamp, end: str | pd.Timestamp, calendar: pd.DatetimeIndex | None = None) -> BacktestResult:
        start, end = pd.Timestamp(start), pd.Timestamp(end)
        if calendar is None:
            all_dates = sorted(set().union(*[set(b.index) for b in self.bars.values()])) if self.bars else []
            calendar = pd.DatetimeIndex(all_dates)
        days = calendar[(calendar >= start) & (calendar <= end)]

        # Day -> [(symbol, score)] for every signal, so the evening screen is a lookup.
        self.by_day: dict[pd.Timestamp, list[tuple[str, float]]] = {}
        for sym, sg in self.signals.items():
            hit = sg[sg["signal"].astype(bool)]
            for day, score in zip(hit.index, hit["score"].astype(float)):
                self.by_day.setdefault(day, []).append((sym, score))

        cash = self.capital
        positions: dict[str, Position] = {}
        pending: list[tuple[str, pd.Timestamp, float]] = []  # symbol, signal date, score
        prev_equity = cash
        equity_rows, trades, skipped = [], [], []
        missing_data: set[str] = set()

        def sector_values() -> dict[str, float]:
            out: dict[str, float] = {}
            for p in positions.values():
                out[p.sector] = out.get(p.sector, 0.0) + p.qty * p.last_close
            return out

        def close_position(p: Position, day: pd.Timestamp, raw_price: float, reason: str) -> float:
            fill = raw_price * (1 - self.slip)
            gross = p.qty * fill
            cost = self.costs.sell(gross)
            buy_value = p.qty * p.entry_price
            pnl = gross - cost - buy_value - p.entry_cost + p.dividends
            trades.append(
                {
                    "symbol": p.symbol,
                    "sector": p.sector,
                    "signal_date": p.signal_date.date(),
                    "entry_date": p.entry_date.date(),
                    "entry_price": round(p.entry_price, 4),
                    "exit_date": day.date(),
                    "exit_price": round(fill, 4),
                    "qty": p.qty,
                    "days_held": p.days_held,
                    "exit_reason": reason,
                    "gross_return_pct": round((fill / p.entry_price - 1) * 100, 3),
                    "costs": round(p.entry_cost + cost, 2),
                    "dividends": round(p.dividends, 2),
                    "pnl": round(pnl, 2),
                    "return_pct": round(pnl / (buy_value + p.entry_cost) * 100, 3),
                }
            )
            return gross - cost

        for day in days:
            # 1. dividends on held shares
            for p in positions.values():
                amt = self.div.get((p.symbol, day))
                if amt:
                    p.dividends += amt * p.qty
                    cash += amt * p.qty

            # 2. fill pending entries at today's open
            entered_today: set[str] = set()
            for sym, sig_date, score in pending:
                bar = self._bar(sym, day)
                if bar is None:
                    skipped.append({"date": day.date(), "symbol": sym, "reason": "no_bar_on_entry_day"})
                    continue
                if len(positions) >= self.risk.max_positions:
                    skipped.append({"date": day.date(), "symbol": sym, "reason": "max_positions"})
                    continue
                fill = float(bar["open"]) * (1 + self.slip)
                alloc = target_allocation(prev_equity, self.risk)
                qty = share_quantity(alloc, fill, cash, self.costs.approx_buy_rate())
                if qty <= 0:
                    skipped.append({"date": day.date(), "symbol": sym, "reason": "insufficient_cash"})
                    continue
                sector = self.universe.industry(sym)
                if not sector_ok(sector, qty * fill, sector_values(), prev_equity, self.risk):
                    skipped.append({"date": day.date(), "symbol": sym, "reason": "sector_cap"})
                    continue
                value = qty * fill
                cost = self.costs.buy(value)
                cash -= value + cost
                stop, target = exit_levels(fill, self.risk)
                positions[sym] = Position(sym, sector, day, fill, qty, stop, target, cost, sig_date, last_close=fill)
                entered_today.add(sym)
            pending = []

            # 3. exits
            for sym in list(positions):
                p = positions[sym]
                bar = self._bar(sym, day)
                if bar is None:
                    if day > self.last_bar.get(sym, day):
                        # Data stopped (delisting/suspension/merger). Exit at last known close.
                        cash += close_position(p, day, p.last_close, "data_end")
                        del positions[sym]
                        missing_data.add(sym)
                    continue  # suspended for the day: no trading, carry position
                p.days_held += 1
                dec = check_exit(
                    float(bar["open"]), float(bar["high"]), float(bar["low"]), float(bar["close"]),
                    p.stop, p.target, p.days_held, self.risk,
                    entered_today=sym in entered_today,
                    same_bar_priority=self.exe.same_bar_priority,
                    gap_fill_at_open=self.exe.gap_fill_at_open,
                )
                p.last_close = float(bar["close"])
                if dec is not None:
                    cash += close_position(p, day, dec.price, dec.reason)
                    del positions[sym]

            # 4. mark to market
            mv = sum(p.qty * p.last_close for p in positions.values())
            equity = cash + mv
            equity_rows.append({"date": day, "cash": cash, "invested": mv, "equity": equity, "positions": len(positions)})
            prev_equity = equity

            # 5. screen for tomorrow
            slots = self.risk.max_positions - len(positions)
            if slots > 0 and day in self.entry_block:
                if self.by_day.get(day):
                    skipped.append({"date": day.date(), "symbol": "*", "reason": "market_mood"})
            elif slots > 0:
                members = self.universe.members(day)
                cands = [(sym, day, score) for sym, score in self.by_day.get(day, ())
                         if sym in members and sym not in positions]
                cands.sort(key=lambda x: (-x[2], x[0]))
                # Queue a few extra in case some are skipped by the sector cap.
                pending = cands[: slots + 3]

        # Close what is still open at the end, marked at last close, for reporting.
        last_day = days[-1] if len(days) else end
        for p in list(positions.values()):
            cash += close_position(p, last_day, p.last_close, "end_of_test")
        positions.clear()
        if equity_rows:
            equity_rows[-1]["equity"] = cash
            equity_rows[-1]["cash"] = cash
            equity_rows[-1]["invested"] = 0.0

        eq = pd.DataFrame(equity_rows)
        tr = pd.DataFrame(trades)
        sk = pd.DataFrame(skipped)
        return BacktestResult(eq, tr, sk, {"missing_data_symbols": sorted(missing_data)})

    def _bar(self, sym: str, day: pd.Timestamp):
        b = self.bars.get(sym)
        if b is None:
            return None
        try:
            row = b.loc[day]
        except KeyError:
            return None
        if np.isnan(row["open"]):
            return None
        return row
