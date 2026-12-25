"""Paper trading desk: simulated buys and sells on stored end-of-day data.

Same rules as the backtester, so paper results and backtests can be compared:
  - an order placed after day T's close fills at day T+1's open, plus slippage, plus costs
  - size: equal weight, or sized to a fixed loss at the stop ([portfolio] position_size_mode = "risk")
    (risk.rules.target_allocation), whole shares, capped by cash
  - gates: max open positions, one position per stock, sector cap (risk.rules.sector_ok), and the
    market mood gate when [regime] gate is on (market.regime, same rule as backtests)
  - exits: stop and target from the fill price, gap fills at the open, time exit after N sessions
    (risk.rules.check_exit), or your own sell order, filled at the next open
Every order is kept, including rejected ones with the reason, so the desk is an audit trail.

A split or bonus re-adjusts the stored prices, so open positions are restated to match (more
shares at a lower price, same value) before any exit is checked. A fraction of a share is paid
into cash.

The ledger is data/store/paper/desk.json (private, git-ignored). Nothing here can reach a broker.
"""
from __future__ import annotations

import json
import shutil
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import pandas as pd

from ..backtest.costs import CostModel
from ..config import Settings
from ..data.bars import adjusted_bars, company_of, rebase_factor, sector_of
from ..data.pipeline import EOD
from ..data.store import Store
from ..risk.rules import RiskConfig, check_exit, exit_levels, sector_ok, share_quantity, target_allocation, loss_at_stop
from ..files import guarded, locked, write_text

NO_BAR_GIVE_UP = 5          # a pending order for a stock that does not trade for this many sessions is rejected
SOURCES = ("manual", "radar", "screener", "watchlist", "journal", "replay", "lookup", "youtube")


class DeskError(ValueError):
    pass


@dataclass(frozen=True)
class DeskConfig:
    capital: float
    risk: RiskConfig
    costs: CostModel
    slip: float
    same_bar_priority: str
    gap_fill_at_open: bool

    @classmethod
    def from_settings(cls, st: Settings) -> "DeskConfig":
        pf, ex, exe = st.section("portfolio"), st.section("exits"), st.section("execution")
        paper = st.section("paper")
        return cls(capital=float(paper.get("starting_capital", pf.get("starting_capital", 1_300_000))),
                   risk=RiskConfig.from_settings(pf, ex), costs=CostModel.from_settings(st.section("costs")),
                   slip=float(exe.get("slippage_bps", 10)) / 10_000,
                   same_bar_priority=str(exe.get("same_bar_priority", "stop")),
                   gap_fill_at_open=bool(exe.get("gap_fill_at_open", True)))


# ---- ledger -------------------------------------------------------------------------------

def _path(st: Settings) -> Path:
    d = Store(st.data_dir).store / "paper"
    d.mkdir(parents=True, exist_ok=True)
    return d / "desk.json"


def _all_dates(st: Settings, after=None) -> list[pd.Timestamp]:
    d = Store(st.data_dir).read_partitioned(EOD, columns=["date"], start=after)
    if d.empty:
        return []
    days = sorted(pd.to_datetime(d["date"]).unique())
    return [pd.Timestamp(x) for x in days if after is None or pd.Timestamp(x) > pd.Timestamp(after)]


@guarded('desk')
def load(st: Settings, create: bool = True) -> dict:
    p = _path(st)
    if p.exists():
        return json.loads(p.read_text())
    days = _all_dates(st)
    if not days and not create:
        return {}
    if not days:
        raise DeskError("No NSE data stored yet. Run: tradeos eod --backfill")
    cfg = DeskConfig.from_settings(st)
    start = str(days[-1].date())
    led = {"version": 1, "created": datetime.now().isoformat(timespec="seconds"), "capital": cfg.capital,
           "cash": cfg.capital, "started": start, "processed_through": start, "next_id": 1,
           "orders": [], "positions": [], "events": [],
           "equity": [{"date": start, "cash": cfg.capital, "invested": 0.0, "equity": cfg.capital, "positions": 0}]}
    save(st, led)
    return led


