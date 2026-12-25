"""Time Machine: replay one trade thousands of times with the stock's own past daily moves.

You give a stock, an entry price (default: the last close), a stop and a target (default: the
[exits] rules) and a time exit. Two answers come back:

  replays   10,000 simulated next-N-session paths. Each path is stitched from blocks of 5
            consecutive real sessions of this stock (open, high, low and close as ratios to the
            previous close), so gaps, wide days and short streaks stay realistic. Each path is
            run through the same exit rules as the desk and the backtest: a gap through the stop
            or target fills at the open, a day touching both counts as the stop, and the time
            exit sells at the close of the last session.
  history   the same stop, target and time exit tried from every real past close of this stock.
            Real order of events, but overlapping trades, so fewer independent tries than it looks.

Verdict: a trade that risks S% to make T% breaks even when it wins S / (S + T) of the decided
trades (for 7% / 20% that is 25.9%). The odds of target-first among trades that hit either
level are compared with that line:
  within 5 points    close to break-even (a coin flip at this risk/reward)
  5 to 15 points     leans in favour / leans against
  15 points or more  strongly in favour / strongly against

What it is NOT: the replays use the stock's typical behaviour, not today's setup. To ask "what
happened after setups like this one", use Explore. Daily bars cannot tell which of stop and
target came first inside one day, so that case is read as the stop. Costs are not included.
Fixed seed: the same inputs always give the same answer.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from ..config import Settings
from ..data import sessions
from ..data.bars import adjusted_bars
from ..research import holdout_start

RUNS = 10_000
SEED = 19
BLOCK = 5                 # consecutive real sessions per block
DEFAULT_LOOKBACK = 750    # sessions in the pool (about 3 years)
MIN_POOL = 120            # refuse with fewer sessions than this
MAX_HORIZON = 250
FAN_PCTS = (5, 25, 50, 75, 95)
RECENT_BARS = 120        # real candles sent with the result, for the chart


class TimeMachineError(ValueError):
    pass


def _ratios(bars: pd.DataFrame) -> np.ndarray:
    """sessions x 4 array of open/high/low/close divided by the previous close."""
    c = bars["close"].to_numpy(float)
    pc = c[:-1]
    o, h, l, cc = (bars[k].to_numpy(float)[1:] for k in ("open", "high", "low", "close"))
    r = np.column_stack([o / pc, h / pc, l / pc, cc / pc])
    r = r[np.isfinite(r).all(axis=1) & (r > 0).all(axis=1)]
    # a bar's high/low must cover its open and close
    r[:, 1] = np.maximum.reduce([r[:, 0], r[:, 1], r[:, 3]])
    r[:, 2] = np.minimum.reduce([r[:, 0], r[:, 2], r[:, 3]])
    return r


def _sample_paths(r: np.ndarray, horizon: int, runs: int, rng: np.random.Generator) -> np.ndarray:
    """runs x horizon x 4 ratios, built from random blocks of BLOCK consecutive sessions."""
    n = len(r)
    block = min(BLOCK, n)
    nblocks = -(-horizon // block)
    starts = rng.integers(0, n - block + 1, size=(runs, nblocks))
    idx = (starts[:, :, None] + np.arange(block)[None, None, :]).reshape(runs, -1)[:, :horizon]
    return r[idx]


def simulate(ratios: np.ndarray, entry: float, stop_pct: float, target_pct: float, horizon: int,
             runs: int = RUNS, seed: int = SEED) -> dict:
    """Run the exit rules over sampled paths. Returns per-run outcome, exit price and day."""
    rng = np.random.default_rng(seed)
    p = _sample_paths(ratios, horizon, runs, rng)
    closes = entry * np.cumprod(p[:, :, 3], axis=1)
    prev = np.concatenate([np.full((runs, 1), entry), closes[:, :-1]], axis=1)
    o, h, l = prev * p[:, :, 0], prev * p[:, :, 1], prev * p[:, :, 2]
    stop, target = entry * (1 - stop_pct), entry * (1 + target_pct)

    # first day touching each level; a gap at the open fills at the open
    hit = (l <= stop) | (h >= target)
    any_hit = hit.any(axis=1)
    day = np.where(any_hit, hit.argmax(axis=1), horizon - 1)
    rows = np.arange(runs)
    od, hd, ld = o[rows, day], h[rows, day], l[rows, day]
    outcome = np.full(runs, "time", dtype=object)
    price = closes[rows, day].copy()
    gap_stop = any_hit & (od <= stop)
    gap_tgt = any_hit & ~gap_stop & (od >= target)
    s_hit = any_hit & ~gap_stop & ~gap_tgt & (ld <= stop)              # both on one day -> stop
    t_hit = any_hit & ~gap_stop & ~gap_tgt & ~s_hit & (hd >= target)
    outcome[gap_stop | s_hit] = "stop"
    outcome[gap_tgt | t_hit] = "target"
    price[gap_stop] = od[gap_stop]
    price[gap_tgt] = od[gap_tgt]
    price[s_hit] = stop
    price[t_hit] = target
    return {"outcome": outcome, "exit": price, "days": day + 1, "closes": closes,
            "gap": gap_stop | gap_tgt}


def history(bars: pd.DataFrame, stop_pct: float, target_pct: float, horizon: int) -> dict:
    """Same rule from every past close that has a full `horizon` sessions after it."""
    c, h, l, o = (bars[k].to_numpy(float) for k in ("close", "high", "low", "open"))
    n = len(c)
    res = {"target": 0, "stop": 0, "time": 0}
    rets = []
    for i in range(n - horizon):
        e = c[i]
        s, t = e * (1 - stop_pct), e * (1 + target_pct)
        out, px = "time", c[i + horizon]
        for j in range(i + 1, i + horizon + 1):
            if o[j] <= s:
                out, px = "stop", o[j]
                break
            if o[j] >= t:
                out, px = "target", o[j]
                break
            if l[j] <= s:
                out, px = "stop", s
                break
            if h[j] >= t:
                out, px = "target", t
                break
        res[out] += 1
        rets.append(px / e - 1)
    tries = sum(res.values())
    if not tries:
        return {"tries": 0}
    decided = res["target"] + res["stop"]
    r = np.array(rets) * 100
    return {"tries": tries,
            "independent_about": max(1, tries // horizon),
            "target_pct": round(res["target"] / tries * 100, 1),
            "stop_pct": round(res["stop"] / tries * 100, 1),
            "time_pct": round(res["time"] / tries * 100, 1),
            "win_of_decided_pct": round(res["target"] / decided * 100, 1) if decided else None,
            "avg_return_pct": round(float(r.mean()), 2),
            "green_pct": round(float((r > 0).mean() * 100), 1),
            "from": str(pd.Timestamp(bars["date"].iloc[0]).date()),
            "to": str(pd.Timestamp(bars["date"].iloc[n - horizon - 1]).date()) if n > horizon else None}


def _next_sessions(st: Settings, last_day: pd.Timestamp, n: int) -> list:
    """The next n trading days, from the NSE calendar (weekdays only past its last listed year)."""
    cal, out = sessions.load(st), []
    d = last_day.date()
    while len(out) < n:
        d = cal.next(d)
        out.append(pd.Timestamp(d))
    return out


def verdict(win_pct: float | None, breakeven_pct: float) -> dict:
    if win_pct is None:
        return {"label": "no decided trades", "tone": "neutral", "edge_points": None}
    edge = win_pct - breakeven_pct
    a = abs(edge)
    if a < 5:
        label, tone = "close to break-even", "neutral"
    elif a < 15:
        label, tone = ("leans in favour", "good") if edge > 0 else ("leans against", "bad")
    else:
        label, tone = ("strongly in favour", "good") if edge > 0 else ("strongly against", "bad")
    return {"label": label, "tone": tone, "edge_points": round(edge, 1)}


def run(st: Settings, symbol: str, entry: float | None = None, stop_pct: float | None = None,
        target_pct: float | None = None, horizon: int | None = None, as_of=None,
        lookback: int = DEFAULT_LOOKBACK, runs: int = RUNS, seed: int = SEED,
        bars: pd.DataFrame | None = None) -> dict:
    """Replay one trade. as_of: replay as if standing on that date (only bars up to it are used)."""
    ex = st.section("exits")
    stop_pct = float(ex.get("stop_pct", 0.07) if stop_pct is None else stop_pct)
    target_pct = float(ex.get("target_pct", 0.20) if target_pct is None else target_pct)
    horizon = int(ex.get("time_exit_trading_days", 40) if horizon is None else horizon)
    if not 0 < stop_pct < 0.9:
        raise TimeMachineError("stop must be between 0% and 90% below the entry")
    if not 0 < target_pct < 10:
        raise TimeMachineError("target must be above 0%")
    if not 1 <= horizon <= MAX_HORIZON:
        raise TimeMachineError(f"time exit must be 1 to {MAX_HORIZON} sessions")
    if not 1_000 <= runs <= 50_000:
        raise TimeMachineError("runs must be 1,000 to 50,000")
    symbol = symbol.strip().upper()
    if bars is None:
        bars = adjusted_bars(st, symbols=[symbol])
    bars = bars[bars["symbol"] == symbol] if "symbol" in bars else bars
    bars = bars.sort_values("date").reset_index(drop=True)
    if as_of is not None:
        bars = bars[pd.to_datetime(bars["date"]) <= pd.Timestamp(as_of)].reset_index(drop=True)
    if bars.empty:
        raise TimeMachineError(f"no stored prices for {symbol}")
    pool_bars = bars.iloc[-(lookback + 1):]
    ratios = _ratios(pool_bars)
    if len(ratios) < MIN_POOL:
        raise TimeMachineError(f"{symbol} has {len(ratios)} usable sessions; the Time Machine needs at least {MIN_POOL}")
    last_close = float(bars["close"].iloc[-1])
    entry = float(last_close if entry is None else entry)
    if entry <= 0:
        raise TimeMachineError("entry price must be above 0")

    sim = simulate(ratios, entry, stop_pct, target_pct, horizon, runs, seed)
    out = sim["outcome"]
    n_t, n_s, n_n = int((out == "target").sum()), int((out == "stop").sum()), int((out == "time").sum())
    ret = sim["exit"] / entry - 1
    r_mult = ret / stop_pct
    decided = n_t + n_s
    win = n_t / decided * 100 if decided else None
    be = stop_pct / (stop_pct + target_pct) * 100

    # fan chart: percentiles of the close each session, ignoring exits (where price could wander)
    fan = np.percentile(sim["closes"], FAN_PCTS, axis=0)
    last_day = pd.Timestamp(bars["date"].iloc[-1])
    fan_dates = _next_sessions(st, last_day, horizon)
    fan_rows = [{"day": d + 1, "date": str(fan_dates[d].date()),
                 **{f"p{q}": round(float(fan[i, d]), 2) for i, q in enumerate(FAN_PCTS)}} for d in range(horizon)]
    tail = bars.iloc[-RECENT_BARS:]
    recent = [{"date": str(pd.Timestamp(r.date).date()), "open": round(float(r.open), 2), "high": round(float(r.high), 2),
               "low": round(float(r.low), 2), "close": round(float(r.close), 2),
               "volume": float(r.volume) if "volume" in tail and pd.notna(r.volume) else None}
              for r in tail.itertuples()]
    edges = np.arange(-1.5, max(3.0, target_pct / stop_pct) + 0.75, 0.5)
    counts, _ = np.histogram(np.clip(r_mult, edges[0], edges[-1] - 1e-9), bins=edges)
    held = holdout_start(st)
    past = bars[pd.to_datetime(bars["date"]) < held]      # the track record never uses the held-back period
    hist = history(past.iloc[-(lookback + horizon + 1):], stop_pct, target_pct, horizon)
    notes = [
        "Replays use this stock's typical daily moves over the pool period, not today's setup. "
        "For setups like this one, use Explore.",
        "A day that touches both the stop and the target counts as the stop. Costs are not included.",
    ]
    if len(past) < len(bars):
        notes.append(f"The history check stops before {held.date()}: later prices are held back for testing. "
                     "The replays above do use recent daily moves.")
    if hist.get("tries"):
        notes.append(f"History tries overlap: about {hist['independent_about']} independent trades, not {hist['tries']}.")
    return {
        "symbol": symbol,
        "as_of": str(pd.Timestamp(bars["date"].iloc[-1]).date()),
        "last_close": round(last_close, 2),
        "entry": round(entry, 2),
        "stop": round(entry * (1 - stop_pct), 2),
        "target": round(entry * (1 + target_pct), 2),
        "stop_pct": stop_pct, "target_pct": target_pct, "horizon": horizon,
        "reward_risk": round(target_pct / stop_pct, 2),
        "runs": runs, "seed": seed,
        "pool": {"sessions": int(len(ratios)), "from": str(pd.Timestamp(pool_bars["date"].iloc[1]).date()),
                 "to": str(pd.Timestamp(pool_bars["date"].iloc[-1]).date()), "block": BLOCK},
        "odds": {"target_first_pct": round(n_t / runs * 100, 1), "stop_first_pct": round(n_s / runs * 100, 1),
                 "neither_pct": round(n_n / runs * 100, 1), "green_pct": round(float((ret > 0).mean() * 100), 1),
                 "win_of_decided_pct": round(win, 1) if win is not None else None,
                 "gap_fills_pct": round(float(sim["gap"].mean() * 100), 1)},
        "breakeven_win_pct": round(be, 1),
        "verdict": verdict(win, be),
        "returns": {"avg_pct": round(float(ret.mean() * 100), 2),
                    "avg_r": round(float(r_mult.mean()), 2),
                    "avg_days": round(float(sim["days"].mean()), 1),
                    **{f"p{q}_pct": round(float(np.percentile(ret, q) * 100), 2) for q in FAN_PCTS}},
        "r_histogram": [{"from_r": round(float(edges[i]), 2), "to_r": round(float(edges[i + 1]), 2),
                         "count": int(counts[i])} for i in range(len(counts))],
        "fan": fan_rows,
        "recent": recent,
        "history": hist,
        "history_verdict": verdict(hist.get("win_of_decided_pct"), be) if hist.get("tries") else None,
        "notes": notes,
    }
