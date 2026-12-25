"""Look-alike search by setup: "find other stocks showing the same changes right now".

A setup is the same thing as a pattern card (journal/changes.py): a few changes over a window of
sessions, e.g. "volume up 50%+, RSI up 10+ points, crossed above the 200-day average, within 15
sessions". This module:

1. derive()  turns a what-changed list (the numbers that moved before a hit or a miss) into a
             draft setup: the 4 biggest price/volume changes, each at half the size it moved,
             so near misses still count.
2. scan()    checks every stock (the whole Nifty 500 you store) today:
               matches   every condition holds over the window ending today
               closest   stocks whose changes over the same window are nearest to the original
                         move, even if they miss a condition (ranked by distance)
             and tests the setup on history: every past day the setup first appeared, the return
             10 and 20 sessions later minus the return after any day ("edge"), judged in a find
             period and checked again in a later verify period, using outcomes before the
             held-back date only.
Fundamentals conditions (only in stored snapshots) are checked today from snapshots and are left
out of the history test, which says so.
"""
from __future__ import annotations

import hashlib
import json

import numpy as np
import pandas as pd

from ..backtest.significance import by_month, month_t
from ..config import Settings
from ..data.store import Store
from . import params as P
from .candles import MIN_MONTHS, holds_up
from .history import History, cached, load_history, stamp

HORIZONS = (10, 20)
VERSION = "s1.2"
# fields where a change in points reads better than a % change
POINTS = {"rsi14", "ret_1w", "ret_1m", "ret_3m", "from_52w_high_pct", "dist_sma20_pct", "dist_sma50_pct",
          "dist_sma200_pct", "range_10_pct", "atr_pct", "sector_ret_1m", "vs_sector_1m", "volume_ratio",
          "volume_ratio_5d"}


class SetupError(ValueError):
    pass


# ---- 1. draft a setup from what changed ------------------------------------------------------

def derive(changes: list[dict], window: int, name: str = "", max_conditions: int = 4) -> dict:
    """A draft setup from what_changed()'s list. Uses price/volume fields only (testable on history)."""
    conds = []
    for c in changes:
        f = c["field"]
        if f not in P.FIELDS or f == "close" or any(x["field"] == f for x in conds):
            continue
        if c["change"] in ("flip_true", "flip_false"):
            conds.append({"field": f, "change": c["change"], "value": None})
        elif f in POINTS:
            d = float(c["after"]) - float(c["before"])
            if abs(d) < 1e-9:
                continue
            conds.append({"field": f, "change": "rise_by" if d > 0 else "fall_by", "value": round(abs(d) / 2, 2)})
        elif c.get("change_pct") is not None:
            pct = float(c["change_pct"])
            if abs(pct) < 2:
                continue
            conds.append({"field": f, "change": "rise_pct" if pct > 0 else "fall_pct", "value": round(abs(pct) / 2, 1)})
        if len(conds) >= max_conditions:
            break
    if not conds:
        raise SetupError("None of the changes are price or volume numbers that can be scanned.")
    window = int(min(max(window, 3), 60))
    return {"id": "", "name": name or "Draft setup", "window_sessions": window, "conditions": conds}


def check(setup: dict) -> dict:
    from ..journal.changes import PatternError, _check_card
    try:
        return _check_card({"id": setup.get("id") or "draft", **{k: v for k, v in setup.items() if k != "id"}})
    except PatternError as e:
        raise SetupError(str(e)) from e


# ---- 2. scan -----------------------------------------------------------------------------------

def _mask(f: pd.DataFrame, cond: dict, w: int) -> np.ndarray:
    """True where the condition holds comparing day t with day t - w (vectorised _holds)."""
    col, ch, v = cond["field"], cond["change"], cond["value"]
    last = f[col]
    first = last.shift(w)
    if col in P.BOOL_FIELDS or ch in ("flip_true", "flip_false"):
        lb, fb = last.astype("boolean"), first.astype("boolean")
        if ch == "flip_true":
            return ((fb == False) & (lb == True)).fillna(False).to_numpy(bool)  # noqa: E712
        if ch == "flip_false":
            return ((fb == True) & (lb == False)).fillna(False).to_numpy(bool)  # noqa: E712
        return np.zeros(len(f), bool)
    a, b = first.astype(float), last.astype(float)
    with np.errstate(invalid="ignore", divide="ignore"):
        if ch == "above":
            m = b > v
        elif ch == "below":
            m = b < v
        elif ch == "rise_by":
            m = (b - a) >= v
        elif ch == "fall_by":
            m = (a - b) >= v
        else:
            rel = (b - a) / a.abs() * 100
            m = (rel >= v) if ch == "rise_pct" else (-rel >= v)
    return np.nan_to_num(m.to_numpy(dtype=float), nan=0.0).astype(bool)


def _snap_conditions(store: Store, symbols: list[str], conds: list[dict], w: int) -> dict[str, bool]:
    """Today's check of fundamentals conditions from stored snapshots (latest vs w snapshots back)."""
    from ..journal.changes import _holds, _snaps
    if not conds:
        return {}
    s = _snaps(store, symbols)
    out = {}
    if s.empty:
        return out
    for sym, g in s.groupby("symbol"):
        win = g.iloc[-(w + 1):]
        if len(win) >= 2:
            out[sym] = all(_holds(c, win.iloc[0]["params"], win.iloc[-1]["params"]) for c in conds)
    return out


