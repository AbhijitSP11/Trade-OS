"""Paper trading desk: simulated buys and sells on stored end-of-day data.

Same rules as the backtester, so paper results and backtests can be compared:
  - an order fills at the open of the first session that starts after you placed it (09:00 IST is the
    cut-off), plus slippage, plus costs. A price that arrives late still fills it at that open
  - size: equal weight, or sized to a fixed loss at the stop ([portfolio] position_size_mode = "risk")
    (risk.rules.target_allocation), whole shares, capped by cash
  - gates: max open positions, one position per stock, sector cap (risk.rules.sector_ok), and the
    market mood gate when [regime] gate is on (market.regime, same rule as backtests)
  - exits: stop and target from the fill price, gap fills at the open, time exit after N sessions
    (risk.rules.check_exit), or your own sell order, filled at the next open
Every order is kept, including rejected ones with the reason, so the desk is an audit trail.

Every session is checked in order and once. A day NSE was open with no usable price for a held stock
stops the walk for that stock, and your own sale of it waits too, until the price arrives or you say
it did not trade.

A split or bonus halves the new price first and re-adjusts the stored prices later. Either sign (an
open 10% down or 20% up on the last close, or a past close that changed) puts an open position on
hold until you say what it was. After a split it is restated to match (more shares at a lower price,
same value) before any exit is checked. A fraction of a share is paid into cash.

Prices come from Upstox only: NSE's terms do not allow its data for simulated trading.

The ledger is data/store/paper/desk.json (private, git-ignored). Nothing here can reach a broker.
"""
from __future__ import annotations

import json
import logging
import math
import shutil
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path

import pandas as pd

from ..accounting import desk as accounts
from ..accounting import ledger, reconcile
from ..accounting.book import replay
from ..accounting.ledger import LedgerError
from ..backtest.costs import CostModel
from ..config import Settings
from ..data import actions, entered, sessions
from ..data.actions import shares_ratio
from ..data.bars import company_of, rebase_factor, sector_of
from ..data import bars as stored_bars
from ..data.instruments import renames
from ..data.pipeline import EOD
from ..data.store import Store
from ..risk.rules import RiskConfig, check_exit, exit_levels, sector_ok, share_quantity, target_allocation, loss_at_stop
from ..files import guarded, locked, write_text

log = logging.getLogger(__name__)

STOPPED_AFTER = 20     # sessions without a price before a stock counts as suspended or delisted
NO_BAR_GIVE_UP = 5          # sessions a buy waits for the price of its fill day before it is rejected
MAX_SESSIONS_BEHIND = 1     # today's close can take until tomorrow morning; anything older stops new buys
PRICE_SOURCE = "UPSTOX"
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


def _now(st: Settings) -> datetime:
    return sessions.now_ist()


def adjusted_bars(st: Settings, **kwargs) -> pd.DataFrame:
    return stored_bars.adjusted_bars(st, source=PRICE_SOURCE, **kwargs)


# ---- ledger -------------------------------------------------------------------------------

def _path(st: Settings) -> Path:
    d = Store(st.data_dir).store / "paper"
    d.mkdir(parents=True, exist_ok=True)
    return d / "desk.json"


def _all_dates(st: Settings, after=None) -> list[pd.Timestamp]:
    d = Store(st.data_dir).read_partitioned(EOD, columns=["date", "source"], start=after)
    now = _now(st)
    final = now.date() if now.time() >= sessions.MARKET_CLOSE else now.date() - timedelta(days=1)
    d = d[(d["source"] == PRICE_SOURCE) & (d["date"] <= pd.Timestamp(final))]   # today's candle still moves
    if d.empty:
        return []
    days = sorted(pd.to_datetime(d["date"]).unique())
    return [pd.Timestamp(x) for x in days if after is None or pd.Timestamp(x) > pd.Timestamp(after)]


def _sessions(st: Settings, after, stored: list[pd.Timestamp] | None = None) -> list[pd.Timestamp]:
    """Sessions after `after`, up to the newest stored day: every day with prices, and every day the
    NSE calendar says was open even if no price has arrived for it."""
    stored = _all_dates(st, after=after) if stored is None else stored
    if not stored:
        return []
    cal = sessions.load(st)
    held = cal.between(pd.Timestamp(after) + pd.Timedelta(days=1), stored[-1])
    return sorted(set(stored) | {pd.Timestamp(d) for d in held if cal.covers(d)})


def _usable(b) -> bool:
    """Open, high, low and close are all there, above zero, and in the right order (to 0.1%)."""
    o, h, low, c = (float(b.open), float(b.high), float(b.low), float(b.close))
    return (all(math.isfinite(x) and x > 0 for x in (o, h, low, c))
            and low <= min(o, c) * 1.001 and h >= max(o, c) * 0.999)


def _value_at(p: dict, close: float, day: str) -> None:
    p.update({"last_close": float(close), "last_close_date": day, "read_on": str(sessions.today_ist())})


@guarded('desk')
def load(st: Settings, create: bool = True) -> dict:
    p = _path(st)
    if p.exists():
        return accounts.adopt(json.loads(p.read_text()))
    days = _all_dates(st)
    if not days and not create:
        return {}
    if not days:
        raise DeskError("The paper desk needs prices from Upstox, and none are stored yet. Put UPSTOX_ACCESS_TOKEN and "
                        "PRIMARY_EOD_PROVIDER=UPSTOX in .env, then run: tradeos eod --backfill")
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
        _record(st, led)


def _record(st: Settings, led: dict) -> None:
    """Bring the event list up to date. A failure is shown by `tradeos reconcile`, which tries again;
    it never stops the desk."""
    try:
        accounts.sync(st, led)
    except (LedgerError, OSError, ValueError) as e:
        log.warning("paper desk events not recorded: %s", e)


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


