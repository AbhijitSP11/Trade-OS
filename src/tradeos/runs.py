"""Run backtests and read saved reports. Shared by the CLI and the local API."""
from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

import pandas as pd

from .backtest.costs import CostModel
from .backtest.engine import Backtester, ExecConfig
from .backtest.metrics import summarize, write_report
from .backtest.strategy import ScreenConfig
from .config import Settings
from .data.actions import dividends_on_adjusted
from .data.store import Store
from .data.universe import PointInTimeUniverse, StaticUniverse, parse_changes, parse_constituents
from .files import read_parquet, write_csv, write_text
from .risk.rules import RiskConfig

CHANGES_FILE = "nifty500_changes.csv"
CONSTITUENTS_FILE = "ind_nifty500list.csv"


class SetupError(RuntimeError):
    """A missing input the user has to provide (shown as a friendly message)."""


def load_universe(store: Store, mode: str = "pit") -> PointInTimeUniverse:
    cpath = store.manual / CONSTITUENTS_FILE
    if not cpath.exists():
        raise SetupError(f"Missing {cpath}. Download the Nifty 500 list from niftyindices.com and run "
                         f"`tradeos import-constituents FILE`.")
    current = parse_constituents(cpath.read_text())
    if mode == "current":
        return StaticUniverse(current)
    chpath = store.manual / CHANGES_FILE
    if not chpath.exists():
        raise SetupError(f"Missing {chpath}. Run `tradeos init` and fill it in from NSE Indices press "
                         f"releases, or use universe 'current' (biased).")
    return PointInTimeUniverse(current, parse_changes(chpath.read_text()))


def mood_block(st: Settings, prices, universe, benchmark, gate: str | None = None) -> tuple[set, str | None]:
    """Days the [regime] gate (or `gate`) blocks new entries, and a note for the report."""
    from .market import regime
    cfg = regime.config(st)
    gate = cfg["gate"] if gate is None else gate
    if gate == "off":
        return set(), None
    table = regime.for_backtest(prices, universe, benchmark, cfg["breadth_min"], cfg["index_sma"])
    days = regime.blocked_days(table, gate)
    return days, (f"Market mood gate '{gate}': no new entries on {len(days)} evenings "
                  f"(Nifty below its {cfg['index_sma']}-day average and/or under {cfg['breadth_min']:.0f}% of members above theirs).")


def build_backtester(st: Settings, prices, universe, dividends, signals=None, entry_block=None) -> Backtester:
    return Backtester(
        prices=prices,
        universe=universe,
        risk=RiskConfig.from_settings(st.section("portfolio"), st.section("exits")),
        screen=ScreenConfig.from_settings(st.section("screen"), st.section("universe")),
        costs=CostModel.from_settings(st.section("costs")),
        execution=ExecConfig.from_settings(st.section("execution")),
        starting_capital=float(st.section("portfolio")["starting_capital"]),
        dividends=dividends,
        signals=signals,
        entry_block=entry_block,
    )


def _save(st: Settings, result, benchmark: pd.DataFrame | None, notes: list[str], tag: str, params: dict) -> Path:
    from .research import checklist, log_variant
    summary = summarize(result.equity, result.trades, benchmark,
                        slippage_bps=float(st.section("execution").get("slippage_bps", 0)))
    out = st.reports_dir / f"{datetime.now():%Y%m%d-%H%M%S}-{tag}"
    write_report(out, result, summary, notes)
    meta = {"tag": tag, "created": datetime.now().isoformat(timespec="seconds"), "params": params,
            "settings": {k: st.section(k) for k in ("portfolio", "exits", "execution", "screen", "universe", "research", "regime")}}
    write_text(out / "meta.json", json.dumps(meta, indent=2, default=str))
    if benchmark is not None and not benchmark.empty and not result.equity.empty:
        b = benchmark.copy()
        b["date"] = pd.to_datetime(b["date"])
        eq = result.equity
        b = b[(b["date"] >= eq["date"].iloc[0]) & (b["date"] <= eq["date"].iloc[-1])]
        write_csv(out / "benchmark.csv", b)
    log_variant(st, {"report": out.name, "kind": "holdout" if params.get("kind") == "holdout" else "backtest",
                     "strategy": params.get("strategy", "breakout"), "params": json.dumps(params.get("strategy_params", {})),
                     "universe": params.get("universe", ""), "start": summary.get("start"), "end": summary.get("end"),
                     "synthetic": bool(params.get("synthetic")), "used_holdout": bool(params.get("used_holdout")),
                     "cagr_pct": summary.get("cagr_pct"), "sharpe": summary.get("sharpe"), "trades": summary.get("trades")})
    items = checklist(st, {**summary, "notes": notes}, result.trades, meta)
    write_text(out / "checklist.json", json.dumps(items, indent=2))
    return out