def _history_stats(frames: dict[str, pd.DataFrame], masks: dict[str, np.ndarray], cutoff: pd.Timestamp) -> dict:
    rows, base, when = [], {n: [] for n in HORIZONS}, {n: [] for n in HORIZONS}
    for sym, f in frames.items():
        c = f["close"].to_numpy(float)
        dates = f["date"].to_numpy()
        m = masks[sym]
        first = m & ~np.r_[False, m[:-1]]  # first day of each run, so one episode counts once
        for n in HORIZONS:
            fwd = np.full(len(c), np.nan)
            ok = np.zeros(len(c), bool)
            if len(c) > n:
                fwd[:-n] = (c[n:] / c[:-n] - 1) * 100
                ok[:-n] = dates[n:] < np.datetime64(cutoff)
            base[n].append(fwd[ok])
            when[n].append(dates[ok])
            for i in np.flatnonzero(first & ok):
                rows.append({"symbol": sym, "date": dates[i], "h": n, "ret": fwd[i]})
    ev = pd.DataFrame(rows)
    out = {"cutoff": str(cutoff.date())}
    if ev.empty:
        return {**out, "n": 0, "holds_up": None}
    all_dates = np.sort(ev["date"].unique())
    split = all_dates[int(len(all_dates) * 0.7)] if len(all_dates) > 10 else all_dates[-1]
    out["split"] = str(pd.Timestamp(split).date())
    out["from"], out["to"] = str(pd.Timestamp(all_dates[0]).date()), str(pd.Timestamp(all_dates[-1]).date())
    for n in HORIZONS:
        b = np.concatenate(base[n]) if base[n] else np.array([])
        bm = float(np.nanmean(b)) if len(b) else 0.0
        months = by_month(np.concatenate(when[n]), b) if len(b) else pd.Series(dtype=float)
        e = ev[ev["h"] == n]
        x = e["ret"].to_numpy()
        out[f"n_{n}"] = int(len(x))
        out[f"avg_{n}"] = float(x.mean()) if len(x) else None
        out[f"edge_{n}"] = float(x.mean() - bm) if len(x) else None
        out[f"up_pct_{n}"] = float((x > 0).mean() * 100) if len(x) else None
        out[f"base_up_pct_{n}"] = float((b > 0).mean() * 100) if len(b) else None
        for part, sel in (("find", e["date"] < split), ("verify", e["date"] >= split)):
            xp = e.loc[sel, "ret"].to_numpy()
            out[f"{part}_n_{n}"] = int(len(xp))
            out[f"{part}_edge_{n}"] = float(xp.mean() - bm) if len(xp) else None
            out[f"{part}_t_{n}"] = month_t(by_month(e.loc[sel, "date"], xp), months, n, MIN_MONTHS) if len(xp) else None
    out["n"] = out["n_10"]
    fe, ft, ve = out["find_edge_10"], out["find_t_10"], out["verify_edge_10"]
    out["holds_up"] = holds_up(np.sign(fe or 0), fe, ft, ve)
    out["direction"] = None if fe is None else ("up" if fe > 0 else "down")
    recent = ev[ev["h"] == 10].sort_values("date").tail(12)
    out["recent"] = [{"symbol": r.symbol, "date": str(pd.Timestamp(r.date).date()), "ret_10": round(float(r.ret), 2)}
                     for r in recent.itertuples()][::-1]
    return out


def _closest(frames: dict[str, pd.DataFrame], target: dict[str, float], w: int, k: int, exclude: str | None) -> list[dict]:
    """Stocks whose change in each field over the last w sessions is nearest the target changes
    (each field scaled by how widely it varies across stocks today)."""
    fields = [f for f in target if f in P.FIELDS and f not in P.BOOL_FIELDS]
    if not fields:
        return []
    rows = {}
    for sym, f in frames.items():
        if len(f) <= w or sym == exclude:
            continue
        d = {}
        for fld in fields:
            a, b = f[fld].iloc[-1 - w], f[fld].iloc[-1]
            if pd.isna(a) or pd.isna(b):
                break
            d[fld] = float(b) - float(a)
        else:
            rows[sym] = d
    if len(rows) < 3:
        return []
    m = pd.DataFrame(rows).T
    sd = m.std().replace(0, np.nan)
    t = pd.Series(target)[fields]
    dist = (((m - t) / sd) ** 2).sum(axis=1, min_count=1).pow(0.5).dropna().sort_values()
    out = []
    for sym, dv in dist.head(k).items():
        out.append({"symbol": sym, "distance": round(float(dv), 3),
                    "changes": {fld: round(float(m.at[sym, fld]), 2) for fld in fields}})
    return out


