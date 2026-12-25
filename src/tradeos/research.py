"""Research hygiene: held-back period, variant log, backtest checklist, walk-forward, comparison.

- A held-back (out-of-sample) period from `research.holdout_start` is kept out of every
  backtest unless you open it on purpose. Each opening is logged.
- Every backtest run is appended to reports/variants.csv, so the number of variants tried is
  always visible (trying many and keeping the best inflates results).
- Every report gets a checklist: next-bar fills, costs, gross vs net, point-in-time universe,
  sample size, t-stat, variants tried, held-back period.
- Walk-forward: pick the best variant on a training window, test it on the following unseen
  window, roll forward. The stitched test windows are the out-of-sample result.
Deterministic code only; no AI in any rule.
"""
from __future__ import annotations

import csv
import io
import json
from datetime import datetime
from pathlib import Path

import numpy as np
import pandas as pd

from .backtest.metrics import _cagr, _max_dd, risk_stats, summarize
from .backtest.strategies import BY_ID, STRATEGIES, compute_strategy_signals, params_label
from .backtest.strategy import ScreenConfig
from .config import Settings
from .files import locked, write_bytes, write_csv, write_text

RESEARCH_DEFAULTS = {"holdout_start": "2025-07-01", "train_years": 2, "test_months": 6, "min_trades": 30}
VARIANT_FIELDS = ["created", "report", "kind", "strategy", "params", "universe", "start", "end", "synthetic",
                  "used_holdout", "cagr_pct", "sharpe", "trades"]


def research_settings(st: Settings) -> dict:
    return {**RESEARCH_DEFAULTS, **st.section("research")}


def holdout_start(st: Settings) -> pd.Timestamp:
    return pd.Timestamp(research_settings(st)["holdout_start"])


def clip_to_holdout(st: Settings, start, end, use_holdout: bool) -> tuple[pd.Timestamp, pd.Timestamp, str | None]:
    """Keep a run out of the held-back period unless it is opened on purpose."""
    start, end, h = pd.Timestamp(start), pd.Timestamp(end), holdout_start(st)
    if use_holdout or end < h:
        return start, end, None
    new_end = h - pd.Timedelta(days=1)
    if new_end <= start:
        raise ValueError(f"The whole range is inside the held-back period (from {h.date()}). "
                         "Pick an earlier start, or open the held-back period on purpose.")
    return start, new_end, (f"Stopped at {new_end.date()}: {h.date()} onward is held back for the final "
                            "out-of-sample test (research.holdout_start).")


# ---- variant log ---------------------------------------------------------------------------

def _log_path(st: Settings) -> Path:
    return st.reports_dir / "variants.csv"


def log_variant(st: Settings, row: dict) -> None:
    path = _log_path(st)
    path.parent.mkdir(parents=True, exist_ok=True)
    line = io.StringIO()
    w = csv.DictWriter(line, fieldnames=VARIANT_FIELDS, extrasaction="ignore")
    with locked(st.data_dir, "variants"):
        old = path.read_bytes() if path.exists() else b""
        if not old:
            w.writeheader()
        w.writerow({"created": datetime.now().isoformat(timespec="seconds"), **row})
        write_bytes(path, old + line.getvalue().encode("utf-8"))


def read_variants(st: Settings) -> pd.DataFrame:
    path = _log_path(st)
    if not path.exists():
        return pd.DataFrame(columns=VARIANT_FIELDS)
    return pd.read_csv(path, dtype=str).fillna("")


def variant_counts(st: Settings, strategy: str, synthetic: bool) -> dict:
    v = read_variants(st)
    if v.empty:
        return {"runs": 0, "distinct": 0, "holdout_opened": 0}
    v = v[(v["strategy"] == strategy) & (v["synthetic"].str.lower() == str(synthetic).lower())]
    tuning = v[v["kind"] != "holdout"]
    return {"runs": int(len(tuning)), "distinct": int(tuning["params"].nunique()),
            "holdout_opened": int(((v["kind"] == "holdout") | (v["used_holdout"].str.lower() == "true")).sum())}


# ---- checklist -----------------------------------------------------------------------------