def save(st: Settings, led: dict) -> None:
    """Write the ledger. A copy that was read before someone else saved is refused, so no order or
    fill is silently lost."""
    p = _path(st)
    with locked(st.data_dir, "desk"):
        stored = int(json.loads(p.read_text()).get("revision", 0)) if p.exists() else 0
        if p.exists() and stored != int(led.get("revision", 0)):
            raise DeskError("The paper desk changed while this was running. Nothing was saved; please try again.")
        led["revision"] = stored + 1
        write_text(p, json.dumps(led, indent=1, default=str))


@guarded('desk')
def reset(st: Settings) -> Path | None:
    """Start a fresh desk. The old ledger is kept next to it with a timestamp, never deleted."""
    p = _path(st)
    if not p.exists():
        return None
    keep = p.with_name(f"desk-{datetime.now():%Y%m%d-%H%M%S}.json")
    shutil.move(p, keep)
    return keep


def _new_id(led: dict, prefix: str) -> str:
    n = int(led.get("next_id", 1))
    led["next_id"] = n + 1
    return f"{prefix}{n}"


def _event(led: dict, date: str, kind: str, symbol: str, text: str, ref: str) -> None:
    led["events"].append({"id": f"paper-{kind}-{ref}", "date": date, "kind": kind, "symbol": symbol, "text": text})


def _open(led: dict) -> list[dict]:
    return [p for p in led["positions"] if p["status"] == "open"]


def _pending(led: dict, side: str | None = None) -> list[dict]:
    return [o for o in led["orders"] if o["status"] == "pending" and (side is None or o["side"] == side)]


# ---- orders -------------------------------------------------------------------------------

def _last_bar(st: Settings, symbol: str, day: str) -> dict | None:
    b = adjusted_bars(st, symbols=[symbol], start=pd.Timestamp(day) - pd.Timedelta(days=10), end=day)
    if b.empty or str(b["date"].iloc[-1].date()) != day:
        return None
    return b.iloc[-1].to_dict()


def _mood_check(st: Settings) -> dict | None:
    """The market mood gate as a buy check, only when [regime] gate is on (same rule as backtests)."""
    from ..market import regime
    cfg = regime.config(st)
    if cfg["gate"] == "off":
        return None
    try:
        m = regime.today(st, sessions=5)
    except Exception as e:  # noqa: BLE001 - never let the mood read break the desk
        return {"check": "Market mood allows new buys", "ok": True, "detail": f"could not read the mood ({e}); not blocking"}
    return {"check": "Market mood allows new buys", "ok": not m["blocked"],
            "detail": f"mood {m['mood']} on {m['date']}, gate '{cfg['gate']}'"}


def preview_buy(st: Settings, symbol: str, led: dict | None = None) -> dict:
    """What a buy would look like if placed now: estimated size, stop, target and every gate."""
    led = led or update(st)["ledger"]
    cfg = DeskConfig.from_settings(st)
    symbol = symbol.strip().upper()
    day = led["processed_through"]
    bar = _last_bar(st, symbol, day)
    equity = led["equity"][-1]["equity"]
    checks = []
    held = {p["symbol"] for p in _open(led)} | {o["symbol"] for o in _pending(led, "buy")}
    slots = len(_open(led)) + len(_pending(led, "buy"))
    checks.append({"check": "Traded on the last data day", "ok": bar is not None,
                   "detail": f"{symbol} has a bar on {day}" if bar else f"no bar for {symbol} on {day}"})
    checks.append({"check": "Not already held or ordered", "ok": symbol not in held, "detail": ""})
    checks.append({"check": f"At most {cfg.risk.max_positions} positions", "ok": slots < cfg.risk.max_positions,
                   "detail": f"{slots} open or pending"})
    mood = _mood_check(st)
    if mood:
        checks.append(mood)
    est = {"symbol": symbol, "date": day, "checks": checks, "ok": False}
    if bar is None:
        return est
    price = float(bar["close"]) * (1 + cfg.slip)
    reserved = sum(o.get("est_value", 0.0) for o in _pending(led, "buy"))
    cash = led["cash"] - reserved
    alloc = target_allocation(equity, cfg.risk)
    qty = share_quantity(alloc, price, cash, cfg.costs.approx_buy_rate())
    checks.append({"check": "Cash for at least one share", "ok": qty > 0,
                   "detail": f"Rs {cash:,.0f} free, Rs {alloc:,.0f} per position"})
    sector = sector_of(st).get(symbol, "Unknown")
    values: dict[str, float] = {}
    for p in _open(led):
        values[p["sector"]] = values.get(p["sector"], 0.0) + p["qty"] * p.get("last_close", p["entry_price"])
    for o in _pending(led, "buy"):
        values[o["sector"]] = values.get(o["sector"], 0.0) + o.get("est_value", 0.0)
    sec_ok = sector_ok(sector, qty * price, values, equity, cfg.risk)
    checks.append({"check": f"Sector at most {cfg.risk.max_sector_weight:.0%} of equity", "ok": sec_ok,
                   "detail": f"{sector}: {(values.get(sector, 0.0) + qty * price) / equity:.0%} after this buy"})
    stop, target = exit_levels(price, cfg.risk)
    est.update({"sector": sector, "last_close": float(bar["close"]), "est_price": round(price, 2), "est_qty": int(qty),
                "est_value": round(qty * price, 2), "est_stop": round(stop, 2), "est_target": round(target, 2),
                "time_exit_sessions": cfg.risk.time_exit_days, "equity": round(equity, 2),
                "size_mode": cfg.risk.size_mode, "risk_per_trade_pct": cfg.risk.risk_per_trade_pct,
                "est_loss_at_stop": round(loss_at_stop(qty, price, cfg.risk), 2),
                "ok": all(c["ok"] for c in checks)})
    return est


