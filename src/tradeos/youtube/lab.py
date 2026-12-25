"""Test the strategies Gemini heard in videos, the same way as every other Trade OS strategy.

A video strategy is plain words ("buy on a close above the 52-week high with volume"). To test it:

  1. Rules. It is written as screener conditions over daily bars (the same fields as your saved
     screens), with a sort for when there are more candidates than free slots, and optionally the
     video's own exits. Gemini drafts them from the words; you check and edit them. Anything the
     rules cannot say (intraday, options, news, fundamentals) is listed, so you know what was left out.
  2. Test. The rules become per-stock daily signals and go through the same engine, costs, sizing,
     universe and held-back period as the built-in strategies: one in-sample backtest up to the
     held-back date (saved as a normal report), then walk-forward windows, then a verdict.
  3. Today. The stocks the rules pick on the latest close, which you can paper-buy.

Files:
  data/manual/yt_strategies/<id>.json   the rules (yours to edit; never overwritten by a re-read video)
  store/yt_strategy_tests/<id>.json     the latest test result, with a hash of the rules it used
"""
from __future__ import annotations

import hashlib
import json
import re
from dataclasses import replace
from datetime import datetime, timezone

import numpy as np
import pandas as pd

from ..config import Settings
from ..data.sessions import today_ist
from ..data.store import Store
from ..screener.custom import FIELDS as SCREEN_FIELDS, TODAY_ONLY
from ..screener.indicators import crossed_above, macd, rsi, sma
from ..files import write_text

# The screen fields that can be computed for every past day from prices alone. Support/resistance
# fields are today-only (swing search per day would be slow), so the lab leaves them out.
LEVEL_FIELDS = ("support", "resistance", "support_dist_pct", "resistance_dist_pct", "support_touches",
                "near_support", "near_resistance", "level_stop_pct")
FIELDS = {k: v for k, v in SCREEN_FIELDS.items() if k not in ("in_portfolio", "in_nifty500", *LEVEL_FIELDS, *TODAY_ONLY)}
OPS = (">=", "<=", ">", "<", "==")
EXIT_KEYS = {"stop_pct": (0.01, 0.5), "target_pct": (0.01, 3.0), "time_exit_trading_days": (1, 750)}
MIN_TRADES = 20          # fewer trades than this cannot say anything


class LabError(ValueError):
    pass


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _rules_dir(st: Settings):
    d = Store(st.data_dir).manual / "yt_strategies"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _tests_dir(st: Settings):
    d = Store(st.data_dir).store / "yt_strategy_tests"
    d.mkdir(parents=True, exist_ok=True)
    return d


_ID = re.compile(r"^[A-Za-z0-9_-]{11}-\d{1,3}$")


def check_id(sid: str) -> str:
    if not _ID.match(sid or ""):
        raise LabError("not a video strategy id (VIDEOID-N)")
    return sid


# ---- the strategies heard in videos --------------------------------------------------------

def heard(st: Settings) -> list[dict]:
    """Every strategy Gemini found, newest video first, with an id of video id + its position."""
    from .store import extraction, videos
    vd = videos(st)
    out = []
    for v in vd[vd["status"] == "done"].sort_values("published", ascending=False, na_position="last").to_dict(orient="records"):
        ex = extraction(st, v["video_id"]) or {}
        for n, s in enumerate(ex.get("strategies", [])):
            out.append({"id": f"{v['video_id']}-{n}", "name": s.get("name") or f"Strategy {n + 1}",
                        "rules_text": s.get("rules", ""), "timeframe": s.get("timeframe", ""), "video_id": v["video_id"],
                        "title": v["title"], "channel_title": v["channel_title"], "published": v["published"]})
    return out


def _heard_one(st: Settings, sid: str) -> dict:
    hit = next((h for h in heard(st) if h["id"] == sid), None)
    if hit is None:
        raise LabError("no strategy with that id in the videos read so far")
    return hit


# ---- rules -----------------------------------------------------------------------------------

