"""Monte Carlo on a backtest's trades: how much of the result was the lucky order of trades?

Two checks, each 1,000 runs with a fixed seed (the same report always gives the same answer):
  reshuffle   the same trades in random order. The total is unchanged, so this shows the range of
              drawdowns you could have lived through with exactly these trades.
  bootstrap   trades drawn at random with replacement, as many as the backtest had. This shows the
              range of total returns a similar strategy might produce: a wide range, or a real
              chance of losing money, means the backtest's single number is fragile.
Each trade moves equity by its return times one position's weight (1 / max positions). Positions
that overlapped in time are treated one after another, so this is an approximation.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

RUNS = 1000
SEED = 42


def _paths(r: np.ndarray, w: float) -> tuple[np.ndarray, np.ndarray]:
    """r: runs x trades of trade returns (fractions). Returns final return % and max drawdown % per run."""
    eq = np.cumprod(1 + w * r, axis=1)
    eq = np.concatenate([np.ones((eq.shape[0], 1)), eq], axis=1)
    peak = np.maximum.accumulate(eq, axis=1)
    dd = (eq / peak - 1).min(axis=1) * 100
    return (eq[:, -1] - 1) * 100, dd


def _pct(x: np.ndarray) -> dict:
    return {f"p{q}": float(np.percentile(x, q)) for q in (5, 25, 50, 75, 95)}


def monte_carlo(trades: pd.DataFrame, max_positions: int, runs: int = RUNS, seed: int = SEED) -> dict:
    if trades is None or trades.empty or "return_pct" not in trades:
        return {"trades": 0, "note": "No trades in this report."}
    t = trades.sort_values(["exit_date", "entry_date"]) if "exit_date" in trades else trades
    r = pd.to_numeric(t["return_pct"], errors="coerce").dropna().to_numpy() / 100
    n = len(r)
    if n < 5:
        return {"trades": n, "note": "Fewer than 5 trades: nothing to resample."}
    w = 1.0 / max(1, max_positions)
    rng = np.random.default_rng(seed)
    actual_ret, actual_dd = _paths(r[None, :], w)
    shuffled = np.stack([rng.permutation(r) for _ in range(runs)])
    _, sh_dd = _paths(shuffled, w)
    boot = r[rng.integers(0, n, size=(runs, n))]
    b_ret, b_dd = _paths(boot, w)
    worse_dd = float((sh_dd < actual_dd[0]).mean() * 100)
    notes = []
    if (b_ret < 0).mean() > 0.1:
        notes.append(f"{(b_ret < 0).mean() * 100:.0f}% of resampled runs lost money: the edge is not reliable.")
    if worse_dd > 50:
        notes.append(f"In {worse_dd:.0f}% of reshuffles the drawdown was deeper than the backtest's: "
                     "plan for the deeper number.")
    if n < 30:
        notes.append(f"Only {n} trades: every range here is wide.")
    hist_edges = np.linspace(min(b_ret.min(), 0), max(b_ret.max(), 0), 21)
    counts, _ = np.histogram(b_ret, bins=hist_edges)
    return {
        "trades": n, "runs": runs, "seed": seed, "position_weight": w,
        "actual": {"return_pct": float(actual_ret[0]), "max_drawdown_pct": float(actual_dd[0])},
        "reshuffle_drawdown": _pct(sh_dd), "deeper_drawdown_pct": worse_dd,
        "bootstrap_return": _pct(b_ret), "bootstrap_drawdown": _pct(b_dd),
        "loss_chance_pct": float((b_ret < 0).mean() * 100),
        "histogram": [{"from": float(a), "to": float(b), "count": int(c)}
                      for a, b, c in zip(hist_edges[:-1], hist_edges[1:], counts)],
        "notes": notes,
    }