def scan(h: History, setup: dict, st: Settings | None = None, target: dict[str, float] | None = None,
         exclude: str | None = None, k: int = 20) -> dict:
    """Run a setup over every stock: today's matches, closest stocks, and its track record."""
    setup = check(setup)
    w = setup["window_sessions"]
    frames = P.all_frames(h.prices, h.sector)
    price_conds = [c for c in setup["conditions"] if c["field"] in P.FIELDS]
    snap_conds = [c for c in setup["conditions"] if c["field"] not in P.FIELDS]
    masks = {}
    for sym, f in frames.items():
        m = np.ones(len(f), bool)
        for c in price_conds:
            m &= _mask(f, c, w)
        masks[sym] = m
    latest = max(f["date"].iloc[-1] for f in frames.values())
    fresh = latest - pd.Timedelta(days=7)
    snap_ok = _snap_conditions(Store(st.data_dir), list(frames), snap_conds, w) if (snap_conds and st) else {}
    matches = []
    for sym, f in frames.items():
        if not len(f) or f["date"].iloc[-1] < fresh or not price_conds and not snap_conds:
            continue
        if price_conds and not masks[sym][-1]:
            continue
        if snap_conds and not snap_ok.get(sym, False):
            continue
        r = f.iloc[-1]
        matches.append({"symbol": sym, "sector": h.sector.get(sym, ""), "date": str(r["date"].date()),
                        "close": round(float(r["close"]), 2),
                        "now": {c["field"]: P._clean(r[c["field"]]) for c in price_conds},
                        "before": {c["field"]: P._clean(f[c["field"]].iloc[-1 - w]) if len(f) > w else None for c in price_conds}})
    matches.sort(key=lambda x: x["symbol"])
    if target is None:
        target = {c["field"]: (c["value"] if c["change"] in ("rise_by", "rise_pct") else -c["value"])
                  for c in price_conds if c["change"] in ("rise_by", "fall_by") and c["field"] not in P.BOOL_FIELDS}
    closest = _closest(frames, target, w, k, exclude)
    for c in closest:
        c["sector"] = h.sector.get(c["symbol"], "")
    hist = _history_stats(frames, masks, h.cutoff) if price_conds else {"n": 0, "holds_up": None}
    notes = list(h.notes)
    if snap_conds:
        notes.append(f"{len(snap_conds)} fundamentals condition(s) checked today from stored snapshots only; "
                     "the track record uses the price and volume conditions.")
    notes.append(f"Track record uses outcomes before {h.cutoff.date()} only; a match is a lead to look at, not a signal.")
    return {"setup": setup, "date": str(latest.date()), "stocks": len(frames), "synthetic": h.synthetic,
            "matches": matches, "closest": closest, "history": hist, "fields": P.FIELDS, "notes": notes}


# ---- entry points (CLI / API) ------------------------------------------------------------------

def scan_setup(st: Settings, setup: dict, demo: bool = False, exclude: str | None = None) -> dict:
    s = check(setup)
    key = json.dumps({k: s[k] for k in ("window_sessions", "conditions")}, sort_keys=True)
    digest = hashlib.sha256(f"{key}|{exclude}".encode()).hexdigest()[:12]
    return cached(st, f"setup-{'demo' if demo else 'real'}-{digest}",
                  stamp(st, demo, f"{VERSION}|{key}|{exclude}"), lambda: scan(load_history(st, demo), s, st, exclude=exclude))


def scan_card(st: Settings, card_id: str, demo: bool = False) -> dict:
    from ..journal.changes import cards
    for c in cards(st):
        if c["id"] == card_id:
            return {**scan_setup(st, c, demo), "card": c}
    raise KeyError(card_id)


def from_event(st: Settings, symbol: str, start: str, end: str, demo: bool = False, name: str = "") -> dict:
    """What changed between two dates for one stock, a draft setup from it, and the scan."""
    sym = symbol.upper()
    h = load_history(st, demo)
    if sym not in h.prices:
        raise KeyError(symbol)
    frames = P.all_frames({sym: h.prices[sym]}, {})
    f = frames[sym]
    da, before = P.params_on(f, start)
    end_ts = pd.Timestamp(end)
    fe = f[f["date"] < end_ts] if end_ts > pd.Timestamp(start) else f[f["date"] <= end_ts]
    db, after = P.params_on(fe, fe["date"].max()) if not fe.empty else (None, {})
    if not da or not db or da == db:
        raise SetupError("Need two different trading days with stored prices for this stock.")
    from ..journal.changes import _diff
    if demo:
        changes = _diff(before, after, 15)
    else:
        from ..journal.changes import what_changed
        changes = what_changed(st, sym, start, end)["changes"] or _diff(before, after, 15)
    window = int(((f["date"] > pd.Timestamp(da)) & (f["date"] <= pd.Timestamp(db))).sum())
    setup = derive(changes, window, name or f"Like {sym} {da} to {db}")
    target = {c["field"]: float(after[c["field"]]) - float(before[c["field"]]) for c in setup["conditions"]
              if c["field"] in before and c["field"] in after and c["field"] not in P.BOOL_FIELDS}
    res = scan(h, setup, st, target=target, exclude=sym)
    return {**res, "source": {"symbol": sym, "start": da, "end": db, "window": window, "changes": changes}}