def check_rules(raw: dict) -> dict:
    """Validate and normalise a rules definition; raise LabError listing every problem."""
    errs: list[str] = []
    conds = raw.get("conditions") or []
    if not isinstance(conds, list) or not conds:
        errs.append("at least one condition is needed")
        conds = []
    out = []
    for i, c in enumerate(conds, 1):
        if not isinstance(c, dict):
            errs.append(f"condition {i}: not a condition")
            continue
        f, op = c.get("field"), c.get("op")
        if f not in FIELDS:
            errs.append(f"condition {i}: unknown field {f!r}")
            continue
        if op not in OPS:
            errs.append(f"condition {i}: comparison must be one of {' '.join(OPS)}")
            continue
        kind = FIELDS[f][0]
        vf = c.get("value_field")
        if vf not in (None, ""):
            if vf not in FIELDS or FIELDS[vf][0] != "num" or kind != "num":
                errs.append(f"condition {i}: {f} can only be compared with another number field")
                continue
            out.append({"field": f, "op": op, "value_field": vf})
            continue
        v = c.get("value")
        if kind == "bool":
            if isinstance(v, str) and v.lower() in ("true", "false", "yes", "no"):
                v = v.lower() in ("true", "yes")
            if op != "==" or not isinstance(v, bool):
                errs.append(f"condition {i}: {f} is yes/no: use == with yes or no")
                continue
            out.append({"field": f, "op": "==", "value": v})
            continue
        try:
            if isinstance(v, bool):
                raise ValueError
            v = float(v)
        except (TypeError, ValueError):
            errs.append(f"condition {i}: {f} needs a number")
            continue
        out.append({"field": f, "op": op, "value": v})
    sort = raw.get("sort") or "volume_ratio"
    if sort not in FIELDS or FIELDS[sort][0] != "num":
        errs.append(f"sort: {sort!r} is not a number field")
    exits = raw.get("exits") or None
    if exits:
        clean = {}
        for k, (lo, hi) in EXIT_KEYS.items():
            if exits.get(k) in (None, ""):
                continue
            try:
                x = float(exits[k])
            except (TypeError, ValueError):
                errs.append(f"exit {k}: needs a number")
                continue
            if not lo <= x <= hi:
                errs.append(f"exit {k}: {x:g} is outside {lo:g} to {hi:g}")
                continue
            clean[k] = int(x) if k == "time_exit_trading_days" else x
        exits = clean or None
    if errs:
        raise LabError("; ".join(errs))
    return {"conditions": out, "sort": sort, "descending": bool(raw.get("descending", True)), "exits": exits,
            "assumptions": [str(a)[:300] for a in (raw.get("assumptions") or []) if str(a).strip()][:10],
            "cannot_test": str(raw.get("cannot_test") or "")[:500], "checked": bool(raw.get("checked", False))}


def rules_hash(rules: dict) -> str:
    keep = {k: rules.get(k) for k in ("conditions", "sort", "descending", "exits")}
    return hashlib.sha256(json.dumps(keep, sort_keys=True).encode()).hexdigest()[:12]


def get_rules(st: Settings, sid: str) -> dict | None:
    p = _rules_dir(st) / f"{check_id(sid)}.json"
    return json.loads(p.read_text()) if p.exists() else None


def save_rules(st: Settings, sid: str, raw: dict, drafted_by: str = "you") -> dict:
    h = _heard_one(st, check_id(sid))
    rules = check_rules(raw)
    old = get_rules(st, sid) or {}
    doc = {**rules, "id": sid, "name": h["name"], "rules_text": h["rules_text"], "video_id": h["video_id"],
           "drafted_by": drafted_by if drafted_by != "you" or not old else old.get("drafted_by", "you"),
           "edited_by_you": drafted_by == "you", "updated": _now()}
    write_text((_rules_dir(st) / f"{sid}.json"), json.dumps(doc, indent=1))
    return doc


