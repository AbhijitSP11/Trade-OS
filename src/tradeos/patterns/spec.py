"""Chart patterns written as numbers, so a pattern seen on a chart can be searched in stored candles.

A pattern is a short run of candles (oldest first), each described by proportions rather than
prices, plus optional context before it. Every limit is a [min, max] range; null leaves a side open.

{
  "name": "Hammer after a pullback",
  "direction": "bullish",                     # bullish | bearish | neutral: what the pattern is meant to say
  "description": "...", "source": "where it came from (e.g. a screenshot of TITAN, 2026-11)",
  "context": {
    "trend_before": {"bars": 10, "return_pct": [-15, -3]},   # move over the bars just before the pattern
    "close_vs_sma": {"period": 50, "pct": [-8, 2]},           # last close before the pattern vs its average
    "from_52w_high_pct": [-25, -5]                            # last candle's close vs the 52-week high
  },
  "candles": [
    {"color": "red", "body_pct": [50, 100], "size_vs_avg": [1.0, null]},
    {"color": "green", "body_pct": [10, 35], "lower_wick_pct": [55, 90], "upper_wick_pct": [0, 15],
     "change_pct": [-1, 3], "volume_vs_avg": [1.2, null]}
  ]
}

Candle fields (all optional):
  color            green (close > open), red, doji (body under 10% of range) or any
  body_pct         body as % of the high-low range
  upper_wick_pct   upper wick as % of range;  lower_wick_pct the same for the lower wick
  size_vs_avg      high-low range / average range of the 20 bars before the pattern
  change_pct       close vs previous close, %
  gap_pct          open vs previous close, %
  volume_vs_avg    volume / average volume of the 20 bars before the pattern
  close_vs_prev_body   where the close sits against the previous candle's body: 0 = its bottom, 100 = its top
                       (above 100 = closed above it), e.g. [50, null] = closed above the middle
  engulfs_prev     true: this body covers the previous candle's whole body
  inside_prev      true: high and low inside the previous candle's range

Matching uses only the bars up to the pattern's last candle. What followed is the close 5, 10 and 20
sessions later; the track record uses only outcomes before the held-back period, found on the first
70% of those dates and checked on the rest (the same test as the built-in candle patterns).
"""
from __future__ import annotations

import json
import re

import numpy as np
import pandas as pd

from ..backtest.significance import by_month, month_t
from .candles import MIN_MONTHS, holds_up

HORIZONS = (5, 10, 20)
COLORS = {"green", "red", "doji", "any"}
RANGE_FIELDS = {"body_pct", "upper_wick_pct", "lower_wick_pct", "size_vs_avg", "change_pct", "gap_pct",
                "volume_vs_avg", "close_vs_prev_body"}
BOOL_FIELDS = {"engulfs_prev", "inside_prev"}
MAX_CANDLES = 12


class SpecError(ValueError):
    """The pattern cannot be used as written; the message says what to fix."""


def _range(v, where: str) -> list[float | None]:
    if not (isinstance(v, (list, tuple)) and len(v) == 2):
        raise SpecError(f"{where} must be [min, max] (use null for an open side)")
    lo, hi = (None if x is None else float(x) for x in v)
    if lo is None and hi is None:
        raise SpecError(f"{where}: give at least one of min or max")
    if lo is not None and hi is not None and lo > hi:
        raise SpecError(f"{where}: min {lo} is above max {hi}")
    return [lo, hi]


