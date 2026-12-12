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
from .data.store import Store
from .data.universe import PointInTimeUniverse, StaticUniverse, parse_changes, parse_constituents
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


def build_backtester(st: Settings, prices, universe, dividends) -> Backtester:
    return Backtester(
        prices=prices,
        universe=universe,
        risk=RiskConfig.from_settings(st.section("portfolio"), st.section("exits")),
        screen=ScreenConfig.from_settings(st.section("screen"), st.section("universe")),
        costs=CostModel.from_settings(st.section("costs")),
        execution=ExecConfig.from_settings(st.section("execution")),
        starting_capital=float(st.section("portfolio")["starting_capital"]),
        dividends=dividends,
    )


def _save(st: Settings, result, benchmark: pd.DataFrame | None, notes: list[str], tag: str, params: dict) -> Path:
    summary = summarize(result.equity, result.trades, benchmark)
    out = st.reports_dir / f"{datetime.now():%Y%m%d-%H%M%S}-{tag}"
    write_report(out, result, summary, notes)
    meta = {"tag": tag, "created": datetime.now().isoformat(timespec="seconds"), "params": params,
            "settings": {k: st.section(k) for k in ("portfolio", "exits", "execution", "screen", "universe")}}
    (out / "meta.json").write_text(json.dumps(meta, indent=2, default=str))
    if benchmark is not None and not benchmark.empty and not result.equity.empty:
        b = benchmark.copy()
        b["date"] = pd.to_datetime(b["date"])
        eq = result.equity
        b = b[(b["date"] >= eq["date"].iloc[0]) & (b["date"] <= eq["date"].iloc[-1])]
        b.to_csv(out / "benchmark.csv", index=False)
    return out


def run_backtest(st: Settings, start: str, end: str, universe_mode: str = "pit") -> Path:
    store = Store(st.data_dir)
    universe = load_universe(store, universe_mode)
    prices = {s: store.read_ohlcv(s) for s in universe.all_symbols_ever()}
    have = {s: p for s, p in prices.items() if p is not None}
    if not have:
        raise SetupError("No price data. Run `tradeos dhan-fetch` first, or try the demo.")
    notes = [f"Universe mode: {universe_mode}"]
    if universe_mode == "current":
        notes.append("WARNING: today's index list applied to the past. Results carry survivorship bias.")
    missing = sorted(set(prices) - set(have))
    if missing:
        notes.append(f"{len(missing)} past/present members have no price data; survivorship gap remains for them.")
    bench = store.read_table("benchmark_tri")
    if bench is None:
        notes.append("No Nifty 50 TRI imported; no benchmark comparison.")
    divs = store.read_table("corporate_actions")
    if divs is None:
        notes.append("No corporate actions imported; dividends not credited.")
    result = build_backtester(st, have, universe, divs).run(start, end)
    return _save(st, result, bench, notes, universe_mode,
                 {"start": start, "end": end, "universe": universe_mode})


def run_demo(st: Settings, start: str = "2017-01-01", end: str = "2026-11-30", seed: int = 7) -> Path:
    from .synthetic import make_dataset
    prices, current, changes, divs, bench = make_dataset(seed=seed)
    universe = PointInTimeUniverse(current, parse_changes(changes.to_csv(index=False)))
    result = build_backtester(st, prices, universe, divs).run(start, end)
    notes = ["SYNTHETIC DATA. Random walks, not real stocks. This only shows the engine works."]
    return _save(st, result, bench, notes, "demo", {"start": start, "end": end, "seed": seed, "synthetic": True})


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
            "tag": meta.get("tag", d.name.split("-")[-1]),
            "created": meta.get("created"),
            "synthetic": bool(meta.get("params", {}).get("synthetic")) or d.name.endswith("-demo"),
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
    last = pd.read_parquet(files[-1], columns=["date"])["date"].max()
    return str(pd.Timestamp(last).date())
