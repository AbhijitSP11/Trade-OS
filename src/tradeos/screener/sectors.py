"""Sector map: how each Nifty 500 sector did against the Nifty 50, over 1 day to 3 months.

Sectors are the industry labels in the Nifty 500 constituents file. A sector's return is the
median return of its member stocks (an equal-weight view, so one heavyweight cannot carry the
whole sector), compared with the benchmark over the same sessions. Measurements only.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from ..config import Settings
from ..data.store import Store

# period id -> (label, sessions, screener column)
PERIODS = {
    "1d": ("1 day", 1, "day_pct"),
    "1w": ("1 week", 5, "ret_1w"),
    "1m": ("1 month", 21, "ret_1m"),
    "3m": ("3 months", 63, "ret_3m"),
}
BENCH_ETF = "NIFTYBEES"   # Nifty 50 ETF, traded in the EQ series, so it is in the NSE bhavcopy we store


def benchmark_series(st: Settings, bars: pd.DataFrame) -> tuple[pd.Series | None, str, str]:
    """Daily Nifty 50 level indexed by date, plus its name and where it came from.

    1. The Nifty 50 TRI you imported by hand (tradeos import-tri), if it reaches the latest day.
    2. Otherwise the Nifty 50 ETF (NIFTYBEES) close from the stored NSE data.
    """
    latest = bars["date"].max() if not bars.empty else None
    tri = Store(st.data_dir).read_table("benchmark_tri")
    if tri is not None and not tri.empty and latest is not None and tri["date"].max() >= latest:
        s = tri.set_index("date")["tri"].astype(float).sort_index()
        return s, "Nifty 50 TRI", "Imported from niftyindices (tradeos import-tri)"
    etf = bars[bars["symbol"] == BENCH_ETF]
    if len(etf) > 1:
        return etf.set_index("date")["close"].astype(float).sort_index(), "Nifty 50 (NIFTYBEES ETF)", \
            "Nifty 50 ETF close from the NSE bhavcopy, used as a stand-in for the index"
    return None, "Nifty 500 median stock", "No Nifty 50 data stored, so sectors are compared with the median Nifty 500 stock"


def series_returns(s: pd.Series, dates: pd.DatetimeIndex) -> dict[str, float | None]:
    """Benchmark returns over the same sessions as the stock data (trading days = stored dates)."""
    s = s[s.index <= dates.max()]
    out = {}
    for pid, (_, n, _) in PERIODS.items():
        if len(dates) <= n:
            out[pid] = None
            continue
        start = dates[-1 - n]
        a = s[s.index <= start]
        out[pid] = None if a.empty or s.empty else float((s.iloc[-1] / a.iloc[-1] - 1) * 100)
    return out


def sector_table(screen: pd.DataFrame, bench: dict[str, float | None]) -> list[dict]:
    """One row per sector with median return, return vs benchmark and breadth, for every period."""
    df = screen[screen["sector"].notna() & (screen["sector"].astype(str) != "")]
    if df.empty:
        return []
    rows = []
    for sector, g in df.groupby("sector"):
        row: dict = {"sector": sector, "stocks": int(len(g))}
        a50 = g["above_sma50"].dropna()
        row["above_sma50_pct"] = None if a50.empty else float(a50.astype(bool).mean() * 100)
        a200 = g["above_sma200"].dropna()
        row["above_sma200_pct"] = None if a200.empty else float(a200.astype(bool).mean() * 100)
        for pid, (_, _, col) in PERIODS.items():
            r = pd.to_numeric(g[col], errors="coerce").dropna()
            med = None if r.empty else float(r.median())
            b = bench.get(pid)
            row[f"ret_{pid}"] = med
            row[f"rel_{pid}"] = None if med is None or b is None else med - b
            row[f"up_{pid}"] = None if r.empty else float((r > 0).mean() * 100)
            if not r.empty:
                best = g.loc[r.idxmax()]
                worst = g.loc[r.idxmin()]
                row[f"best_{pid}"] = {"symbol": best["symbol"], "ret": float(r.max())}
                row[f"worst_{pid}"] = {"symbol": worst["symbol"], "ret": float(r.min())}
        rows.append(row)
    out = pd.DataFrame(rows)
    # Rank 1 = strongest. Overall = average of the four period ranks.
    ranks = []
    for pid in PERIODS:
        col = f"rel_{pid}" if out[f"rel_{pid}"].notna().any() else f"ret_{pid}"
        out[f"rank_{pid}"] = out[col].rank(ascending=False, method="min")
        ranks.append(out[f"rank_{pid}"])
    out["rank_overall"] = pd.concat(ranks, axis=1).mean(axis=1).rank(method="min")
    out = out.sort_values("rank_overall")
    return out.replace({np.nan: None}).to_dict("records")


def sector_index(bars: pd.DataFrame, members: list[str], sessions: int = 63) -> pd.Series:
    """Equal-weight index of today's sector members over the last `sessions`, rebased to 100."""
    dates = pd.DatetimeIndex(sorted(bars["date"].unique()))[-(sessions + 1):]
    sub = bars[bars["symbol"].isin(members) & bars["date"].isin(dates)]
    wide = sub.pivot_table(index="date", columns="symbol", values="close").reindex(dates)
    daily = wide.pct_change().mean(axis=1, skipna=True).fillna(0.0)
    return 100 * (1 + daily).cumprod()


def sector_map(st: Settings) -> dict:
    """Ranked sector table for the latest day, with the benchmark's returns."""
    from .engine import cached_screen, load_bars
    screen = cached_screen(st)
    if screen.empty:
        return {"date": None, "benchmark": None, "sectors": []}
    bars = load_bars(st)
    dates = pd.DatetimeIndex(sorted(bars["date"].unique()))
    s, name, source = benchmark_series(st, bars)
    if s is not None:
        bench = series_returns(s, dates)
    else:  # compare with the median Nifty 500 stock
        pool = screen[screen["in_nifty500"]] if screen["in_nifty500"].any() else screen
        bench = {pid: (None if pool[col].dropna().empty else float(pd.to_numeric(pool[col]).median()))
                 for pid, (_, _, col) in PERIODS.items()}
    return {"date": str(screen["date"].iloc[0]), "benchmark": {"name": name, "source": source, "returns": bench},
            "periods": [{"id": k, "label": v[0], "sessions": v[1]} for k, v in PERIODS.items()],
            "sectors": sector_table(screen, bench)}


def sector_detail(st: Settings, sector: str, sessions: int = 63) -> dict | None:
    """Member stocks of one sector, plus its equal-weight index against the benchmark."""
    from .engine import cached_screen, load_bars
    screen = cached_screen(st)
    if screen.empty:
        return None
    members = screen[screen["sector"] == sector]
    if members.empty:
        return None
    bars = load_bars(st)
    idx = sector_index(bars, members["symbol"].tolist(), sessions)
    s, name, _ = benchmark_series(st, bars)
    series = pd.DataFrame({"date": idx.index, "sector": idx.values})
    if s is not None:
        b = s.reindex(idx.index, method="ffill")
        series["benchmark"] = (b / b.iloc[0] * 100).values if b.notna().iloc[0] else None
    return {"sector": sector, "benchmark_name": name, "series": series, "stocks": members}
