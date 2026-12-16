"""Market breadth and the heatmap: is the whole market rising, or only a few big names?

Measured on the Nifty 500 members (today's list; all stored stocks if the list is not imported),
from NSE closing prices adjusted for splits:
  advancers / decliners   stocks that closed up / down on the day, and the cumulative A/D line
  above 50d / 200d        share of stocks closing above their 50 and 200-day averages
  new highs / lows        stocks closing at a 52-week (252-session) closing high / low
Heatmap: one box per stock, grouped by sector, sized by 20-day average traded value and coloured
by return. Measurements only, no signals.
"""
from __future__ import annotations

import pandas as pd

from ..config import Settings
from ..data.bars import adjusted_bars, latest_date, sector_of
from ..screener.sectors import BENCH_ETF, PERIODS

HISTORY_SESSIONS = 250


def _universe(st: Settings, symbols: list[str]) -> list[str]:
    members = sector_of(st)
    return [s for s in symbols if s in members] if members else [s for s in symbols if s != BENCH_ETF]


def breadth(st: Settings, sessions: int = HISTORY_SESSIONS) -> dict:
    end = latest_date(st)
    if end is None:
        return {"date": None, "series": [], "today": None}
    start = end - pd.Timedelta(days=int((sessions + 270) * 1.5))
    bars = adjusted_bars(st, start=start, end=end)
    syms = _universe(st, sorted(bars["symbol"].unique()))
    bars = bars[bars["symbol"].isin(syms)]
    if bars.empty:
        return {"date": str(end.date()), "series": [], "today": None, "universe": 0}
    close = bars.pivot_table(index="date", columns="symbol", values="close").sort_index()
    chg = close.diff()
    adv, dec = (chg > 0).sum(axis=1), (chg < 0).sum(axis=1)
    traded = close.notna().sum(axis=1)
    sma50 = close.rolling(50, min_periods=50).mean()
    sma200 = close.rolling(200, min_periods=200).mean()
    hi = close.rolling(252, min_periods=252).max()
    lo = close.rolling(252, min_periods=252).min()

    def share(mask, base):
        n = base.notna().sum(axis=1)
        return (mask.sum(axis=1) / n.where(n > 0) * 100)
    df = pd.DataFrame({
        "advancers": adv, "decliners": dec, "unchanged": traded - adv - dec,
        "above_50d_pct": share(close > sma50, sma50), "above_200d_pct": share(close > sma200, sma200),
        "new_highs": ((close >= hi) & hi.notna()).sum(axis=1), "new_lows": ((close <= lo) & lo.notna()).sum(axis=1),
        "has_52w": hi.notna().sum(axis=1),
    }).iloc[1:]
    df["ad_net"] = df["advancers"] - df["decliners"]
    df["ad_line"] = df["ad_net"].cumsum()
    df = df.tail(sessions)
    df["ad_line"] = df["ad_line"] - df["ad_line"].iloc[0]
    eq = (df["advancers"] + df["decliners"]).where(lambda x: x > 0)
    df["ad_ratio"] = df["advancers"] / df["decliners"].where(df["decliners"] > 0)
    df["up_pct"] = df["advancers"] / eq * 100
    series = []
    for d, r in df.iterrows():
        series.append({"date": str(pd.Timestamp(d).date()), **{k: (None if pd.isna(v) else float(v)) for k, v in r.items()}})
    last = series[-1]
    week = series[-6] if len(series) > 5 else series[0]
    return {"date": last["date"], "universe": len(syms), "series": series,
            "today": {**last, "above_50d_week_ago": week["above_50d_pct"], "above_200d_week_ago": week["above_200d_pct"],
                      "reading": reading(last)},
            "movers": movers(st, syms)}


def reading(r: dict) -> str:
    """A one-line, rule-based description of the day (no forecast)."""
    a200 = r.get("above_200d_pct")
    up = r.get("up_pct")
    parts = []
    if up is not None:
        parts.append(f"{up:.0f}% of stocks rose today")
    if a200 is not None:
        tone = "broad uptrend" if a200 >= 60 else ("weak, most stocks in downtrends" if a200 < 40 else "mixed")
        parts.append(f"{a200:.0f}% are above their 200-day average ({tone})")
    if r.get("has_52w"):
        parts.append(f"{int(r['new_highs'])} new 52-week highs vs {int(r['new_lows'])} new lows")
    return "; ".join(parts) + "." if parts else ""


def movers(st: Settings, syms: list[str], top: int = 10) -> dict:
    from ..screener.engine import cached_screen
    s = cached_screen(st)
    if s.empty:
        return {}
    s = s[s["symbol"].isin(syms) & (pd.to_numeric(s["traded_value_cr"], errors="coerce") >= 10)]
    cols = ["symbol", "company", "sector", "close", "day_pct", "volume_ratio", "ret_1m"]
    pick = lambda df: df[cols].to_dict(orient="records")  # noqa: E731
    dp = pd.to_numeric(s["day_pct"], errors="coerce")
    vr = pd.to_numeric(s["volume_ratio"], errors="coerce")
    return {"gainers": pick(s.loc[dp.nlargest(top).index]), "losers": pick(s.loc[dp.nsmallest(top).index]),
            "volume": pick(s.loc[vr.nlargest(top).index])}


def heatmap(st: Settings, period: str = "1d") -> dict:
    from ..screener.engine import cached_screen
    if period not in PERIODS:
        raise ValueError(f"period must be one of {', '.join(PERIODS)}")
    s = cached_screen(st)
    if s.empty:
        return {"date": None, "sectors": []}
    members = sector_of(st)
    if members:
        s = s[s["symbol"].isin(members)]
        s = s.assign(sector=s["symbol"].map(members))
    else:
        s = s.assign(sector=s["sector"].fillna("Unlabelled"))
    col = PERIODS[period][2]
    out = []
    for sec, g in s.groupby("sector"):
        g = g.assign(_v=pd.to_numeric(g["traded_value_cr"], errors="coerce").fillna(0.0))
        g = g[g["_v"] > 0].sort_values("_v", ascending=False)
        if g.empty:
            continue
        r = pd.to_numeric(g[col], errors="coerce")
        out.append({"sector": sec, "value": float(g["_v"].sum()),
                    "ret": None if r.dropna().empty else float((r * g["_v"]).sum() / g.loc[r.notna(), "_v"].sum()),
                    "stocks": [{"symbol": x["symbol"], "company": x.get("company") or "", "value": float(x["_v"]),
                                "ret": None if pd.isna(rv) else float(rv), "close": x["close"]}
                               for x, rv in zip(g.to_dict(orient="records"), r)]})
    out.sort(key=lambda x: -x["value"])
    return {"date": str(s["date"].iloc[0]), "period": period, "label": PERIODS[period][0], "sectors": out}
