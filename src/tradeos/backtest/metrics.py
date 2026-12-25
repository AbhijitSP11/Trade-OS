"""Performance statistics and report writing."""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd

from ..files import write_csv, write_text

TRADING_DAYS = 248  # approx NSE sessions per year


def _cagr(series: pd.Series, dates: pd.Series) -> float:
    if len(series) < 2 or series.iloc[0] <= 0:
        return float("nan")
    years = (dates.iloc[-1] - dates.iloc[0]).days / 365.25
    return (series.iloc[-1] / series.iloc[0]) ** (1 / years) - 1 if years > 0 else float("nan")


def _max_dd(series: pd.Series) -> float:
    peak = series.cummax()
    return float((series / peak - 1).min())


def drawdown_durations(series: pd.Series, dates: pd.Series) -> tuple[int, int, bool]:
    """Longest stretch from a peak until it is regained: (sessions, calendar days, still underwater at the end)."""
    v = series.to_numpy(dtype=float)
    d = pd.to_datetime(pd.Series(dates)).reset_index(drop=True)
    best = (0, 0, False)
    peak_i, peak = 0, v[0] if len(v) else 0.0
    for i in range(1, len(v)):
        if v[i] >= peak:
            n = i - peak_i
            if n > 1 and n - 1 > best[0]:
                best = (n - 1, int((d.iloc[i] - d.iloc[peak_i]).days), False)
            peak_i, peak = i, v[i]
    n = len(v) - 1 - peak_i
    if n > best[0]:
        best = (n, int((d.iloc[len(v) - 1] - d.iloc[peak_i]).days), True)
    return best


def risk_stats(rets: pd.Series) -> dict:
    """Daily-return statistics: annual volatility, Sharpe, Sortino and the t-stat of the mean."""
    rets = rets.dropna()
    if len(rets) < 2 or rets.std() == 0:
        return {"annual_vol_pct": None, "sharpe": None, "sortino": None, "t_stat": None, "sessions": int(len(rets))}
    sd = rets.std()
    down = rets[rets < 0].std()
    return {
        "annual_vol_pct": round(float(sd * np.sqrt(TRADING_DAYS) * 100), 2),
        "sharpe": round(float(rets.mean() / sd * np.sqrt(TRADING_DAYS)), 2),
        "sortino": round(float(rets.mean() / down * np.sqrt(TRADING_DAYS)), 2) if down and down > 0 else None,
        # t-stat of the mean daily return: below about 2, the result could easily be luck.
        "t_stat": round(float(rets.mean() / sd * np.sqrt(len(rets))), 2),
        "sessions": int(len(rets)),
    }


def kelly(trades: pd.DataFrame) -> dict:
    """Kelly fraction from trade results, for information only (sizing stays in settings).

    f = W - (1 - W) / R, with W the win rate and R the average win over the average loss.
    Full Kelly is far too aggressive on estimated numbers; half Kelly is the usual ceiling.
    """
    if trades is None or trades.empty:
        return {}
    r = trades["return_pct"] / 100
    wins, losses = r[r > 0], r[r <= 0]
    if wins.empty or losses.empty or losses.mean() == 0:
        return {}
    w, ratio = len(wins) / len(r), wins.mean() / -losses.mean()
    f = w - (1 - w) / ratio
    return {"kelly_fraction": round(float(f), 3), "half_kelly_fraction": round(float(f / 2), 3),
            "win_loss_ratio": round(float(ratio), 2)}