DRAFT_PROMPT = """You turn a stock-trading strategy described in words into rules a daily backtester can run on
NSE stocks. Use ONLY these fields, computed from daily prices up to that day's close:
{fields}

Answer with ONE JSON object, no other text:
{{
  "conditions": [{{"field": "<field>", "op": ">= | <= | > | < | ==", "value": <number or true/false>}}
                 or {{"field": "<number field>", "op": ">", "value_field": "<another number field>"}}],
  "sort": "<number field that ranks candidates, best first>",
  "descending": true or false,
  "exits": {{"stop_pct": 0.07, "target_pct": 0.2, "time_exit_trading_days": 40}} or null,
  "assumptions": ["each place you had to choose a number or a reading the words did not give"],
  "cannot_test": "what in the strategy these fields cannot express (intraday timing, options, news, fundamentals...), or ''"
}}
Rules: yes/no fields only take == true or false. Percent fields are in percent (5 means 5%). Exits are
fractions (0.07 = 7%) and only when the strategy states them; otherwise null. Keep it to what the words
say: do not add filters of your own. Liquidity and price floors are added by the system.

Strategy name: {name}
Timeframe: {timeframe}
The strategy in words: {text}"""


def draft_rules(st: Settings, sid: str, http=None) -> dict:
    """Ask Gemini to write the rules for a video strategy. Saved unchecked, for you to read and edit."""
    from . import sources
    from .store import keys, settings as yt_settings
    h = _heard_one(st, check_id(sid))
    _, gk = keys()
    if not gk:
        raise LabError("GEMINI_API_KEY is not set: write the rules yourself, or add the key")
    fields = "\n".join(f"- {k} ({'yes/no' if t == 'bool' else 'number'}): {d}" for k, (t, d) in FIELDS.items())
    prompt = DRAFT_PROMPT.format(fields=fields, name=h["name"], timeframe=h["timeframe"] or "not said", text=h["rules_text"])
    try:
        raw, _ = sources.gemini_text(prompt, gk, yt_settings(st)["gemini_model"], http=http or sources.requests)
    except sources.SourceError as e:
        from .store import explain_error
        raise LabError(explain_error(str(e))) from e
    if not isinstance(raw, dict):
        raise LabError("Gemini's answer was not a set of rules; write them yourself")
    try:
        return save_rules(st, sid, {**raw, "checked": False}, drafted_by="gemini")
    except LabError as e:
        # Keep what can be kept: drop the conditions that failed, say so in the assumptions.
        good = []
        for c in raw.get("conditions") or []:
            try:
                check_rules({"conditions": [c], "sort": "volume_ratio"})
                good.append(c)
            except LabError:
                continue
        if not good:
            raise LabError(f"Gemini's rules did not check out ({e}); write them yourself") from e
        fixed = {**raw, "conditions": good, "sort": raw.get("sort") if raw.get("sort") in FIELDS else "volume_ratio",
                 "exits": None if "exit" in str(e) else raw.get("exits"),
                 "assumptions": list(raw.get("assumptions") or []) + [f"Some of Gemini's draft was dropped: {e}"], "checked": False}
        return save_rules(st, sid, fixed, drafted_by="gemini")


def describe(rules: dict) -> list[str]:
    """Each condition in words, for the page and the CLI."""
    words = {">=": "at least", "<=": "at most", ">": "above", "<": "below", "==": "is"}
    plain = lambda f: re.sub(r", (Rs|%|0-100)$", "", FIELDS.get(f, ("", f))[1])  # noqa: E731
    out = []
    for c in rules.get("conditions", []):
        name = plain(c["field"])
        if c.get("value_field"):
            out.append(f"{name} {words[c['op']]} the {plain(c['value_field'])}")
        elif isinstance(c.get("value"), bool):
            out.append(f"{name}: {'yes' if c['value'] else 'no'}")
        else:
            unit = "%" if FIELDS[c["field"]][1].endswith(", %") else ""
            out.append(f"{name} {words[c['op']]} {c['value']:g}{unit}")
    return out


# ---- every field for every past day ---------------------------------------------------------

