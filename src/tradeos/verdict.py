"""Buy verdict for one stock on the Stock lookup page.

Two parts:

1. Chart verdict (default). A fixed list of chart readings (trend, momentum, volume, levels) plus
   the chart and candle patterns of the last few sessions, each scored bullish (+), bearish (-) or
   neutral (0). The sum, scaled to -100..+100, gives Strong buy / Buy / Wait / Sell / Strong sell,
   with a buy price, a stop (sell if it closes below) and targets from support, resistance and the
   exits in settings.toml. A pattern counts double when its track record across all stocks held up
   on unseen data. This is a reading of the chart, not a tested strategy: `history` shows how the
   same score (core readings only, no patterns) did on this stock's own past.

2. Buy rules (yours). A rule set is a list of screener conditions, each with a weight and an
   optional "must pass" flag, saved in data/manual/buy_rules/<id>.json. The percent is the
   weighted share of rules that pass today. It says Buy when the percent reaches the set's
   buy_at and every must-pass rule passes; otherwise Wait, with what is still missing and how far
   each number is from passing.

Read-only: nothing here places orders.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

import numpy as np
import pandas as pd

from .config import Settings
from .data.store import Store
from .files import write_text

RECENT_CHART_SESSIONS = 10     # a chart pattern counts while it is this fresh
RECENT_CANDLE_SESSIONS = 3     # a candle pattern only matters for a few days
HISTORY_STEP = 5               # sample every 5th session for the score's own track record
HISTORY_HORIZON = 20           # ...and look 20 sessions ahead
HISTORY_SESSIONS = 750         # about 3 years

BANDS = [(50, "strong_buy", "Strong buy"), (20, "buy", "Buy"), (-20, "wait", "Wait"),
         (-50, "sell", "Sell"), (-101, "strong_sell", "Strong sell")]


# ---- one stock's screener row --------------------------------------------------------------

def stock_row(st: Settings, symbol: str) -> dict | None:
    """Today's screener fields for one stock: from the screener cache when it is there, else
    computed from its own bars (stocks outside the cache, or a stale cache)."""
    from .screener.engine import cached_screen
    sym = symbol.strip().upper()
    try:
        df = cached_screen(st)
    except Exception:  # noqa: BLE001 - fall back to computing the one stock
        df = pd.DataFrame()
    if not df.empty and "symbol" in df:
        hit = df[df["symbol"] == sym]
        if len(hit):
            return {k: _clean(v) for k, v in hit.iloc[0].to_dict().items()}
    return _row_from_bars(st, sym)


def _row_from_bars(st: Settings, sym: str) -> dict | None:
    from .data.bars import adjusted_bars
    from .screener.engine import latest_snapshot, trend_label
    from .screener.extra import extra_fields
    from .screener.levels import level_fields
    from .screener.more import candle_fields, delivery_fields, weekly_fields
    bars = adjusted_bars(st, symbols=[sym], with_delivery=True)
    if bars.empty:
        return None
    g = bars.reset_index(drop=True)
    snap = latest_snapshot(g)
    if snap is None:
        return None
    for fn in (level_fields, extra_fields, weekly_fields, candle_fields, delivery_fields):
        try:
            snap.update(fn(g))
        except Exception:  # noqa: BLE001 - a missing extra never hides the rest
            pass
    snap.update({"symbol": sym, "trend": trend_label(snap), "date": str(pd.Timestamp(g["date"].iloc[-1]).date())})
    return {k: _clean(v) for k, v in snap.items()}


def _clean(v):
    if isinstance(v, (np.floating, float)):
        return None if np.isnan(v) else float(v)
    if isinstance(v, np.integer):
        return int(v)
    if isinstance(v, np.bool_):
        return bool(v)
    return v


# ---- 1. chart verdict ----------------------------------------------------------------------

def _check(group: str, label: str, points: float, weight: float, reading: str) -> dict:
    return {"group": group, "label": label, "points": round(points, 2), "weight": weight,
            "signal": "bullish" if points > 0 else "bearish" if points < 0 else "neutral", "reading": reading}


def _f(v, d=1):
    return "–" if v is None else f"{v:,.{d}f}"


def chart_checks(r: dict) -> list[dict]:
    """The chart readings. A reading whose fields are missing is left out, so the same function
    scores a full screener row and a past snapshot that has only the core fields."""
    out: list[dict] = []
    g = r.get

    # trend
    if g("above_sma200") is not None:
        rising = g("sma200_rising")
        if g("above_sma200") and rising:
            out.append(_check("Trend", "Above a rising 200-day average", 2, 2, f"close {_f(g('close'))} vs 200-day {_f(g('sma200'))}"))
        elif not g("above_sma200") and rising is False:
            out.append(_check("Trend", "Below a falling 200-day average", -2, 2, f"close {_f(g('close'))} vs 200-day {_f(g('sma200'))}"))
        else:
            side = "above" if g("above_sma200") else "below"
            out.append(_check("Trend", f"Price {side} the 200-day, average {'rising' if rising else 'not rising'}", 0, 2,
                              f"close {_f(g('close'))} vs 200-day {_f(g('sma200'))}"))
    if g("above_sma50") is not None:
        out.append(_check("Trend", "Above the 50-day average" if g("above_sma50") else "Below the 50-day average",
                          1 if g("above_sma50") else -1, 1, f"50-day {_f(g('sma50'))}"))
    if g("supertrend_up") is not None:
        out.append(_check("Trend", "Supertrend up" if g("supertrend_up") else "Supertrend down",
                          1 if g("supertrend_up") else -1, 1, f"line at {_f(g('supertrend'))}"))
    if g("w_above_sma30") is not None:
        up = g("w_above_sma30") and g("w_sma30_rising")
        down = not g("w_above_sma30") and g("w_sma30_rising") is False
        out.append(_check("Trend", "Weekly uptrend (above a rising 30-week)" if up else
                          "Weekly downtrend (below a falling 30-week)" if down else "Weekly trend mixed",
                          1 if up else -1 if down else 0, 1, f"30-week average {_f(g('w_sma30'))}"))

    # momentum
    rsi = g("rsi14")
    if rsi is not None:
        if rsi >= 75:
            out.append(_check("Momentum", "RSI stretched (75+): wait for a dip", -1, 1, f"RSI {rsi:.0f}"))
        elif rsi >= 50:
            out.append(_check("Momentum", "RSI 50 to 75: buyers in control", 1, 1, f"RSI {rsi:.0f}"))
        elif rsi < 40 and g("above_sma200"):
            out.append(_check("Momentum", "RSI under 40 in an uptrend: pullback", 1, 1, f"RSI {rsi:.0f}"))
        elif rsi < 40:
            out.append(_check("Momentum", "RSI under 40 below the 200-day: weak", -1, 1, f"RSI {rsi:.0f}"))
        else:
            out.append(_check("Momentum", "RSI 40 to 50: no push either way", 0, 1, f"RSI {rsi:.0f}"))
    if g("macd_above_signal") is not None:
        out.append(_check("Momentum", "MACD above its signal" if g("macd_above_signal") else "MACD below its signal",
                          1 if g("macd_above_signal") else -1, 1, f"histogram {_f(g('macd_hist'), 2)}"))
    adx, pdi, mdi = g("adx14"), g("plus_di"), g("minus_di")
    if adx is not None and pdi is not None and mdi is not None:
        if adx >= 25:
            out.append(_check("Momentum", f"Strong {'up' if pdi > mdi else 'down'} trend (ADX 25+)", 1 if pdi > mdi else -1, 1,
                              f"ADX {adx:.0f}, +DI {pdi:.0f} / -DI {mdi:.0f}"))
        else:
            out.append(_check("Momentum", "No strong trend (ADX under 25)", 0, 1, f"ADX {adx:.0f}"))
    rs = g("rs_rating")
    if rs is not None:
        out.append(_check("Momentum", "Beating most stocks over a year" if rs >= 70 else "Lagging most stocks over a year" if rs <= 30
                          else "Middle of the pack over a year", 1 if rs >= 70 else -1 if rs <= 30 else 0, 1,
                          f"relative strength {rs:.0f} of 99"))

    # volume
    if g("obv_rising") is not None:
        out.append(_check("Volume", "Volume flowing in (OBV rising)" if g("obv_rising") else "Volume flowing out (OBV falling)",
                          1 if g("obv_rising") else -1, 1, "On-Balance Volume vs its 20-day average"))
    vr, day = g("volume_ratio"), g("day_pct")
    if vr is not None and day is not None:
        if vr >= 1.5:
            out.append(_check("Volume", f"Heavy volume on an {'up' if day > 0 else 'down'} day", 1 if day > 0 else -1, 1,
                              f"{vr:.1f}x the 20-day volume, {day:+.1f}% on the day"))
        else:
            out.append(_check("Volume", "Normal volume", 0, 1, f"{vr:.1f}x the 20-day volume"))

    # levels
    if g("breakout_20") or g("breakout_55"):
        n = 55 if g("breakout_55") else 20
        out.append(_check("Levels", f"Breaking out above the {n}-day high", 1, 1, f"previous high {_f(g(f'prior_high_{n}'))}"))
    elif g("near_support") is not None or g("near_resistance") is not None:
        if g("near_support"):
            out.append(_check("Levels", "Sitting just above support", 1, 1,
                              f"support {_f(g('support'))}, {_f(g('support_dist_pct'))}% below"))
        elif g("near_resistance"):
            out.append(_check("Levels", "Just under resistance: may stall", -1, 1,
                              f"resistance {_f(g('resistance'))}, {_f(g('resistance_dist_pct'))}% above"))
        else:
            out.append(_check("Levels", "Between support and resistance", 0, 1,
                              f"support {_f(g('support'))}, resistance {_f(g('resistance'))}"))
    hi = g("from_52w_high_pct")
    if hi is not None:
        if hi >= -5:
            out.append(_check("Levels", "Within 5% of the 52-week high", 1, 1, f"{hi:.1f}% from the high"))
        elif hi <= -35:
            out.append(_check("Levels", "Far below the 52-week high", -1, 1, f"{hi:.1f}% from the high"))
        else:
            out.append(_check("Levels", "Off the 52-week high", 0, 1, f"{hi:.1f}% from the high"))
    return out


def pattern_checks(marks: list[dict], track: list[dict], last_date: str | None, dates: list[str]) -> list[dict]:
    """Recent chart and candle patterns. Each counts 1 point (2 for a chart pattern), doubled
    when its all-stocks track record held up on unseen data, and dropped when the record says
    the pattern did the opposite of its name."""
    if not marks or not last_date:
        return []
    by_id = {t["pattern"]: t for t in track}
    pos = {d: i for i, d in enumerate(dates)}
    end = pos.get(last_date, len(dates) - 1)
    seen: dict[str, dict] = {}
    for m in marks:
        if m.get("direction") not in ("bullish", "bearish") or m["date"] not in pos:
            continue
        age = end - pos[m["date"]]
        if age < 0 or age >= (RECENT_CHART_SESSIONS if m["kind"] == "chart" else RECENT_CANDLE_SESSIONS):
            continue
        if m["pattern"] not in seen or m["date"] > seen[m["pattern"]]["date"]:
            seen[m["pattern"]] = {**m, "age": age}
    out = []
    for pid, m in seen.items():
        t = by_id.get(pid, {})
        sign = 1 if m["direction"] == "bullish" else -1
        base = 2.0 if m["kind"] == "chart" else 1.0
        edge = t.get("all_edge_10")
        proven = t.get("holds_up") is True
        if edge is not None and edge * sign < 0:
            pts, note = 0.0, "its record across all stocks went the other way, so it is not counted"
        else:
            pts = sign * base * (2 if proven else 1)
            note = "record held up on unseen data, counted double" if proven else "record not proven, normal weight"
        rec = f"after it: {edge:+.2f}% vs any day over 10 sessions" if edge is not None else "no track record yet"
        when = "today" if m["age"] == 0 else f"{m['age']} session{'s' if m['age'] > 1 else ''} ago"
        out.append({**_check("Patterns", f"{m['label']} ({m['direction']}, {when})", pts, base * 2, f"{rec}; {note}"),
                    "pattern": pid, "date": m["date"]})
    return out


def score_of(checks: list[dict]) -> float | None:
    total = sum(c["weight"] for c in checks)
    if not total:
        return None
    return max(-100.0, min(100.0, sum(c["points"] for c in checks) / total * 100))


def band(score: float | None) -> tuple[str, str]:
    if score is None:
        return "none", "Not enough data"
    for cut, key, label in BANDS:
        if score >= cut:
            return key, label
    return BANDS[-1][1], BANDS[-1][2]


def trade_plan(st: Settings, r: dict) -> dict:
    """Buy price, stop and targets from levels, capped by the exits in settings.toml."""
    ex = st.section("exits")
    stop_pct, target_pct = float(ex.get("stop_pct", 0.07)), float(ex.get("target_pct", 0.20))
    close = r.get("close")
    if not close:
        return {}
    res, sup = r.get("resistance"), r.get("support")
    just_under = res is not None and r.get("resistance_dist_pct") is not None and r["resistance_dist_pct"] <= 3
    entry = round(res * 1.002, 2) if just_under else round(close, 2)
    entry_note = (f"Buy on a close above resistance {res:,.2f}; it has stalled there before." if just_under
                  else "Buy near today's close.")
    cap = entry * (1 - stop_pct)
    structural = sup * 0.995 if sup is not None and sup < entry else None
    stop = round(max(structural, cap) if structural is not None else cap, 2)
    stop_note = (f"Just under support {sup:,.2f}." if structural is not None and structural >= cap
                 else f"{stop_pct * 100:.0f}% below the buy (the stop in settings).")
    t1 = round(res, 2) if res is not None and res > entry * 1.01 else None
    t2 = round(entry * (1 + target_pct), 2)
    risk = entry - stop
    return {"entry": entry, "entry_note": entry_note, "stop": stop, "stop_note": stop_note,
            "stop_pct": round((1 - stop / entry) * 100, 2), "target_1": t1, "target_2": t2,
            "target_1_note": "Nearest resistance above the buy." if t1 else None,
            "target_2_note": f"{target_pct * 100:.0f}% target from settings.",
            "reward_risk": round((t2 - entry) / risk, 2) if risk > 0 else None,
            "sell_when": [f"It closes below {stop:,.2f} (stop).",
                          f"It reaches {t2:,.2f} (target){f', or take some at {t1:,.2f}' if t1 else ''}.",
                          f"{int(ex.get('time_exit_trading_days', 40))} sessions pass without either (time exit).",
                          "The chart verdict turns Sell (trend and momentum have flipped)."]}


def score_history(st: Settings, symbol: str) -> dict | None:
    """How the chart score (core readings only: averages, RSI, MACD, volume, breakouts, 52-week
    range; no patterns, levels or extra indicators) did on this stock's own past: average return
    over the next 20 sessions when it said Buy, Wait or Sell."""
    from .data.bars import adjusted_bars
    from .research import holdout_start
    from .screener.engine import snapshots_at
    held = holdout_start(st)
    bars = adjusted_bars(st, symbols=[symbol.upper()])
    bars = bars[bars["date"] < held]          # the track record never uses the held-back period
    if len(bars) < 260:
        return None
    bars = bars.reset_index(drop=True).tail(HISTORY_SESSIONS + HISTORY_HORIZON + 260).reset_index(drop=True)
    last = len(bars) - 1 - HISTORY_HORIZON
    positions = list(range(max(220, last - HISTORY_SESSIONS), last + 1, HISTORY_STEP))
    snaps = snapshots_at(bars, positions)
    close = bars["close"].to_numpy(float)
    rows = []
    for p, s in zip(positions, snaps):
        if s is None:
            continue
        sc = score_of(chart_checks(s))
        if sc is None:
            continue
        key = "buy" if sc >= 20 else "sell" if sc <= -20 else "wait"
        rows.append((key, (close[p + HISTORY_HORIZON] / close[p] - 1) * 100))
    if len(rows) < 20:
        return None
    df = pd.DataFrame(rows, columns=["verdict", "fwd"])

    def stats(x: pd.Series) -> dict:
        return {"n": int(len(x)), "avg": round(float(x.mean()), 2) if len(x) else None,
                "up_pct": round(float((x > 0).mean() * 100), 1) if len(x) else None}
    return {"horizon": HISTORY_HORIZON, "step": HISTORY_STEP, "from": str(pd.Timestamp(bars["date"].iloc[positions[0]]).date()),
            "all": stats(df["fwd"]), **{k: stats(df.loc[df["verdict"] == k, "fwd"]) for k in ("buy", "wait", "sell")},
            "to": str(pd.Timestamp(bars["date"].iloc[-1]).date()),
            "note": "Core readings only, sampled every 5th session; outcomes overlap, so treat small differences as noise. "
                    f"Stops before {held.date()}: later prices are held back for testing."}


def chart_verdict(st: Settings, symbol: str, row: dict | None = None, with_history: bool = True) -> dict:
    sym = symbol.strip().upper()
    r = row if row is not None else stock_row(st, sym)
    if r is None:
        raise KeyError(sym)
    checks = chart_checks(r)
    try:
        from .patterns.service import stock_marks
        pm = stock_marks(st, sym, bars=30)
        dates = [b["date"] for b in pm["bars"]]
        checks += pattern_checks(pm["marks"], pm["track"], dates[-1] if dates else None, dates)
    except Exception:  # noqa: BLE001 - patterns are a bonus; the readings still stand
        pass
    sc = score_of(checks)
    key, label = band(sc)
    groups = {}
    for c in checks:
        gsum = groups.setdefault(c["group"], {"group": c["group"], "points": 0.0, "weight": 0.0})
        gsum["points"] += c["points"]
        gsum["weight"] += c["weight"]
    hist = None
    if with_history:
        try:
            hist = score_history(st, sym)
        except Exception:  # noqa: BLE001
            hist = None
    return {"symbol": sym, "date": r.get("date"), "close": r.get("close"), "trend": r.get("trend"),
            "score": None if sc is None else round(sc, 1), "verdict": key, "label": label,
            "bullish": sum(1 for c in checks if c["points"] > 0), "bearish": sum(1 for c in checks if c["points"] < 0),
            "neutral": sum(1 for c in checks if c["points"] == 0),
            "groups": [{**v, "score": round(v["points"] / v["weight"] * 100, 1) if v["weight"] else None} for v in groups.values()],
            "checks": checks, "plan": trade_plan(st, r), "history": hist,
            "bands": [{"from": cut, "verdict": k, "label": lab} for cut, k, lab in BANDS]}


# ---- 2. your buy rules ---------------------------------------------------------------------

_ID = re.compile(r"^[a-z0-9][a-z0-9_]{1,40}$")


class RuleError(ValueError):
    pass


STARTERS = [
    {"id": "starter_pullback", "label": "Pullback in an uptrend", "buy_at": 80,
     "description": "Buy a dip in a healthy uptrend, near support, before it turns back up.",
     "rules": [{"field": "above_sma200", "op": "==", "value": True, "weight": 2, "must": True},
               {"field": "sma200_rising", "op": "==", "value": True, "weight": 1, "must": False},
               {"field": "rsi14", "op": "<=", "value": 45, "weight": 2, "must": False},
               {"field": "near_support", "op": "==", "value": True, "weight": 2, "must": False},
               {"field": "cdl_bullish_any", "op": "==", "value": True, "weight": 1, "must": False},
               {"field": "traded_value_cr", "op": ">=", "value": 10, "weight": 1, "must": True}]},
    {"id": "starter_breakout", "label": "Breakout on volume", "buy_at": 80,
     "description": "Buy strength: a new 55-day high on heavy volume in an uptrend.",
     "rules": [{"field": "breakout_55", "op": "==", "value": True, "weight": 3, "must": True},
               {"field": "volume_ratio", "op": ">=", "value": 1.5, "weight": 2, "must": False},
               {"field": "above_sma50", "op": "==", "value": True, "weight": 1, "must": False},
               {"field": "rsi14", "op": "<=", "value": 75, "weight": 1, "must": False},
               {"field": "rs_rating", "op": ">=", "value": 70, "weight": 1, "must": False},
               {"field": "traded_value_cr", "op": ">=", "value": 10, "weight": 1, "must": True}]},
    {"id": "starter_trend", "label": "Trend follower", "buy_at": 75,
     "description": "Ride an established trend: averages stacked up, momentum positive, not stretched.",
     "rules": [{"field": "close", "op": ">", "value": "ema20", "weight": 1, "must": False},
               {"field": "ema20", "op": ">", "value": "ema50", "weight": 1, "must": False},
               {"field": "ema50", "op": ">", "value": "ema200", "weight": 2, "must": True},
               {"field": "macd_above_signal", "op": "==", "value": True, "weight": 1, "must": False},
               {"field": "adx14", "op": ">=", "value": 20, "weight": 1, "must": False},
               {"field": "rsi14", "op": "<=", "value": 70, "weight": 1, "must": False}]},
]


def _dir(st: Settings) -> Path:
    d = Store(st.data_dir).manual / "buy_rules"
    d.mkdir(parents=True, exist_ok=True)
    return d


def check_set(raw: dict, need_id: bool = True) -> dict:
    """Validate a rule set; raise RuleError naming every problem. Field and op checks are the
    screener's own (screener/custom.check), so anything the Screener accepts works here."""
    from .screener.custom import FIELDS, ScreenError
    from .screener.custom import check as check_screen
    errs = []
    sid = str(raw.get("id", "")).strip().lower()
    if need_id and not _ID.match(sid):
        errs.append("id: 2-41 characters, lower case letters, digits and _")
    label = str(raw.get("label", "")).strip()[:80] or "My buy rules"
    try:
        buy_at = float(raw.get("buy_at", 100))
    except (TypeError, ValueError):
        buy_at = -1
    if not 1 <= buy_at <= 100:
        errs.append("buy_at: a percent from 1 to 100")
    rules = raw.get("rules") or []
    if not isinstance(rules, list) or not rules:
        errs.append("rules: at least one")
        rules = []
    out = []
    for i, r in enumerate(rules):
        try:
            p = check_screen({"id": "rule_check", "label": "x", "conditions": [
                {"field": r.get("field"), "op": r.get("op"), "value": r.get("value")}]})
        except ScreenError as e:
            errs.append(str(e).replace("condition 1", f"rule {i + 1}"))
            continue
        try:
            w = float(r.get("weight", 1))
        except (TypeError, ValueError):
            w = -1
        if not 0 < w <= 10:
            errs.append(f"rule {i + 1}: weight above 0, at most 10")
            continue
        f, op, v = p.conditions[0]
        out.append({"field": f, "op": op, "value": v, "weight": w, "must": bool(r.get("must", False)),
                    "label": str(r.get("label", "")).strip()[:120] or None, "field_label": FIELDS[f][1]})
    if errs:
        raise RuleError("; ".join(errs))
    return {"id": sid, "label": label, "description": str(raw.get("description", "")).strip()[:300],
            "buy_at": buy_at, "rules": out}