def summarize(equity: pd.DataFrame, trades: pd.DataFrame, benchmark: pd.DataFrame | None = None,
              slippage_bps: float = 0.0) -> dict:
    eq = equity.copy()
    eq["date"] = pd.to_datetime(eq["date"])
    rets = eq["equity"].pct_change().dropna()
    out: dict = {
        "start": str(eq["date"].iloc[0].date()) if len(eq) else None,
        "end": str(eq["date"].iloc[-1].date()) if len(eq) else None,
        "start_equity": float(eq["equity"].iloc[0]) if len(eq) else None,
        "end_equity": round(float(eq["equity"].iloc[-1]), 2) if len(eq) else None,
        "total_return_pct": round((eq["equity"].iloc[-1] / eq["equity"].iloc[0] - 1) * 100, 2) if len(eq) else None,
        "cagr_pct": round(_cagr(eq["equity"], eq["date"]) * 100, 2) if len(eq) else None,
        "max_drawdown_pct": round(_max_dd(eq["equity"]) * 100, 2) if len(eq) else None,
        **risk_stats(rets),
        "avg_exposure_pct": round(float((eq["invested"] / eq["equity"]).mean() * 100), 1) if len(eq) else None,
    }
    if len(eq) > 1:
        n, days, ongoing = drawdown_durations(eq["equity"], eq["date"])
        out.update({"max_dd_sessions": n, "max_dd_days": days, "dd_ongoing": ongoing})
        cagr, mdd = out.get("cagr_pct"), out.get("max_drawdown_pct")
        out["calmar"] = round(cagr / -mdd, 2) if cagr is not None and mdd and mdd < 0 else None
    if trades is not None and not trades.empty:
        wins = trades[trades["pnl"] > 0]
        losses = trades[trades["pnl"] <= 0]
        gross_loss = -losses["pnl"].sum()
        out.update(
            {
                "trades": int(len(trades)),
                "win_rate_pct": round(len(wins) / len(trades) * 100, 1),
                "avg_win_pct": round(float(wins["return_pct"].mean()), 2) if len(wins) else 0.0,
                "avg_loss_pct": round(float(losses["return_pct"].mean()), 2) if len(losses) else 0.0,
                "expectancy_pct": round(float(trades["return_pct"].mean()), 2),
                "profit_factor": round(float(wins["pnl"].sum() / gross_loss), 2) if gross_loss > 0 else None,
                "avg_days_held": round(float(trades["days_held"].mean()), 1),
                "total_costs": round(float(trades["costs"].sum()), 2),
                "total_dividends": round(float(trades["dividends"].sum()), 2),
                "exit_reasons": trades["exit_reason"].value_counts().to_dict(),
            }
        )
        # Gross (before costs and slippage) next to net, so cost drag is visible.
        slippage = 0.0
        if slippage_bps:
            # Fill prices already include slippage; this estimates what it cost in rupees.
            slippage = float(((trades["entry_price"] + trades["exit_price"]) * trades["qty"]).sum() * slippage_bps / 10_000)
        drag = float(trades["costs"].sum()) + slippage
        out["total_slippage"] = round(slippage, 2)
        if len(eq):
            gross_end = float(eq["equity"].iloc[-1]) + drag
            out["gross_end_equity"] = round(gross_end, 2)
            out["gross_total_return_pct"] = round((gross_end / eq["equity"].iloc[0] - 1) * 100, 2)
            out["cost_drag_pct"] = round(drag / float(eq["equity"].iloc[0]) * 100, 2)
        r = trades["return_pct"]
        out["trade_t_stat"] = round(float(r.mean() / r.std() * np.sqrt(len(r))), 2) if len(r) > 1 and r.std() > 0 else None
        out.update(kelly(trades))
    else:
        out["trades"] = 0
    if benchmark is not None and not benchmark.empty and len(eq):
        b = benchmark.copy()
        b["date"] = pd.to_datetime(b["date"])
        b = b[(b["date"] >= eq["date"].iloc[0]) & (b["date"] <= eq["date"].iloc[-1])]
        if len(b) > 1:
            out["benchmark_total_return_pct"] = round((b["tri"].iloc[-1] / b["tri"].iloc[0] - 1) * 100, 2)
            out["benchmark_cagr_pct"] = round(_cagr(b["tri"], b["date"]) * 100, 2)
            out["benchmark_max_drawdown_pct"] = round(_max_dd(b["tri"]) * 100, 2)
            if out.get("cagr_pct") is not None:
                out["excess_cagr_pct"] = round(out["cagr_pct"] - out["benchmark_cagr_pct"], 2)
            # Is the lead over the Nifty more than luck? t_stat above only tests against zero,
            # which a rising market passes on its own.
            both = pd.merge(eq[["date", "equity"]], b[["date", "tri"]], on="date")
            excess = (both["equity"].pct_change() - both["tri"].pct_change()).dropna()
            out["excess_t_stat"] = risk_stats(excess)["t_stat"]
    return out


def write_report(out_dir: Path, result, summary: dict, notes: list[str]) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    write_csv(out_dir / "equity.csv", result.equity)
    write_csv(out_dir / "trades.csv", result.trades)
    write_csv(out_dir / "skipped.csv", result.skipped)
    write_text(out_dir / "summary.json", json.dumps({**summary, **result.config, "notes": notes}, indent=2, default=str))
    lines = ["# Backtest summary", ""]
    for n in notes:
        lines.append(f"> {n}")
    lines.append("")
    lines.append("| Metric | Value |")
    lines.append("|---|---|")
    for k, v in summary.items():
        lines.append(f"| {k} | {v} |")
    write_text(out_dir / "summary.md", "\n".join(lines) + "\n")
    return out_dir