def _days_since(flag: pd.Series) -> pd.Series:
    pos = pd.Series(np.arange(len(flag), dtype=float), index=flag.index)
    last = pos.where(flag.fillna(False).astype(bool)).ffill()
    return pos - last


def _yn(flag: pd.Series, needs: pd.Series) -> pd.Series:
    """A yes/no field that is unknown (not no) while the average it needs is not ready yet."""
    return flag.astype("boolean").mask(needs.isna())


def field_frame(bars: pd.DataFrame) -> pd.DataFrame:
    """The screen fields for every day of one stock (row T uses rows up to T only), indexed by date.
    Same definitions as screener.engine.snapshots_at, computed as whole series."""
    d = bars.sort_values("date").set_index("date")
    c, h, l, v = d["close"].astype(float), d["high"].astype(float), d["low"].astype(float), d["volume"].astype(float)
    s20, s50, s200 = sma(c, 20), sma(c, 50), sma(c, 200)
    r = rsi(c)
    ml, ms, mh = macd(c)
    vavg = v.shift(1).rolling(20, min_periods=20).mean()
    hi52, lo52 = h.rolling(252, min_periods=1).max(), l.rolling(252, min_periods=1).min()
    ret = lambda n: (c / c.shift(n) - 1) * 100  # noqa: E731
    f = pd.DataFrame({
        "close": c, "day_pct": ret(1), "ret_1w": ret(5), "ret_1m": ret(21), "ret_3m": ret(63), "ret_1y": ret(252),
        "sma20": s20, "sma50": s50, "sma200": s200,
        "above_sma20": _yn(c > s20, s20), "above_sma50": _yn(c > s50, s50), "above_sma200": _yn(c > s200, s200),
        "sma200_rising": _yn(s200 > s200.shift(20), s200.shift(20)),
        "golden_cross_days": _days_since(crossed_above(s50, s200)), "death_cross_days": _days_since(crossed_above(s200, s50)),
        "rsi14": r, "rsi14_prev": r.shift(1), "macd": ml, "macd_signal": ms, "macd_hist": mh, "macd_above_signal": _yn(mh > 0, mh),
        "macd_cross_days": _days_since(crossed_above(ml, ms)), "volume": v, "volume_ratio": v / vavg.replace(0, np.nan),
        "traded_value_cr": (c * v).rolling(20, min_periods=1).mean() / 1e7, "high_52w": hi52, "low_52w": lo52,
        "from_52w_high_pct": (c / hi52 - 1) * 100, "from_52w_low_pct": (c / lo52 - 1) * 100,
        "breakout_55": _yn(c > (hi55 := c.shift(1).rolling(55, min_periods=55).max()), hi55),
        "breakout_20": _yn(c > (hi20 := c.shift(1).rolling(20, min_periods=20).max()), hi20),
        "range_10_pct": (h.rolling(10).max() / l.rolling(10).min() - 1) * 100,
    })
    return f


def _cond(f: pd.DataFrame, c: dict) -> pd.Series:
    a = f[c["field"]]
    if isinstance(c.get("value"), bool):
        return (a.astype("boolean") == c["value"]).fillna(False).astype(bool)
    b = f[c["value_field"]] if c.get("value_field") else c["value"]
    a = a.astype(float)
    res = {">=": a >= b, "<=": a <= b, ">": a > b, "<": a < b, "==": a == b}[c["op"]]
    return res.fillna(False).astype(bool)


def compute_rule_signals(rules: dict, prices: dict[str, pd.DataFrame], base, universe=None) -> dict[str, pd.DataFrame]:
    """Per-symbol frames (date index) with `signal` and `score`, like backtest.strategies."""
    out = {}
    for s, df in prices.items():
        if df is None or df.empty:
            continue
        f = field_frame(df)
        sig = pd.Series(np.arange(len(f)) >= 29, index=f.index)     # the screener needs 30 bars first
        for c in rules["conditions"]:
            sig &= _cond(f, c)
        liquid = (f["traded_value_cr"] >= base.min_avg_traded_value_cr) & (f["close"] >= base.min_price)
        sig &= liquid.fillna(False)
        score = f[rules["sort"]].astype(float)
        score = (score if rules.get("descending", True) else -score).fillna(0.0)
        out[s] = pd.DataFrame({"signal": sig.astype(bool), "score": score})
    return out