def _item(id_, label, status, detail):
    return {"id": id_, "label": label, "status": status, "detail": detail}


def _expected_reviews(params: dict) -> int:
    """Index reviews that must have happened between the run's dates (NSE: two a year), less one."""
    days = (pd.Timestamp(params["end"]) - pd.Timestamp(params["start"])).days
    return max(1, int(days / 182.6) - 1)


def index_changes_between(universe, start, end) -> int:
    return sum(pd.Timestamp(start) <= d <= pd.Timestamp(end) for d in universe.change_dates())


def checklist(st: Settings, summary: dict, trades: pd.DataFrame, meta: dict) -> list[dict]:
    """Sanity checks shown with every backtest. status: pass, warn, fail or info."""
    rs = research_settings(st)
    params = meta.get("params", {})
    strategy = params.get("strategy", "breakout")
    synthetic = bool(params.get("synthetic"))
    used_holdout = bool(params.get("used_holdout"))
    kind = params.get("kind", "backtest")
    ex = meta.get("settings", {}).get("execution", {})
    items = []

    n = int(summary.get("trades") or 0)
    if n == 0:
        items.append(_item("next_bar", "Fills on the next bar", "info", "No trades to check."))
    else:
        sig = pd.to_datetime(trades["signal_date"])
        ent = pd.to_datetime(trades["entry_date"])
        late = int((ent > sig).sum())
        ok = late == n and ex.get("entry", "next_open") == "next_open"
        items.append(_item("next_bar", "Fills on the next bar", "pass" if ok else "fail",
                           f"{late} of {n} trades entered the session after their signal, at that session's open."
                           if ok else f"Only {late} of {n} trades entered after their signal day. Look-ahead bias."))

    slip = float(ex.get("slippage_bps", 0) or 0)
    costs_ok = n == 0 or bool((trades["costs"] > 0).all())
    if costs_ok and slip > 0:
        items.append(_item("costs", "Costs and slippage charged", "pass",
                           f"Delivery charges on every buy and sell, plus {slip:g} bps slippage each side."))
    else:
        items.append(_item("costs", "Costs and slippage charged", "warn",
                           "Some trades show no costs." if not costs_ok else "Slippage is set to zero; real fills are worse."))

    if summary.get("gross_total_return_pct") is not None:
        items.append(_item("gross_net", "Net and gross both shown", "pass",
                           f"Net {summary['total_return_pct']:+.1f}%, before costs and slippage "
                           f"{summary['gross_total_return_pct']:+.1f}%; costs and slippage came to {summary['cost_drag_pct']:.1f}% of starting capital."))
    else:
        items.append(_item("gross_net", "Net and gross both shown", "info", "No trades, so no cost drag."))

    uni = params.get("universe", "pit")
    if synthetic:
        items.append(_item("universe", "Index members as they were", "info", "Synthetic data with its own made-up index changes."))
    elif uni == "pit" and params.get("index_changes") == 0:
        items.append(_item("universe", "Index members as they were", "fail",
                           "No index changes are recorded for these dates, so today's list stands in for the past. "
                           "Fill data/manual/nifty500_changes.csv."))
    elif uni == "pit" and params.get("index_changes") is not None and params["index_changes"] < _expected_reviews(params):
        items.append(_item("universe", "Index members as they were", "warn",
                           f"Index changes are recorded on only {params['index_changes']} dates; NSE reviews the index "
                           "twice a year, so the history looks incomplete."))
    elif uni == "pit":
        items.append(_item("universe", "Index members as they were", "pass",
                           "Each day uses that day's Nifty 500 members, so stocks that later left still count."))
    else:
        items.append(_item("universe", "Index members as they were", "fail",
                           "Today's list applied to the past: survivorship bias makes results look better."))

    items.append(_item("benchmark", "Compared with the Nifty 50 TRI",
                       "pass" if summary.get("benchmark_cagr_pct") is not None else "warn",
                       f"TRI {summary['benchmark_cagr_pct']:.1f}% a year over the same dates."
                       if summary.get("benchmark_cagr_pct") is not None else "No TRI imported; nothing to compare with."))

    mt = int(rs["min_trades"])
    items.append(_item("sample", "Enough trades", "pass" if n >= mt else "warn",
                       f"{n} trades (at least {mt} wanted)." if n >= mt else f"Only {n} trades; one or two can swing the result."))

    t = summary.get("excess_t_stat")
    if t is None:
        items.append(_item("t_stat", "Distinguishable from luck", "warn",
                           "No Nifty 50 TRI to compare with, so a rising market cannot be told apart from skill."))
    else:
        items.append(_item("t_stat", "Distinguishable from luck", "pass" if t >= 2 else "warn",
                           f"t-stat {t:.2f} on daily returns minus the Nifty's" + (" (2 or more is the usual bar)." if t >= 2
                                                                  else ": below 2, the lead over the Nifty could easily be luck.")))

    if n >= 5:
        from .backtest.montecarlo import monte_carlo
        mc = monte_carlo(trades, int(st.section("portfolio").get("max_positions", 5)))
        loss = mc["loss_chance_pct"]
        items.append(_item("monte_carlo", "Survives reshuffled trades", "pass" if loss <= 10 else "warn",
                           f"Resampling the trades 1,000 times: {loss:.0f}% of runs lost money; drawdown in 95% of "
                           f"reshuffles was no worse than {mc['reshuffle_drawdown']['p5']:.1f}%."
                           + ("" if loss <= 10 else " The result depends on a few lucky trades.")))

    vc = variant_counts(st, strategy, synthetic)
    label = BY_ID[strategy].label if strategy in BY_ID else strategy
    items.append(_item("variants", "Every variant tried is disclosed", "warn" if vc["distinct"] >= 20 else "info",
                       f"{vc['runs']} run{'s' if vc['runs'] != 1 else ''} of {label} so far, {vc['distinct']} different setting{'s' if vc['distinct'] != 1 else ''}, all in reports/variants.csv. "
                       + ("Keeping the best of many tries flatters it: expect worse out of sample."
                          if vc["distinct"] >= 20 else "The more settings you try, the more the best one is luck.")))

    h = holdout_start(st).date()
    if kind == "holdout":
        items.append(_item("holdout", "Held-back period", "pass" if vc["holdout_opened"] <= 1 else "warn",
                           f"This is the out-of-sample test on {h} onward. Opened {vc['holdout_opened']} time(s) for {label}"
                           + ("." if vc["holdout_opened"] <= 1 else ": each look makes it less trustworthy.")))
    elif used_holdout:
        items.append(_item("holdout", "Held-back period", "warn",
                           f"This run includes the held-back period ({h} onward). It has been opened {vc['holdout_opened']} time(s) for {label}."))
    else:
        items.append(_item("holdout", "Held-back period untouched", "pass",
                           f"Stops before {h}; that period is kept for the final test (tradeos compare --holdout)."))

    if kind != "walkforward" and not params.get("walkforward_done"):
        items.append(_item("oos", "Out-of-sample check", "info",
                           "This is one in-sample run. Run Compare strategies (tradeos compare) for walk-forward results."))

    notes = " ".join(summary.get("notes", []) if isinstance(summary.get("notes"), list) else [])
    if "dividends not credited" in notes:
        items.append(_item("dividends", "Dividends credited", "warn", "No corporate actions imported; dividends are missing."))
    return items


