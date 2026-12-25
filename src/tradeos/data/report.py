"""What the stored prices can and cannot support: depth, gaps, how much is confirmed, stocks that stopped.

Only counts, dates and percentages, never holdings or trades, so the report can be shared.
"""
from __future__ import annotations

import json
from datetime import date, datetime

import pandas as pd

from ..config import Settings
from . import sessions
from .store import Store

STOPPED_AFTER = 20      # sessions without a price, as on the paper desk
EVENINGS = 20           # phase P1 is done after this many evenings in a row
YEAR = 250


def _evenings(st: Settings, cal: sessions.Sessions, missing: set[str], partial: set[str], last: str, now: datetime) -> dict:
    """The newest sessions, and whether a price run finished before the next session opened and the day is whole."""
    runs = []
    for p in (Store(st.data_dir).data_dir / "logs").glob("eod-*.json"):
        try:
            runs.append(datetime.fromisoformat(json.loads(p.read_text(encoding="utf-8"))["finished"]))
        except (ValueError, KeyError, OSError):
            continue        # cut off before it finished: that is no finished run
    runs = [r if r.tzinfo else r.replace(tzinfo=sessions.IST) for r in runs]
    days, d = [], cal.last_closed(now)
    while len(days) < EVENINGS:
        after, before = datetime.combine(d, sessions.MARKET_CLOSE, sessions.IST), datetime.combine(cal.next(d), sessions.MARKET_OPEN, sessions.IST)
        days.append({"date": str(d), "ran": any(after <= r < before for r in runs), "whole": str(d) <= last and str(d) not in missing | partial})      # `missing` ends at the newest price
        d = cal.previous(d)
    streak = next((i for i, x in enumerate(days) if not (x["ran"] and x["whole"])), len(days))
    return {"streak": streak, "needed": EVENINGS, "ran": sum(x["ran"] for x in days), "days": days}


def build(st: Settings, now: datetime | None = None) -> dict:
    store, cal = Store(st.data_dir), sessions.load(st)
    now = now or sessions.now_ist()
    e = store.read_partitioned("eod", columns=["date", "symbol", "source"])
    if e.empty:
        return {"rows": 0}
    e["symbol"], e["source"] = e["symbol"].astype("category"), e["source"].astype("category")
    v = store.read_partitioned("eod_validated", columns=["date", "symbol", "status"])
    last = e["date"].max()
    per = e.groupby("symbol", observed=True)["date"].agg(["min", "max", "nunique"])
    cutoff = pd.Timestamp(last.date())
    for _ in range(STOPPED_AFTER):
        cutoff = pd.Timestamp(cal.previous(cutoff))
    gone = per[per["max"] < cutoff]

    seen = sessions.check(st)
    missing, partial = seen["missing"], [p["date"] for p in seen["partial"]]
    # a stock's own holes: sessions between its first and last price on which the market has prices and it has none
    market = pd.Index(sorted(set(e["date"]))).get_indexer
    span = market(pd.DatetimeIndex(per["max"])) - market(pd.DatetimeIndex(per["min"])) + 1
    holes = span - per["nunique"].to_numpy()

    years = []
    status = v.groupby([v["date"].dt.year, "status"]).size().unstack(fill_value=0) if len(v) else pd.DataFrame()
    for y, g in e.groupby(e["date"].dt.year):
        s = status.loc[y] if y in status.index else pd.Series(dtype=float)
        years.append({"year": int(y), "sessions": int(g["date"].nunique()), "stocks": int(g["symbol"].nunique()), "rows": len(g),
                      "missing_days": sum(d.startswith(str(y)) for d in missing), "part_days": sum(d.startswith(str(y)) for d in partial),
                      "calendar": y in cal.years, "verified": int(s.get("VERIFIED", 0)), "invalid": int(s.get("INVALID", 0)),
                      "stopped": int((gone["max"].dt.year == y).sum())})
    n_v = int((v["status"] == "VERIFIED").sum()) if len(v) else 0

    index = None
    from .. import runs
    try:
        ever = set(runs.load_universe(store).all_symbols_ever())
        have = set(per.index)
        index = {"ever": len(ever), "without_prices": len(ever - have), "stopped": len(ever & set(gone.index))}
    except (runs.SetupError, ValueError, KeyError):
        pass        # no list or no changes: said below as "unknown", never as zero
    ref = last
    return {
        "made": now.isoformat(timespec="minutes"), "rows": len(e), "stocks": len(per), "first": str(e["date"].min().date()), "last": str(last.date()),
        "sources": {k: int(n) for k, n in e["source"].value_counts().items() if n},
        "history": {"five_years": int((per["min"] <= ref - pd.DateOffset(years=5) + pd.Timedelta(days=10)).sum()),
                    "one_year": int((per["nunique"] >= YEAR).sum()), "under_one_year": int((per["nunique"] < YEAR).sum())},
        "missing": missing, "partial": seen["partial"], "conflicts": seen["conflicts"], "unlisted_years": seen["unlisted"],
        "stocks_with_holes": int((holes > 0).sum()), "holes": int(holes.sum()),
        "checked": len(v), "unverified_pct": round(100 * (1 - n_v / len(v)), 1) if len(v) else None,
        "stopped": len(gone), "stopped_pct": round(100 * len(gone) / len(per), 1), "index": index, "years": years,
        "evenings": _evenings(st, cal, set(missing), set(partial), str(last.date()), now),
    }


