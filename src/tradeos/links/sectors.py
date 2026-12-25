"""Sector links: correlation, lead-lag and ripple alerts.

Sector return  = equal-weight average daily return of the stocks labelled with that industry.
Excess         = sector return minus the average of all stocks that day, so the whole market
                 moving does not count as a link.
Unusual move   = excess beyond 2 standard deviations of its past 60 sessions (only past days).
Follow-through = another sector's summed excess over the next 1 to 5 sessions after the move,
                 signed by the move's direction (positive = it followed, negative = it reversed).

A link is "proven" only if in the first 70% of the dates before the held-back period it has
t >= 3 (strict, because many pairs are tested) and at least 15 events, and in the last 30% it points the same way with t >= 1.
Everything else is shown as unproven. Ripple alerts on the latest day list the sectors that
have historically followed today's unusual movers, with how big the follow-through was.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

Z = 2.0
WINDOW = 60
FOLLOW = 5


def sector_returns(prices: dict[str, pd.DataFrame], sector: dict[str, str], min_stocks: int = 3) -> tuple[pd.DataFrame, pd.Series]:
    """Daily sector excess returns (date x sector, percent) and the all-stock average return."""
    rets = {s: p.set_index("date")["close"].astype(float).pct_change() * 100 for s, p in prices.items()}
    wide = pd.DataFrame(rets).sort_index()
    wide = wide.clip(-30, 30)                          # guard against bad prints
    market = wide.mean(axis=1, skipna=True)
    cols = {}
    labels = pd.Series(sector)
    for name, members in labels[labels != ""].groupby(labels[labels != ""]):
        m = [s for s in members.index if s in wide.columns]
        if len(m) < min_stocks:
            continue
        sub = wide[m]
        avg = sub.mean(axis=1, skipna=True).where(sub.count(axis=1) >= min_stocks)
        cols[name] = avg - market
    return pd.DataFrame(cols).dropna(how="all"), market


def zscores(ex: pd.DataFrame) -> pd.DataFrame:
    sd = ex.rolling(WINDOW, min_periods=40).std().shift(1)
    return ex / sd


def correlation(ex: pd.DataFrame, sessions: int = 250) -> dict:
    sub = ex.tail(sessions)
    c = sub.corr(min_periods=60)
    names = list(c.columns)
    return {"sectors": names, "sessions": int(len(sub)),
            "matrix": [[None if pd.isna(c.iloc[i, j]) else round(float(c.iloc[i, j]), 3) for j in range(len(names))]
                       for i in range(len(names))]}


def _follow(ex: pd.DataFrame) -> pd.DataFrame:
    """For each day, each sector's summed excess over the next FOLLOW sessions."""
    return ex[::-1].rolling(FOLLOW, min_periods=FOLLOW).sum()[::-1].shift(-1)


def apart(ev: pd.Series, index: pd.DatetimeIndex, sessions: int = FOLLOW) -> pd.Series:
    """Events whose results do not overlap: after one, the next few sessions are its result, so another
    event inside them is the same evidence again."""
    keep, free_from = [], -1
    for i, pos in enumerate(index.get_indexer(ev.index)):
        if pos > free_from:
            keep.append(i)
            free_from = pos + sessions - 1
    return ev.iloc[keep]


