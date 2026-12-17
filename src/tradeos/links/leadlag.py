"""Who moves first: lag profiles between sectors, a sector leader board, and first movers
inside one sector.

All on daily moves net of the market, and all on dates before research.holdout_start, split
70/30 into a find half and a check half like the rest of the links research.

  lag_profile()   correlation of A today with B k sessions later, for k = -5..+5. A peak at a
                  positive k means A tends to move first.
  leader_board()  per sector: how many sectors it leads or follows (proven event links from
                  sectors.lead_lag) and its average next-day pull on the others.
  first_movers()  inside a sector: stocks whose moves tend to come before the rest of the
                  sector (leaders) or after it (followers), checked in both halves.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

MAX_LAG = 5
FIRST_HORIZON = 3


def _split(index: pd.DatetimeIndex, cutoff: pd.Timestamp) -> tuple[pd.DatetimeIndex, pd.Timestamp] | None:
    days = index[index < cutoff - pd.Timedelta(days=10)]
    if len(days) < 200:
        return None
    return days, days[int(len(days) * 0.7)]


def lag_profile(ex: pd.DataFrame, a: str, b: str, cutoff: pd.Timestamp) -> dict:
    sp = _split(ex.index, cutoff)
    if sp is None or a not in ex or b not in ex:
        return {"leader": a, "follower": b, "lags": []}
    days, _ = sp
    x, y = ex[a].reindex(days), ex[b].reindex(days)
    n = int(pd.concat([x, y], axis=1).dropna().shape[0])
    band = 2 / np.sqrt(n) if n else None
    lags = []
    for k in range(-MAX_LAG, MAX_LAG + 1):
        c = x.corr(y.shift(-k))
        lags.append({"lag": k, "corr": None if pd.isna(c) else round(float(c), 3),
                     "significant": bool(band is not None and pd.notna(c) and abs(c) >= band)})
    return {"leader": a, "follower": b, "sessions": n, "band": band, "lags": lags}


def _role(leads: int, follows: int) -> str:
    if leads > follows:
        return "leader"
    if follows > leads:
        return "follower"
    return "both" if leads else "independent"


def leader_board(ex: pd.DataFrame, links: list[dict], cutoff: pd.Timestamp) -> list[dict]:
    """Rank sectors by how often they move first. Uses only proven links for the counts."""
    sp = _split(ex.index, cutoff)
    names = list(ex.columns)
    pull = {n: [] for n in names}
    if sp is not None:
        days, _ = sp
        sub = ex.reindex(days)
        nxt = sub.shift(-1)
        band = 2 / np.sqrt(max(len(sub), 1))
        for a in names:
            for b in names:
                if a == b:
                    continue
                c = sub[a].corr(nxt[b])
                if pd.notna(c) and abs(c) >= band:
                    pull[a].append(abs(float(c)))
    proven = [l for l in links if l.get("proven")]
    rows = []
    for n in names:
        leads = sorted({l["follower"] for l in proven if l["leader"] == n})
        follows = sorted({l["leader"] for l in proven if l["follower"] == n})
        rows.append({"sector": n, "leads": leads, "follows": follows,
                     "role": _role(len(leads), len(follows)),
                     "next_day_links": len(pull[n]),
                     "avg_next_day_corr": float(np.mean(pull[n])) if pull[n] else None})
    rows.sort(key=lambda r: (len(r["leads"]) - len(r["follows"]), r["next_day_links"]), reverse=True)
    return rows


def first_movers(wide: pd.DataFrame, syms: list[str], cutoff: pd.Timestamp, horizon: int = FIRST_HORIZON) -> list[dict]:
    """Inside one sector: does this stock move before or after the rest of its sector?

    lead = corr(stock today, rest of sector over the next `horizon` sessions)
    lag  = corr(rest of sector today, stock over the next `horizon` sessions)
    A stock is a first mover when lead - lag > 0 with a clear gap in both halves (and the
    reverse for a follower). The gap needs to clear 2/sqrt(n) in the find half.
    """
    syms = [s for s in syms if s in wide.columns]
    sp = _split(wide.index, cutoff)
    if sp is None or len(syms) < 4:
        return []
    days, split = sp
    sub = wide[syms].reindex(days)
    out = []
    for s in syms:
        rest = sub.drop(columns=s).mean(axis=1, skipna=True)
        me = sub[s]
        fwd_rest = rest[::-1].rolling(horizon, min_periods=horizon).sum()[::-1].shift(-1)
        fwd_me = me[::-1].rolling(horizon, min_periods=horizon).sum()[::-1].shift(-1)
        row = {"symbol": s}
        for part, mask in (("find", days < split), ("verify", days >= split)):
            lead = me[mask].corr(fwd_rest[mask])
            lag = rest[mask].corr(fwd_me[mask])
            n = int(me[mask].notna().sum())
            row[f"{part}_lead"] = None if pd.isna(lead) else float(lead)
            row[f"{part}_lag"] = None if pd.isna(lag) else float(lag)
            row[f"{part}_gap"] = None if pd.isna(lead) or pd.isna(lag) else float(lead - lag)
            row[f"{part}_n"] = n
        gf, gv, nf = row["find_gap"], row["verify_gap"], row["find_n"]
        band = 2 / np.sqrt(nf) if nf else 1
        if gf is not None and gv is not None and abs(gf) >= band and np.sign(gf) == np.sign(gv):
            row["role"] = "moves first" if gf > 0 else "follows"
        else:
            row["role"] = "no clear order"
        out.append(row)
    out.sort(key=lambda r: -(r["find_gap"] or 0))
    return out