@guarded('desk')
def place_buy(st: Settings, symbol: str, source: str = "manual", note: str = "") -> dict:
    """Queue a paper buy for the next session's open. A failed gate records a rejected order."""
    led = update(st)["ledger"]
    pv = preview_buy(st, symbol, led)
    failed = [c["check"] for c in pv["checks"] if not c["ok"]]
    order = {"id": _new_id(led, "O"), "side": "buy", "symbol": pv["symbol"], "placed": led["processed_through"],
             "placed_at": datetime.now().isoformat(timespec="seconds"), "source": source if source in SOURCES else "manual",
             "note": note[:500], "status": "rejected" if failed else "pending", "reason": "; ".join(failed),
             "sector": pv.get("sector", "Unknown"), "est_qty": pv.get("est_qty"), "est_value": pv.get("est_value", 0.0)}
    led["orders"].append(order)
    save(st, led)
    return {**order, "preview": pv}


@guarded('desk')
def place_sell(st: Settings, position_id: str, note: str = "") -> dict:
    led = update(st)["ledger"]
    pos = next((p for p in _open(led) if p["id"] == position_id or p["symbol"] == position_id.upper()), None)
    if pos is None:
        raise DeskError(f"No open paper position {position_id!r}")
    if any(o["position_id"] == pos["id"] for o in _pending(led, "sell")):
        raise DeskError(f"A sell for {pos['symbol']} is already waiting for the next open")
    order = {"id": _new_id(led, "O"), "side": "sell", "symbol": pos["symbol"], "position_id": pos["id"],
             "placed": led["processed_through"], "placed_at": datetime.now().isoformat(timespec="seconds"),
             "source": "manual", "note": note[:500], "status": "pending", "reason": ""}
    led["orders"].append(order)
    save(st, led)
    return order


@guarded('desk')
def cancel(st: Settings, order_id: str) -> dict:
    led = load(st)
    o = next((o for o in _pending(led) if o["id"] == order_id), None)
    if o is None:
        raise DeskError(f"No waiting order {order_id!r}")
    o["status"], o["reason"] = "cancelled", "Cancelled by you before it filled"
    save(st, led)
    return o


# ---- corporate actions --------------------------------------------------------------------

