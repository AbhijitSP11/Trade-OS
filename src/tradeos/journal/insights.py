"""What the graded journal says so far: Claude's calibration, whether higher rule scores did better
in real life, and who was right when Claude and the rules disagreed.

Everything here reads the grades table (journal/grading.py) and never changes the journal.

  calibration   Claude's "beat the Nifty" forecasts grouped by the confidence it gave (50-60%,
                60-70%, ...): how often it was actually right in each group. A well calibrated
                forecaster is right about 80% of the time when it says 80%.
  score_bands   graded signals grouped by the rule score they had on the signal day: did 70+
                scores really beat the ones under 50? The live version of the rulebook backtest.
  agreement     Claude's call next to the rule verdict of that day (Buy / Buy candidate agree, Claude
                Buy but rules say Not worth it disagree, ...): average result in each group, and in
                disagreements, how often each side was right.
  latest_signals  the newest Claude signal per stock with its grade so far, for the Watchlist tab.

Small samples are flagged: under MIN_SAMPLE graded forecasts a group is shown but called too few.
"""
from __future__ import annotations

import pandas as pd

from ..config import Settings
from ..data.store import Store

MIN_SAMPLE = 10
CONF_BUCKETS = [(0.5, 0.6, "50-60%"), (0.6, 0.7, "60-70%"), (0.7, 0.8, "70-80%"), (0.8, 0.9, "80-90%"), (0.9, 1.01, "90-100%")]
SCORE_BANDS = [(0, 30, "0-30"), (30, 50, "30-50"), (50, 70, "50-70"), (70, 100.01, "70-100")]
STANCE = {"Buy candidate": "Buy", "Watch": "Hold", "Not worth it": "Avoid"}   # rule verdict -> the call it amounts to


def _graded(grades: pd.DataFrame, source: str | None = "claude", horizon: str | None = None) -> pd.DataFrame:
    if grades is None or grades.empty:
        return pd.DataFrame()
    g = grades[grades["status"] == "graded"]
    if source:
        g = g[g["source"] == source]
    if horizon:
        g = g[g["horizon"] == horizon]
    return g


def _mean(x: pd.Series) -> float | None:
    v = pd.to_numeric(x, errors="coerce").dropna()
    return None if v.empty else float(v.mean())


def _rate(x: pd.Series) -> float | None:
    v = x.dropna()
    return None if v.empty else float(v.astype(bool).mean() * 100)


def calibration(grades: pd.DataFrame, source: str = "claude") -> dict:
    """Stated confidence vs how often the beat/lag forecast came true, per horizon and overall."""
    g = _graded(grades, source)
    need = {"confidence", "beat_correct"}
    if g.empty or not need <= set(g.columns):
        return {"buckets": [], "graded": 0, "stated_pct": None, "actual_pct": None, "gap": None, "verdict": "no graded forecasts yet"}
    g = g.dropna(subset=["confidence", "beat_correct"])
    g = g.assign(confidence=pd.to_numeric(g["confidence"], errors="coerce")).dropna(subset=["confidence"])
    out = []
    for lo, hi, label in CONF_BUCKETS:
        x = g[(g["confidence"] >= lo) & (g["confidence"] < hi)]
        if x.empty:
            continue
        stated, actual = float(x["confidence"].mean() * 100), float(x["beat_correct"].astype(bool).mean() * 100)
        out.append({"bucket": label, "graded": int(len(x)), "stated_pct": stated, "actual_pct": actual,
                    "gap": actual - stated, "too_few": len(x) < MIN_SAMPLE,
                    "by_horizon": {h: {"graded": int(len(y)), "actual_pct": float(y["beat_correct"].astype(bool).mean() * 100)}
                                   for h, y in x.groupby("horizon")}})
    if g.empty:
        return {"buckets": [], "graded": 0, "stated_pct": None, "actual_pct": None, "gap": None, "verdict": "no graded forecasts yet"}
    stated, actual = float(g["confidence"].mean() * 100), float(g["beat_correct"].astype(bool).mean() * 100)
    gap = actual - stated
    if len(g) < MIN_SAMPLE:
        verdict = f"only {len(g)} graded forecasts: too few to judge calibration"
    elif gap <= -10:
        verdict = f"overconfident: says {stated:.0f}% on average, right {actual:.0f}% of the time"
    elif gap >= 10:
        verdict = f"underconfident: says {stated:.0f}% on average, right {actual:.0f}% of the time"
    else:
        verdict = f"roughly calibrated: says {stated:.0f}%, right {actual:.0f}%"
    return {"buckets": out, "graded": int(len(g)), "stated_pct": stated, "actual_pct": actual, "gap": gap, "verdict": verdict}


def _outcome_stats(x: pd.DataFrame) -> dict:
    return {"graded": int(len(x)), "avg_return_pct": _mean(x.get("return_pct", pd.Series(dtype=float))),
            "avg_excess_pct": _mean(x.get("excess_pct", pd.Series(dtype=float))),
            "beat_pct": None if "excess_pct" not in x else _rate(pd.to_numeric(x["excess_pct"], errors="coerce").dropna() > 0),
            "too_few": len(x) < MIN_SAMPLE}


def with_rule_verdicts(st: Settings, grades: pd.DataFrame) -> pd.DataFrame:
    """Journal grades plus the graded monthly rule verdicts of watched stocks, for the score bands."""
    from .grading import grade_rule_verdicts
    both = [x for x in (grades, grade_rule_verdicts(st)) if x is not None and not x.empty]
    return pd.concat(both, ignore_index=True) if both else pd.DataFrame()