def rule_sets(st: Settings) -> list[dict]:
    """Saved sets first, then the starters (which you can copy and change)."""
    mine = []
    for f in sorted(_dir(st).glob("*.json")):
        try:
            mine.append({**check_set(json.loads(f.read_text())), "starter": False})
        except (RuleError, json.JSONDecodeError):
            continue
    return mine + [{**check_set(s), "starter": True} for s in STARTERS if s["id"] not in {m["id"] for m in mine}]


def save_set(st: Settings, raw: dict) -> dict:
    s = check_set(raw)
    if s["id"].startswith("starter_"):
        raise RuleError("id: starter sets can't be overwritten; save under a new name")
    body = {k: s[k] for k in ("id", "label", "description", "buy_at")}
    body["rules"] = [{k: r[k] for k in ("field", "op", "value", "weight", "must", "label") if r[k] is not None} for r in s["rules"]]
    write_text((_dir(st) / f"{s['id']}.json"), json.dumps(body, indent=2))
    return {**s, "starter": False}


def drop_set(st: Settings, sid: str) -> bool:
    p = _dir(st) / f"{sid}.json"
    if not _ID.match(sid) or not p.exists():
        return False
    p.unlink()
    return True


def find_set(st: Settings, sid: str) -> dict | None:
    return next((s for s in rule_sets(st) if s["id"] == sid), None)