def _rebase(st: Settings, led: dict) -> bool:
    """Restate open positions whose stored prices were re-adjusted by a split or bonus."""
    held = _open(led)
    if not held:
        return False
    day = led["processed_through"]
    since = min(pd.Timestamp(p.get("last_close_date") or p["entry_date"]) for p in held)
    bars = adjusted_bars(st, symbols=sorted({p["symbol"] for p in held}), start=since - pd.Timedelta(days=10), end=day)
    changed = False
    for p in held:
        b = bars[bars["symbol"] == p["symbol"]]
        if b.empty:
            continue
        # ledgers written before last_close_date: last_close came from the latest bar processed
        ref = p.get("last_close_date") or str(b["date"].iloc[-1].date())
        f = rebase_factor(b, ref, p["last_close"])
        if f == 1.0:
            continue
        old_qty, exact = p["qty"], p["qty"] / f
        whole = int(exact + 1e-6)
        fraction = max(exact - whole, 0.0) if whole else 0.0
        p["qty"] = whole or exact
        for k in ("entry_price", "stop", "target", "last_close"):
            p[k] = round(p[k] * f, 4)
        p["last_close_date"] = ref
        if fraction:
            led["cash"] += fraction * p["last_close"]
            p["adjust_pnl"] = round(p.get("adjust_pnl", 0.0) + fraction * (p["last_close"] - p["entry_price"]), 2)
        _event(led, day, "corporate_action", p["symbol"],
               f"{p['symbol']}: prices re-adjusted x{f:.4g} (split or bonus). Paper position restated from "
               f"{old_qty} to {p['qty']:g} shares; stop {p['stop']:,.2f}, target {p['target']:,.2f}", f"{p['id']}-{day}")
        changed = True
    return changed


# ---- the daily step -----------------------------------------------------------------------