def lead_lag(ex: pd.DataFrame, cutoff: pd.Timestamp) -> list[dict]:
    z = zscores(ex)
    fwd = _follow(ex)
    # outcome must land before the held-back period
    known_until = ex.index[ex.index < cutoff]
    if len(known_until) <= FOLLOW + WINDOW:
        return []
    last_ok = known_until[-(FOLLOW + 1)]
    days = ex.index[(ex.index <= last_ok)]
    split = days[int(len(days) * 0.7)]
    rows = []
    for a in ex.columns:
        za = z[a].reindex(days)
        ev = apart(za[za.abs() >= Z].dropna(), ex.index)
        if len(ev) < 10:
            continue
        sign = np.sign(ev)
        for b in ex.columns:
            if b == a:
                continue
            resp = (fwd[b].reindex(ev.index) * sign).dropna()
            base_sd = fwd[b].reindex(days).std()
            out = {"leader": a, "follower": b}
            for name, part in (("find", resp[resp.index < split]), ("verify", resp[resp.index >= split]), ("all", resp)):
                n = len(part)
                m = float(part.mean()) if n else None
                t = float(m / (part.std(ddof=1) / np.sqrt(n))) if n >= 5 and part.std(ddof=1) > 0 else None
                out[f"{name}_n"], out[f"{name}_avg"], out[f"{name}_t"] = n, m, t
                out[f"{name}_hit_pct"] = float((part > 0).mean() * 100) if n else None
            ft, vt, fa, va = out["find_t"], out["verify_t"], out["find_avg"], out["verify_avg"]
            out["proven"] = bool(ft is not None and vt is not None and abs(ft) >= 3 and out["find_n"] >= 15
                                 and np.sign(fa) == np.sign(va) and abs(vt) >= 1)
            out["kind"] = "follows" if (out["all_avg"] or 0) > 0 else "reverses"
            out["typical_5d"] = float(base_sd) if pd.notna(base_sd) else None
            rows.append(out)
    rows.sort(key=lambda r: (r["proven"], abs(r["find_t"] or 0)), reverse=True)
    return rows


def ripples(ex: pd.DataFrame, links: list[dict], day: pd.Timestamp | None = None) -> dict:
    """Unusual sector moves on the latest day and the sectors that historically followed them."""
    if ex.empty:
        return {"date": None, "movers": []}
    z = zscores(ex)
    day = ex.index[-1] if day is None else day
    zt = z.loc[day].dropna()
    movers = []
    for a, zv in zt[zt.abs() >= Z].sort_values(key=np.abs, ascending=False).items():
        foll = [l for l in links if l["leader"] == a and (l["proven"] or (l["find_t"] and abs(l["find_t"]) >= 2.5))]
        movers.append({"sector": a, "excess_pct": float(ex.loc[day, a]), "z": float(zv),
                       "direction": "up" if zv > 0 else "down",
                       "followers": [{"sector": l["follower"], "proven": l["proven"], "kind": l["kind"],
                                      "expected_5d_pct": None if l["all_avg"] is None else float(l["all_avg"] * np.sign(zv)),
                                      "hit_pct": l["all_hit_pct"], "events": l["all_n"], "find_t": l["find_t"],
                                      "verify_t": l["verify_t"]} for l in foll[:6]]})
    return {"date": str(pd.Timestamp(day).date()), "movers": movers}


def stock_peers(prices: dict[str, pd.DataFrame], sector: dict[str, str], symbol: str, sessions: int = 250, k: int = 10) -> dict:
    """Stocks whose daily moves (net of the market) tracked this one's most closely over the last year."""
    if symbol not in prices:
        return {"symbol": symbol, "peers": []}
    rets = {s: p.set_index("date")["close"].astype(float).pct_change() for s, p in prices.items()}
    wide = pd.DataFrame(rets).sort_index().tail(sessions)
    wide = wide.sub(wide.mean(axis=1), axis=0)
    if symbol not in wide or wide[symbol].count() < 60:
        return {"symbol": symbol, "peers": []}
    c = wide.corrwith(wide[symbol], min_periods=60).drop(symbol).dropna().sort_values(ascending=False)
    last = wide.iloc[-1] * 100
    peers = [{"symbol": s, "sector": sector.get(s, ""), "same_sector": sector.get(s, "") == sector.get(symbol, ""),
              "correlation": float(v), "last_day_excess_pct": None if pd.isna(last.get(s)) else float(last[s])}
             for s, v in c.head(k).items()]
    return {"symbol": symbol, "sector": sector.get(symbol, ""), "sessions": int(len(wide)),
            "last_day_excess_pct": None if pd.isna(last.get(symbol)) else float(last[symbol]), "peers": peers}