def preview_buy(st: Settings, symbol: str, led: dict | None = None, ignore_stale: bool = False) -> dict:
    """What a buy would look like if placed now: estimated size, stop, target and every gate."""
    led = led or update(st)["ledger"]
    cfg = DeskConfig.from_settings(st)
    symbol = symbol.strip().upper()
    day = led["processed_through"]
    bar = _last_bar(st, symbol, day)
    equity = led["equity"][-1]["equity"]
    checks = []
    held = {p["symbol"] for p in _open(led)} | {o["symbol"] for o in _pending(led, "buy")}
    held |= {renames(st).get(s, s) for s in held}
    slots = len([p for p in _open(led) if not p.get("stopped_since")]) + len(_pending(led, "buy"))
    checks.append({"check": "Traded on the last data day", "ok": bar is not None,
                   "detail": f"{symbol} has a bar on {day}" if bar else f"no bar for {symbol} on {day}"})
    checks.append({"check": "Not already held or ordered", "ok": symbol not in held, "detail": ""})
    checks.append({"check": f"At most {cfg.risk.max_positions} positions", "ok": slots < cfg.risk.max_positions,
                   "detail": f"{slots} open or pending"})
    stale = [p["symbol"] for p in _open(led) if (p.get("waiting_for") or p.get("hold")) and not p.get("stopped_since")]
    checks.append({"check": "Every held stock is priced and checked", "ok": not stale or ignore_stale,
                   "detail": "" if not stale else
                   f"{', '.join(stale)} waiting for a price or on hold" + (" (you chose to buy anyway)" if ignore_stale else "")})
    mood = _mood_check(st)
    if mood:
        checks.append(mood)
    now = _now(st)
    due = sessions.load(st).last_closed(now)
    behind = len(sessions.load(st).between(pd.Timestamp(day) + pd.Timedelta(days=1), due))
    checks.append({"check": "Prices are up to date", "ok": behind <= MAX_SESSIONS_BEHIND,
                   "detail": f"newest prices are from {day}" + (f", {behind} sessions behind. Run: tradeos daily" if behind else "")})
    est = {"symbol": symbol, "date": day, "checks": checks, "ok": False, "fills_on": str(sessions.load(st).next_open(now))}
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


def _placed(st: Settings) -> dict:
    now = _now(st)
    return {"placed_at": now.isoformat(timespec="seconds"), "fills_on": str(sessions.load(st).next_open(now))}


def _fill_day(st: Settings, o: dict, priced: list[pd.Timestamp]) -> pd.Timestamp:
    """The session an order fills at. A day that turned out to be closed moves it to the next one."""
    cal = sessions.load(st)
    if "fills_on" in o:
        day = pd.Timestamp(o["fills_on"]).date()
    elif o.get("placed_at"):     # written before orders kept their fill day; the time was the PC's, taken as India's
        when = pd.Timestamp(o["placed_at"])
        day = cal.next_open((when.tz_localize(sessions.IST) if when.tzinfo is None else when).to_pydatetime())
    else:
        day = cal.next(o["placed"])
    have = {d.date() for d in priced}
    # with no official list for that year, a day without a price for any stock was a holiday
    while not cal.is_session(day) or (not cal.covers(day) and day not in have and any(d > day for d in have)):
        day = cal.next(day)
    o["fills_on"] = str(day)
    return pd.Timestamp(day)


