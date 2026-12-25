"""Bar replay practice: a past chart shown up to one day, you decide, then the future is revealed.

Each hand:
  1. A random liquid Nifty 500 stock and a random past day (or your pick). By default the hand is
     blind: the name and dates are hidden and prices rescaled, so you cannot remember what happened.
  2. Step forward a session at a time if you want more bars.
  3. Call Buy or Avoid. A Buy uses the desk's rules (next open, stop, target, time exit) unless you
     change the stop or target; an Avoid is scored by what that same Buy would have done.
  4. The next sessions are revealed with the result, the stock and the dates.

Your scorecard compares your Buy results with buying every hand you were shown, which is the
"no skill" baseline. Hands stay in data/store/practice/replay.json, separate from the journal, so
practice never mixes with real forecasts. Days in the held-back research period are not dealt.
"""
from __future__ import annotations

import json
import random
import uuid
from datetime import datetime
from pathlib import Path

import numpy as np
import pandas as pd

from ..config import Settings
from ..data.bars import adjusted_bars, company_of, sector_of
from ..data.store import Store
from ..risk.rules import RiskConfig, check_exit
from ..screener.indicators import rsi, sma
from ..files import guarded, write_text

SHOW_BARS = 250           # bars on screen
MIN_HISTORY = 260         # bars needed before the start day
MAX_STEPS = 120           # how far a hand may be stepped forward


class ReplayError(ValueError):
    pass


def _path(st: Settings) -> Path:
    d = Store(st.data_dir).store / "practice"
    d.mkdir(parents=True, exist_ok=True)
    return d / "replay.json"


def _load(st: Settings) -> list[dict]:
    p = _path(st)
    return json.loads(p.read_text()) if p.exists() else []


def _save(st: Settings, hands: list[dict]) -> None:
    p = _path(st)
    write_text(p, json.dumps(hands, indent=1, default=str))


def _risk(st: Settings) -> RiskConfig:
    return RiskConfig.from_settings(st.section("portfolio"), st.section("exits"))


def _bars(st: Settings, symbol: str) -> pd.DataFrame:
    b = adjusted_bars(st, symbols=[symbol])
    return b.reset_index(drop=True)


@guarded('practice')
def deal(st: Settings, symbol: str | None = None, blind: bool = True, rng: random.Random | None = None) -> dict:
    rng = rng or random.Random()
    from ..research import holdout_start
    cap = holdout_start(st)
    window = _risk(st).time_exit_days
    pool = [symbol.strip().upper()] if symbol else sorted(sector_of(st))
    if not pool:
        from ..data.bars import latest_date
        if latest_date(st) is None:
            raise ReplayError("No NSE data stored yet. Run: tradeos eod --backfill")
        pool = sorted(Store(st.data_dir).read_partitioned("eod", columns=["symbol"])["symbol"].unique())
    rng.shuffle(pool)
    for sym in pool[:60]:
        b = _bars(st, sym)
        if len(b) < MIN_HISTORY + window + 5:
            continue
        tv = (b["close"] * b["volume"]).rolling(20).mean() / 1e7
        ok = [i for i in range(MIN_HISTORY, len(b) - window - 1)
              if b["date"].iloc[i] < cap - pd.Timedelta(days=window * 2) and (tv.iloc[i] or 0) >= 10]
        if not ok:
            continue
        i = rng.choice(ok)
        hand = {"id": uuid.uuid4().hex[:10], "symbol": sym, "start_date": str(b["date"].iloc[i].date()),
                "cursor": str(b["date"].iloc[i].date()), "blind": bool(blind), "steps": 0,
                "scale": round(100.0 / float(b["close"].iloc[i]), 8) if blind else 1.0,
                "status": "open", "created": datetime.now().isoformat(timespec="seconds"), "call": None, "result": None}
        hands = _load(st)
        hands.append(hand)
        _save(st, hands)
        return view(st, hand["id"])
    raise ReplayError("No stock with enough liquid history before the held-back period"
                      + (f" for {symbol}" if symbol else "") + ".")