def _rule_text(r: dict) -> str:
    from .screener.custom import FIELDS
    name = r["field_label"]
    if r["op"] == "==":
        return f"{name}: {'yes' if r['value'] else 'no'}"
    words = {">=": "at least", "<=": "at most", ">": "above", "<": "below",
             "crosses_above": "crosses above", "crosses_below": "crosses below"}[r["op"]]
    other = FIELDS[r["value"]][1] if isinstance(r["value"], str) else f"{r['value']:g}"
    return f"{name} {words} {other}"


def evaluate_rule(row: dict, r: dict) -> dict:
    """One rule on one stock: pass / fail / no data, today's value, and the gap to passing."""
    import pandas as pd

    from .screener.engine import condition_mask
    f, op, v = r["field"], r["op"], r["value"]
    cur = row.get(f)
    other = row.get(v) if isinstance(v, str) else v
    if cur is None or (isinstance(v, str) and other is None):
        status, gap = "missing", None
    else:
        ok = bool(condition_mask(pd.DataFrame([row]), f, op, v).iloc[0])
        status = "pass" if ok else "fail"
        gap = None
        if not ok and op in (">=", ">", "<=", "<") and isinstance(cur, (int, float)) and isinstance(other, (int, float)):
            gap = round(float(other) - float(cur), 4)          # + means it has to rise, - means fall
    target = None if isinstance(v, bool) else other
    return {**r, "text": r.get("label") or _rule_text(r), "status": status, "now": cur, "target": target, "gap": gap,
            "gap_pct": round(gap / abs(cur) * 100, 2) if gap is not None and cur not in (0, None) else None}