# ---- walk-forward --------------------------------------------------------------------------

def windows(data_start: pd.Timestamp, end: pd.Timestamp, train_years: int, test_months: int) -> list[dict]:
    out = []
    test_start = data_start + pd.DateOffset(years=train_years)
    while test_start < end:
        test_end = min(test_start + pd.DateOffset(months=test_months) - pd.Timedelta(days=1), end)
        out.append({"train_start": test_start - pd.DateOffset(years=train_years), "train_end": test_start - pd.Timedelta(days=1),
                    "test_start": test_start, "test_end": test_end})
        test_start = test_start + pd.DateOffset(months=test_months)
    return out


def _slice_stats(eq: pd.DataFrame, trades: pd.DataFrame, a, b) -> dict:
    e = eq[(eq["date"] >= a) & (eq["date"] <= b)]
    if len(e) < 2:
        return {"return_pct": None, "sharpe": None, "trades": 0}
    r = e["equity"].pct_change().dropna()
    n = 0 if trades.empty else int(((pd.to_datetime(trades["entry_date"]) >= a) & (pd.to_datetime(trades["entry_date"]) <= b)).sum())
    return {"return_pct": round(float((e["equity"].iloc[-1] / e["equity"].iloc[0] - 1) * 100), 2),
            "sharpe": risk_stats(r)["sharpe"], "trades": n}