@guarded('desk')
def place_buy(st: Settings, symbol: str, source: str = "manual", note: str = "", ignore_stale: bool = False) -> dict:
    """Queue a paper buy for the next session's open. A failed gate records a rejected order."""
    led = update(st)["ledger"]
    pv = preview_buy(st, symbol, led, ignore_stale)
    failed = [c["check"] for c in pv["checks"] if not c["ok"]]
    order = {"id": _new_id(led, "O"), "side": "buy", "symbol": pv["symbol"], "placed": led["processed_through"],
             **_placed(st), "source": source if source in SOURCES else "manual",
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
             "placed": led["processed_through"], **_placed(st),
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


# ---- prices that changed after the fact ----------------------------------------------------

HOLD_RATIO_TOLERANCE = 0.02   # how far your split ratio may be from the change seen in stored prices
FINAL_CLOSE_TOLERANCE = 0.03  # a close read the same evening may move this much when the exchange's own arrives
JUMP_DOWN, JUMP_UP = 0.90, 1.20  # an open this far from the last close can be a split, a bonus or a demerger
JUMP_RATIO_TOLERANCE = 0.25   # on the ex-date itself the market move is mixed into the ratio


def _stored_close(st: Settings, symbol: str, day: str) -> float | None:
    bar = _last_bar(st, symbol, day)
    return None if bar is None else float(bar["close"])


def _hold_changed_prices(st: Settings, led: dict, recorded: pd.DataFrame) -> pd.Timestamp | None:
    """A stored close that moved may be a split, a bonus or just a correction. Prices alone cannot
    tell, so nothing is rewritten: the position is held, with its automatic exits paused, until you
    say which it was, or until a recorded split or bonus explains it. Returns the newest price day."""
    held = _open(led)
    if not held:
        return None
    day = led["processed_through"]
    since = min(pd.Timestamp(p.get("last_close_date") or p["entry_date"]) for p in held)
    bars = adjusted_bars(st, symbols=sorted({p["symbol"] for p in held}), start=since - pd.Timedelta(days=10))
    newest = None if bars.empty else bars["date"].max()
    for p in held:
        due = newest is not None and _due(p, recorded, newest)[1] is not None
        b = bars[bars["symbol"] == p["symbol"]]
        if b.empty:
            continue
        # ledgers written before last_close_date: last_close came from the latest bar processed
        upto = b[b["date"] <= pd.Timestamp(day)]
        ref = p.get("last_close_date") or (day if upto.empty else str(upto["date"].iloc[-1].date()))
        if ref < p.get("rescaled", ""):
            continue   # already restated for a split that the stored history may or may not show yet
        f = rebase_factor(b, ref, p["last_close"])
        if f == 1.0 and not p.get("hold"):
            continue
        stored = float(p["last_close"]) * f
        if not p.get("hold") and not due and p.get("read_on") == ref and abs(f - 1) <= FINAL_CLOSE_TOLERANCE:
            _value_at(p, stored, ref)
            continue
        if p.get("hold", {}).get("kind") == "jump":
            if f == 1.0:
                now = b[b["date"] == pd.Timestamp(p["hold"]["date"])]
                if not now.empty and not due and _usable(now.iloc[-1]) and not _is_jump(p["hold"]["recorded_close"], now.iloc[-1]["open"]):
                    _event(led, day, "resolved", p["symbol"], f"{p['symbol']}: the price for {p['hold']['date']} was corrected, "
                           "so its stop and target are checked again", f"{p['id']}-{day}-price")
                    del p["hold"]
                continue
            p["hold"] = {"date": p["hold"]["date"], "price_date": ref, "recorded_close": p["last_close"],
                         "stored_close": round(stored, 4), "factor": f}   # the history now shows the exact ratio
        elif p.get("hold"):
            p["hold"]["stored_close"] = round(stored, 4)
        else:
            p["last_close_date"] = ref
            p["hold"] = {"date": day, "price_date": ref, "recorded_close": p["last_close"],
                         "stored_close": round(stored, 4), "factor": f}
            _event(led, day, "hold", p["symbol"],
                   f"{p['symbol']} is on hold: the stored close for {ref} changed from {p['last_close']:,.2f} to "
                   f"{stored:,.2f}. Its stop and target are paused until you say whether this was a split or bonus, "
                   "or a price correction", f"{p['id']}-{day}")
        p["hold"]["unadjusted_pct"] = round((stored / p["entry_price"] - 1) * 100, 2)
    return newest


def _last_checked(p: dict) -> tuple[str, float] | None:
    """The last day that traded and had its stop checked, with its close. last_close can already be
    a newer price than that, while an older day is still missing."""
    if p.get("last_bar"):
        return p.get("last_bar_date", p["checked_through"]), p["last_bar"][3]
    if p.get("last_close_date", "9999") <= p["checked_through"]:
        return p["last_close_date"], p["last_close"]
    return None


def _is_jump(close: float, open_: float) -> bool:
    """An open too far from the last close to be taken as a plain move."""
    r = float(open_) / close
    return r <= JUMP_DOWN + 1e-9 or r >= JUMP_UP - 1e-9


def _hold_jump(led: dict, p: dict, day: str, open_: float, ref: str, close: float) -> None:
    ratio = float(open_) / close
    p["hold"] = {"date": day, "price_date": ref, "recorded_close": round(close, 4),
                 "stored_close": round(float(open_), 4), "factor": ratio, "kind": "jump",
                 "unadjusted_pct": round((float(open_) / p["entry_price"] - 1) * 100, 2)}
    _event(led, day, "hold", p["symbol"],
           f"{p['symbol']} is on hold: it opened at {float(open_):,.2f} on {day}, {(ratio - 1) * 100:+.0f}% from the last "
           f"close of {close:,.2f}. That can be a split, a bonus or a demerger, or a real move. Its stop and target wait "
           "until you say which", f"{p['id']}-{day}")


@guarded('desk')
def resolve(st: Settings, position_id: str, action: str, shares_per_share: float | None = None,
            ex_date: str | None = None) -> dict:
    """Clear a hold. action "split": a split or bonus, with how many shares one old share became
    (2 for a 1:1 bonus, 5 for a 1:5 split) and its ex-date. action "correction": the old stored
    price was wrong and the position keeps its quantity, stop and target. action "real": the stock
    really opened that far away, so its exits are checked against that price."""
    led = update(st)["ledger"]
    p = _find_open(led, position_id)
    hold = p.get("hold")
    if not hold:
        raise DeskError(f"{p['symbol']} is not on hold")
    ref, jumped = hold["price_date"], hold.get("kind") == "jump"
    if action == ("correction" if jumped else "real"):
        raise DeskError("A jump to a new price is either a split or bonus, or real. If the new price is wrong, fetch it again."
                        if jumped else "A past price changed, so this is either a split or bonus, or a price correction")
    stored = _stored_close(st, p["symbol"], ref)
    if stored is None and not jumped:
        raise DeskError(f"No stored price for {p['symbol']} on {ref}. Fetch prices again first.")
    day = led["processed_through"]
    if action == "real":
        p.setdefault("real_moves", []).append(hold["date"])
        stored = p["last_close"]
        text = f"{p['symbol']}: you confirmed the move of {(hold['factor'] - 1) * 100:+.0f}% on {hold['date']} was real"
    elif action == "correction":
        text = f"{p['symbol']}: you confirmed a price correction. Quantity, stop and target are unchanged"
    elif action == "split":
        if not shares_per_share or shares_per_share <= 0 or not ex_date:
            raise DeskError("A split or bonus needs the shares you got for each old share, and the ex-date")
        try:
            ex = str(pd.Timestamp(ex_date).date())
        except ValueError as e:
            raise DeskError(f"Ex-date {ex_date!r} is not a date") from e
        if ex <= p["entry_date"]:
            raise DeskError(f"The ex-date must be after you bought ({p['entry_date']})")
        if jumped and not ref < ex <= hold["date"]:
            raise DeskError(f"The price changed between {ref} and {hold['date']}, so the ex-date must be after {ref} and "
                            f"not later than {hold['date']}")
        f = 1.0 / float(shares_per_share)
        if abs(hold["factor"] / f - 1) > (JUMP_RATIO_TOLERANCE if jumped else HOLD_RATIO_TOLERANCE):
            raise DeskError(f"That ratio moves prices x{f:.4g}, but the price moved x{hold['factor']:.4g}. "
                            "Check the ratio.")
        if jumped:   # the stored history is still on the old scale
            stored = hold["recorded_close"] * f
            p["last_close_date"], p["rescaled"] = ref, ex
        text = _restate(led, p, float(shares_per_share), ex, stored, "you confirmed a split or bonus")
    else:
        raise DeskError("action must be split, correction or real")
    p["last_close"] = stored
    del p["hold"]
    _event(led, day, "resolved", p["symbol"], text, f"{p['id']}-{day}")
    save(st, led)
    update(st)   # the sessions missed while on hold are checked now
    return _find_any(load(st), p["id"])


def _restate(led: dict, p: dict, ratio: float, ex: str, stored: float, who: str) -> str:
    """Put a position on the new number of shares. What it cost stays what it was."""
    f = 1.0 / ratio
    old_qty, exact = p["qty"], p["qty"] / f
    whole = int(exact + 1e-6)
    fraction = max(exact - whole, 0.0) if whole else 0.0
    p["qty"] = whole or exact
    p["entry_price"] = round(p["entry_price"] * f, 8)   # 4 places lost up to ten paise on 2,000 shares
    for k in ("stop", "target"):
        p[k] = round(p[k] * f, 4)
    paid = round(fraction * stored, 2)
    if fraction:
        led["cash"] += paid
        p["adjust_pnl"] = p.get("adjust_pnl", 0.0) + paid - fraction * p["entry_price"]
    p.setdefault("actions", []).append({"ex_date": ex, "shares_per_share": ratio,
                                        "confirmed_on": led["processed_through"], "cash": paid})
    p.pop("last_bar", None)   # it is on the old scale
    return (f"{p['symbol']}: {who} (ex-date {ex}). Restated from {old_qty} to "
            f"{p['qty']:g} shares; stop {p['stop']:,.2f}, target {p['target']:,.2f}")


def _ready(st: Settings, p: dict, ex: str) -> bool:
    """Every session before that day has been checked for this position."""
    return not [d for d in _sessions(st, after=p["checked_through"]) if str(d.date()) < ex]


def _apply_entered(st: Settings, led: dict, rows: list[dict]) -> dict[str, str]:
    """Carry out the rights, mergers and demergers you entered, each on its own day. Returns the positions
    that first need their earlier days checked, with the day they must wait at."""
    limit: dict[str, str] = {}
    now = led["processed_through"]
    newest = _all_dates(st, after=now)
    upto = max([now] + [str(d.date()) for d in newest[-1:]])
    for r in rows:
        ex = r["ex_date"]
        for p in list(_open(led)):
            if r["kind"] not in ("rights", "merger", "demerger", "real") or p["symbol"] != r["symbol"] or ex <= p.get("since", p["entry_date"]):
                continue
            if ex > upto or p["id"] in limit or r["id"] in p.get("entered", []):
                continue
            if not _ready(st, p, ex):
                limit[p["id"]] = ex
                continue
            p.setdefault("entered", []).append(r["id"])
            p.setdefault("real_moves", []).append(ex)
            h = p.pop("hold", None)
            if h and h.get("kind") != "jump":      # the history was restated for it: go on from the price it had before
                p["last_close"], p["last_close_date"] = h["recorded_close"], h["price_date"]
            if p["checked_through"] >= ex:
                _event(led, now, "review", p["symbol"], f"{p['symbol']}: what you entered for {ex} came after that day was checked. Its stop "
                       "was checked at unadjusted prices since then, so please look at those days yourself", f"{p['id']}-{r['id']}-late")
            text = {"rights": _rights, "merger": _merger, "demerger": _demerger, "real": lambda *a: "the fall was real"}[r["kind"]](led, p, r)
            p["rescaled"] = max(ex, p.get("rescaled", ""))
            _event(led, now, "resolved", p["symbol"], f"{r['symbol']}: {text} ({ex}, from {r['source']})", f"{p['id']}-{r['id']}")
    return limit


def _rights(led: dict, p: dict, r: dict) -> str:
    n, late = int(p["qty"] * r["ratio"] + 1e-6), p["checked_through"] >= r["ex_date"]
    close = p["last_close"]
    f = 1.0 if late else min((close + r["ratio"] * r["amount"]) / (1 + r["ratio"]) / close, 1.0)   # the price after the offer, by the usual sum
    paid = round(n * r["amount"], 2)
    if n < 1 or paid > led["cash"]:
        n, paid = 0, 0.0
    else:
        led["cash"] -= paid
        p["entry_price"] = (p["qty"] * p["entry_price"] + paid) / (p["qty"] + n)
        p["qty"] += n
        p.setdefault("actions", []).append({"kind": "rights", "ex_date": r["ex_date"], "shares": n, "cash": paid, "entry": r["id"]})
    for k in ("stop", "target", "last_close"):
        p[k] = round(p[k] * f, 4)
    p.pop("last_bar", None)
    return f"{n} new shares taken at {r['amount']:,.2f}" if n else "no new shares taken, because the paper cash or your holding is too small"


def _merger(led: dict, p: dict, r: dict) -> str:
    old, ratio, each = p["qty"], r["ratio"], r["amount"]
    exact = old * ratio
    whole = int(exact + 1e-6)
    close = max((p["last_close"] - each) / ratio, 0.01)
    paid = round(old * each + (exact - whole) * close, 2) if exact - whole > 1e-6 or each else 0.0
    led["cash"] += paid
    for k in ("stop", "target"):
        p[k] = round(max((p[k] - each) / ratio, 0.01), 4)
    entry = p["entry_price"] / ratio
    lost = max(exact - whole, 0.0)
    if whole:
        p["adjust_pnl"] = p.get("adjust_pnl", 0.0) + paid - lost * (entry + p["buy_cost"] / exact)
        p["buy_cost"] -= p["buy_cost"] * lost / exact
    p.setdefault("bought_symbol", p["symbol"])
    p.setdefault("actions", []).append({"kind": "merger", "ex_date": r["ex_date"], "ratio": ratio, "new_symbol": r["new_symbol"], "cash": paid, "entry": r["id"]})
    p.update({"symbol": r["new_symbol"], "entry_price": entry, "last_close": round(close, 4), "qty": whole})
    p.pop("last_bar", None)
    p.pop("renamed_to", None)
    for o in _pending(led, "sell"):
        if o["position_id"] == p["id"]:
            o["symbol"] = r["new_symbol"]
    if not whole:      # too few shares for even one new one: all of it was paid in money
        pnl = paid - exact * entry - p["buy_cost"] + p.get("adjust_pnl", 0.0)
        p.update({"status": "closed", "exit_date": r["ex_date"], "exit_price": round(close, 4), "exit_reason": "merger", "sell_cost": 0.0,
                  "sell_value": paid, "pnl": round(pnl, 2), "pnl_pct": round(pnl / (exact * entry + p["buy_cost"]) * 100, 3)})
    return f"{old:g} shares became {whole} of {r['new_symbol']}" + (f" and Rs {paid:,.2f}" if paid else "")


def _demerger(led: dict, p: dict, r: dict) -> str:
    part, exact = r["cost_pct"] / 100, p["qty"] * r["ratio"]
    whole, late = int(exact + 1e-6), p["checked_through"] >= r["ex_date"]
    lost = max(exact - whole, 0.0)
    basis, fee = p["qty"] * p["entry_price"] * part, p["buy_cost"] * part
    close = p["last_close"] * (1.0 if not late else 1 / (1 - part)) * part / r["ratio"]     # until it trades: its part of the old price
    paid = round(lost * close, 2) if lost > 1e-6 else 0.0
    led["cash"] += paid
    pid = _new_id(led, "P")
    if whole:
        child = {k: p[k] for k in ("company", "sector", "order_id", "source", "note", "entry_date", "days_held")}
        entry = basis / exact
        child.update({"id": pid, "child_of": p["id"], "since": r["ex_date"], "symbol": r["new_symbol"], "bought_symbol": r["new_symbol"],
                      "qty": whole, "entry_price": entry, "buy_cost": fee * whole / exact, "buy_cost_paid": 0.0, "bought_qty": whole, "buy_value": 0.0,
                      "stop": round(p["stop"] * part / r["ratio"], 4), "target": round(p["target"] * part / r["ratio"], 4),
                      "adjust_pnl": paid - lost * (entry + fee / exact), "last_close": round(close, 4), "last_close_date": p["last_close_date"],
                      "checked_through": str((pd.Timestamp(r["ex_date"]) - pd.Timedelta(days=1)).date()), "status": "open",
                      "company": r["new_symbol"], "rescaled": r["ex_date"], "note": f"from the demerger of {p['symbol']}"})
        led["positions"].append(child)
        p["entry_price"] *= 1 - part
        p["buy_cost"] -= fee
        for k in ("stop", "target") if late else ("stop", "target", "last_close"):
            p[k] = round(p[k] * (1 - part), 4)
        p.pop("last_bar", None)
        p.setdefault("actions", []).append({"kind": "demerger", "ex_date": r["ex_date"], "ratio": r["ratio"], "new_symbol": r["new_symbol"],
                                            "part": part, "child": pid, "cash": paid, "entry": r["id"]})
    else:
        led["cash"] -= paid
        return f"your holding is too small for one share of {r['new_symbol']}; nothing was changed"
    return f"{whole} shares of {r['new_symbol']} received, with {r['cost_pct']:g}% of the cost"


def _due(p: dict, recorded: pd.DataFrame, upto) -> tuple[float, str | None]:
    """Recorded splits and bonuses of this position, up to a day, that it has not had yet."""
    had = p.get("actions", [])
    had = [a for a in had if a.get("kind", "split") == "split"]
    after = max([p.get("since", p["entry_date"])] + [a["ex_date"] for a in had] + p.get("real_moves", []))
    ratio, ex = shares_ratio(recorded, p["symbol"], after, upto)
    if ex and had and abs(had[-1]["shares_per_share"] / ratio - 1) < 0.01 and (pd.Timestamp(ex) - pd.Timestamp(had[-1]["ex_date"])).days <= 7:
        return 1.0, None   # the one you confirmed yourself, listed a few days off
    return ratio, ex


def _apply_recorded(led: dict, recorded: pd.DataFrame, upto) -> None:
    """Clear a hold without asking when NSE or Upstox lists a split or bonus and the prices moved by
    exactly that. The list alone or the prices alone are not enough."""
    for p in _open(led):
        h = p.get("hold")
        ratio, ex = _due(p, recorded, upto)
        if not h or ex is None or h.get("kind") == "jump" or abs(h["factor"] * ratio - 1) > HOLD_RATIO_TOLERANCE:
            continue
        day = led["processed_through"]
        text = _restate(led, p, ratio, ex, h["stored_close"], "a recorded split or bonus matches the prices")
        p["last_close"], p["last_close_date"], p["rescaled"] = h["stored_close"], h["price_date"], ex
        del p["hold"]
        _event(led, day, "resolved", p["symbol"], text, f"{p['id']}-{ex}")


@guarded('desk')
def confirm_no_trade(st: Settings, position_id: str) -> dict:
    """You checked: the stock did not trade on the sessions that have no price (suspended, say)."""
    led = update(st)["ledger"]
    p = _find_open(led, position_id)
    first = p.get("waiting_for")
    if not first:
        raise DeskError(f"{p['symbol']} is not waiting for a price")
    have = {b.date for b in adjusted_bars(st, symbols=[p["symbol"]], start=first).itertuples() if _usable(b)}
    missing = []
    for d in _sessions(st, after=p["checked_through"]):
        if d in have:
            break
        missing.append(str(d.date()))
    p.setdefault("no_trade", []).extend(missing)
    span = missing[0] if len(missing) == 1 else f"{missing[0]} to {missing[-1]}"
    _event(led, led["processed_through"], "no_trade", p["symbol"],
           f"{p['symbol']}: you confirmed it did not trade on {span}", f"{p['id']}-{missing[-1]}")
    save(st, led)
    update(st)
    return _find_any(load(st), p["id"])


def _find_open(led: dict, position_id: str) -> dict:
    p = next((p for p in _open(led) if p["id"] == position_id or p["symbol"] == position_id.upper()), None)
    if p is None:
        raise DeskError(f"No open paper position {position_id!r}")
    return p


def _find_any(led: dict, position_id: str) -> dict:
    return next(p for p in led["positions"] if p["id"] == position_id)


def _start_tracking_checks(st: Settings, led: dict) -> None:
    """Ledgers written before each position kept its own checked-through date."""
    for p in _open(led):
        if p.get("checked_through"):
            continue
        day = p["checked_through"] = led["processed_through"]
        have = set(adjusted_bars(st, symbols=[p["symbol"]], start=p["entry_date"], end=day)["date"])
        gaps = [str(d.date()) for d in _sessions(st, after=p["entry_date"])
                if str(d.date()) <= day and d not in have]
        if gaps:
            _event(led, day, "review", p["symbol"],
                   f"{p['symbol']}: no price is stored for {', '.join(gaps[:5])}{' and more' if len(gaps) > 5 else ''}, "
                   "so the stop was never checked on those days. Please check them yourself", p["id"])


# ---- the daily step -----------------------------------------------------------------------

@guarded('desk')
def update(st: Settings) -> dict:
    """Fill orders, check exits and mark to market.

    Each position keeps its own checked-through date and walks every later session in order. A
    session with no usable price for the stock stops the walk there until the price arrives, so a stop
    is never skipped. The last session is checked again if its price has changed since. Orders and the
    equity curve move forward with the newest session."""
    led = load(st)
    before = json.dumps(led, default=str)
    n_events = len(led["events"])
    _start_tracking_checks(st, led)
    listed = actions.recorded(st, sorted({p["symbol"] for p in led["positions"]}))
    limit = _apply_entered(st, led, entered.load(st, "paper"))
    newest = _hold_changed_prices(st, led, listed)
    if newest is not None:
        _apply_recorded(led, listed, newest)
    done = led["processed_through"]
    was_waiting = {p["id"]: p.get("waiting_for") for p in _open(led)}
    for p in _open(led):
        p.pop("waiting_for", None)
        p.pop("waiting_note", None)
    floor = min([done] + [p["checked_through"] for p in _open(led) if not p.get("hold")]
                + [str((pd.Timestamp(o.get("fills_on") or o["placed"]) - pd.Timedelta(days=1)).date()) for o in _pending(led)])
    priced = _all_dates(st, after=floor)
    fill_day = {o["id"]: _fill_day(st, o, priced) for o in _pending(led)}
    days = _sessions(st, floor, priced)
    cfg = DeskConfig.from_settings(st)
    syms = sorted({p["symbol"] for p in _open(led)} | {o["symbol"] for o in _pending(led)})
    last = priced[-1] if priced else pd.Timestamp(floor)
    bars = adjusted_bars(st, symbols=syms, start=floor, end=last) if syms else pd.DataFrame()
    by = {(r.symbol, pd.Timestamp(r.date)): r for r in bars.itertuples() if _usable(r)} if not bars.empty else {}
    cal = sessions.load(st)
    shut = {d for d in days if cal.covers(d) and not cal.is_session(d)}   # stray rows on a day NSE was closed
    days = [d for d in days if d not in shut or any((s, d) in by for s in syms)]
    names = company_of(st)
    late: list[str] = []
    processed = 0

    def sell(p: dict, day: str, raw: float, reason: str) -> None:
        fill = raw * (1 - cfg.slip)
        gross = p["qty"] * fill
        cost = cfg.costs.sell(gross)
        pnl = gross - cost - p["qty"] * p["entry_price"] - p["buy_cost"] + p.get("adjust_pnl", 0.0)
        led["cash"] += gross - cost
        p.pop("stopped_since", None)
        p.update({"status": "closed", "exit_date": day, "exit_price": round(fill, 4), "exit_reason": reason,
                  "sell_cost": round(cost, 2), "sell_value": round(gross, 2), "pnl": round(pnl, 2),
                  "pnl_pct": round(pnl / (p["qty"] * p["entry_price"] + p["buy_cost"]) * 100, 3)})
        note = ""
        if day <= done:
            p["recorded_late"] = True
            late.append(p["symbol"])
            note = ". Recorded late, because the price arrived after that day was processed"
        _event(led, day, "exit", p["symbol"], f"Paper sold {p['qty']} {p['symbol']} at {fill:,.2f} ({REASONS.get(reason, reason)}), "
               f"P&L Rs {pnl:,.0f} ({p['pnl_pct']:+.1f}%){note}", p["id"])

    def check(p: dict, day: str, b) -> None:
        """One session's stop, target and time check. The bar is kept, to notice if it changes."""
        dec = check_exit(float(b.open), float(b.high), float(b.low), float(b.close), p["stop"], p["target"],
                         p["days_held"], cfg.risk, entered_today=day == p["entry_date"],
                         same_bar_priority=cfg.same_bar_priority, gap_fill_at_open=cfg.gap_fill_at_open)
        p["checked_through"] = p["last_bar_date"] = day
        p["last_bar"] = [float(b.open), float(b.high), float(b.low), float(b.close)]
        if dec is not None:
            sell(p, day, dec.price, dec.reason)

    for p in _open(led):
        day = p["checked_through"]
        b = by.get((p["symbol"], pd.Timestamp(day)))
        if p.get("hold") or b is None or not p.get("last_bar") or day in p.get("no_trade", []):
            continue
        if any(abs(new / old - 1) > 1e-6 for new, old in zip((b.open, b.high, b.low, b.close), p["last_bar"])):
            if p["last_close_date"] == day:
                _value_at(p, b.close, day)
            check(p, day, b)

    for d in days:
        day = str(d.date())
        new = day > done
        prev_equity = next((r["equity"] for r in reversed(led["equity"]) if r["date"] < day), led["capital"])
        for p in _open(led):
            b = by.get((p["symbol"], d))
            if b is None or day <= p["checked_through"] or p.get("hold") or p.get("waiting_for") or day in p.get("real_moves", []):
                continue
            if day >= limit.get(p["id"], "9") or (p.get("child_of") and not p.get("last_bar")):   # nothing to compare a first price with
                continue
            seen = _last_checked(p)
            ratio, ex = _due(p, listed, d)
            if seen and (_is_jump(seen[1], b.open) or (ex is not None and ex > seen[0] and abs(ratio - 1) > stored_bars.REBASE_TOLERANCE)):
                _hold_jump(led, p, day, b.open, *seen)
        for o in _pending(led, "buy"):
            b = by.get((o["symbol"], d))
            if b is None or d != fill_day[o["id"]]:
                continue
            # when the price came late, only the slots and the cash that were free on that day count
            taken = [p for p in led["positions"] if (p["status"] == "open" and not p.get("stopped_since")) or (not new and p["exit_date"] >= day)]
            free = min([led["cash"]] + [r["cash"] for r in led["equity"] if not new and r["date"] >= day])
            if len(taken) >= cfg.risk.max_positions:
                o["status"], o["reason"] = "rejected", "max positions reached at the open"
                continue
            fill = float(b.open) * (1 + cfg.slip)
            qty = share_quantity(target_allocation(prev_equity, cfg.risk), fill, free, cfg.costs.approx_buy_rate())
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
                "entry_date": day, "entry_price": round(fill, 8), "buy_cost": round(cost, 2),
                "bought_qty": int(qty), "buy_cost_paid": round(cost, 2), "buy_value": round(qty * fill, 2),   # never restated
                "stop": round(stop, 4), "target": round(target, 4), "days_held": 0, "last_close": float(b.close),
                "last_close_date": day, "checked_through": str((d - pd.Timedelta(days=1)).date()), "status": "open"})
            if not new:
                led["positions"][-1]["recorded_late"] = True
                late.append(o["symbol"])
            o.pop("waiting_for", None)
            o.update({"status": "filled", "fill_date": day, "fill_price": round(fill, 4), "qty": int(qty), "position_id": pid})
            _event(led, day, "fill", o["symbol"], f"Paper bought {qty} {o['symbol']} at {fill:,.2f}; stop {stop:,.2f}, "
                   f"target {target:,.2f}", o["id"])
        # your own sell orders fill at the first price after you placed them, once every earlier day is checked
        for o in _pending(led, "sell"):
            p = next((p for p in _open(led) if p["id"] == o["position_id"]), None)
            if p is None:
                o["status"], o["reason"] = "cancelled", "position already closed"
                continue
            if day >= limit.get(p["id"], "9"):
                continue
            if p.get("hold") or p.get("waiting_for"):   # a stop may already have closed it on an unchecked day
                o["reason"] = ("waits until you say why its price changed" if p.get("hold")
                               else f"waits for the price of {p['waiting_for']}")
                continue
            b = by.get((o["symbol"], d))
            if b is None or d < fill_day[o["id"]]:
                continue
            p["days_held"] += 1
            sell(p, day, float(b.open), "manual")
            o.update({"status": "filled", "reason": "", "fill_date": day, "fill_price": p["exit_price"], "qty": p["qty"]})
        for p in _open(led):
            if p.get("hold") or p.get("waiting_for") or day <= p["checked_through"] or day >= limit.get(p["id"], "9"):
                continue
            b = by.get((p["symbol"], d))
            if b is None:
                if day in p.get("no_trade", []) or d in shut:
                    p["checked_through"] = day
                else:
                    p["waiting_for"] = day
                continue
            p["days_held"] += 1
            _value_at(p, b.close, day)
            check(p, day, b)
            if p["status"] == "open" and p["days_held"] == cfg.risk.time_exit_days - 5:
                _event(led, day, "time_warning", p["symbol"], f"{p['symbol']}: 5 sessions left before the "
                       f"{cfg.risk.time_exit_days}-session time exit", p["id"])
        if new:
            if d in priced:
                led["equity"].append({"date": day, **_totals(led)})
            led["processed_through"] = day
            processed += 1

    if any(_ready(st, p, limit[p["id"]]) for p in _open(led) if p["id"] in limit):
        save(st, led)      # every day before it is checked now: apply what you entered, then go on from that day
        again = update(st)
        return {**again, "processed": processed + again["processed"], "events": again["ledger"]["events"][n_events:]}

    for o in _pending(led, "buy"):
        gone = [d for d in days if d >= fill_day[o["id"]] and d not in shut]
        if len(gone) >= NO_BAR_GIVE_UP:
            o["status"], o["reason"] = "rejected", (f"no price for {o['fills_on']} arrived in {NO_BAR_GIVE_UP} sessions, "
                                                    "so there is no fair price to fill at")
        elif gone:
            o["waiting_for"] = o["fills_on"]

    for p in _open(led):
        missing = p.get("waiting_for")
        if not missing:
            continue
        later = [by[k] for k in sorted(by) if k[0] == p["symbol"] and k[1] > pd.Timestamp(missing)]
        if later:   # value it at the newest price, even though the stop is not checked yet
            close = (_last_checked(p) or ("", p["last_close"]))[1]
            for b in later:
                if _is_jump(close, b.open):   # maybe a split: the same quantity at the new price would be a false loss
                    break
                close = b.close
                _value_at(p, close, str(b.date.date()))
            below = next((b for b in later if b.low <= p["stop"]), None)
            if below is not None:
                p["waiting_note"] = f"The price on {below.date.date()} was at or below your stop"
        if was_waiting.get(p["id"]) != missing:
            _event(led, led["processed_through"], "waiting", p["symbol"],
                   f"{p['symbol']}: no usable price for {missing}. Its stop is not checked past that day until the price "
                   f"arrives. {p.get('waiting_note', 'Fetch prices again')}", f"{p['id']}-{missing}")
    _stopped_trading(st, led)
    row, now = led["equity"][-1], _totals(led)
    if not processed and abs(now["equity"] - row["equity"]) > 0.005:   # late prices or exits belong to the last row
        row.update(now)
        if late:
            _event(led, row["date"], "correction", "", f"Equity for {row['date']} restated after a late price for "
                   f"{', '.join(late)}", row["date"])
    _not_applied(led, listed)
    if json.dumps(led, default=str) != before:
        save(st, led)
    else:
        _record(st, led)   # a dividend may have been listed since
    return {"ledger": led, "processed": processed, "events": led["events"][n_events:]}


