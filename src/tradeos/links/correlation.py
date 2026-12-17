"""Rolling correlations: between sectors, and between the stocks inside one sector.

Every number here uses daily moves net of the whole market (the all-stock average that day),
so a market-wide day does not make everything look linked. Same-day correlation says what
moves together; it is not a signal on its own (see leadlag.py and ripple.py for that).

  matrices()      sector x sector correlation over the last 60, 120 and 250 sessions, plus the
                  same window one period earlier, so you can see links forming or breaking.
  pair_series()   one pair's rolling correlation through time.
  cohesion()      per sector: how tightly its own stocks move together, now and a year ago.
  stock_matrix()  stock x stock correlation inside one sector.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

WINDOWS = (60, 120, 250)
MAX_STOCKS = 30


def _round(v) -> float | None:
    return None if v is None or pd.isna(v) else round(float(v), 3)


def _grid(c: pd.DataFrame, names: list[str]) -> list[list[float | None]]:
    c = c.reindex(index=names, columns=names)
    return [[_round(c.iloc[i, j]) for j in range(len(names))] for i in range(len(names))]


def order(c: pd.DataFrame) -> list[str]:
    """Order rows so sectors that move together sit next to each other (greedy nearest neighbour)."""
    names = list(c.columns)
    if len(names) <= 2:
        return names
    arr = c.fillna(0.0).to_numpy(dtype=float, copy=True)
    np.fill_diagonal(arr, np.nan)
    filled = pd.DataFrame(arr, index=names, columns=names)
    start = filled.abs().mean().idxmax()
    out, left = [start], set(names) - {start}
    while left:
        last = out[-1]
        nxt = max(left, key=lambda n: (filled.loc[last, n] if pd.notna(filled.loc[last, n]) else -9, n))
        out.append(nxt)
        left.remove(nxt)
    return out


def matrices(ex: pd.DataFrame) -> dict:
    """Correlation now and one window earlier, for each window. Rows in a readable order."""
    if ex.empty:
        return {"sectors": [], "windows": []}
    base = ex.tail(250).corr(min_periods=40)
    names = order(base)
    wins = []
    for w in WINDOWS:
        now = ex.tail(w)
        prev = ex.iloc[-2 * w:-w] if len(ex) >= 2 * w else ex.iloc[:0]
        cn = now.corr(min_periods=max(20, w // 3))
        cp = prev.corr(min_periods=max(20, w // 3)) if len(prev) else None
        m_now = _grid(cn, names)
        m_prev = _grid(cp, names) if cp is not None else None
        changes = []
        if m_prev is not None:
            for i, a in enumerate(names):
                for j in range(i + 1, len(names)):
                    x, y = m_now[i][j], m_prev[i][j]
                    if x is not None and y is not None:
                        changes.append({"a": a, "b": names[j], "now": x, "before": y, "change": round(x - y, 3)})
        changes.sort(key=lambda r: abs(r["change"]), reverse=True)
        wins.append({"sessions": w, "from": str(now.index[0].date()), "to": str(now.index[-1].date()),
                     "matrix": m_now, "prior": m_prev,
                     "prior_from": str(prev.index[0].date()) if len(prev) else None,
                     "prior_to": str(prev.index[-1].date()) if len(prev) else None,
                     "biggest_changes": changes[:12]})
    return {"sectors": names, "windows": wins}


def pair_series(ex: pd.DataFrame, a: str, b: str, window: int = 60, step: int = 5) -> list[dict]:
    """Rolling correlation of two sectors (net of market), sampled every `step` sessions."""
    if a not in ex or b not in ex:
        raise KeyError(f"{a if a not in ex else b} is not a sector with enough stocks")
    r = ex[a].rolling(window, min_periods=int(window * 0.8)).corr(ex[b]).dropna()
    r = r.iloc[::-1].iloc[::step].iloc[::-1]
    return [{"date": str(d.date()), "corr": _round(v)} for d, v in r.items()]


def stock_excess(prices: dict[str, pd.DataFrame]) -> pd.DataFrame:
    """date x stock daily return net of the all-stock average, in percent."""
    rets = {s: p.set_index("date")["close"].astype(float).pct_change() * 100 for s, p in prices.items()}
    wide = pd.DataFrame(rets).sort_index().clip(-30, 30)
    return wide.sub(wide.mean(axis=1, skipna=True), axis=0)


def _avg_offdiag(c: pd.DataFrame) -> float | None:
    v = c.to_numpy(dtype=float)
    if v.shape[0] < 2:
        return None
    mask = ~np.eye(v.shape[0], dtype=bool)
    x = v[mask]
    x = x[~np.isnan(x)]
    return float(x.mean()) if len(x) else None


def cohesion(wide: pd.DataFrame, sector: dict[str, str], min_stocks: int = 3) -> list[dict]:
    """How tightly each sector's stocks move together: average pairwise correlation."""
    labels = pd.Series(sector)
    labels = labels[(labels != "") & labels.index.isin(wide.columns)]
    rows = []
    for name, members in labels.groupby(labels):
        m = list(members.index)
        if len(m) < min_stocks:
            continue
        sub = wide[m]
        now60 = _avg_offdiag(sub.tail(60).corr(min_periods=40))
        now250 = _avg_offdiag(sub.tail(250).corr(min_periods=120))
        prev = sub.iloc[-500:-250] if len(sub) >= 500 else sub.iloc[:0]
        before = _avg_offdiag(prev.corr(min_periods=120)) if len(prev) else None
        rows.append({"sector": name, "stocks": len(m), "avg_corr_60": now60, "avg_corr_250": now250,
                     "avg_corr_year_ago": before,
                     "change": None if now250 is None or before is None else now250 - before})
    rows.sort(key=lambda r: -(r["avg_corr_250"] or -9))
    return rows


def members(prices: dict[str, pd.DataFrame], sector: dict[str, str], name: str, limit: int = MAX_STOCKS) -> list[str]:
    """A sector's stocks, the most traded first (median daily value over the last 60 sessions)."""
    m = [s for s, lab in sector.items() if lab == name and s in prices]
    val = {}
    for s in m:
        t = prices[s].tail(60)
        val[s] = float((t["close"] * t["volume"]).median()) if len(t) else 0.0
    return sorted(m, key=lambda s: -val[s])[:limit]


def stock_matrix(wide: pd.DataFrame, syms: list[str], sessions: int = 250) -> dict:
    sub = wide[[s for s in syms if s in wide.columns]].tail(sessions)
    c = sub.corr(min_periods=max(40, sessions // 3))
    names = order(c) if len(c) else []
    return {"stocks": names, "sessions": int(len(sub)), "matrix": _grid(c, names),
            "avg_corr": _avg_offdiag(c)}