def lines(r: dict) -> list[str]:
    if not r["rows"]:
        return ["No prices are stored."]
    h, x = r["history"], r["evenings"]
    out = [f"Prices: {r['rows']:,} rows, {r['stocks']:,} stocks, {r['first']} to {r['last']}. Sources: "
           + ", ".join(f"{k} {n / r['rows'] * 100:.0f}%" for k, n in r["sources"].items()) + ".",
           f"History: {h['one_year']:,} stocks have at least {YEAR} days, {h['under_one_year']:,} have fewer; {h['five_years']:,} go back five years.",
           f"Missing: {len(r['missing'])} whole days, {len(r['partial'])} days with part of the market, {r['holes']:,} single prices in {r['stocks_with_holes']:,} stocks.",
           "Confirmed by a second source: " + ("nothing was checked." if r["unverified_pct"] is None else f"{100 - r['unverified_pct']:.1f}%, so {r['unverified_pct']:.1f}% is not."),
           f"Stopped trading: {r['stopped']:,} stocks ({r['stopped_pct']}%) have had no price for {STOPPED_AFTER} sessions or more.",
           "Nifty 500 members past and present: " + ("unknown, the list or its changes are missing." if r["index"] is None else
           f"{r['index']['ever']}, of which {r['index']['without_prices']} have no prices and {r['index']['stopped']} stopped trading."),
           f"Evenings: {x['streak']} in a row complete, {x['needed']} needed. A run finished on {x['ran']} of the last {len(x['days'])}."]
    if r["unlisted_years"]:
        out.append(f"No NSE holiday list for {', '.join(map(str, r['unlisted_years']))}: a missing day there cannot be told from a holiday.")
    if r["conflicts"]:
        out.append(f"{len(r['conflicts'])} days do not fit NSE's calendar: " + "; ".join(f"{c['date']} {c['why']}" for c in r["conflicts"][:5]))
    if r["missing"]:
        out.append(f"Missing days: {', '.join(r['missing'][-15:])}{' (the newest 15)' if len(r['missing']) > 15 else ''}")
    out.append("")
    out.append(f"{'Year':<6}{'Sessions':>9}{'Missing':>9}{'Part':>6}{'Stocks':>8}{'Confirmed':>11}{'Invalid':>9}{'Stopped':>9}")
    out += [f"{y['year']:<6}{y['sessions']:>9}{y['missing_days'] if y['calendar'] else '?':>9}{y['part_days']:>6}{y['stocks']:>8,}"
            f"{y['verified'] / y['rows']:>11.0%}{y['invalid']:>9,}{y['stopped']:>9,}" for y in r["years"]]
    return out