def walk_forward(variant_runs: list[dict], wins: list[dict]) -> dict:
    """variant_runs: [{"params", "equity", "trades"}], each one continuous run up to the holdout.

    For each window, the variant with the best training Sharpe is chosen using only training data,
    then its returns over the next (unseen) window are kept. One continuous run per variant means
    no look-ahead: the choice at each window uses only dates before the test window.
    """
    rows, oos = [], []
    for w in wins:
        best, best_score, best_train = None, -np.inf, None
        for i, v in enumerate(variant_runs):
            tr = _slice_stats(v["equity"], v["trades"], w["train_start"], w["train_end"])
            score = tr["sharpe"] if tr["sharpe"] is not None else -np.inf
            if score > best_score:
                best, best_score, best_train = i, score, tr
        if best is None:
            continue
        v = variant_runs[best]
        te = _slice_stats(v["equity"], v["trades"], w["test_start"], w["test_end"])
        e = v["equity"]
        before = e[e["date"] < w["test_start"]]
        seg = e[(e["date"] >= w["test_start"]) & (e["date"] <= w["test_end"])]
        if not before.empty:
            seg = pd.concat([before.iloc[-1:], seg])        # the day before, for the first test-day return
        oos.append(seg.set_index("date")["equity"].pct_change().dropna())
        rows.append({"train": f"{w['train_start'].date()} to {w['train_end'].date()}",
                     "test": f"{w['test_start'].date()} to {w['test_end'].date()}",
                     "chosen": params_label(v["params"]), "train_sharpe": best_train["sharpe"],
                     "train_return_pct": best_train["return_pct"], "test_sharpe": te["sharpe"],
                     "test_return_pct": te["return_pct"], "test_trades": te["trades"]})
    if not oos:
        return {"windows": rows, "oos": None, "oos_equity": pd.DataFrame()}
    r = pd.concat(oos)
    r = r[~r.index.duplicated()]
    eq = (1 + r).cumprod()
    curve = pd.concat([pd.Series([1.0], index=[eq.index[0] - pd.Timedelta(days=1)]), eq])
    stats = risk_stats(r)
    train_sh = [x["train_sharpe"] for x in rows if x["train_sharpe"] is not None]
    summary = {"start": str(eq.index[0].date()), "end": str(eq.index[-1].date()),
               "total_return_pct": round(float((eq.iloc[-1] - 1) * 100), 2),
               "cagr_pct": round(_cagr(curve.reset_index(drop=True), pd.Series(curve.index)) * 100, 2),
               "max_drawdown_pct": round(_max_dd(curve) * 100, 2),
               **stats, "trades": int(sum(x["test_trades"] for x in rows)),
               "avg_train_sharpe": round(float(np.mean(train_sh)), 2) if train_sh else None}
    if summary["sharpe"] is not None and summary["avg_train_sharpe"]:
        # Walk-forward efficiency: how much of the in-sample Sharpe survives out of sample.
        summary["efficiency"] = round(summary["sharpe"] / summary["avg_train_sharpe"], 2) if summary["avg_train_sharpe"] > 0 else None
    return {"windows": rows, "oos": summary,
            "oos_equity": pd.DataFrame({"date": eq.index, "equity": eq.values})}


# ---- strategy comparison -------------------------------------------------------------------

