"""Market mood: is this a market to be buying in? Read before any new trade ("context").

Two plain checks on each day's close:
  index trend   the Nifty 50 (imported TRI, else the NIFTYBEES ETF) is above its 200-day average
  breadth       at least `breadth_min` % of index members close above their own 200-day average
Mood: good (both pass), caution (one passes), weak (neither).

The gate ([regime] gate in settings.toml) can stop new buys:
  off       never blocks (default)
  weak      blocks new buys on weak days
  caution   blocks new buys unless the mood is good
It is applied the same way in backtests (no new entries queued on a blocked evening) and on the
paper desk (a buy check), so the effect can be tested before it is trusted: `tradeos regime --test`.
In backtests breadth uses the point-in-time index members of each day. Exits are never blocked.
"""
from __future__ import annotations

import pandas as pd

from ..config import Settings
from ..files import write_text

GATES = ("off", "weak", "caution")
DEFAULTS = {"gate": "off", "breadth_min": 50.0, "index_sma": 200}
MIN_STOCKS = 20          # breadth needs at least this many members with a 200-day average


def config(st: Settings) -> dict:
    cfg = {**DEFAULTS, **st.section("regime")}
    gate = str(cfg["gate"]).strip().lower()
    if gate not in GATES:
        raise ValueError(f"[regime] gate must be one of {GATES}, not {gate!r}")
    return {"gate": gate, "breadth_min": float(cfg["breadth_min"]), "index_sma": int(cfg["index_sma"])}


def compute(closes: pd.DataFrame, index_close: pd.Series | None, members=None,
            breadth_min: float = 50.0, index_sma: int = 200) -> pd.DataFrame:
    """closes: date x symbol close prices. index_close: date-indexed series. members(day) -> set,
    or None to use every column. Returns one row per date with the checks and the mood."""
    closes = closes.sort_index()
    sma = closes.rolling(200, min_periods=200).mean()
    above = (closes > sma) & sma.notna()
    has = sma.notna()
    if members is not None:
        import numpy as np
        cols = list(closes.columns)
        arr = np.zeros(closes.shape, dtype=bool)
        last, cur = None, None
        for i, d in enumerate(closes.index):
            m = members(d)
            if m is not last:
                cur = np.array([c in m for c in cols], dtype=bool)
                last = m
            arr[i] = cur
        mask = pd.DataFrame(arr, index=closes.index, columns=cols)
        above, has = above & mask, has & mask
    n = has.sum(axis=1)
    breadth = (above.sum(axis=1) / n.where(n >= MIN_STOCKS) * 100)
    out = pd.DataFrame({"above_200d_pct": breadth, "stocks": n})
    if index_close is not None and len(index_close):
        ix = index_close.sort_index().astype(float)
        ix_sma = ix.rolling(index_sma, min_periods=index_sma).mean()
        out["index_close"] = ix.reindex(out.index).ffill()
        out["index_sma"] = ix_sma.reindex(out.index).ffill()
    else:
        out["index_close"], out["index_sma"] = float("nan"), float("nan")
    out["index_up"] = (out["index_close"] > out["index_sma"]).where(out["index_sma"].notna())
    out["breadth_ok"] = (out["above_200d_pct"] >= breadth_min).where(out["above_200d_pct"].notna())
    out["mood"] = [_mood(a, b) for a, b in zip(out["index_up"], out["breadth_ok"])]
    out.index.name = "date"
    return out


def _mood(index_up, breadth_ok) -> str:
    checks = [c for c in (index_up, breadth_ok) if c is not None and not pd.isna(c)]
    if not checks:
        return "unknown"
    passed = sum(bool(c) for c in checks)
    if len(checks) == 1:                       # only one check measurable: it decides alone
        return "good" if passed else "weak"
    return {2: "good", 1: "caution", 0: "weak"}[passed]


def blocks(mood: str, gate: str) -> bool:
    """True when the gate stops new buys on a day with this mood. Unknown mood never blocks."""
    if gate == "weak":
        return mood == "weak"
    if gate == "caution":
        return mood in ("weak", "caution")
    return False


def blocked_days(table: pd.DataFrame, gate: str) -> set[pd.Timestamp]:
    return {pd.Timestamp(d) for d, m in zip(table.index, table["mood"]) if blocks(m, gate)}


def for_backtest(prices: dict[str, pd.DataFrame], universe, benchmark: pd.DataFrame | None,
                 breadth_min: float = 50.0, index_sma: int = 200) -> pd.DataFrame:
    """Mood per day for a backtest, from the same prices and point-in-time members."""
    closes = pd.DataFrame({s: df.set_index("date")["close"] for s, df in prices.items() if df is not None and not df.empty})
    ix = None
    if benchmark is not None and not benchmark.empty:
        col = "tri" if "tri" in benchmark else "close"
        ix = benchmark.assign(date=pd.to_datetime(benchmark["date"])).set_index("date")[col]
    elif "NIFTYBEES" in prices:
        ix = prices["NIFTYBEES"].set_index("date")["close"]
    return compute(closes, ix, members=universe.members, breadth_min=breadth_min, index_sma=index_sma)


