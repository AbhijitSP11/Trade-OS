"""Ripple alerts that are backtested before they are allowed to fire.

A ripple pattern is "when sector A makes an unusual move (net of the market), sector B's next
5 sessions go the same way (follows) or the other way (reverses)". Patterns come from the
sector pairs tested in sectors.lead_lag. Each one is replayed over every past event before
research.holdout_start and only becomes ACTIVE when all of these hold:

  1. proven: found in the first 70% of the dates (t >= 3, 15+ events) and pointing the same
     way in the last 30% (t >= 1)                                 (sectors.lead_lag)
  2. at least `min_events` past events                            (default 20)
  3. played out in the expected direction at least `min_hit_pct` % of the time  (default 55)
     and at least half the time in the check half on its own
  4. the average follow-through is at least `min_avg_pct` %      (default 0.3)
  5. it is not an echo: it still passes after taking out what stronger active leaders into the
     same sector already explain

Anything else is shown with the reason it is not alerting, and never sent to the inbox.

For every active pattern the stocks of the following sector are tested the same way (find
half t >= 2.5 with 15+ events, same sign in the check half, hit rate >= `stock_min_hit_pct`).
Those that pass are named in the alert.

Live record: every alert that fires is logged in data/store/links/ripple_log.json and graded
once its 5 sessions have passed. A pattern whose live record falls below `pause_hit_pct` % after
`pause_after` graded alerts is paused automatically. The held-back period (since the holdout
date) is shown separately as an unseen check, and never used to choose patterns.

Settings in [links] of settings.toml override the defaults below.
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd

from ..config import Settings
from ..data.store import Store
from .sectors import FOLLOW, WINDOW, Z, apart, zscores
from ..files import guarded, write_text

DEFAULTS = {
    "min_events": 20, "min_hit_pct": 55.0, "min_avg_pct": 0.3,
    "stock_min_events": 15, "stock_min_hit_pct": 58.0, "stock_find_t": 2.5,
    "pause_after": 8, "pause_hit_pct": 35.0,
}


def config(st: Settings | None) -> dict:
    cfg = dict(DEFAULTS)
    if st is not None:
        for k, v in st.section("links").items():
            if k in cfg:
                cfg[k] = type(DEFAULTS[k])(v)
    return cfg


def _fwd_parts(ex: pd.DataFrame, follow: int = FOLLOW) -> tuple[pd.DataFrame, list[pd.DataFrame]]:
    """Summed next-`follow`-session excess per day, and the next sessions one by one."""
    total = ex[::-1].rolling(follow, min_periods=follow).sum()[::-1].shift(-1)
    days = [ex.shift(-k) for k in range(1, follow + 1)]
    return total, days


def _tstat(x: pd.Series) -> float | None:
    n = len(x)
    if n < 5:
        return None
    sd = x.std(ddof=1)
    return float(x.mean() / (sd / np.sqrt(n))) if sd > 0 else None


def _stats(x: pd.Series) -> dict:
    """x = outcomes already signed so that positive = went the expected way."""
    n = len(x)
    return {"n": n, "avg": float(x.mean()) if n else None, "median": float(x.median()) if n else None,
            "hit_pct": float((x > 0).mean() * 100) if n else None, "t": _tstat(x),
            "worst": float(x.min()) if n else None}


def _known_days(ex: pd.DataFrame, cutoff: pd.Timestamp) -> tuple[pd.DatetimeIndex, pd.Timestamp] | None:
    before = ex.index[ex.index < cutoff]
    if len(before) <= FOLLOW + WINDOW:
        return None
    last_ok = before[-(FOLLOW + 1)]
    days = ex.index[ex.index <= last_ok]
    return days, days[int(len(days) * 0.7)]


def backtest(ex: pd.DataFrame, links: list[dict], cutoff: pd.Timestamp, cfg: dict | None = None,
             wide: pd.DataFrame | None = None, sector: dict[str, str] | None = None, limit: int = 40) -> list[dict]:
    """Replay each candidate pattern over past events and decide whether it may alert."""
    cfg = cfg or dict(DEFAULTS)
    kd = _known_days(ex, cutoff)
    if kd is None:
        return []
    days, split = kd
    z = zscores(ex)
    total, per_day = _fwd_parts(ex)
    last_known = ex.index[-(FOLLOW + 1)] if len(ex.index) > FOLLOW else ex.index[0]
    unseen_days = ex.index[(ex.index >= cutoff) & (ex.index <= last_known)]
    if wide is not None:
        s_total, _ = _fwd_parts(wide)
    candidates = [l for l in links if l["proven"] or abs(l.get("find_t") or 0) >= 2.0][:limit]
    out, event_days = [], {}
    for l in candidates:
        a, b = l["leader"], l["follower"]
        kind_sign = 1.0 if l["kind"] == "follows" else -1.0
        za = z[a]
        ev = za.reindex(days)
        ev = apart(ev[ev.abs() >= Z].dropna(), ex.index)
        sign = np.sign(ev) * kind_sign
        res = (total[b].reindex(ev.index) * sign).dropna()
        late = (total[b] - per_day[0][b]).reindex(ev.index) * sign       # skipping the first session
        path = [float((sum(per_day[k][b] for k in range(j + 1)).reindex(ev.index) * sign).mean())
                for j in range(FOLLOW)] if len(ev) else []
        up, down = res[ev.reindex(res.index) > 0], res[ev.reindex(res.index) < 0]
        st_all, st_find, st_ver = _stats(res), _stats(res[res.index < split]), _stats(res[res.index >= split])
        reasons = []
        if not l["proven"]:
            reasons.append("not proven in both halves of the past")
        if st_all["n"] < cfg["min_events"]:
            reasons.append(f"only {st_all['n']} past events (needs {cfg['min_events']})")
        if (st_all["hit_pct"] or 0) < cfg["min_hit_pct"]:
            reasons.append(f"played out {st_all['hit_pct'] or 0:.0f}% of the time (needs {cfg['min_hit_pct']:.0f}%)")
        if st_ver["n"] and (st_ver["hit_pct"] or 0) < 50:
            reasons.append(f"check half played out only {st_ver['hit_pct']:.0f}%")
        if abs(st_all["avg"] or 0) < cfg["min_avg_pct"]:
            reasons.append(f"average follow-through {st_all['avg'] or 0:+.2f}% is under {cfg['min_avg_pct']}%")
        # unseen period: shown, never used to choose
        uev = za.reindex(unseen_days)
        uev = apart(uev[uev.abs() >= Z].dropna(), ex.index)
        unseen = _stats((total[b].reindex(uev.index) * np.sign(uev) * kind_sign).dropna())
        p = {"id": f"{a}>{b}", "leader": a, "follower": b, "kind": l["kind"],
             "status": "active" if not reasons else "not active", "reasons": reasons,
             "events": st_all["n"], "hit_pct": st_all["hit_pct"], "avg_pct": st_all["avg"],
             "median_pct": st_all["median"], "worst_pct": st_all["worst"], "t": st_all["t"],
             "find": st_find, "verify": st_ver, "after_first_day_avg": float(late.mean()) if len(late.dropna()) else None,
             "on_up_moves": _stats(up), "on_down_moves": _stats(down), "path": path,
             "period": {"from": str(days[0].date()), "to": str(days[-1].date()), "split": str(split.date())},
             "unseen": unseen, "stocks": []}
        event_days[p["id"]] = sign
        if not reasons and wide is not None and sector:
            p["stocks"] = _stock_responders(s_total, ev, kind_sign, [s for s, lab in sector.items() if lab == b], split, cfg)
        out.append(p)
    _drop_echoes(out, event_days, ex, total, days, cfg)
    out.sort(key=lambda p: (p["status"] == "active", p["hit_pct"] or 0), reverse=True)
    return out


def _drop_echoes(patterns: list[dict], signs: dict[str, pd.Series], ex: pd.DataFrame, total: pd.DataFrame,
                 days: pd.DatetimeIndex, cfg: dict) -> None:
    """A sector can look like a leader only because it mirrors a stronger leader (net of the
    market, when one sector jumps the others look weak). Each active pattern is re-tested after
    taking out what the stronger active leaders into the same sector already explain: the
    follower's 5-day move is regressed on those leaders' same-day moves, and the pattern must
    still pass on what is left. Otherwise it is an echo and does not alert on its own."""
    act = sorted([p for p in patterns if p["status"] == "active"], key=lambda p: -abs(p["t"] or 0))
    kept: list[dict] = []
    for p in act:
        stronger = [q for q in kept if q["follower"] == p["follower"]]
        if stronger:
            cols = [q["leader"] for q in stronger]
            df = pd.concat([total[p["follower"]].rename("_y"), ex[cols]], axis=1).reindex(days).dropna()
            if len(df) > 50:
                X, y = df[cols].to_numpy(), df["_y"].to_numpy()
                beta = np.linalg.lstsq(X, y, rcond=None)[0]
                resid = pd.Series(y - X @ beta, index=df.index)
                sg = signs[p["id"]]
                s = _stats((resid.reindex(sg.index) * sg).dropna())
                if s["n"] < cfg["min_events"] or (s["hit_pct"] or 0) < cfg["min_hit_pct"] or (s["avg"] or 0) < cfg["min_avg_pct"]:
                    names = ", ".join(cols)
                    p["status"], p["stocks"] = "not active", []
                    p["reasons"] = [f"after taking out what {names} already explains, it played out "
                                    f"{s['hit_pct'] or 0:.0f}% of {s['n']} times: an echo of {names}"]
                    continue
        kept.append(p)


def _stock_responders(s_total: pd.DataFrame, ev: pd.Series, kind_sign: float, syms: list[str],
                      split: pd.Timestamp, cfg: dict) -> list[dict]:
    rows = []
    sign = np.sign(ev) * kind_sign
    for s in syms:
        if s not in s_total:
            continue
        r = (s_total[s].reindex(ev.index) * sign).dropna()
        f, v = r[r.index < split], r[r.index >= split]
        tf = _tstat(f)
        if len(f) < cfg["stock_min_events"] or tf is None or tf < cfg["stock_find_t"] or not len(v) or v.mean() <= 0:
            continue
        hit = float((r > 0).mean() * 100)
        if hit < cfg["stock_min_hit_pct"]:
            continue
        rows.append({"symbol": s, "events": int(len(r)), "hit_pct": hit, "avg_pct": float(r.mean()),
                     "find_t": tf, "verify_avg": float(v.mean())})
    rows.sort(key=lambda x: -x["hit_pct"])
    return rows[:8]


def current(ex: pd.DataFrame, patterns: list[dict], day: pd.Timestamp | None = None) -> dict:
    """Unusual sector moves on `day` (default latest) and the active patterns they trigger."""
    if ex.empty:
        return {"date": None, "movers": [], "alerts": []}
    z = zscores(ex)
    day = ex.index[-1] if day is None else pd.Timestamp(day)
    zt = z.loc[day].dropna()
    movers, alerts = [], []
    for a, zv in zt[zt.abs() >= Z].sort_values(key=np.abs, ascending=False).items():
        direction = "up" if zv > 0 else "down"
        mine = [p for p in patterns if p["leader"] == a]
        act = [p for p in mine if p["status"] == "active"]
        for p in act:
            exp_up = (zv > 0) == (p["kind"] == "follows")
            alerts.append({"id": f"ripple:{p['id']}:{day.date()}", "pattern": p["id"], "date": str(day.date()),
                           "leader": a, "direction": direction, "excess_pct": float(ex.loc[day, a]), "z": float(zv),
                           "follower": p["follower"], "kind": p["kind"], "expect": "up" if exp_up else "down",
                           "expected_pct": abs(p["avg_pct"] or 0) * (1 if exp_up else -1), "hit_pct": p["hit_pct"],
                           "events": p["events"], "stocks": p["stocks"][:5]})
        movers.append({"sector": a, "direction": direction, "excess_pct": float(ex.loc[day, a]), "z": float(zv),
                       "active": [p["follower"] for p in act],
                       "not_active": [{"follower": p["follower"], "why": p["reasons"][0]} for p in mine if p["status"] != "active"][:4]})
    return {"date": str(day.date()), "movers": movers, "alerts": alerts}


# ---- live record --------------------------------------------------------------------------

def _log_path(st: Settings) -> Path:
    d = Store(st.data_dir).store / "links"
    d.mkdir(parents=True, exist_ok=True)
    return d / "ripple_log.json"


def read_log(st: Settings) -> list[dict]:
    p = _log_path(st)
    return json.loads(p.read_text()) if p.exists() else []


@guarded('links')
def record(st: Settings, alerts: list[dict], ex: pd.DataFrame) -> list[dict]:
    """Add newly fired alerts to the log and grade those whose 5 sessions have passed."""
    log = read_log(st)
    seen = {r["id"] for r in log}
    for a in alerts:
        if a["id"] not in seen:
            log.append({**{k: a[k] for k in ("id", "pattern", "date", "leader", "direction", "follower", "kind",
                                              "expect", "expected_pct")}, "outcome_pct": None, "hit": None})
    for r in log:
        if r["outcome_pct"] is not None or r["follower"] not in ex:
            continue
        after = ex.index[ex.index > pd.Timestamp(r["date"])]
        if len(after) < FOLLOW:
            continue
        got = float(ex[r["follower"]].reindex(after[:FOLLOW]).sum())
        r["outcome_pct"] = got
        r["hit"] = bool(got > 0) if r["expect"] == "up" else bool(got < 0)
    write_text(_log_path(st), json.dumps(log, indent=1))
    return log


def live_record(log: list[dict]) -> dict[str, dict]:
    out: dict[str, dict] = {}
    for r in log:
        d = out.setdefault(r["pattern"], {"fired": 0, "graded": 0, "hits": 0})
        d["fired"] += 1
        if r["hit"] is not None:
            d["graded"] += 1
            d["hits"] += int(r["hit"])
    for d in out.values():
        d["hit_pct"] = d["hits"] / d["graded"] * 100 if d["graded"] else None
    return out


def apply_live(patterns: list[dict], log: list[dict], cfg: dict) -> list[dict]:
    """Attach each pattern's live record and pause the ones that stopped working."""
    live = live_record(log)
    for p in patterns:
        p["live"] = live.get(p["id"], {"fired": 0, "graded": 0, "hits": 0, "hit_pct": None})
        L = p["live"]
        if p["status"] == "active" and L["graded"] >= cfg["pause_after"] and (L["hit_pct"] or 0) < cfg["pause_hit_pct"]:
            p["status"] = "paused"
            p["reasons"] = [f"live record {L['hits']} of {L['graded']} played out ({L['hit_pct']:.0f}%), "
                            f"under {cfg['pause_hit_pct']:.0f}%: paused"]
    return patterns


def inbox_items(alerts: list[dict]) -> list[dict]:
    items = []
    for a in alerts:
        names = ", ".join(s["symbol"] for s in a["stocks"][:4])
        items.append({"id": a["id"], "date": a["date"], "kind": "ripple", "symbol": None,
                      "title": f"{a['leader']} moved {a['direction']} {a['excess_pct']:+.1f}% vs market: "
                               f"{a['follower']} usually {'follows' if a['kind'] == 'follows' else 'moves the other way'} "
                               f"({a['expected_pct']:+.1f}% vs market over 5 days)",
                      "detail": f"Played out {a['hit_pct']:.0f}% of {a['events']} past times."
                                + (f" Stocks that followed best: {names}." if names else ""),
                      "source": "ripple"})
    return items
