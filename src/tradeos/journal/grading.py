"""Grade every signal against what really happened, at 3 months, 6 months and 1 year.

For each signal and horizon (63 / 126 / 252 trading days after the signal's close):
  return          close at the horizon vs the signal-day close
  benchmark       Nifty 50 over the same sessions (imported TRI if current, else NIFTYBEES)
  excess          return minus benchmark
  in_range        the return fell inside the forecast range
  call_correct    Buy beat the benchmark / Avoid or Sell lagged it (Hold is not scored)
  beat_correct    the beat/lag forecast was right
  brier           (forecast probability of beating - outcome)^2; 0 is perfect, 0.25 is a coin toss
  first_hit       target or stop, whichever the daily highs and lows touched first (stop if both
                  on one day), or neither, within the horizon

A split or bonus after the signal re-adjusts the stored prices but not the locked entry, so the
entry, stop and target are moved onto the current scale (price_factor) while grading.

Until a horizon is reached the row is "open" and shows the return so far. A stock with no price for 20
sessions is "stopped": it is counted apart, because leaving it out would hide the worst calls. Grades are recomputed
from the journal and prices each time, so they are never edited by hand.
"""
from __future__ import annotations

import pandas as pd

from ..config import Settings
from ..data.bars import adjusted_bars, rebase_factor
from ..data.store import Store
from .store import HORIZONS, signals
from ..files import guarded

TABLE = "grades"
JUMP_DOWN, JUMP_UP = 0.90, 1.20
STOPPED_AFTER = 20   # sessions without a price: suspended or delisted
DAILY = "watchlist_daily"
RULE_CALL = {"Buy candidate": "Buy", "Watch": "Hold", "Not worth it": "Avoid"}


def bars_since(st: Settings, symbols: list[str], start: str) -> pd.DataFrame:
    """Split-adjusted daily bars for these symbols from `start` (INVALID rows dropped)."""
    return adjusted_bars(st, symbols=symbols, start=start)


def _first_hit(path: pd.DataFrame, stop: float | None, target: float | None) -> tuple[str, str | None]:
    for r in path.itertuples():
        hit_stop = stop is not None and r.low <= stop
        hit_target = target is not None and r.high >= target
        if hit_stop:
            return "stop", str(r.date.date())
        if hit_target:
            return "target", str(r.date.date())
    return "neither", None


def grade_one(sig: dict, bars: pd.DataFrame, bench: pd.Series | None, market_days: pd.Series | None = None) -> list[dict]:
    """Grade rows for one signal (one per horizon). bars: that symbol's bars from the signal date."""
    d0 = pd.Timestamp(sig["date"])
    after = bars[bars["date"] > d0].reset_index(drop=True)
    if len(after) > 1 and "open" in after:
        # a big gap on the newest day may be a split that the history shows only tomorrow: grade it then
        gap = after["open"].iloc[-1] / after["close"].iloc[-2]
        if gap <= JUMP_DOWN or gap >= JUMP_UP:
            after = after.iloc[:-1]
    factor = rebase_factor(bars, d0, sig["price"])
    price = sig["price"] * factor
    stop, target = (None if sig.get(k) is None else sig[k] * factor for k in ("stop", "target"))
    last = bars["date"].max() if len(bars) else d0
    stopped = market_days is not None and int((market_days > last).sum()) >= STOPPED_AFTER
    out = []
    for h in sig["horizons"]:
        n = HORIZONS[h]
        done = len(after) >= n
        path = after.iloc[:n]
        f = sig["forecasts"].get(h, {}) if sig.get("forecasts") else {}
        row = {"signal_id": sig["signal_id"], "source": sig["source"], "author": sig.get("author", ""),
               "symbol": sig["symbol"], "call": sig["call"], "date": sig["date"], "horizon": h,
               "sessions": int(len(path)), "sessions_needed": n, "status": "graded" if done else "stopped" if stopped else "open",
               "price": sig["price"], "price_factor": factor, "rule_score": sig.get("rule_score"), "rule_verdict": sig.get("rule_verdict"),
               "rulebook": sig.get("rulebook"), "confidence": f.get("confidence"), "beat_forecast": f.get("beat_benchmark")}
        if path.empty:
            out.append(row)
            continue
        end = path.iloc[-1]
        ret = (end["close"] / price - 1) * 100
        b = None
        if bench is not None and not bench.empty:
            b0, b1 = bench[bench.index <= d0], bench[bench.index <= end["date"]]
            if not b0.empty and not b1.empty:
                b = (b1.iloc[-1] / b0.iloc[-1] - 1) * 100
        hit, hit_date = _first_hit(path, stop, target)
        rng = f.get("return_range")
        beat = f.get("beat_benchmark")
        conf = f.get("confidence")
        excess = None if b is None else ret - b
        row.update({"end_date": str(end["date"].date()), "return_pct": ret, "benchmark_pct": b, "excess_pct": excess,
                    "first_hit": hit, "hit_date": hit_date,
                    "in_range": None if not rng else bool(rng[0] <= ret <= rng[1]),
                    "range_low": rng[0] if rng else None, "range_high": rng[1] if rng else None})
        if excess is not None:
            if sig["call"] == "Buy":
                row["call_correct"] = excess > 0
            elif sig["call"] in ("Avoid", "Sell"):
                row["call_correct"] = excess < 0
            if beat is not None:
                row["beat_correct"] = (excess > 0) == beat
                if conf is not None:
                    p = conf if beat else 1 - conf
                    row["brier"] = (p - (1.0 if excess > 0 else 0.0)) ** 2
        out.append(row)
    return out