@guarded('desk')
def update(st: Settings) -> dict:
    """Walk every stored session after the last processed one: fill orders, check exits, mark to market."""
    led = load(st)
    n_events = len(led["events"])
    rebased = _rebase(st, led)
    days = _all_dates(st, after=led["processed_through"])
    if not days:
        if rebased:
            save(st, led)
        return {"ledger": led, "processed": 0, "events": led["events"][n_events:]}
    cfg = DeskConfig.from_settings(st)
    syms = sorted({p["symbol"] for p in _open(led)} | {o["symbol"] for o in _pending(led)})
    bars = adjusted_bars(st, symbols=syms, start=days[0], end=days[-1]) if syms else pd.DataFrame()
    by = {(r.symbol, pd.Timestamp(r.date)): r for r in bars.itertuples()} if not bars.empty else {}
    names = company_of(st)

    def sell(p: dict, day: str, raw: float, reason: str) -> None:
        fill = raw * (1 - cfg.slip)
        gross = p["qty"] * fill
        cost = cfg.costs.sell(gross)
        pnl = gross - cost - p["qty"] * p["entry_price"] - p["buy_cost"] + p.get("adjust_pnl", 0.0)
        led["cash"] += gross - cost
        p.update({"status": "closed", "exit_date": day, "exit_price": round(fill, 4), "exit_reason": reason,
                  "sell_cost": round(cost, 2), "pnl": round(pnl, 2),
                  "pnl_pct": round(pnl / (p["qty"] * p["entry_price"] + p["buy_cost"]) * 100, 3)})
        _event(led, day, "exit", p["symbol"], f"Paper sold {p['qty']} {p['symbol']} at {fill:,.2f} ({REASONS.get(reason, reason)}), "
               f"P&L Rs {pnl:,.0f} ({p['pnl_pct']:+.1f}%)", p["id"])

    for d in days:
        day = str(d.date())
        prev_equity = led["equity"][-1]["equity"]
        entered: set[str] = set()
        for o in _pending(led, "buy"):
            b = by.get((o["symbol"], d))
            if b is None:
                o["waited"] = o.get("waited", 0) + 1
                if o["waited"] >= NO_BAR_GIVE_UP:
                    o["status"], o["reason"] = "rejected", f"{o['symbol']} did not trade for {NO_BAR_GIVE_UP} sessions"
                continue
            if len(_open(led)) >= cfg.risk.max_positions:
                o["status"], o["reason"] = "rejected", "max positions reached at the open"
                continue
            fill = float(b.open) * (1 + cfg.slip)
            qty = share_quantity(target_allocation(prev_equity, cfg.risk), fill, led["cash"], cfg.costs.approx_buy_rate())
            if qty <= 0:
                o["status"], o["reason"] = "rejected", "not enough cash at the open"
                continue
            values: dict[str, float] = {}
            for p in _open(led):
                values[p["sector"]] = values.get(p["sector"], 0.0) + p["qty"] * p.get("last_close", p["entry_price"])
            if not sector_ok(o["sector"], qty * fill, values, prev_equity, cfg.risk):
                o["status"], o["reason"] = "rejected", f"sector cap: {o['sector']} would pass {cfg.risk.max_sector_weight:.0%}"
                continue
            cost = cfg.costs.buy(qty * fill)
            led["cash"] -= qty * fill + cost
            stop, target = exit_levels(fill, cfg.risk)
            pid = _new_id(led, "P")
            led["positions"].append({
                "id": pid, "symbol": o["symbol"], "company": names.get(o["symbol"], ""), "sector": o["sector"],
                "order_id": o["id"], "source": o["source"], "note": o["note"], "qty": int(qty),
                "entry_date": day, "entry_price": round(fill, 4), "buy_cost": round(cost, 2),
                "stop": round(stop, 4), "target": round(target, 4), "days_held": 0, "last_close": float(b.close), "last_close_date": day,
                "status": "open"})
            o.update({"status": "filled", "fill_date": day, "fill_price": round(fill, 4), "qty": int(qty), "position_id": pid})
            entered.add(o["symbol"])
            _event(led, day, "fill", o["symbol"], f"Paper bought {qty} {o['symbol']} at {fill:,.2f}; stop {stop:,.2f}, "
                   f"target {target:,.2f}", o["id"])
        for o in _pending(led, "sell"):
            p = next((p for p in _open(led) if p["id"] == o["position_id"]), None)
            if p is None:
                o["status"], o["reason"] = "cancelled", "position already closed"
                continue
            b = by.get((o["symbol"], d))
            if b is None:
                continue
            p["days_held"] += 1
            sell(p, day, float(b.open), "manual")
            o.update({"status": "filled", "fill_date": day, "fill_price": p["exit_price"], "qty": p["qty"]})
        for p in _open(led):
            b = by.get((p["symbol"], d))
            if b is None:
                continue
            p["days_held"] += 1
            dec = check_exit(float(b.open), float(b.high), float(b.low), float(b.close), p["stop"], p["target"],
                             p["days_held"], cfg.risk, entered_today=p["symbol"] in entered,
                             same_bar_priority=cfg.same_bar_priority, gap_fill_at_open=cfg.gap_fill_at_open)
            p["last_close"], p["last_close_date"] = float(b.close), day
            if dec is not None:
                sell(p, day, dec.price, dec.reason)
            elif p["days_held"] == cfg.risk.time_exit_days - 5:
                _event(led, day, "time_warning", p["symbol"], f"{p['symbol']}: 5 sessions left before the "
                       f"{cfg.risk.time_exit_days}-session time exit", p["id"])
        mv = sum(p["qty"] * p["last_close"] for p in _open(led))
        led["equity"].append({"date": day, "cash": round(led["cash"], 2), "invested": round(mv, 2),
                              "equity": round(led["cash"] + mv, 2), "positions": len(_open(led))})
        led["processed_through"] = day
    save(st, led)
    return {"ledger": led, "processed": len(days), "events": led["events"][n_events:]}


REASONS = {"stop": "stop hit", "stop_gap": "opened below the stop", "target": "target hit",
           "target_gap": "opened above the target", "time": "time exit", "manual": "your sell order"}


# ---- views --------------------------------------------------------------------------------

def stats(closed: list[dict]) -> dict:
    if not closed:
        return {"trades": 0}
    r = pd.Series([c["pnl_pct"] for c in closed], dtype=float)
    wins, losses = r[r > 0], r[r <= 0]
    gross_win = sum(c["pnl"] for c in closed if c["pnl"] > 0)
    gross_loss = -sum(c["pnl"] for c in closed if c["pnl"] <= 0)
    return {"trades": len(closed), "win_rate_pct": float((r > 0).mean() * 100),
            "avg_win_pct": None if wins.empty else float(wins.mean()),
            "avg_loss_pct": None if losses.empty else float(losses.mean()),
            "expectancy_pct": float(r.mean()), "profit_factor": None if gross_loss == 0 else gross_win / gross_loss,
            "realised_pnl": float(sum(c["pnl"] for c in closed)),
            "avg_days_held": float(pd.Series([c["days_held"] for c in closed]).mean()),
            "exit_reasons": pd.Series([c["exit_reason"] for c in closed]).value_counts().to_dict()}