# ---- the test --------------------------------------------------------------------------------

def _verdict(ins: dict, oos: dict | None, windows: list[dict]) -> tuple[str, list[str]]:
    trades = ins.get("trades") or 0
    if trades < MIN_TRADES:
        return "too_few", [f"Only {trades} trades in the whole test: too few to tell skill from luck (need {MIN_TRADES}+)."]
    why = []
    cagr, bench, sharpe = ins.get("cagr_pct"), ins.get("benchmark_cagr_pct"), ins.get("sharpe")
    beat = cagr is not None and (cagr > bench if bench is not None else cagr > 0)
    why.append(f"{'Beat' if beat else 'Did not beat'} {'Nifty 50' if bench is not None else 'zero'}: "
               f"{cagr if cagr is not None else '–'}% a year vs {bench if bench is not None else 0}%.")
    good_sharpe = sharpe is not None and sharpe >= 0.5
    why.append(f"Sharpe {sharpe if sharpe is not None else '–'} ({'0.5 or more' if good_sharpe else 'under 0.5'}).")
    tested = [w for w in windows if w.get("test_return_pct") is not None]
    up = sum(1 for w in tested if w["test_return_pct"] > 0)
    steady = bool(tested) and up / len(tested) >= 0.6
    if tested:
        why.append(f"Made money in {up} of {len(tested)} walk-forward periods ({'steady' if steady else 'patchy'}).")
    if oos and oos.get("cagr_pct") is not None:
        why.append(f"Walk-forward periods together: {oos['cagr_pct']}% a year, worst fall {oos.get('max_drawdown_pct')}%.")
    if beat and good_sharpe and steady:
        return "passed", why
    if (cagr or 0) > 0 and (beat or steady):
        return "mixed", why
    return "failed", why


def todays_picks(signals: dict[str, pd.DataFrame], limit: int = 10) -> dict:
    last = max((df.index.max() for df in signals.values() if not df.empty), default=None)
    if last is None:
        return {"date": None, "symbols": []}
    rows = [(s, float(df.loc[last, "score"])) for s, df in signals.items() if last in df.index and bool(df.loc[last, "signal"])]
    rows.sort(key=lambda x: -x[1])
    return {"date": str(pd.Timestamp(last).date()), "symbols": [s for s, _ in rows[:limit]], "count": len(rows)}