def _grade(st: Settings, sigs: list[dict]) -> pd.DataFrame:
    if not sigs:
        return pd.DataFrame()
    from ..screener.sectors import BENCH_ETF, benchmark_series
    start = str((pd.Timestamp(min(s["date"] for s in sigs)) - pd.Timedelta(days=10)).date())
    syms = sorted({s["symbol"] for s in sigs})
    bars = bars_since(st, syms + [BENCH_ETF], start)
    bench, _, _ = benchmark_series(st, bars[bars["symbol"] == BENCH_ETF] if not bars.empty else bars)
    days = bars.loc[bars["symbol"] == BENCH_ETF, "date"] if not bars.empty else None
    rows = []
    for s in sigs:
        b = bars[bars["symbol"] == s["symbol"]] if not bars.empty else bars
        rows += grade_one(s, b, bench, days)
    return pd.DataFrame(rows)


@guarded('journal')
def grade_all(st: Settings) -> pd.DataFrame:
    """Grade every signal in the journal and save the table. Returns it."""
    df = _grade(st, signals(st))
    if not df.empty:
        Store(st.data_dir).write_table(TABLE, df)
    return df


def grade_rule_verdicts(st: Settings) -> pd.DataFrame:
    """What the rules said about watched stocks, graded like any signal. One reading per stock per
    month (its first stored day), so a verdict that stands for weeks is not counted every day.
    Without this only stocks Claude or a channel picked are graded, which is a biased sample."""
    daily = Store(st.data_dir).read_partitioned(DAILY, columns=["date", "symbol", "close", "score", "verdict", "rulebook"])
    if daily.empty:
        return pd.DataFrame()
    daily = daily.sort_values("date")
    daily = daily[~daily.assign(month=daily["date"].dt.to_period("M")).duplicated(["symbol", "month"])]
    sigs = [{"signal_id": f"rules-{r.symbol}-{r.date.date()}", "source": "rules", "symbol": r.symbol,
             "call": RULE_CALL.get(r.verdict, "Hold"), "date": str(r.date.date()), "price": float(r.close),
             "horizons": list(HORIZONS), "rule_score": float(r.score), "rule_verdict": r.verdict, "rulebook": r.rulebook}
            for r in daily.itertuples() if r.close > 0]
    return _grade(st, sigs)


def scorecard(grades: pd.DataFrame, by: str = "source") -> list[dict]:
    """Per source (or author/channel) and horizon: how often the calls and forecasts were right."""
    if grades.empty:
        return []
    g = grades[grades["status"] == "graded"]
    out = []
    halted = grades[grades["status"] == "stopped"].groupby([by, "horizon"]).size()
    for (key, h), x in g.groupby([by, "horizon"]):
        def rate(col):
            if col not in x:
                return None
            v = x[col].dropna()
            return None if v.empty else float(v.astype(bool).mean() * 100)

        def mean(col):
            if col not in x:
                return None
            v = pd.to_numeric(x[col], errors="coerce").dropna()
            return None if v.empty else float(v.mean())
        hits = x["first_hit"].value_counts() if "first_hit" in x else pd.Series(dtype=int)
        out.append({by: key, "horizon": h, "graded": int(len(x)), "stopped": int(halted.get((key, h), 0)), "call_correct_pct": rate("call_correct"),
                    "in_range_pct": rate("in_range"), "beat_correct_pct": rate("beat_correct"),
                    "avg_return_pct": mean("return_pct"), "avg_excess_pct": mean("excess_pct"), "brier": mean("brier"),
                    "target_first": int(hits.get("target", 0)), "stop_first": int(hits.get("stop", 0))})
    return out


def events(grades: pd.DataFrame) -> list[dict]:
    """Hits and misses worth a what-changed review: target or stop reached, or a graded return
    outside its forecast range. One event per signal (the earliest)."""
    if grades.empty:
        return []
    out = {}
    for r in grades.sort_values("sessions").to_dict(orient="records"):
        sid = r["signal_id"]
        if sid in out:
            continue
        if r.get("first_hit") in ("target", "stop"):
            out[sid] = {"signal_id": sid, "symbol": r["symbol"], "signal_date": r["date"],
                        "event": "target_hit" if r["first_hit"] == "target" else "stop_hit", "event_date": r["hit_date"]}
        elif r.get("status") == "graded" and r.get("in_range") is False:
            above = r["return_pct"] > (r.get("range_high") or 0)
            out[sid] = {"signal_id": sid, "symbol": r["symbol"], "signal_date": r["date"],
                        "event": "above_range" if above else "below_range", "event_date": r["end_date"]}
    return list(out.values())