def _benchmark(st: Settings, start: str) -> pd.Series | None:
    from ..screener.sectors import BENCH_ETF, benchmark_series
    b = adjusted_bars(st, symbols=[BENCH_ETF], start=start)
    s, _, _ = benchmark_series(st, b)
    if s is None or s.empty:
        return None
    return s[s.index >= pd.Timestamp(start)]


def view(st: Settings) -> dict:
    led = update(st)["ledger"]
    cfg = DeskConfig.from_settings(st)
    eq = pd.DataFrame(led["equity"])
    eq["date"] = pd.to_datetime(eq["date"])
    bench = _benchmark(st, led["started"])
    if bench is not None and len(bench):
        bs = pd.Series(bench.to_numpy(), index=pd.DatetimeIndex(bench.index).strftime("%Y-%m-%d"))
        b = pd.Series(bs.reindex(eq["date"].dt.strftime("%Y-%m-%d")).to_numpy(), index=eq.index).ffill()
        first = b.dropna()
        eq["benchmark"] = (b / first.iloc[0] * led["capital"]) if len(first) else None
    eq["drawdown_pct"] = (eq["equity"] / eq["equity"].cummax() - 1) * 100
    last = eq.iloc[-1]
    opened = []
    for p in _open(led):
        value = p["qty"] * p["last_close"]
        cost_basis = p["qty"] * p["entry_price"] + p["buy_cost"]
        opened.append({**p, "value": round(value, 2), "unrealised": round(value - cost_basis, 2),
                       "unrealised_pct": round((value / cost_basis - 1) * 100, 2),
                       "to_stop_pct": round((p["stop"] / p["last_close"] - 1) * 100, 2),
                       "to_target_pct": round((p["target"] / p["last_close"] - 1) * 100, 2),
                       "sessions_left": cfg.risk.time_exit_days - p["days_held"],
                       "weight_pct": round(value / last["equity"] * 100, 2) if last["equity"] else None})
    sectors: dict[str, float] = {}
    for p in opened:
        sectors[p["sector"]] = sectors.get(p["sector"], 0.0) + p["value"]
    closed = sorted([p for p in led["positions"] if p["status"] == "closed"], key=lambda p: p["exit_date"], reverse=True)
    return {
        "as_of": led["processed_through"], "started": led["started"], "capital": led["capital"],
        "cash": round(led["cash"], 2), "equity": float(last["equity"]), "invested": float(last["invested"]),
        "total_return_pct": (float(last["equity"]) / led["capital"] - 1) * 100,
        "benchmark_return_pct": None if "benchmark" not in eq or pd.isna(eq["benchmark"].iloc[-1])
        else (float(eq["benchmark"].iloc[-1]) / led["capital"] - 1) * 100,
        "max_drawdown_pct": float(eq["drawdown_pct"].min()),
        "rules": {"max_positions": cfg.risk.max_positions, "stop_pct": cfg.risk.stop_pct, "target_pct": cfg.risk.target_pct,
                  "max_sector_weight": cfg.risk.max_sector_weight, "time_exit_days": cfg.risk.time_exit_days,
                  "slippage_bps": cfg.slip * 10_000},
        "positions": opened,
        "pending": _pending(led),
        "orders": sorted(led["orders"], key=lambda o: (o["placed"], int(o["id"][1:])), reverse=True)[:200],
        "closed": closed,
        "stats": stats(closed),
        "sectors": [{"sector": k, "value": round(v, 2), "weight_pct": round(v / last["equity"] * 100, 2)}
                    for k, v in sorted(sectors.items(), key=lambda kv: -kv[1])],
        "equity_curve": [{**{k: (None if pd.isna(v) else v) for k, v in r.items() if k != "date"},
                          "date": str(r["date"].date())} for r in eq.to_dict(orient="records")],
        "events": led["events"][-50:][::-1],
    }