def run_test(st: Settings, sid: str, start: str = "2017-01-01", end: str | None = None, demo: bool = False,
             universe_mode: str = "pit", progress=print) -> dict:
    """Backtest the rules in-sample up to the held-back date, then walk-forward, then a verdict."""
    from ..backtest.metrics import summarize
    from ..backtest.strategy import ScreenConfig
    from ..research import holdout_start, research_settings, walk_forward, windows
    from ..runs import _demo_inputs, _real_inputs, _save, build_backtester
    rules = get_rules(st, check_id(sid))
    if not rules:
        raise LabError("write or draft the rules first")
    progress("loading prices")
    if demo:
        prices, universe, divs, bench = _demo_inputs()
        notes = ["SYNTHETIC DATA. Random walks, not real stocks. This only shows the test works."]
    else:
        prices, universe, divs, bench, notes = _real_inputs(st, universe_mode)
    stx = st if not rules.get("exits") else replace(st, raw={**st.raw, "exits": {**st.section("exits"), **rules["exits"]}})
    base = ScreenConfig.from_settings(st.section("screen"), st.section("universe"))
    h = holdout_start(st)
    end_ts = pd.Timestamp(end) if end else pd.Timestamp(today_ist())
    pre_end = min(end_ts, h - pd.Timedelta(days=1))
    s0 = pd.Timestamp(start)
    if pre_end <= s0:
        raise LabError(f"nothing to test before the held-back date {h.date()}: pick an earlier start")
    progress("turning the rules into daily signals")
    sig = compute_rule_signals(rules, prices, base, universe)
    progress("backtesting")
    res = build_backtester(stx, prices, universe, divs, signals=sig).run(s0, pre_end)
    notes = notes + [f"Video strategy '{rules['name']}' ({sid}); rules {rules_hash(rules)}.",
                     f"Held-back period from {h.date()} not used."]
    report = _save(stx, res, bench, notes, f"yt-{sid}{'-demo' if demo else ''}",
                   {"start": str(s0.date()), "end": str(pre_end.date()), "universe": "pit" if demo else universe_mode,
                    "strategy": f"youtube:{sid}", "strategy_params": {"rules": rules_hash(rules)}, "synthetic": demo,
                    "used_holdout": False})
    ins = summarize(res.equity, res.trades, bench, slippage_bps=float(st.section("execution").get("slippage_bps", 0)))
    progress("walk-forward")
    rs = research_settings(st)
    wins = windows(s0, pre_end, int(rs["train_years"]), int(rs["test_months"]))
    eq = res.equity.assign(date=pd.to_datetime(res.equity["date"]))
    wf = walk_forward([{"params": {"rules": rules_hash(rules)}, "equity": eq, "trades": res.trades}], wins)
    verdict, why = _verdict(ins, wf["oos"], wf["windows"])
    ex = stx.section("exits")
    out = {"id": sid, "tested_at": _now(), "rules_hash": rules_hash(rules), "rules_checked": bool(rules.get("checked")),
           "synthetic": demo, "report": report.name, "start": str(s0.date()), "end": str(pre_end.date()),
           "holdout_start": str(h.date()),
           "exits": {"stop_pct": ex.get("stop_pct"), "target_pct": ex.get("target_pct"),
                     "time_exit_trading_days": ex.get("time_exit_trading_days"), "from_video": bool(rules.get("exits"))},
           "summary": {k: ins.get(k) for k in ("cagr_pct", "total_return_pct", "benchmark_cagr_pct", "max_drawdown_pct",
                                              "sharpe", "trades", "win_rate_pct", "expectancy_pct", "avg_exposure_pct")},
           "walk_forward": {"windows": [{"test": w["test"], "return_pct": w["test_return_pct"], "trades": w["test_trades"]}
                                        for w in wf["windows"]], "oos": wf["oos"]},
           "verdict": verdict, "why": why, "today": todays_picks(sig)}
    write_text((_tests_dir(st) / f"{sid}.json"), json.dumps(out, indent=1, default=str))
    return out


def get_result(st: Settings, sid: str) -> dict | None:
    p = _tests_dir(st) / f"{check_id(sid)}.json"
    return json.loads(p.read_text()) if p.exists() else None


VERDICT_TEXT = {"passed": "Passed: beat Nifty, Sharpe 0.5+, steady across periods. Worth paper trading.",
                "mixed": "Mixed: made money but not convincingly. Paper trade small, if at all.",
                "failed": "Failed: did not make money, or worse than holding Nifty.",
                "too_few": "Too few trades to judge."}


def overview(st: Settings) -> dict:
    """Every heard strategy with its rules (if any) and latest result (marked stale if the rules changed)."""
    items = []
    for hd in heard(st):
        r = get_rules(st, hd["id"])
        t = get_result(st, hd["id"])
        items.append({**hd, "rules": r, "rules_words": describe(r) if r else [],
                      "result": t, "stale": bool(r and t and t["rules_hash"] != rules_hash(r))})
    return {"items": items, "fields": [{"id": k, "kind": t, "label": d} for k, (t, d) in FIELDS.items()],
            "ops": list(OPS), "verdict_text": VERDICT_TEXT, "exits": st.section("exits"), "min_trades": MIN_TRADES}