def _stopped_trading(st: Settings, led: dict) -> None:
    """A stock without a price for 20 sessions no longer takes up a slot. It stays in the book at its last
    price, marked, until you say what you got for it: only settle() closes it. Also notes new names."""
    now = renames(st)
    for p in _open(led):
        new = now.get(p["symbol"])
        if new and p.get("renamed_to") != new:
            p["renamed_to"] = new
            _event(led, led["processed_through"], "renamed", p["symbol"], f"{p['symbol']} trades as {new} now. It is the same share", f"{p['id']}-{new}")
        since = p.get("last_close_date") or p["entry_date"]
        gone = [d for d in _sessions(st, after=since) if str(d.date()) <= led["processed_through"]]
        if len(gone) < STOPPED_AFTER:
            p.pop("stopped_since", None)
        elif p.get("stopped_since") != since:
            p["stopped_since"] = since
            _event(led, led["processed_through"], "stopped", p["symbol"],
                   f"{p['symbol']} has had no price since {since}. It may be suspended or delisted. It is still counted at its last "
                   "price, which may be far too high, and no longer takes up a slot. When you know what was paid for it, enter that",
                   f"{p['id']}-{since}")


@guarded('desk')
def dividend_paid(st: Settings, event: str, amount: float, day: str) -> dict:
    """A dividend that was due has been paid: `amount` as received, after any tax taken off."""
    led = update(st)["ledger"]
    due = next((d for d in dividends_due(st, led) if d["event"] == event), None)
    if due is None:
        raise DeskError(f"No dividend {event!r} is due")
    try:
        d = str(pd.Timestamp(day).date())
    except ValueError as e:
        raise DeskError(f"{day!r} is not a date") from e
    if not due["ex_date"] <= d <= str(_now(st).date()):
        raise DeskError(f"It is paid after its ex-date ({due['ex_date']}) and not in the future")
    if not (math.isfinite(amount) and 0 < amount <= due["amount"] * 1.001 + 0.01):
        raise DeskError(f"Rs {due['amount']:,.2f} is due. Enter what was paid, after tax")
    led.setdefault("dividends_paid", []).append({"event": event, "symbol": due["symbol"], "amount": round(amount, 2), "day": d})
    led["cash"] += round(amount, 2)
    _event(led, led["processed_through"], "dividend", due["symbol"], f"{due['symbol']} dividend of Rs {amount:,.2f} received", event)
    save(st, led)
    update(st)
    return {**due, "paid": round(amount, 2)}


