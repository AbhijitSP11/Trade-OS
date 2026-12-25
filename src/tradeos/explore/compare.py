"""Seasonality and side-by-side stock comparison, from stored closing prices.

Seasonality: month-by-month returns for one stock, one sector (equal-weight: median daily
return of its members) or the Nifty 50, every year in the store, plus each month's average and
how often it was up. A pattern in a handful of years is usually chance: the count is shown.

Compare: up to 5 stocks from a common start. Growth of Rs 100, return, volatility, drawdown,
correlation of daily returns, delivery %, and your rulebook score and verdict where available.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from ..config import Settings
from ..data.bars import adjusted_bars, company_of, latest_date, sector_of
from ..research import holdout_start
from ..screener.sectors import BENCH_ETF

PERIOD_DAYS = {"3m": 92, "6m": 183, "1y": 365, "3y": 1096, "5y": 1827, "max": None}
MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
MAX_COMPARE = 5


class CompareError(ValueError):
    pass


def _series_for(st: Settings, symbol: str | None, sector: str | None) -> tuple[pd.Series, str]:
    if sector:
        members = [s for s, sec in sector_of(st).items() if sec == sector]
        if not members:
            raise CompareError(f"no Nifty 500 stocks in sector {sector!r}")
        bars = adjusted_bars(st, symbols=members)
        if bars.empty:
            raise CompareError("no stored prices for that sector")
        px = bars.pivot_table(index="date", columns="symbol", values="close").sort_index()
        daily = px.pct_change(fill_method=None).median(axis=1).fillna(0.0)
        return 100 * (1 + daily).cumprod(), f"{sector} (median stock, {len(members)} members)"
    sym = (symbol or BENCH_ETF).strip().upper()
    bars = adjusted_bars(st, symbols=[sym])
    if bars.empty:
        raise CompareError(f"no stored prices for {sym}")
    label = "Nifty 50 (NIFTYBEES ETF)" if sym == BENCH_ETF else sym
    return bars.set_index("date")["close"].astype(float), label


def seasonality(st: Settings, symbol: str | None = None, sector: str | None = None) -> dict:
    s, label = _series_for(st, symbol, sector)
    month_end = s.resample("ME").last().dropna()
    first_month_full = s.index.min().day <= 5
    rets = month_end.pct_change() * 100
    if not first_month_full:
        rets = rets.iloc[1:]
    rets = rets.dropna()
    last = s.index.max()
    grid: dict[int, dict] = {}
    for d, r in rets.items():
        partial = d.year == last.year and d.month == last.month and last.day < 25
        grid.setdefault(d.year, {})[MONTHS[d.month - 1]] = {"ret": float(r), "partial": partial}
    years = []
    for y in sorted(grid):
        row = {"year": y, **{m: grid[y].get(m, {}).get("ret") for m in MONTHS},
               "partial": [m for m in MONTHS if grid[y].get(m, {}).get("partial")]}
        yr = s[s.index.year == y]
        prev = s[s.index.year < y]
        base = prev.iloc[-1] if len(prev) else yr.iloc[0]
        row["year_ret"] = float((yr.iloc[-1] / base - 1) * 100)
        years.append(row)
    held_back = holdout_start(st)
    months = []
    for i, m in enumerate(MONTHS):
        vals = rets[(rets.index.month == i + 1) & (rets.index < held_back)
                    & ~((rets.index.year == last.year) & (rets.index.month == last.month) & (last.day < 25))]
        months.append({"month": m, "years": int(len(vals)), "avg": None if vals.empty else float(vals.mean()),
                       "median": None if vals.empty else float(vals.median()),
                       "up_pct": None if vals.empty else float((vals > 0).mean() * 100),
                       "best": None if vals.empty else float(vals.max()), "worst": None if vals.empty else float(vals.min())})
    return {"label": label, "first": str(s.index.min().date()), "last": str(last.date()), "years": years, "months": months,
            "note": f"{len(years)} calendar years of data. With fewer than about 10 years a month's average is mostly noise. "
                    f"The averages leave out {held_back.date()} and later, the held-back period."}


def _drawdown(s: pd.Series) -> pd.Series:
    return (s / s.cummax() - 1) * 100


def compare(st: Settings, symbols: list[str], period: str = "1y", with_benchmark: bool = True) -> dict:
    syms = []
    for x in symbols:
        x = x.strip().upper()
        if x and x not in syms:
            syms.append(x)
    if not syms:
        raise CompareError("pick at least one stock")
    if len(syms) > MAX_COMPARE:
        raise CompareError(f"at most {MAX_COMPARE} stocks at a time")
    if period not in PERIOD_DAYS:
        raise CompareError(f"period must be one of {', '.join(PERIOD_DAYS)}")
    end = latest_date(st)
    if end is None:
        raise CompareError("No NSE data stored yet. Run: tradeos eod --backfill")
    days = PERIOD_DAYS[period]
    start = None if days is None else end - pd.Timedelta(days=days)
    want = syms + ([BENCH_ETF] if with_benchmark and BENCH_ETF not in syms else [])
    bars = adjusted_bars(st, symbols=want, start=start, end=end, with_delivery=True)
    missing = [s for s in syms if s not in set(bars["symbol"])]
    if missing:
        raise CompareError(f"no stored prices for {', '.join(missing)}")
    px = bars.pivot_table(index="date", columns="symbol", values="close").sort_index()
    common = px[syms].dropna().index
    if len(common) < 2:
        raise CompareError("these stocks have no overlapping trading days in that period")
    px = px.loc[px.index >= common[0]].ffill()
    norm = px / px.iloc[0] * 100
    rets = px[syms].pct_change(fill_method=None).dropna(how="all")
    names, sectors = company_of(st), sector_of(st)
    scores = _scores(st, syms)
    screen = _screen_rows(st, syms)
    rows = []
    for s in syms:
        c = px[s].dropna()
        r = rets[s].dropna()
        yrs = max((c.index[-1] - c.index[0]).days / 365.25, 1e-9)
        dd = _drawdown(c)
        dv = bars[(bars["symbol"] == s)].tail(20)["deliv_pct"] if "deliv_pct" in bars else pd.Series(dtype=float)
        sc = screen.get(s, {})
        rows.append({
            "symbol": s, "company": names.get(s, ""), "sector": sectors.get(s, sc.get("sector") or ""),
            "close": float(c.iloc[-1]), "total_return_pct": float((c.iloc[-1] / c.iloc[0] - 1) * 100),
            "cagr_pct": float(((c.iloc[-1] / c.iloc[0]) ** (1 / yrs) - 1) * 100) if yrs >= 1 else None,
            "volatility_pct": float(r.std() * np.sqrt(252) * 100) if len(r) > 5 else None,
            "max_drawdown_pct": float(dd.min()), "current_drawdown_pct": float(dd.iloc[-1]),
            "best_day_pct": float(r.max() * 100) if len(r) else None, "worst_day_pct": float(r.min() * 100) if len(r) else None,
            "avg_delivery_20d": None if dv.dropna().empty else float(dv.dropna().mean()),
            "rsi14": sc.get("rsi14"), "trend": sc.get("trend"), "from_52w_high_pct": sc.get("from_52w_high_pct"),
            "ret_1m": sc.get("ret_1m"), "ret_3m": sc.get("ret_3m"), "ret_1y": sc.get("ret_1y"),
            **scores.get(s, {}),
        })
    corr = rets.corr().round(2) if len(syms) > 1 else None
    series = []
    for d, r in norm.iterrows():
        series.append({"date": str(d.date()), **{k: (None if pd.isna(v) else round(float(v), 3)) for k, v in r.items()}})
    return {"symbols": syms, "period": period, "start": str(common[0].date()), "end": str(end.date()),
            "benchmark": BENCH_ETF if BENCH_ETF in norm else None, "rows": rows, "series": series,
            "correlation": None if corr is None else [{"symbol": a, **{b: float(corr.loc[a, b]) for b in syms}} for a in syms]}


def _screen_rows(st: Settings, syms: list[str]) -> dict:
    try:
        from ..screener.engine import cached_screen
        s = cached_screen(st)
        return {r["symbol"]: r for r in s[s["symbol"].isin(syms)].to_dict(orient="records")} if not s.empty else {}
    except Exception:  # noqa: BLE001
        return {}


def _scores(st: Settings, syms: list[str]) -> dict:
    try:
        from ..rules.rulebook import load_rulebook
        from ..rules.scoring import score_all
        df = score_all(st, load_rulebook(st))
        df = df[df["symbol"].isin(syms)]
        return {r["symbol"]: {"score": r.get("score"), "verdict": r.get("verdict")} for r in df.to_dict(orient="records")}
    except Exception:  # noqa: BLE001 - the rulebook is optional here
        return {}
