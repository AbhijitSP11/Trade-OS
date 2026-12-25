"""Price history for pattern and link research, plus a small cache keyed on the stored data.

Real mode reads the VERIFIED daily prices that backtests use (data/store/ohlcv, every symbol that
was ever in the Nifty 500 list you imported). Demo mode uses the synthetic data set.
Outcomes used to judge a pattern or link stop before research.holdout_start, so the held-back
period stays unseen; today's readings still use the latest bars.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path

import pandas as pd

from ..config import Settings
from ..data.bars import COMPLETE_LOOKBACK, latest_complete
from ..data.store import Store
from ..files import write_text


@dataclass
class History:
    prices: dict[str, pd.DataFrame]     # symbol -> date, open, high, low, close, volume (sorted)
    sector: dict[str, str]              # symbol -> industry label ('' when unknown)
    cutoff: pd.Timestamp                # outcomes must land before this day
    synthetic: bool
    notes: list[str]


def load_history(st: Settings, demo: bool = False) -> History:
    from .. import runs
    from ..research import holdout_start
    if demo:
        prices, universe, _, _ = runs._demo_inputs()
        notes = ["SYNTHETIC data: random walks, not real prices. The numbers mean nothing."]
    else:
        try:
            prices, universe, _, _, notes = runs._real_inputs(st, "pit")
        except runs.SetupError:
            prices, universe, _, _, notes = runs._real_inputs(st, "current")
        newest = pd.concat([p[["date"]].tail(2 * COMPLETE_LOOKBACK).assign(symbol=s) for s, p in prices.items()])
        end = latest_complete(newest)
        prices = {s: p[p["date"] <= end] for s, p in prices.items()}
    clean = {}
    for s, p in prices.items():
        p = p.sort_values("date").reset_index(drop=True)
        p["date"] = pd.to_datetime(p["date"])
        if len(p) >= 60:
            clean[s] = p
    sector = {s: (universe.industry(s) or "") for s in clean}
    return History(prices=clean, sector=sector, cutoff=holdout_start(st), synthetic=demo, notes=list(notes))


def stamp(st: Settings, demo: bool, extra: str = "") -> str:
    """Changes when any stored price file changes (or the holdout date, or the code version)."""
    from ..research import holdout_start
    if demo:
        base = "demo"
    else:
        files = sorted((Store(st.data_dir).store / "ohlcv").glob("*.parquet"))
        base = "|".join(f"{f.name}:{f.stat().st_mtime_ns}" for f in files)
    return hashlib.sha256(f"{base}|{holdout_start(st).date()}|{extra}".encode()).hexdigest()[:16]


def cache_dir(st: Settings) -> Path:
    d = Store(st.data_dir).store / "research_cache"
    d.mkdir(parents=True, exist_ok=True)
    return d


def cached(st: Settings, name: str, key: str, build):
    """JSON-able result of build(), reused while `key` is unchanged."""
    path = cache_dir(st) / f"{name}.json"
    if path.exists():
        try:
            data = json.loads(path.read_text())
            if data.get("_key") == key:
                return data["value"]
        except (ValueError, KeyError):
            pass
    from ..backtest.rulebook_test import _no_nan
    value = _no_nan(build())
    write_text(path, json.dumps({"_key": key, "value": value}, default=str))
    return value