def dividends_due(st: Settings, led: dict) -> list[dict]:
    """Dividends counted on their ex-date and not yet marked as paid."""
    ev = ledger.read(st, accounts.book_name(led))
    paid = {e.refers_to for e in ev if e.type in ("dividend_paid", "reversal")}
    out = []
    for e in ev:
        if e.type == "dividend" and e.id not in paid:
            before = [x for x in ev if x.day < e.day or (x.day == e.day and x.id == e.id)]
            known = {x.id for x in before}
            amount = float(replay([x for x in before if x.type not in ("dividend_paid", "reversal") or x.refers_to in known]).receivable
                           - replay([x for x in before if x.id != e.id and (x.type not in ("dividend_paid", "reversal") or x.refers_to in known)]).receivable)
            if amount:
                out.append({"event": e.id, "symbol": e.symbol, "ex_date": e.day, "per_share": float(e.per_share), "amount": round(amount, 2), "source": e.source})
    return out


@guarded('desk')
def settle(st: Settings, position_id: str, price: float, day: str, why: str) -> dict:
    """Close a stock that stopped trading with what was really paid a share: a buyback at delisting, or 0
    to write it off. Only for a stock with no price for 20 sessions, and never automatic."""
    led = update(st)["ledger"]
    p = _find_open(led, position_id)
    if not p.get("stopped_since"):
        raise DeskError(f"{p['symbol']} still has prices. Sell it at the next open instead")
    if p.get("hold"):
        raise DeskError(f"{p['symbol']} is on hold. Say first why its price changed")
    try:
        d = str(pd.Timestamp(day).date())
    except ValueError as e:
        raise DeskError(f"{day!r} is not a date") from e
    if not p["stopped_since"] < d <= led["processed_through"]:
        raise DeskError(f"The date must be after its last price ({p['stopped_since']}) and not after {led['processed_through']}")
    if not (math.isfinite(price) and price >= 0) or not why.strip():
        raise DeskError("Give the price paid a share, 0 to write it off, and where you know it from")
    gross = p["qty"] * price
    basis = p["qty"] * p["entry_price"] + p["buy_cost"]
    pnl = gross - basis + p.get("adjust_pnl", 0.0)
    led["cash"] += gross
    p.update({"status": "closed", "exit_date": d, "exit_price": price, "exit_reason": "settlement", "settled_note": why.strip()[:300],
              "sell_cost": 0.0, "sell_value": round(gross, 2), "pnl": round(pnl, 2), "pnl_pct": round(pnl / basis * 100, 3)})
    for k in ("waiting_for", "waiting_note"):
        p.pop(k, None)
    _event(led, led["processed_through"], "exit", p["symbol"], f"{p['symbol']} closed at {price:,.2f} a share ({why.strip()[:200]}), P&L Rs {pnl:,.0f}", p["id"])
    save(st, led)
    update(st)
    return _find_any(load(st), p["id"])


