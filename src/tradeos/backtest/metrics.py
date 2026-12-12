"""Performance statistics and report writing."""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd

TRADING_DAYS = 248  # approx NSE sessions per year


def _cagr(series: pd.Series, dates: pd.Series) -> float:
    if len(series) < 2 or series.iloc[0] <= 0:
        return float("nan")
    years = (dates.iloc[-1] - dates.iloc[0]).days / 365.25
    return (series.iloc[-1] / series.iloc[0]) ** (1 / years) - 1 if years > 0 else float("nan")


def _max_dd(series: pd.Series) -> float:
    peak = series.cummax()
    return float((series / peak - 1).min())


def summarize(equity: pd.DataFrame, trades: pd.DataFrame, benchmark: pd.DataFrame | None = None) -> dict:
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
        "sharpe": round(float(rets.mean() / rets.std() * np.sqrt(TRADING_DAYS)), 2) if len(rets) > 1 and rets.std() > 0 else None,
        "avg_exposure_pct": round(float((eq["invested"] / eq["equity"]).mean() * 100), 1) if len(eq) else None,
    }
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
    return out


def write_report(out_dir: Path, result, summary: dict, notes: list[str]) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    result.equity.to_csv(out_dir / "equity.csv", index=False)
    result.trades.to_csv(out_dir / "trades.csv", index=False)
    result.skipped.to_csv(out_dir / "skipped.csv", index=False)
    (out_dir / "summary.json").write_text(json.dumps({**summary, **result.config, "notes": notes}, indent=2, default=str))
    lines = ["# Backtest summary", ""]
    for n in notes:
        lines.append(f"> {n}")
    lines.append("")
    lines.append("| Metric | Value |")
    lines.append("|---|---|")
    for k, v in summary.items():
        lines.append(f"| {k} | {v} |")
    (out_dir / "summary.md").write_text("\n".join(lines) + "\n")
    return out_dir