def slug(name: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
    return s[:60] or "pattern"


def parse_spec(raw) -> dict:
    """Check a pattern (dict or JSON text) and return it in a clean shape. Raises SpecError."""
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except ValueError as e:
            raise SpecError(f"not valid JSON: {e}") from e
    if not isinstance(raw, dict):
        raise SpecError("a pattern is a JSON object")
    name = str(raw.get("name", "")).strip()
    if not name:
        raise SpecError("name is required")
    direction = str(raw.get("direction", "neutral")).lower()
    if direction not in ("bullish", "bearish", "neutral"):
        raise SpecError("direction must be bullish, bearish or neutral")
    candles = raw.get("candles")
    if not isinstance(candles, list) or not 1 <= len(candles) <= MAX_CANDLES:
        raise SpecError(f"candles must be a list of 1 to {MAX_CANDLES} candles, oldest first")
    out_c = []
    for i, c in enumerate(candles, 1):
        if not isinstance(c, dict):
            raise SpecError(f"candle {i} must be an object")
        unknown = set(c) - RANGE_FIELDS - BOOL_FIELDS - {"color", "note"}
        if unknown:
            raise SpecError(f"candle {i}: unknown field(s) {', '.join(sorted(unknown))}")
        color = str(c.get("color", "any")).lower()
        if color not in COLORS:
            raise SpecError(f"candle {i}: color must be one of {', '.join(sorted(COLORS))}")
        cc = {"color": color, "note": str(c.get("note", ""))}
        for k in RANGE_FIELDS & set(c):
            if c[k] is not None:
                cc[k] = _range(c[k], f"candle {i} {k}")
        for k in BOOL_FIELDS & set(c):
            if c[k] is not None:
                if not isinstance(c[k], bool):
                    raise SpecError(f"candle {i} {k} must be true or false")
                if i == 1:
                    raise SpecError(f"candle 1 {k}: the first candle has no previous candle in the pattern")
                cc[k] = c[k]
        if i == 1 and "close_vs_prev_body" in cc:
            raise SpecError("candle 1 close_vs_prev_body: the first candle has no previous candle in the pattern")
        out_c.append(cc)
    ctx_in = raw.get("context") or {}
    if not isinstance(ctx_in, dict):
        raise SpecError("context must be an object")
    unknown = set(ctx_in) - {"trend_before", "close_vs_sma", "from_52w_high_pct"}
    if unknown:
        raise SpecError(f"context: unknown field(s) {', '.join(sorted(unknown))}")
    ctx = {}
    if ctx_in.get("trend_before"):
        t = ctx_in["trend_before"]
        bars = int(t.get("bars", 10))
        if not 2 <= bars <= 120:
            raise SpecError("context trend_before bars must be 2 to 120")
        ctx["trend_before"] = {"bars": bars, "return_pct": _range(t.get("return_pct"), "context trend_before return_pct")}
    if ctx_in.get("close_vs_sma"):
        t = ctx_in["close_vs_sma"]
        period = int(t.get("period", 50))
        if not 5 <= period <= 200:
            raise SpecError("context close_vs_sma period must be 5 to 200")
        ctx["close_vs_sma"] = {"period": period, "pct": _range(t.get("pct"), "context close_vs_sma pct")}
    if ctx_in.get("from_52w_high_pct") is not None:
        ctx["from_52w_high_pct"] = _range(ctx_in["from_52w_high_pct"], "context from_52w_high_pct")
    if not any(len(c) > 2 or c["color"] != "any" for c in out_c) and not ctx:
        raise SpecError("the pattern has no conditions: it would match every day")
    return {"name": name, "slug": slug(name), "direction": direction, "description": str(raw.get("description", "")),
            "source": str(raw.get("source", "")), "context": ctx, "candles": out_c}


def _in(x: np.ndarray, r: list[float | None]) -> np.ndarray:
    m = np.isfinite(x)
    if r[0] is not None:
        m &= x >= r[0]
    if r[1] is not None:
        m &= x <= r[1]
    return m


def matches(bars: pd.DataFrame, spec: dict) -> np.ndarray:
    """True at index t when the pattern's last candle is bar t."""
    n = len(spec["candles"])
    o, h, l, c = (bars[k].astype(float).to_numpy() for k in ("open", "high", "low", "close"))
    v = bars["volume"].astype(float).to_numpy() if "volume" in bars else np.full(len(c), np.nan)
    N = len(c)
    if N < n + 21:
        return np.zeros(N, bool)
    s = pd.Series
    rng = h - l
    with np.errstate(divide="ignore", invalid="ignore"):
        body = np.abs(c - o)
        safe = np.where(rng > 0, rng, np.nan)
        body_pct = body / safe * 100
        upper = (h - np.maximum(o, c)) / safe * 100
        lower = (np.minimum(o, c) - l) / safe * 100
        prev_c = s(c).shift(1).to_numpy()
        change = (c / prev_c - 1) * 100
        gap = (o / prev_c - 1) * 100
        prev_lo_body = s(np.minimum(o, c)).shift(1).to_numpy()
        prev_hi_body = s(np.maximum(o, c)).shift(1).to_numpy()
        pb = np.where(prev_hi_body > prev_lo_body, prev_hi_body - prev_lo_body, np.nan)
        close_in_prev = (c - prev_lo_body) / pb * 100
        engulfs = (np.minimum(o, c) <= prev_lo_body) & (np.maximum(o, c) >= prev_hi_body) & (body > pb)
        inside = (h < s(h).shift(1).to_numpy()) & (l > s(l).shift(1).to_numpy())
        # averages over the 20 bars before the pattern's first candle, aligned to the pattern's last bar
        avg_r = s(rng).rolling(20, min_periods=20).mean().shift(n).to_numpy()
        avg_v = s(v).rolling(20, min_periods=20).mean().shift(n).to_numpy()
    green, red, doji = c > o, c < o, body_pct < 10
    ok = np.ones(N, bool)
    for k, cand in enumerate(spec["candles"]):
        lag = n - 1 - k                      # this candle is `lag` bars before the last one

        def at(a):
            return s(a).shift(lag).to_numpy()
        m = np.ones(N, bool)
        col = cand["color"]
        if col == "green":
            m &= at(green.astype(float)) == 1.0
        elif col == "red":
            m &= at(red.astype(float)) == 1.0
        elif col == "doji":
            m &= at(doji.astype(float)) == 1.0
        fields = {"body_pct": body_pct, "upper_wick_pct": upper, "lower_wick_pct": lower, "change_pct": change,
                  "gap_pct": gap, "close_vs_prev_body": close_in_prev}
        for f, arr in fields.items():
            if f in cand:
                m &= _in(at(arr), cand[f])
        with np.errstate(divide="ignore", invalid="ignore"):
            if "size_vs_avg" in cand:
                m &= _in(at(rng) / avg_r, cand["size_vs_avg"])
            if "volume_vs_avg" in cand:
                m &= _in(at(v) / avg_v, cand["volume_vs_avg"])
        if cand.get("engulfs_prev") is not None:
            m &= at(engulfs.astype(float)) == float(cand["engulfs_prev"])
        if cand.get("inside_prev") is not None:
            m &= at(inside.astype(float)) == float(cand["inside_prev"])
        ok &= m
    ctx = spec["context"]
    with np.errstate(divide="ignore", invalid="ignore"):
        if "trend_before" in ctx:
            b = ctx["trend_before"]["bars"]
            ret = (s(c).shift(n).to_numpy() / s(c).shift(n + b).to_numpy() - 1) * 100
            ok &= _in(ret, ctx["trend_before"]["return_pct"])
        if "close_vs_sma" in ctx:
            p = ctx["close_vs_sma"]["period"]
            sma = s(c).rolling(p, min_periods=p).mean().to_numpy()
            ok &= _in((s(c).shift(n).to_numpy() / s(sma).shift(n).to_numpy() - 1) * 100, ctx["close_vs_sma"]["pct"])
        if "from_52w_high_pct" in ctx:
            hi = s(h).rolling(252, min_periods=120).max().to_numpy()
            ok &= _in((c / hi - 1) * 100, ctx["from_52w_high_pct"])
    ok[: n + 20] = False
    return ok


def run(prices: dict[str, pd.DataFrame], sector: dict[str, str], spec: dict, cutoff: pd.Timestamp,
        recent_sessions: int = 5) -> dict:
    """Every place the pattern appeared, what followed, its track record and the latest matches."""
    rows, base, when = [], {n: [] for n in HORIZONS}, []
    latest = max((p["date"].max() for p in prices.values()), default=None)
    for sym, p in prices.items():
        m = matches(p, spec)
        c = p["close"].astype(float).to_numpy()
        d = pd.DatetimeIndex(p["date"])
        for hz in HORIZONS:
            if len(c) > hz:
                ok_dates = d[hz:] < cutoff
                base[hz].append(((c[hz:] / c[:-hz] - 1) * 100)[ok_dates])
                if hz == 10:
                    when.append(d[:-hz][ok_dates])
        for i in np.where(m)[0]:
            r = {"symbol": sym, "sector": sector.get(sym, ""), "date": d[i], "close": float(c[i])}
            for hz in HORIZONS:
                r[f"ret_{hz}"] = float((c[i + hz] / c[i] - 1) * 100) if i + hz < len(c) else None
                r[f"known_{hz}"] = bool(i + hz < len(c) and d[i + hz] < cutoff)
            rows.append(r)
    df = pd.DataFrame(rows)
    base_mean = {hz: (float(np.concatenate(base[hz]).mean()) if base[hz] and sum(map(len, base[hz])) else 0.0)
                 for hz in HORIZONS}
    base_up = {hz: (float((np.concatenate(base[hz]) > 0).mean() * 100) if base[hz] and sum(map(len, base[hz])) else None)
               for hz in HORIZONS}
    stats = {}
    if not df.empty:
        known = df[df["known_10"]]
        dates = np.sort(known["date"].unique()) if not known.empty else np.array([])
        split = pd.Timestamp(dates[int(len(dates) * 0.7)]) if len(dates) > 10 else None
        for hz in HORIZONS:
            k = df[df[f"known_{hz}"]][f"ret_{hz}"].dropna().to_numpy()
            stats[str(hz)] = {"n": int(len(k)), "avg": float(k.mean()) if len(k) else None,
                              "edge": float(k.mean() - base_mean[hz]) if len(k) else None,
                              "up_pct": float((k > 0).mean() * 100) if len(k) else None, "base_up_pct": base_up[hz],
                              "p10": float(np.percentile(k, 10)) if len(k) else None,
                              "p90": float(np.percentile(k, 90)) if len(k) else None}
        halves = {}
        if split is not None:
            months = by_month(np.concatenate(when), np.concatenate(base[10]))
            for name, part in (("find", known[known["date"] < split]), ("verify", known[known["date"] >= split])):
                x = part["ret_10"].dropna().to_numpy()
                t = month_t(by_month(part["date"], part["ret_10"]), months, 10, MIN_MONTHS) if len(x) else None
                halves[name] = {"n": int(len(x)), "edge": float(x.mean() - base_mean[10]) if len(x) else None, "t": t}
        sign = {"bullish": 1, "bearish": -1}.get(spec["direction"], 0)
        f, vv = halves.get("find", {}), halves.get("verify", {})
        holds = None if sign == 0 else holds_up(sign, f.get("edge"), f.get("t"), vv.get("edge"))
        stats["halves"] = {**halves, "split": None if split is None else str(split.date())}
        stats["holds_up"] = holds
    recent = pd.DataFrame()
    if not df.empty and latest is not None:
        all_dates = sorted({x for p in prices.values() for x in pd.DatetimeIndex(p["date"])[-recent_sessions:]})
        since = all_dates[-recent_sessions] if len(all_dates) >= recent_sessions else all_dates[0]
        recent = df[df["date"] >= since].sort_values("date", ascending=False)
    hist = df[df["known_10"]].sort_values("date", ascending=False).head(60) if not df.empty else df

    def rec(x: pd.DataFrame) -> list[dict]:
        if x.empty:
            return []
        y = x.drop(columns=[k for k in x.columns if k.startswith("known_")]).copy()
        y["date"] = y["date"].dt.strftime("%Y-%m-%d")
        return json.loads(y.to_json(orient="records"))
    return {"pattern": spec, "matches_total": int(len(df)), "stocks_with_matches": int(df["symbol"].nunique()) if not df.empty else 0,
            "stats": stats, "base": {str(k): {"avg": base_mean[k], "up_pct": base_up[k]} for k in HORIZONS},
            "recent": rec(recent), "history": rec(hist), "cutoff": str(pd.Timestamp(cutoff).date()),
            "latest": None if latest is None else str(pd.Timestamp(latest).date())}