def run_compare(st: Settings, prices, universe, divs, bench, start, end, universe_mode: str, synthetic: bool,
                use_holdout: bool = False, strategies: list[str] | None = None, progress=print) -> Path:
    """Every strategy and every variant in its grid, then walk-forward, all before the held-back
    period; optionally one final test of each strategy's pre-holdout pick on the held-back period."""
    from .runs import build_backtester
    rs = research_settings(st)
    h = holdout_start(st)
    start = pd.Timestamp(start)
    pre_end = min(pd.Timestamp(end), h - pd.Timedelta(days=1))
    if pre_end <= start:
        raise ValueError(f"Nothing to test before the held-back period ({h.date()}). Pick an earlier start.")
    base = ScreenConfig.from_settings(st.section("screen"), st.section("universe"))
    slip = float(st.section("execution").get("slippage_bps", 0))
    wins = windows(start, pre_end, int(rs["train_years"]), int(rs["test_months"]))
    out_dir = st.reports_dir / f"{datetime.now():%Y%m%d-%H%M%S}-compare{'-demo' if synthetic else ''}"
    out_dir.mkdir(parents=True, exist_ok=True)
    results, curves = [], {}
    for sid in strategies or [s.id for s in STRATEGIES]:
        sp = BY_ID[sid]
        grid = sp.grid if sp.defaults in sp.grid else [sp.defaults] + sp.grid
        runs_ = []
        for params in grid:
            progress(f"{sp.label}: {params_label(params)}")
            sig = compute_strategy_signals(sid, params, prices, base, universe)
            res = build_backtester(st, prices, universe, divs, signals=sig).run(start, pre_end)
            summ = summarize(res.equity, res.trades, bench, slippage_bps=slip)
            eq = res.equity.assign(date=pd.to_datetime(res.equity["date"]))
            runs_.append({"params": params, "equity": eq, "trades": res.trades, "summary": summ})
            log_variant(st, {"report": out_dir.name, "kind": "walkforward", "strategy": sid, "params": json.dumps(params),
                             "universe": universe_mode, "start": str(start.date()), "end": str(pre_end.date()),
                             "synthetic": synthetic, "used_holdout": False, "cagr_pct": summ.get("cagr_pct"),
                             "sharpe": summ.get("sharpe"), "trades": summ.get("trades")})
        default = next(r for r in runs_ if r["params"] == sp.defaults)
        wf = walk_forward(runs_, wins)
        curves[sid] = default["equity"].set_index("date")["equity"]
        if not wf["oos_equity"].empty:
            write_csv(out_dir / f"oos-{sid}.csv", wf["oos_equity"].assign(strategy=sid))
        entry = {"id": sid, "label": sp.label, "description": sp.description, "defaults": sp.defaults,
                 "in_sample": {k: default["summary"].get(k) for k in
                               ("cagr_pct", "total_return_pct", "gross_total_return_pct", "max_drawdown_pct", "sharpe",
                                "t_stat", "excess_t_stat", "trades", "win_rate_pct", "expectancy_pct", "max_dd_days", "avg_exposure_pct",
                                "benchmark_cagr_pct", "half_kelly_fraction")},
                 "variants": [{"params": params_label(r["params"]), "cagr_pct": r["summary"].get("cagr_pct"),
                               "sharpe": r["summary"].get("sharpe"), "max_drawdown_pct": r["summary"].get("max_drawdown_pct"),
                               "trades": r["summary"].get("trades"), "is_default": r["params"] == sp.defaults} for r in runs_],
                 "walk_forward": {"windows": wf["windows"], "oos": wf["oos"]}}
        if use_holdout:
            # The variant with the best Sharpe over all pre-holdout data is the one taken to the final test.
            pick = max(runs_, key=lambda r: r["summary"].get("sharpe") if r["summary"].get("sharpe") is not None else -np.inf)
            progress(f"{sp.label}: held-back test with {params_label(pick['params'])}")
            sig = compute_strategy_signals(sid, pick["params"], prices, base, universe)
            hres = build_backtester(st, prices, universe, divs, signals=sig).run(h, pd.Timestamp(end))
            hs = summarize(hres.equity, hres.trades, bench, slippage_bps=slip)
            entry["holdout"] = {"params": params_label(pick["params"]), **{k: hs.get(k) for k in
                                ("start", "end", "total_return_pct", "cagr_pct", "max_drawdown_pct", "sharpe", "trades",
                                 "benchmark_total_return_pct")}}
            log_variant(st, {"report": out_dir.name, "kind": "holdout", "strategy": sid, "params": json.dumps(pick["params"]),
                             "universe": universe_mode, "start": str(h.date()), "end": str(pd.Timestamp(end).date()),
                             "synthetic": synthetic, "used_holdout": True, "cagr_pct": hs.get("cagr_pct"),
                             "sharpe": hs.get("sharpe"), "trades": hs.get("trades")})
        entry["counts"] = variant_counts(st, sid, synthetic)
        results.append(entry)

    write_csv(out_dir / "equity.csv", pd.DataFrame(curves).rename_axis("date").reset_index())
    if bench is not None and not bench.empty:
        b = bench.copy()
        b["date"] = pd.to_datetime(b["date"])
        write_csv(out_dir / "benchmark.csv", b[(b["date"] >= start) & (b["date"] <= pre_end)])
    notes = []
    if synthetic:
        notes.append("SYNTHETIC DATA. Random walks, not real stocks. This only shows the engine works.")
    if universe_mode == "pit" and not synthetic and not index_changes_between(universe, start, pre_end):
        notes.append("WARNING: no index changes are recorded for these dates, so today's list stands in for the past. "
                     "Results carry survivorship bias.")
    if universe_mode == "current":
        notes.append("WARNING: today's index list applied to the past. Results carry survivorship bias.")
    notes.append(f"In-sample runs and walk-forward stop at {pre_end.date()}; {h.date()} onward is held back"
                 + (" and was opened for this report." if use_holdout else "."))
    summary = {"kind": "compare", "start": str(start.date()), "end": str(pre_end.date()), "holdout_start": str(h.date()),
               "holdout_opened": use_holdout, "train_years": int(rs["train_years"]), "test_months": int(rs["test_months"]),
               "windows": len(wins), "strategies": results, "notes": notes, "synthetic": synthetic, "universe": universe_mode}
    write_text(out_dir / "summary.json", json.dumps(summary, indent=2, default=str))
    write_text(out_dir / "meta.json", json.dumps({"tag": "compare", "kind": "compare", "created": datetime.now().isoformat(timespec="seconds"),
                                                    "params": {"start": str(start.date()), "end": str(pd.Timestamp(end).date()),
                                                               "universe": universe_mode, "synthetic": synthetic,
                                                               "holdout": use_holdout}}, indent=2))
    _write_compare_md(out_dir, summary)
    return out_dir