def _strategy(st: Settings, strategy: str, strategy_params: dict | None, prices, universe):
    from .backtest.strategies import BY_ID, compute_strategy_signals, spec
    spec(strategy)
    params = {**BY_ID[strategy].defaults, **(strategy_params or {})}
    base = ScreenConfig.from_settings(st.section("screen"), st.section("universe"))
    if strategy == "breakout" and not strategy_params:
        params = {"breakout_lookback": base.breakout_lookback, "volume_surge": base.volume_surge}
        return params, None            # the settings file's own screen
    return params, compute_strategy_signals(strategy, params, prices, base, universe)


def _real_inputs(st: Settings, universe_mode: str):
    store = Store(st.data_dir)
    universe = load_universe(store, universe_mode)
    prices = {s: store.read_ohlcv(s) for s in universe.all_symbols_ever()}
    have = {s: p for s, p in prices.items() if p is not None}
    if not have:
        raise SetupError("No price data. Run `tradeos eod --backfill` first, or try the demo.")
    notes = [f"Universe mode: {universe_mode}"]
    if universe_mode == "current":
        notes.append("WARNING: today's index list applied to the past. Results carry survivorship bias.")
    missing = sorted(set(prices) - set(have))
    if missing:
        notes.append(f"{len(missing)} past/present members have no price data; survivorship gap remains for them.")
    bench = store.read_table("benchmark_tri")
    if bench is None:
        notes.append("No Nifty 50 TRI imported; no benchmark comparison.")
    divs = dividends_on_adjusted(st)
    if divs.empty:
        divs = None
        notes.append("No dividends are recorded; none are credited.")
    return have, universe, divs, bench, notes


def run_backtest(st: Settings, start: str, end: str, universe_mode: str = "pit", strategy: str = "breakout",
                 strategy_params: dict | None = None, use_holdout: bool = False) -> Path:
    from .research import clip_to_holdout, index_changes_between
    try:
        s0, e0, clip_note = clip_to_holdout(st, start, end, use_holdout)
    except ValueError as e:
        raise SetupError(str(e))
    have, universe, divs, bench, notes = _real_inputs(st, universe_mode)
    if clip_note:
        notes.append(clip_note)
    params, signals = _strategy(st, strategy, strategy_params, have, universe)
    block, mood_note = mood_block(st, have, universe, bench)
    if mood_note:
        notes.append(mood_note)
    result = build_backtester(st, have, universe, divs, signals=signals, entry_block=block).run(s0, e0)
    return _save(st, result, bench, notes, f"{strategy}-{universe_mode}" if strategy != "breakout" else universe_mode,
                 {"start": str(s0.date()), "end": str(e0.date()), "universe": universe_mode, "strategy": strategy,
                  "index_changes": index_changes_between(universe, s0, e0),
                  "strategy_params": params, "used_holdout": bool(use_holdout and clip_note is None and e0 >= _h(st))})


def _h(st: Settings):
    from .research import holdout_start
    return holdout_start(st)


def _demo_inputs(seed: int = 7):
    from .synthetic import make_dataset
    prices, current, changes, divs, bench = make_dataset(seed=seed)
    universe = PointInTimeUniverse(current, parse_changes(changes.to_csv(index=False)))
    return prices, universe, divs, bench