def _get(st: Settings, hand_id: str) -> tuple[list[dict], dict]:
    hands = _load(st)
    h = next((x for x in hands if x["id"] == hand_id), None)
    if h is None:
        raise ReplayError(f"no practice hand {hand_id!r}")
    return hands, h


def _frame(b: pd.DataFrame, upto: int, h: dict, extra: int = 0) -> list[dict]:
    """Bars from upto-SHOW_BARS+1 to upto+extra, with 50/200-day averages and RSI computed on the
    whole history up to each bar (no look-ahead). Blind hands are rescaled and undated."""
    c = b["close"]
    s50, s200, r = sma(c, 50), sma(c, 200), rsi(c)
    lo = max(0, upto - SHOW_BARS + 1)
    k = h["scale"]
    rows = []
    for j in range(lo, min(len(b), upto + 1 + extra)):
        rows.append({"n": j - upto, "date": None if h["blind"] and h["status"] == "open" else str(b["date"].iloc[j].date()),
                     "open": round(b["open"].iloc[j] * k, 4), "high": round(b["high"].iloc[j] * k, 4),
                     "low": round(b["low"].iloc[j] * k, 4), "close": round(c.iloc[j] * k, 4),
                     "volume": float(b["volume"].iloc[j]),
                     "sma50": None if pd.isna(s50.iloc[j]) else round(s50.iloc[j] * k, 4),
                     "sma200": None if pd.isna(s200.iloc[j]) else round(s200.iloc[j] * k, 4),
                     "rsi14": None if pd.isna(r.iloc[j]) else round(float(r.iloc[j]), 2),
                     "future": j > upto})
    return rows


def view(st: Settings, hand_id: str) -> dict:
    _, h = _get(st, hand_id)
    b = _bars(st, h["symbol"])
    i = int(np.flatnonzero(b["date"] == pd.Timestamp(h["cursor"]))[0])
    revealed = h["status"] == "revealed"
    extra = (h["result"] or {}).get("shown_after", 0) if revealed else 0
    risk = _risk(st)
    out = {"id": h["id"], "status": h["status"], "blind": h["blind"], "steps": h["steps"], "can_step": h["steps"] < MAX_STEPS
           and i + risk.time_exit_days + 1 < len(b) and h["status"] == "open",
           "bars": _frame(b, i, h, extra), "call": h["call"], "result": h["result"],
           "rules": {"stop_pct": round(risk.stop_pct * 100, 2), "target_pct": round(risk.target_pct * 100, 2), "time_exit": risk.time_exit_days}}
    if not h["blind"] or revealed:
        out.update({"symbol": h["symbol"], "company": company_of(st).get(h["symbol"], ""),
                    "sector": sector_of(st).get(h["symbol"], ""), "cursor": h["cursor"], "start_date": h["start_date"]})
    return out


@guarded('practice')
def step(st: Settings, hand_id: str, n: int = 1) -> dict:
    hands, h = _get(st, hand_id)
    if h["status"] != "open":
        raise ReplayError("this hand is finished; deal a new one")
    b = _bars(st, h["symbol"])
    i = int(np.flatnonzero(b["date"] == pd.Timestamp(h["cursor"]))[0])
    n = max(1, min(int(n), MAX_STEPS - h["steps"], len(b) - _risk(st).time_exit_days - 2 - i))
    if n <= 0:
        raise ReplayError("no more steps for this hand")
    h["cursor"] = str(b["date"].iloc[i + n].date())
    h["steps"] += n
    _save(st, hands)
    return view(st, hand_id)