def _not_applied(led: dict, recorded: pd.DataFrame) -> None:
    """A listed split or bonus on a day this position was held and already checked, but its prices never
    showed it: the list may be wrong, or an exit was checked at a price on the wrong scale. Said once."""
    if recorded.empty:
        return
    for p in led["positions"]:
        upto = p.get("exit_date") or p["checked_through"]
        ratio, ex = _due(p, recorded, upto)
        if p.get("hold") or ex is None or ex in p.get("asked_about", []):
            continue
        p.setdefault("asked_about", []).append(ex)
        _event(led, led["processed_through"], "review", p["symbol"],
               f"{p['symbol']}: a split or bonus of {ratio:g} for 1 is listed for {ex}, but the prices this position was "
               "checked with do not show it. Quantity, stop and any sale since then may be wrong. Please check them", f"{p['id']}-{ex}")


def _totals(led: dict) -> dict:
    mv = sum(p["qty"] * p["last_close"] for p in _open(led))
    return {"cash": round(led["cash"], 2), "invested": round(mv, 2), "equity": round(led["cash"] + mv, 2),
            "positions": len(_open(led))}


REASONS = {"stop": "stop hit", "stop_gap": "opened below the stop", "target": "target hit",
           "target_gap": "opened above the target", "time": "time exit", "manual": "your sell order",
           "settlement": "settled or written off", "merger": "paid out in a merger"}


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
    check = reconcile.desk(st, led)
    # the event list is used only while it agrees with the desk; otherwise the page shows the desk's own sums and says so
    book = replay(ledger.read(st, accounts.book_name(led))) if accounts.use_events(st) and check["clean"] else None
    eq = pd.DataFrame(led["equity"])
    if book is not None and book.dividends:
        ev = ledger.read(st, accounts.book_name(led))
        steps = {d: float(replay(ev, as_of=d).receivable) for d in sorted({e.day for e in ev if e.type in ("dividend", "dividend_paid", "reversal")})}
        eq["due"] = [next((v for d, v in reversed(steps.items()) if d <= day), 0.0) for day in eq["date"]]
        eq["equity"] = eq["equity"] + eq.pop("due")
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
        if p.get("stopped_since"):   # what it would do to you if the last price is not what you get
            p["if_half"], p["if_nothing"] = round(-value / 2, 2), round(-value, 2)
        cost_basis = p["qty"] * p["entry_price"] + p["buy_cost"]
        if book is not None:
            cost_basis = float(book.lots[p["id"]].cost)
            p["dividends"] = round(float(book.lots[p["id"]].dividends), 2)
        opened.append({**p, "value": round(value, 2), "unrealised": round(value - cost_basis, 2),
                       "unrealised_pct": round((value / cost_basis - 1) * 100, 2),
                       "to_stop_pct": round((p["stop"] / p["last_close"] - 1) * 100, 2),
                       "to_target_pct": round((p["target"] / p["last_close"] - 1) * 100, 2),
                       "sessions_left": cfg.risk.time_exit_days - p["days_held"],
                       "weight_pct": round(value / last["equity"] * 100, 2) if last["equity"] else None})
    sectors: dict[str, float] = {}
    for p in opened:
        sectors[p["sector"]] = sectors.get(p["sector"], 0.0) + p["value"]
    closed = sorted([dict(p) for p in led["positions"] if p["status"] == "closed"], key=lambda p: p["exit_date"], reverse=True)
    for p in closed if book is not None else ():
        x = book.lots[p["id"]]
        basis = p["pnl"] / p["pnl_pct"] * 100 if p["pnl_pct"] else p["qty"] * p["entry_price"] + p["buy_cost"]
        p.update({"dividends": round(float(x.dividends), 2), "pnl": round(float(x.realised + x.dividends), 2)})
        p["pnl_pct"] = round(p["pnl"] / basis * 100, 3)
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
        "accounting": {"source": "events" if book is not None else "desk", "clean": check["clean"], "text": check["text"],
                       "dividends": float(book.dividends) if book is not None else None, "receivable": float(book.receivable) if book is not None else None,
                       "due": dividends_due(st, led) if book is not None else []},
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