def today(st: Settings, sessions: int = 250) -> dict:
    """Today's mood for the Market tab and the paper desk, with a short history."""
    from ..data.bars import adjusted_bars, latest_date, sector_of
    from ..screener.sectors import benchmark_series
    cfg = config(st)
    end = latest_date(st)
    if end is None:
        return {"date": None, "mood": "unknown", "gate": cfg["gate"], "blocked": False, "series": [], **cfg}
    start = end - pd.Timedelta(days=int((sessions + 260) * 1.5))
    bars = adjusted_bars(st, start=start, end=end)
    members = set(sector_of(st))
    stocks = bars[bars["symbol"].isin(members)] if members else bars
    closes = stocks.pivot_table(index="date", columns="symbol", values="close")
    ix, ix_label, _ = benchmark_series(st, bars)
    if ix_label.startswith("Nifty 500 median"):
        ix = None
    t = compute(closes, ix, breadth_min=cfg["breadth_min"], index_sma=cfg["index_sma"]).tail(sessions)
    last = t.iloc[-1]
    mood = str(last["mood"])

    def num(v, d=2):
        return None if pd.isna(v) else round(float(v), d)
    return {
        "date": str(pd.Timestamp(t.index[-1]).date()), "mood": mood, "gate": cfg["gate"], "blocked": blocks(mood, cfg["gate"]),
        "index_label": ix_label if ix is not None else None,
        "index_close": num(last["index_close"]), "index_sma": num(last["index_sma"]),
        "index_up": None if pd.isna(last["index_up"]) else bool(last["index_up"]),
        "above_200d_pct": num(last["above_200d_pct"], 1), "breadth_min": cfg["breadth_min"],
        "breadth_ok": None if pd.isna(last["breadth_ok"]) else bool(last["breadth_ok"]),
        "stocks": int(last["stocks"]), "index_sma_days": cfg["index_sma"],
        "days_by_mood": {k: int(v) for k, v in t["mood"].value_counts().items()},
        "series": [{"date": str(pd.Timestamp(d).date()), "mood": m, "above_200d_pct": num(b, 1),
                    "index_close": num(c), "index_sma": num(s)}
                   for d, m, b, c, s in zip(t.index, t["mood"], t["above_200d_pct"], t["index_close"], t["index_sma"])],
    }


def test_gates(st: Settings, start: str = "2017-01-01", end: str | None = None, demo: bool = False,
               strategy: str = "breakout") -> dict:
    """Backtest the same strategy with the gate off, 'weak' and 'caution', before the held-back
    period, and keep the comparison. Each run is saved as a normal report (logged as a variant)."""
    import json
    from dataclasses import asdict  # noqa: F401
    from ..data.store import Store
    from ..research import clip_to_holdout
    from ..runs import _demo_inputs, _real_inputs, _save, _strategy, build_backtester, mood_block
    from ..backtest.metrics import summarize
    end = end or str(pd.Timestamp.today().date())
    s0, e0, clip_note = clip_to_holdout(st, start, end, False)
    if demo:
        prices, universe, divs, bench = _demo_inputs()
        notes = ["SYNTHETIC DATA. Random walks, not real stocks."]
    else:
        prices, universe, divs, bench, notes = _real_inputs(st, "pit")
    if clip_note:
        notes.append(clip_note)
    params, signals = _strategy(st, strategy, None, prices, universe)
    rows = []
    for gate in GATES:
        block, note = mood_block(st, prices, universe, bench, gate=gate)
        res = build_backtester(st, prices, universe, divs, signals=signals, entry_block=block).run(s0, e0)
        sm = summarize(res.equity, res.trades, bench, slippage_bps=float(st.section("execution").get("slippage_bps", 0)))
        rep = _save(st, res, bench, notes + ([note] if note else []), f"mood-{gate}" + ("-demo" if demo else ""),
                    {"start": str(s0.date()), "end": str(e0.date()), "universe": "pit", "strategy": strategy,
                     "strategy_params": {**params, "mood_gate": gate}, "synthetic": demo, "kind": "mood-test"})
        pick = lambda k: sm.get(k)  # noqa: E731
        rows.append({"gate": gate, "blocked_evenings": len(block), "report": rep.name,
                     "cagr_pct": pick("cagr_pct"), "sharpe": pick("sharpe"), "max_drawdown_pct": pick("max_drawdown_pct"),
                     "trades": pick("trades"), "win_rate_pct": pick("win_rate_pct"), "total_return_pct": pick("total_return_pct")})
    out = {"tested_at": pd.Timestamp.now().isoformat(timespec="seconds"), "start": str(s0.date()), "end": str(e0.date()),
           "strategy": strategy, "synthetic": demo, "rows": rows, "notes": notes}
    path = Store(st.data_dir).store / "regime_test.json"
    write_text(path, json.dumps(out, indent=2, default=str))
    return out


def last_test(st: Settings) -> dict | None:
    import json
    from ..data.store import Store
    path = Store(st.data_dir).store / "regime_test.json"
    return json.loads(path.read_text()) if path.exists() else None