def simulate(b: pd.DataFrame, i: int, stop_pct: float, target_pct: float, risk: RiskConfig) -> dict:
    """Buy at bar i+1's open; exit by the desk's rules. Returns the outcome (no costs or slippage)."""
    if i + 1 >= len(b):
        return {"outcome": "no data"}
    entry = float(b["open"].iloc[i + 1])
    stop, target = entry * (1 - stop_pct), entry * (1 + target_pct)
    for k, j in enumerate(range(i + 1, len(b)), start=1):
        dec = check_exit(float(b["open"].iloc[j]), float(b["high"].iloc[j]), float(b["low"].iloc[j]),
                         float(b["close"].iloc[j]), stop, target, k, risk, entered_today=(k == 1))
        if dec is not None:
            return {"outcome": dec.reason, "entry": entry, "exit": dec.price, "sessions": k,
                    "return_pct": (dec.price / entry - 1) * 100}
    last = float(b["close"].iloc[-1])
    return {"outcome": "data_end", "entry": entry, "exit": last, "sessions": len(b) - i - 1,
            "return_pct": (last / entry - 1) * 100}


@guarded('practice')
def call(st: Settings, hand_id: str, action: str, stop_pct: float | None = None, target_pct: float | None = None,
         note: str = "") -> dict:
    hands, h = _get(st, hand_id)
    if h["status"] != "open":
        raise ReplayError("this hand already has a call")
    action = action.lower()
    if action not in ("buy", "avoid"):
        raise ReplayError("call must be buy or avoid")
    risk = _risk(st)
    sp = risk.stop_pct if stop_pct is None else float(stop_pct) / 100
    tp = risk.target_pct if target_pct is None else float(target_pct) / 100
    if not (0.005 <= sp <= 0.5 and 0.005 <= tp <= 2):
        raise ReplayError("stop must be 0.5-50% and target 0.5-200%")
    b = _bars(st, h["symbol"])
    i = int(np.flatnonzero(b["date"] == pd.Timestamp(h["cursor"]))[0])
    sim = simulate(b, i, sp, tp, risk)
    ret = sim.get("return_pct")
    correct = None if ret is None else (ret > 0 if action == "buy" else ret <= 0)
    h["call"] = {"action": action, "stop_pct": round(sp * 100, 2), "target_pct": round(tp * 100, 2), "note": note[:500],
                 "date": h["cursor"], "made": datetime.now().isoformat(timespec="seconds")}
    h["result"] = {**sim, "correct": correct, "buy_return_pct": ret,
                   "your_return_pct": ret if action == "buy" else 0.0,
                   "shown_after": int(min(len(b) - i - 1, max(sim.get("sessions", 0) + 10, 60)))}
    h["status"] = "revealed"
    _save(st, hands)
    return view(st, hand_id)


def scorecard(st: Settings) -> dict:
    done = [h for h in _load(st) if h["status"] == "revealed" and h["result"] and h["result"].get("buy_return_pct") is not None]
    if not done:
        return {"hands": 0, "recent": []}
    buys = [h for h in done if h["call"]["action"] == "buy"]
    avoids = [h for h in done if h["call"]["action"] == "avoid"]
    all_buy = [h["result"]["buy_return_pct"] for h in done]
    mean = lambda xs: None if not xs else float(np.mean(xs))  # noqa: E731
    your = mean([h["result"]["buy_return_pct"] for h in buys])
    base = mean(all_buy)
    recent = [{"id": h["id"], "symbol": h["symbol"], "date": h["call"]["date"], "action": h["call"]["action"],
               "outcome": h["result"]["outcome"], "return_pct": h["result"]["buy_return_pct"], "correct": h["result"]["correct"]}
              for h in sorted(done, key=lambda x: x["call"]["made"], reverse=True)[:30]]
    return {"hands": len(done), "buys": len(buys), "avoids": len(avoids),
            "buy_win_pct": None if not buys else float(np.mean([h["result"]["buy_return_pct"] > 0 for h in buys]) * 100),
            "avoid_correct_pct": None if not avoids else float(np.mean([h["result"]["correct"] for h in avoids]) * 100),
            "your_avg_buy_pct": your, "baseline_avg_pct": base,
            "skill_pct": None if your is None or base is None else your - base,
            "note": "Skill = your average Buy result minus buying every hand you were dealt. Below about 30 hands it is mostly luck.",
            "recent": recent}


def open_hand(st: Settings) -> str | None:
    open_ = [h for h in _load(st) if h["status"] == "open"]
    return open_[-1]["id"] if open_ else None
