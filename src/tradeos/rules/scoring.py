"""Score every stock against the rulebook and give it a verdict.

Pure arithmetic: the same data and the same rulebook always give the same score, and every point
is shown. The verdict is mechanical:

  Not worth it   a disqualifier is true, a filter fails, or the score is below watch_min
  Buy candidate  score >= buy_min, every filter and score rule had data, no disqualifier
  Watch          everything in between (including a high score with missing data)

A Buy candidate is a stock your rules like. Nothing is bought: paper trades are opened by you.
"""
from __future__ import annotations

import json

import numpy as np
import pandas as pd

from ..config import Settings
from .fundamentals import load_fundamentals
from .rulebook import Rulebook

BUY, WATCH, AVOID = "Buy candidate", "Watch", "Not worth it"
VERDICTS = (BUY, WATCH, AVOID)


def _status(ok: bool | None, yes: str = "pass", no: str = "fail") -> str:
    return "missing" if ok is None else (yes if ok else no)


def evaluate(row: dict, rb: Rulebook) -> dict:
    """Score one stock. row: screener fields plus fundamentals for that stock."""
    filters = [{"id": r.id, "label": r.label, "rule": r.describe(), "value": row.get(r.field),
                "status": _status(r.check(row.get(r.field)))} for r in rb.filters]
    scores = []
    earned = 0.0
    for r in rb.scores:
        ok = r.check(row.get(r.field))
        pts = r.points if ok else 0.0
        earned += pts
        scores.append({"id": r.id, "group": r.group, "label": r.label, "rule": r.describe(),
                       "value": row.get(r.field), "points": r.points, "earned": pts, "status": _status(ok)})
    disq = [{"id": r.id, "label": r.label, "rule": r.describe(), "value": row.get(r.field),
             "status": _status(r.check(row.get(r.field)), yes="hit", no="clear")} for r in rb.disqualifiers]

    total = rb.total_points
    score = round(100 * earned / total, 1) if total else 0.0
    missing_score = sum(s["points"] for s in scores if s["status"] == "missing")
    failed = [f["label"] for f in filters if f["status"] == "fail"]
    missing = [x["label"] for x in (*filters, *scores) if x["status"] == "missing"]
    hits = [d["label"] for d in disq if d["status"] == "hit"]
    passes = not failed and (rb.verdict["missing_data"] == "include" or not any(f["status"] == "missing" for f in filters))
    incomplete = bool(missing)
    v = rb.verdict
    if hits:
        verdict, reason = AVOID, f"Disqualified: {hits[0]}"
    elif failed:
        verdict, reason = AVOID, f"Fails filter: {failed[0]}"
    elif score >= v["buy_min"] and not incomplete:
        verdict, reason = BUY, f"Score {score:g} of 100, all data present, no disqualifier"
    elif score >= v["watch_min"]:
        verdict = WATCH
        reason = (f"Score {score:g} would qualify, but data is missing: {missing[0]}"
                  if score >= v["buy_min"] else f"Score {score:g}, below the Buy line of {v['buy_min']}")
    elif incomplete and missing_score:
        pts = round(100 * missing_score / total)
        verdict, reason = AVOID, (f"Score {score:g}, below the Watch line of {v['watch_min']}; "
                                  f"{pts:g} points had no data (add data/manual/fundamentals.csv)")
    else:
        verdict, reason = AVOID, f"Score {score:g}, below the Watch line of {v['watch_min']}"
    return {
        "score": score,
        "score_if_complete": round(100 * (earned + missing_score) / total, 1) if total else 0.0,
        "verdict": verdict, "reason": reason, "passes_filters": passes, "incomplete": incomplete,
        "disqualified": bool(hits), "missing": missing,
        "filters": filters, "scores": scores, "disqualifiers": disq,
    }


def _clean(v):
    if isinstance(v, (np.bool_,)):
        return bool(v)
    if isinstance(v, (np.integer,)):
        return int(v)
    if isinstance(v, (float, np.floating)):
        return None if np.isnan(v) else float(v)
    return v


def scoring_frame(st: Settings, screen: pd.DataFrame) -> pd.DataFrame:
    """The screener table with the fundamentals columns joined on, in place of the ones the screen was stored with."""
    if screen.empty:
        return screen
    fund = load_fundamentals(st)
    return screen.drop(columns=[c for c in fund.columns if c != "symbol" and c in screen]).merge(fund, on="symbol", how="left")


def score_all(st: Settings, rb: Rulebook, screen: pd.DataFrame | None = None) -> pd.DataFrame:
    """One row per stock: score, verdict, flags, and the breakdown as JSON."""
    if screen is None:
        from ..screener.engine import cached_screen
        screen = cached_screen(st)
    df = scoring_frame(st, screen)
    if df.empty:
        return pd.DataFrame()
    out = []
    for row in df.to_dict(orient="records"):
        row = {k: _clean(v) for k, v in row.items()}
        e = evaluate(row, rb)
        out.append({
            "symbol": row["symbol"], "date": row.get("date"), "close": row.get("close"),
            "company": row.get("company") or "", "sector": row.get("sector"),
            "score": e["score"], "score_if_complete": e["score_if_complete"], "verdict": e["verdict"],
            "reason": e["reason"], "passes_filters": e["passes_filters"], "incomplete": e["incomplete"],
            "disqualified": e["disqualified"], "rulebook": rb.label,
            "breakdown": json.dumps({k: e[k] for k in ("filters", "scores", "disqualifiers", "missing")}, default=_clean),
        })
    return pd.DataFrame(out)


def params_of(row: dict) -> str:
    """Every measurable field of a stock on a day, as JSON: the daily snapshot that later lets
    Trade OS see which numbers changed before a stock hit its target or missed a forecast."""
    keep = {k: _clean(v) for k, v in row.items()
            if k not in ("symbol", "date", "company", "sector", "trend") and not isinstance(v, str)}
    return json.dumps({k: v for k, v in keep.items() if v is not None}, sort_keys=True)
