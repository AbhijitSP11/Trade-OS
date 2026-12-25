"""Rulebook backtest: replay your rules at past month-ends and see whether higher scores did better.

At every month-end from `start` to `end` (stopping before the held-back period unless opened):
  1. Rebuild each stock's indicators from the bars up to that day only (no look-ahead), mark
     whether it was in the Nifty 500 that day (point-in-time list), and attach fundamentals only
     from rows whose as_of date had passed (data/manual/fundamentals.csv history).
  2. Score it with the rulebook, exactly as the watchlist does today.
  3. Measure what happened next: close-to-close return after 63, 126 and 252 trading days, and the
     same against the benchmark (Nifty 50 TRI if imported, else NIFTYBEES). Only outcomes that
     land on or before `end` count, so the held-back period never leaks into the result.

Reported:
  bands      score band (0-30, 30-50, 50-70, 70-100): average and median return, excess, % that beat
  verdicts   the same by verdict (Buy candidate / Watch / Not worth it)
  rules      for each rule: average excess when it passed vs when it failed, with a t-stat
  ic         rank correlation between score and later excess, averaged over month-ends
  portfolio  each month-end buy the top N eligible scores (pass filters, no disqualifier), equal
             weight, hold to the next month-end, costs and slippage charged on turnover

Limits are written into every report: close-to-close returns, no dividends, fundamentals only as
far back as your dated rows go.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import numpy as np
import pandas as pd

from ..config import Settings
from ..files import write_csv, write_parquet, write_text
from ..rules.rulebook import Rulebook
from ..rules.scoring import evaluate
from ..screener.engine import snapshots_at
from .costs import CostModel

HORIZONS = {"3m": 63, "6m": 126, "1y": 252}
BANDS = [(0, 30, "0-30"), (30, 50, "30-50"), (50, 70, "50-70"), (70, 100.01, "70-100")]


@dataclass
class Inputs:
    prices: dict[str, pd.DataFrame]          # symbol -> date, open, high, low, close, volume
    universe: object                         # PointInTimeUniverse
    bench: pd.Series | None                  # benchmark level by date
    fundamentals: pd.DataFrame               # fundamentals_history() rows
    notes: list[str]


def month_ends(dates: pd.DatetimeIndex, start, end) -> list[pd.Timestamp]:
    d = pd.DatetimeIndex(sorted(set(dates)))
    d = d[(d >= pd.Timestamp(start)) & (d <= pd.Timestamp(end))]
    if d.empty:
        return []
    s = pd.Series(d, index=d)
    return list(s.groupby([d.year, d.month]).max())


def _fund_at(fund: pd.DataFrame, day: pd.Timestamp) -> dict[str, dict]:
    if fund.empty:
        return {}
    f = fund[fund["fund_as_of"] <= day]
    if f.empty:
        return {}
    f = f.drop_duplicates("symbol", keep="last")
    cols = [c for c in f.columns if c not in ("symbol", "fund_as_of")]
    return {r["symbol"]: {k: (None if pd.isna(r[k]) else float(r[k])) for k in cols} for r in f.to_dict(orient="records")}


def _bench_ret(bench: pd.Series | None, d0: pd.Timestamp, d1: pd.Timestamp) -> float | None:
    if bench is None or bench.empty:
        return None
    a, b = bench[bench.index <= d0], bench[bench.index <= d1]
    if a.empty or b.empty:
        return None
    return float((b.iloc[-1] / a.iloc[-1] - 1) * 100)


def replay(rb: Rulebook, inp: Inputs, start, end, progress=None) -> pd.DataFrame:
    """One row per (month-end, stock): score, verdict, rule results, forward returns."""
    all_dates = pd.DatetimeIndex(sorted({d for p in inp.prices.values() for d in pd.to_datetime(p["date"])}))
    ends = month_ends(all_dates, start, end)
    end_ts = pd.Timestamp(end)
    fund_by_day = {d: _fund_at(inp.fundamentals, d) for d in ends}
    members = {d: inp.universe.members(d) for d in ends}
    rule_ids = [(r.kind, r.id) for r in (*rb.filters, *rb.scores, *rb.disqualifiers)]
    rows = []
    for k, (sym, p) in enumerate(sorted(inp.prices.items())):
        if progress and k % 50 == 0:
            progress(f"scoring {k}/{len(inp.prices)} stocks")
        p = p.sort_values("date").reset_index(drop=True)
        dates = pd.DatetimeIndex(pd.to_datetime(p["date"]))
        want = []
        for d in ends:  # last bar on or before the month-end (a stock may not trade on that exact day)
            i = int(dates.searchsorted(d, side="right")) - 1
            if i >= 0 and (d - dates[i]).days <= 7 and sym in members[d]:
                want.append((d, i))
        if not want:
            continue
        snaps = snapshots_at(p, [i for _, i in want])
        close = p["close"].to_numpy(float)
        for (d, i), snap in zip(want, snaps):
            if snap is None:
                continue
            row = {**snap, "in_nifty500": True, **fund_by_day[d].get(sym, {})}
            e = evaluate(row, rb)
            out = {"date": d, "symbol": sym, "sector": inp.universe.industry(sym), "score": e["score"],
                   "verdict": e["verdict"], "passes": e["passes_filters"], "disqualified": e["disqualified"],
                   "incomplete": e["incomplete"]}
            status = {(x_kind, x["id"]): x["status"] for x_kind, xs in (("filter", e["filters"]), ("score", e["scores"]),
                                                                        ("disqualifier", e["disqualifiers"])) for x in xs}
            for kind, rid in rule_ids:
                out[f"rule:{rid}"] = status[(kind, rid)]
            for h, n in HORIZONS.items():
                # the outcome must also fall inside the test window, so nothing leaks from the held-back period
                if i + n < len(close) and dates[i + n] <= end_ts:
                    r = (close[i + n] / close[i] - 1) * 100
                    b = _bench_ret(inp.bench, d, dates[i + n])
                    out[f"ret_{h}"] = r
                    out[f"excess_{h}"] = None if b is None else r - b
            rows.append(out)
    return pd.DataFrame(rows)


def _group_stats(df: pd.DataFrame, key: str) -> list[dict]:
    out = []
    for g, x in df.groupby(key, observed=True):
        row = {key: g, "observations": int(len(x))}
        for h in HORIZONS:
            r = pd.to_numeric(x.get(f"ret_{h}"), errors="coerce").dropna() if f"ret_{h}" in x else pd.Series(dtype=float)
            e = pd.to_numeric(x.get(f"excess_{h}"), errors="coerce").dropna() if f"excess_{h}" in x else pd.Series(dtype=float)
            row[f"n_{h}"] = int(len(r))
            row[f"avg_ret_{h}"] = None if r.empty else float(r.mean())
            row[f"median_ret_{h}"] = None if r.empty else float(r.median())
            row[f"avg_excess_{h}"] = None if e.empty else float(e.mean())
            row[f"beat_pct_{h}"] = None if e.empty else float((e > 0).mean() * 100)
        out.append(row)
    return out


def _tstat(dates: pd.Series, values: pd.Series, when_true: pd.Series, when_false: pd.Series, sessions: int) -> float | None:
    """How sure the gap between the two groups is, counted as in journal.prove: stocks in one month
    move together, so each month gives one difference; and a result spanning several months overlaps
    its neighbours, so the t-stat across months is shrunk by sqrt(months each result spans)."""
    month = pd.to_datetime(dates).dt.to_period("M")
    a, b = values[when_true].dropna(), values[when_false].dropna()
    d = (a.groupby(month.loc[a.index]).mean() - b.groupby(month.loc[b.index]).mean()).dropna()
    if len(d) < 3 or not d.std(ddof=1) > 0:
        return None
    t = d.mean() / (d.std(ddof=1) / np.sqrt(len(d)))
    return float(t / np.sqrt(max(1.0, sessions / 21)))


def rule_stats(df: pd.DataFrame, rb: Rulebook, horizon: str = "3m") -> list[dict]:
    col = f"excess_{horizon}" if df.get(f"excess_{horizon}") is not None and df[f"excess_{horizon}"].notna().any() else f"ret_{horizon}"
    out = []
    for r in (*rb.filters, *rb.scores, *rb.disqualifiers):
        s = df[f"rule:{r.id}"]
        ok = "hit" if r.kind == "disqualifier" else "pass"
        no = "clear" if r.kind == "disqualifier" else "fail"
        y = pd.to_numeric(df[col], errors="coerce") if col in df else pd.Series(dtype=float)
        a, b = y[s == ok].dropna(), y[s == no].dropna()
        out.append({"id": r.id, "kind": r.kind, "label": r.label, "points": r.points, "measure": col,
                    "n_true": int(len(a)), "n_false": int(len(b)), "missing_pct": float((s == "missing").mean() * 100),
                    "avg_when_true": None if a.empty else float(a.mean()), "avg_when_false": None if b.empty else float(b.mean()),
                    "difference": None if a.empty or b.empty else float(a.mean() - b.mean()), "t_stat": None if col not in df else _tstat(df["date"], y, s == ok, s == no, HORIZONS[horizon])})
    return out


def information_coefficient(df: pd.DataFrame) -> dict:
    out = {}
    for h in HORIZONS:
        col = f"excess_{h}" if f"excess_{h}" in df and df[f"excess_{h}"].notna().any() else f"ret_{h}"
        if col not in df:
            out[h] = None
            continue
        ics = []
        for _, x in df.dropna(subset=[col]).groupby("date"):
            if len(x) >= 5 and x["score"].nunique() > 1:
                ics.append(x["score"].rank().corr(pd.to_numeric(x[col]).rank()))
        out[h] = None if not ics else {"mean": float(np.nanmean(ics)), "months": len(ics),
                                       "positive_pct": float(np.mean(np.array(ics) > 0) * 100)}
    return out


def portfolio(df: pd.DataFrame, prices: dict[str, pd.DataFrame], bench: pd.Series | None, top_n: int,
              cost_per_side: float) -> dict:
    """Monthly: equal-weight the top_n eligible scores, hold to the next month-end."""
    if df.empty:
        return {"months": 0}
    ends = sorted(df["date"].unique())
    close = {s: p.set_index(pd.to_datetime(p["date"]))["close"] for s, p in prices.items()}
    eq, rows, prev = 1.0, [], set()
    beq = 1.0
    for d0, d1 in zip(ends[:-1], ends[1:]):
        x = df[(df["date"] == d0) & df["passes"] & ~df["disqualified"]].sort_values("score", ascending=False).head(top_n)
        picks = list(x["symbol"])
        rets = []
        for s in picks:
            c = close[s]
            a, b = c[c.index <= d0], c[c.index <= d1]
            if not a.empty and not b.empty:
                rets.append(b.iloc[-1] / a.iloc[-1] - 1)
        cur = set(picks)
        turnover = (len(cur - prev) + len(prev - cur)) / max(top_n, 1)
        gross = float(np.mean(rets)) if rets else 0.0
        net = gross - turnover * cost_per_side
        eq *= 1 + net
        br = _bench_ret(bench, pd.Timestamp(d0), pd.Timestamp(d1))
        if br is not None:
            beq *= 1 + br / 100
        rows.append({"date": str(pd.Timestamp(d1).date()), "picks": ",".join(picks), "held": len(rets),
                     "return_pct": net * 100, "equity": eq, "benchmark_equity": beq if br is not None else None})
        prev = cur
    curve = pd.DataFrame(rows)
    if curve.empty:
        return {"months": 0}
    years = len(curve) / 12
    dd = (curve["equity"] / curve["equity"].cummax() - 1).min() * 100
    bench_cagr = None
    if curve["benchmark_equity"].notna().all():
        bench_cagr = (curve["benchmark_equity"].iloc[-1] ** (1 / years) - 1) * 100
    m = curve["return_pct"] / 100
    return {"months": int(len(curve)), "top_n": top_n, "cagr_pct": float((eq ** (1 / years) - 1) * 100),
            "benchmark_cagr_pct": None if bench_cagr is None else float(bench_cagr), "max_drawdown_pct": float(dd),
            "monthly_hit_pct": float((m > 0).mean() * 100),
            "sharpe": None if m.std() == 0 else float(m.mean() / m.std() * np.sqrt(12)),
            "empty_months": int((curve["held"] == 0).sum()), "curve": curve}


def cost_per_side(st: Settings) -> float:
    c = CostModel.from_settings(st.section("costs"))
    slip = float(st.section("execution").get("slippage_bps", 0)) / 1e4
    return (c.buy(1e6) + c.sell(1e6) - c.dp_charge_per_sell * (1 + c.gst_rate)) / 2e6 + slip


def run(st: Settings, rb: Rulebook, inp: Inputs, start, end, top_n: int = 5, progress=None) -> dict:
    panel = replay(rb, inp, start, end, progress)
    if panel.empty:
        return {"panel": panel, "summary": {"observations": 0, "notes": inp.notes + ["No stock had enough history on any month-end."]}}
    panel["band"] = pd.cut(panel["score"], [b[0] for b in BANDS] + [BANDS[-1][1]], right=False, labels=[b[2] for b in BANDS])
    port = portfolio(panel, inp.prices, inp.bench, top_n, cost_per_side(st))
    rules = rule_stats(panel, rb)
    notes = list(inp.notes)
    fund_rules = [r for r in rules if r["missing_pct"] > 50]
    if fund_rules:
        notes.append("Mostly no data for: " + ", ".join(r["label"] for r in fund_rules)
                     + ". Upstox history starts about 3 years back and builds up from your first fetch; dated rows in "
                     "data/manual/fundamentals.csv fill earlier years. Until then they score 0 in the past.")
    if inp.bench is None:
        notes.append("No benchmark data: excess returns are missing; raw returns shown instead.")
    notes.append("Returns are close to close, dividends not included, so all returns are slightly understated.")
    summary = {
        "rulebook": rb.label, "rulebook_hash": rb.hash, "start": str(panel["date"].min().date()),
        "end": str(panel["date"].max().date()), "month_ends": int(panel["date"].nunique()),
        "stocks": int(panel["symbol"].nunique()), "observations": int(len(panel)),
        "bands": _group_stats(panel, "band"), "verdicts": _group_stats(panel, "verdict"), "rules": rules,
        "ic": information_coefficient(panel),
        "portfolio": {k: v for k, v in port.items() if k != "curve"}, "notes": notes,
    }
    return {"panel": panel, "summary": summary, "curve": port.get("curve")}


def _no_nan(x):
    """JSON has no NaN: write null instead (the browser cannot parse NaN)."""
    if isinstance(x, dict):
        return {k: _no_nan(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [_no_nan(v) for v in x]
    if isinstance(x, (float, np.floating)):
        return None if not np.isfinite(x) else float(x)
    if isinstance(x, np.integer):
        return int(x)
    if isinstance(x, np.bool_):
        return bool(x)
    return x


def save(st: Settings, res: dict, tag: str, params: dict) -> Path:
    from ..research import log_variant
    out = st.reports_dir / "rulebook" / f"{datetime.now():%Y%m%d-%H%M%S}-{tag}"
    out.mkdir(parents=True, exist_ok=True)
    s = {**res["summary"], "params": params, "created": datetime.now().isoformat(timespec="seconds")}
    write_text(out / "summary.json", json.dumps(_no_nan(s), indent=1, default=str))
    if res.get("curve") is not None:
        write_csv(out / "portfolio.csv", res["curve"])
    if not res["panel"].empty:
        write_parquet(out / "panel.parquet", res["panel"])
    p = s.get("portfolio", {})
    log_variant(st, {"report": f"rulebook/{out.name}", "kind": "holdout" if params.get("used_holdout") else "rulebook",
                     "strategy": "rulebook", "params": json.dumps({"rulebook": s.get("rulebook"), "top_n": params.get("top_n")}),
                     "universe": params.get("universe", ""), "start": s.get("start"), "end": s.get("end"),
                     "synthetic": bool(params.get("synthetic")), "used_holdout": bool(params.get("used_holdout")),
                     "cagr_pct": p.get("cagr_pct"), "sharpe": p.get("sharpe"), "trades": s.get("observations")})
    return out


def list_runs(st: Settings) -> list[dict]:
    root = st.reports_dir / "rulebook"
    if not root.exists():
        return []
    out = []
    for d in sorted(root.iterdir(), reverse=True):
        f = d / "summary.json"
        if f.exists():
            s = json.loads(f.read_text())
            out.append({"id": d.name, "rulebook": s.get("rulebook"), "start": s.get("start"), "end": s.get("end"),
                        "created": s.get("created"), "synthetic": bool(s.get("params", {}).get("synthetic")),
                        "cagr_pct": s.get("portfolio", {}).get("cagr_pct"), "compare_to": s.get("params", {}).get("compare_to")})
    return out


def read_run(st: Settings, run_id: str) -> dict:
    root = (st.reports_dir / "rulebook").resolve()
    d = (root / run_id).resolve()
    if d.parent != root or not (d / "summary.json").exists():
        raise FileNotFoundError(run_id)
    s = json.loads((d / "summary.json").read_text())
    curve = pd.read_csv(d / "portfolio.csv") if (d / "portfolio.csv").exists() else pd.DataFrame()
    s["curve"] = [] if curve.empty else curve.replace({np.nan: None}).to_dict(orient="records")
    s["id"] = run_id
    return s