def _fmt(v, d=1, sign=False):
    return "–" if v is None else (f"{v:+.{d}f}" if sign else f"{v:.{d}f}")


def _write_compare_md(out_dir: Path, s: dict) -> None:
    lines = ["# Strategy comparison", "", *[f"> {n}" for n in s["notes"]], "",
             f"In-sample: {s['start']} to {s['end']}. Walk-forward: {s['windows']} windows, train {s['train_years']}y, test {s['test_months']}m.", "",
             "| Strategy | CAGR % | Sharpe | Max DD % | t-stat vs Nifty | Trades | OOS CAGR % | OOS Sharpe | WF efficiency |",
             "|---|---:|---:|---:|---:|---:|---:|---:|---:|"]
    for r in s["strategies"]:
        i, o = r["in_sample"], r["walk_forward"]["oos"] or {}
        lines.append(f"| {r['label']} | {_fmt(i['cagr_pct'])} | {_fmt(i['sharpe'], 2)} | {_fmt(i['max_drawdown_pct'])} | "
                     f"{_fmt(i['excess_t_stat'], 2)} | {i['trades']} | {_fmt(o.get('cagr_pct'))} | {_fmt(o.get('sharpe'), 2)} | {_fmt(o.get('efficiency'), 2)} |")
    if any("holdout" in r for r in s["strategies"]):
        lines += ["", f"## Held-back period ({s['holdout_start']} onward)", "", "| Strategy | Settings | Return % | Sharpe | Trades |", "|---|---|---:|---:|---:|"]
        for r in s["strategies"]:
            hh = r.get("holdout")
            if hh:
                lines.append(f"| {r['label']} | {hh['params']} | {_fmt(hh['total_return_pct'])} | {_fmt(hh['sharpe'], 2)} | {hh['trades']} |")
    write_text(out_dir / "summary.md", "\n".join(lines) + "\n")