def run_demo(st: Settings, start: str = "2017-01-01", end: str = "2026-11-30", seed: int = 7, strategy: str = "breakout",
             strategy_params: dict | None = None, use_holdout: bool = False) -> Path:
    from .research import clip_to_holdout
    try:
        s0, e0, clip_note = clip_to_holdout(st, start, end, use_holdout)
    except ValueError as e:
        raise SetupError(str(e))
    prices, universe, divs, bench = _demo_inputs(seed)
    params, signals = _strategy(st, strategy, strategy_params, prices, universe)
    block, mood_note = mood_block(st, prices, universe, bench)
    result = build_backtester(st, prices, universe, divs, signals=signals, entry_block=block).run(s0, e0)
    notes = ["SYNTHETIC DATA. Random walks, not real stocks. This only shows the engine works."]
    if mood_note:
        notes.append(mood_note)
    if clip_note:
        notes.append(clip_note)
    return _save(st, result, bench, notes, "demo" if strategy == "breakout" else f"{strategy}-demo",
                 {"start": str(s0.date()), "end": str(e0.date()), "seed": seed, "synthetic": True, "strategy": strategy,
                  "strategy_params": params, "universe": "pit",
                  "used_holdout": bool(use_holdout and clip_note is None and e0 >= _h(st))})


def compare(st: Settings, start: str, end: str, universe_mode: str = "pit", demo: bool = False,
            use_holdout: bool = False, strategies: list[str] | None = None, progress=print) -> Path:
    from .research import run_compare
    if demo:
        prices, universe, divs, bench = _demo_inputs()
        universe_mode = "pit"
    else:
        prices, universe, divs, bench, _ = _real_inputs(st, universe_mode)
    try:
        return run_compare(st, prices, universe, divs, bench, start, end, universe_mode, demo, use_holdout, strategies, progress)
    except ValueError as e:
        raise SetupError(str(e))


# ---- reading reports ------------------------------------------------------------

def list_reports(st: Settings) -> list[dict]:
    root = st.reports_dir
    if not root.exists():
        return []
    out = []
    for d in sorted(root.iterdir(), reverse=True):
        if not (d / "summary.json").exists():
            continue
        s = json.loads((d / "summary.json").read_text())
        meta = json.loads((d / "meta.json").read_text()) if (d / "meta.json").exists() else {}
        out.append({
            "id": d.name,
            "kind": s.get("kind", "backtest"),
            "strategy": meta.get("params", {}).get("strategy", "breakout"),
            "tag": meta.get("tag", d.name.split("-")[-1]),
            "created": meta.get("created"),
            "synthetic": bool(meta.get("params", {}).get("synthetic")) or d.name.endswith("-demo"),
            "used_holdout": bool(meta.get("params", {}).get("used_holdout") or meta.get("params", {}).get("holdout")),
            "start": s.get("start"), "end": s.get("end"),
            "cagr_pct": s.get("cagr_pct"), "max_drawdown_pct": s.get("max_drawdown_pct"),
            "trades": s.get("trades"), "benchmark_cagr_pct": s.get("benchmark_cagr_pct"),
        })
    return out


def report_dir(st: Settings, report_id: str) -> Path:
    d = (st.reports_dir / report_id).resolve()
    if d.parent != st.reports_dir.resolve() or not (d / "summary.json").exists():
        raise FileNotFoundError(report_id)
    return d


def read_csv(path: Path) -> pd.DataFrame:
    if not path.exists() or path.stat().st_size == 0:
        return pd.DataFrame()
    try:
        return pd.read_csv(path)
    except pd.errors.EmptyDataError:
        return pd.DataFrame()


def data_status(st: Settings) -> dict:
    store = Store(st.data_dir)
    syms = store.ohlcv_symbols()
    last = None
    if syms:
        sample = [store.last_date(s) for s in syms[:50]]
        sample = [d for d in sample if d is not None]
        last = str(max(sample).date()) if sample else None
    bench = store.read_table("benchmark_tri")
    ca = store.read_table("corporate_actions")
    dl = store.read_table("delivery")
    cpath = store.manual / CONSTITUENTS_FILE
    chpath = store.manual / CHANGES_FILE
    n_changes = 0
    if chpath.exists():
        try:
            n_changes = len(parse_changes(chpath.read_text()))
        except Exception:
            n_changes = -1
    return {
        "dhan_credentials": bool(st.dhan_client_id and st.dhan_access_token),
        "price_symbols": len(syms),
        "price_last_date": last,
        "constituents": len(parse_constituents(cpath.read_text())) if cpath.exists() else 0,
        "index_changes": n_changes,
        "benchmark_days": 0 if bench is None else len(bench),
        "benchmark_range": None if bench is None or bench.empty else
            [str(pd.Timestamp(bench["date"].min()).date()), str(pd.Timestamp(bench["date"].max()).date())],
        "corporate_actions": 0 if ca is None else len(ca),
        "delivery_rows": 0 if dl is None else len(dl),
        "eod_last_date": _eod_last_date(store),
        "dhan_enabled": bool(st.data("ENABLE_DHAN")),
    }