def score_bands(grades: pd.DataFrame, source: str | None = None) -> dict:
    """Graded results grouped by the rule score and verdict each signal had on its day.
    One signal counts once per horizon. Default: every source, since the rule score is the same
    whoever made the call; the question is only whether high-scoring stocks did better."""
    g = _graded(grades, source)
    if g.empty or "rule_score" not in g:
        return {"bands": [], "verdicts": []}
    g = g.assign(rule_score=pd.to_numeric(g["rule_score"], errors="coerce"))
    # the same stock on the same day can carry signals from several sources: count it once
    g = g.drop_duplicates(["symbol", "date", "horizon"])
    bands, verdicts = [], []
    for h, x in g.groupby("horizon"):
        for lo, hi, label in SCORE_BANDS:
            y = x[(x["rule_score"] >= lo) & (x["rule_score"] < hi)]
            if not y.empty:
                bands.append({"horizon": h, "band": label, **_outcome_stats(y)})
        for v, y in x.groupby("rule_verdict"):
            verdicts.append({"horizon": h, "verdict": v, **_outcome_stats(y)})
    return {"bands": bands, "verdicts": verdicts}


def _rules_right(verdict: str | None, excess: float | None) -> bool | None:
    if excess is None or pd.isna(excess):
        return None
    if verdict == "Buy candidate":
        return excess > 0
    if verdict == "Not worth it":
        return excess < 0
    return None   # Watch is a "hold", not scored, like Claude's Hold


def agreement(grades: pd.DataFrame, source: str = "claude") -> dict:
    """Claude's call against the rule verdict of the same day, and who was right when they differed."""
    g = _graded(grades, source)
    if g.empty:
        return {"groups": [], "disagreements": []}
    g = g.copy()
    g["rule_call"] = g["rule_verdict"].map(STANCE)
    g["agree"] = g["rule_call"] == g["call"]
    groups = []
    for (h, call, rv), x in g.groupby(["horizon", "call", "rule_verdict"]):
        groups.append({"horizon": h, "claude": call, "rules": rv, "agree": bool(x["agree"].iloc[0]), **_outcome_stats(x)})
    dis = []
    for h, x in g[~g["agree"]].groupby("horizon"):
        ex = pd.to_numeric(x.get("excess_pct"), errors="coerce")
        claude = x.get("call_correct", pd.Series(index=x.index, dtype=object))
        rules = pd.Series([_rules_right(v, e) for v, e in zip(x["rule_verdict"], ex)], index=x.index, dtype=object)
        dis.append({"horizon": h, "graded": int(len(x)), "claude_right_pct": _rate(claude),
                    "rules_right_pct": _rate(rules), "too_few": len(x) < MIN_SAMPLE})
    return {"groups": groups, "disagreements": dis}


def latest_signals(st: Settings, source: str = "claude") -> dict[str, dict]:
    """Newest signal per stock from this source, with its shortest-horizon grade so far."""
    from .store import signals
    sigs = [s for s in signals(st) if s["source"] == source]
    if not sigs:
        return {}
    latest: dict[str, dict] = {}
    for s in sigs:                      # signals() is sorted by date, so the last one wins
        latest[s["symbol"]] = s
    g = Store(st.data_dir).read_table("grades")
    out = {}
    for sym, s in latest.items():
        row = {"signal_id": s["signal_id"], "date": s["date"], "call": s["call"], "price": s["price"],
               "entry": s.get("entry"), "stop": s.get("stop"), "target": s.get("target"),
               "rule_verdict_then": s.get("rule_verdict"), "rule_score_then": s.get("rule_score"),
               "status": None, "horizon": None, "return_pct": None, "excess_pct": None, "first_hit": None}
        if g is not None and not g.empty:
            mine = g[g["signal_id"] == s["signal_id"]]
            if not mine.empty:
                order = {"3m": 0, "6m": 1, "1y": 2}
                open_ = mine[mine["status"] == "open"]
                pick = (open_ if not open_.empty else mine).assign(o=lambda d: d["horizon"].map(order)).sort_values("o")
                r = pick.iloc[0 if not open_.empty else -1]
                hit = mine["first_hit"].dropna() if "first_hit" in mine else pd.Series(dtype=object)
                hit = [h for h in hit if h in ("target", "stop")]
                f = r.get("price_factor")
                if pd.notna(f) and f != 1:          # split or bonus since the signal: show today's scale
                    row.update({k: None if row[k] is None else round(row[k] * float(f), 2)
                                for k in ("price", "entry", "stop", "target")})
                row.update({"status": r["status"], "horizon": r["horizon"],
                            "return_pct": None if pd.isna(r.get("return_pct")) else float(r["return_pct"]),
                            "excess_pct": None if pd.isna(r.get("excess_pct")) else float(r["excess_pct"]),
                            "first_hit": hit[0] if hit else None})
        out[sym] = row
    return out


def quarterly_review(st: Settings) -> dict:
    """Everything /patterns needs in one place: scorecards, calibration, score bands, agreement,
    hits and misses with what changed, and pattern cards with their proof so far."""
    from .changes import cards, match_patterns, review_events
    from .grading import grade_all, scorecard
    g = grade_all(st)
    graded = 0 if g.empty else int((g["status"] == "graded").sum())
    return {"signals": 0 if g.empty else int(g["signal_id"].nunique()), "graded": graded,
            "scorecard": scorecard(g, "source") if not g.empty else [],
            "calibration": calibration(g), "score_bands": score_bands(with_rule_verdicts(st, g)), "agreement": agreement(g),
            "events": review_events(st) if not g.empty else [],
            "cards": cards(st), "matches_today": match_patterns(st),
            "note": "Under 10 graded forecasts in a group is too few to trust; the rulebook backtest "
                    "(tradeos rulebook-test) gives the bigger sample."}