def rule_verdict(row: dict, rs: dict) -> dict:
    """The percent bar: weighted share of rules passing today, and Buy or Wait."""
    rules = [evaluate_rule(row, r) for r in rs["rules"]]
    total = sum(r["weight"] for r in rules)
    got = sum(r["weight"] for r in rules if r["status"] == "pass")
    pct = round(got / total * 100, 1) if total else 0.0
    must_fail = [r for r in rules if r["must"] and r["status"] != "pass"]
    missing = [r for r in rules if r["status"] == "missing"]
    buy = pct >= rs["buy_at"] and not must_fail
    if buy:
        why = f"{pct:.0f}% of your rules pass (you buy at {rs['buy_at']:.0f}%) and every must-pass rule passes."
    elif must_fail:
        why = f"Wait: must-pass rule{'s' if len(must_fail) > 1 else ''} not met: " + "; ".join(r["text"] for r in must_fail) + "."
    else:
        why = f"Wait: {pct:.0f}% pass, you buy at {rs['buy_at']:.0f}%."
    return {"set": {k: rs[k] for k in ("id", "label", "description", "buy_at")} | {"starter": rs.get("starter", False)},
            "percent": pct, "buy_at": rs["buy_at"], "verdict": "buy" if buy else "wait", "label": "Buy" if buy else "Wait",
            "reason": why, "passed": sum(1 for r in rules if r["status"] == "pass"), "total": len(rules),
            "missing": len(missing), "rules": rules,
            "next": [r["text"] for r in rules if r["status"] == "fail"][:5]}


def stock_verdict(st: Settings, symbol: str, set_id: str | None = None, draft: dict | None = None) -> dict:
    sym = symbol.strip().upper()
    row = stock_row(st, sym)
    if row is None:
        raise KeyError(sym)
    sets = rule_sets(st)
    rs = check_set(draft, need_id=False) if draft else (find_set(st, set_id) if set_id else (sets[0] if sets else None))
    return {"symbol": sym, "date": row.get("date"), "chart": chart_verdict(st, sym, row),
            "rules": rule_verdict(row, rs) if rs else None,
            "sets": [{k: s[k] for k in ("id", "label", "description", "buy_at", "starter")} for s in sets]}