def _eod_last_date(store: Store) -> str | None:
    d = store.store / "eod"
    files = sorted(d.glob("*.parquet")) if d.exists() else []
    if not files:
        return None
    last = read_parquet(files[-1], columns=["date"])["date"].max()
    return str(pd.Timestamp(last).date())


# ---- rulebook backtest ------------------------------------------------------------------------

def history_inputs(st: Settings, start: str, end: str, universe_mode: str = "pit", demo: bool = False,
                   use_holdout: bool = False):
    """Prices, point-in-time universe, benchmark and dated fundamentals for a replay over past
    dates, clipped before the held-back period unless opened. Returns (Inputs, start, end, used_holdout).
    Shared by the rulebook backtest and the pattern-card test."""
    from .backtest.rulebook_test import Inputs
    from .research import clip_to_holdout
    from .rules.fundamentals import fundamentals_history
    try:
        s0, e0, clip_note = clip_to_holdout(st, start, end, use_holdout)
    except ValueError as e:
        raise SetupError(str(e))
    if demo:
        prices, universe, _, bench_df = _demo_inputs()
        notes = ["SYNTHETIC data: random walks, not real prices. The numbers mean nothing."]
        fund = fundamentals_history(st).iloc[0:0]
    else:
        prices, universe, _, bench_df, notes = _real_inputs(st, universe_mode)
        fund = fundamentals_history(st)
        if bench_df is None:
            etf = Store(st.data_dir).read_ohlcv("NIFTYBEES")
            if etf is not None:
                bench_df = etf.rename(columns={"close": "tri"})[["date", "tri"]]
                notes.append("Benchmark: NIFTYBEES ETF close (no Nifty 50 TRI imported).")
    bench = None
    if bench_df is not None and not bench_df.empty:
        bench = bench_df.assign(date=pd.to_datetime(bench_df["date"])).set_index("date")["tri"].astype(float).sort_index()
    if clip_note:
        notes.append(clip_note)
    inp = Inputs(prices=prices, universe=universe, bench=bench, fundamentals=fund, notes=notes)
    used_holdout = bool(use_holdout and clip_note is None and e0 >= _h(st))
    return inp, s0, e0, used_holdout


def rulebook_test(st: Settings, start: str, end: str, universe_mode: str = "pit", demo: bool = False,
                  use_holdout: bool = False, top_n: int = 5, rules_text: str | None = None,
                  compare_text: str | None = None, progress=None) -> Path:
    """Replay a rulebook (default: the current one) at past month-ends; optionally a second one
    side by side (a proposed change). Saves under reports/rulebook/."""
    from .backtest.rulebook_test import run, save
    from .rules.rulebook import RulebookError, load_rulebook, parse_rulebook
    try:
        rb = parse_rulebook(rules_text, "proposed") if rules_text else load_rulebook(st)
        other = parse_rulebook(compare_text, "proposed") if compare_text else None
    except RulebookError as e:
        raise SetupError(f"Rulebook problem: {e}")
    inp, s0, e0, used_holdout = history_inputs(st, start, end, universe_mode, demo, use_holdout)
    params = {"start": str(s0.date()), "end": str(e0.date()), "universe": universe_mode, "top_n": top_n,
              "synthetic": demo, "used_holdout": used_holdout}
    res = run(st, rb, inp, s0, e0, top_n, progress)
    if other is not None:
        res2 = run(st, other, inp, s0, e0, top_n, progress)
        res["summary"]["compare"] = {k: res2["summary"].get(k) for k in ("rulebook", "rulebook_hash", "bands", "verdicts", "rules", "ic", "portfolio")}
        res["summary"]["compare"]["rulebook"] = "proposed"
        params["compare_to"] = "proposed"
    return save(st, res, ("demo-" if demo else "") + rb.label, params)
