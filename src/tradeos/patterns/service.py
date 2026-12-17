"""Entry points used by the CLI, the API and the daily update (results cached on the stored data)."""
from __future__ import annotations

import pandas as pd

from ..config import Settings
from . import candles, lookalike
from .history import History, cached, load_history, stamp

VERSION = "p5.2"


def _hist(st: Settings, demo: bool) -> History:
    return load_history(st, demo)


def patterns_overview(st: Settings, demo: bool = False, horizon: int = 10) -> dict:
    def build():
        h = _hist(st, demo)
        ev = candles.events(h.prices)
        stats = candles.pattern_stats(ev, h.cutoff, horizon)
        latest = max(p["date"].max() for p in h.prices.values())
        return {"date": str(latest.date()), "synthetic": h.synthetic, "cutoff": str(h.cutoff.date()), "horizon": horizon,
                "stocks": len(h.prices), "stats": stats, "hits": candles.latest_hits(h.prices, h.sector, stats, days=3),
                "notes": h.notes + [
                    f"Track records use outcomes before {h.cutoff.date()} only (held-back period).",
                    "Edge = average move after the pattern minus the average move after any day. "
                    "Same-stock events overlap, so t values are a little optimistic."]}
    return cached(st, f"patterns-{'demo' if demo else 'real'}-{horizon}", stamp(st, demo, f"{VERSION}|{horizon}"), build)


def stock_marks(st: Settings, symbol: str, demo: bool = False, bars: int = 120) -> dict:
    """One stock: recent bars, pattern marks, chart-pattern outlines, and each pattern's track
    record in this stock and across all stocks (outcomes before the held-back date only)."""
    from .chart import shapes
    h = _hist(st, demo)
    sym = symbol.upper()
    p = h.prices.get(sym)
    if p is None:
        raise KeyError(symbol)
    tail = p.tail(bars)
    marks = candles.stock_patterns(p, bars)
    lately = {m["pattern"] for m in candles.stock_patterns(p, 20)}
    return {"symbol": sym, "sector": h.sector.get(sym, ""), "cutoff": str(h.cutoff.date()),
            "bars": [{"date": str(d.date()), "open": float(o), "high": float(hi), "low": float(lo), "close": float(c)}
                     for d, o, hi, lo, c in zip(tail["date"], tail["open"], tail["high"], tail["low"], tail["close"])],
            "marks": marks, "shapes": shapes(p, bars), "track": stock_track(st, h, sym, demo, lately),
            "synthetic": h.synthetic}


def stock_track(st: Settings, h: History, sym: str, demo: bool, recent: set[str]) -> list[dict]:
    """Per pattern: how often it showed up in this stock before the cutoff and what followed in
    10 sessions, next to the all-stocks record. Patterns seen in the recent bars come first."""
    ev = candles.events({sym: h.prices[sym]})
    known = ev[ev["fwd_10_date"] < h.cutoff]
    base = known["fwd_10"].dropna()
    try:
        allstats = {s["id"]: s for s in patterns_overview(st, demo)["stats"]}
    except Exception:  # noqa: BLE001 - the all-stocks record is a bonus; never break the stock page
        allstats = {}
    out = []
    for pid, (label, direction, desc) in candles.PATTERNS.items():
        x = known.loc[known[pid], "fwd_10"].dropna()
        a = allstats.get(pid, {})
        if not len(x) and pid not in recent:
            continue
        out.append({"pattern": pid, "label": label, "direction": direction, "description": desc,
                    "kind": "candle" if pid in candles.CANDLE_IDS else "chart", "recent": pid in recent,
                    "n": int(len(x)), "avg_10": float(x.mean()) if len(x) else None,
                    "up_pct": float((x > 0).mean() * 100) if len(x) else None,
                    "base_up_pct": float((base > 0).mean() * 100) if len(base) else None,
                    "edge_10": float(x.mean() - base.mean()) if len(x) and len(base) else None,
                    "all_n": a.get("all_n"), "all_edge_10": a.get("edge_10"), "all_up_pct": a.get("all_up_pct"),
                    "holds_up": a.get("holds_up")})
    out.sort(key=lambda r: (not r["recent"], r["holds_up"] is not True, -(r["n"] or 0)))
    return out


def lookalike_stock(st: Settings, symbol: str, date: str | None = None, bars: int = 20, demo: bool = False, k: int = 30) -> dict:
    h = _hist(st, demo)
    sym = symbol.upper()
    p = h.prices.get(sym)
    if p is None:
        raise KeyError(symbol)
    if date:
        p = p[p["date"] <= pd.Timestamp(date)]
    if len(p) < bars:
        raise ValueError(f"{sym} has fewer than {bars} bars up to that date.")
    end = p["date"].iloc[-1]
    res = lookalike.search(h.prices, p["close"].to_numpy(), h.cutoff, bars, k, exclude=(sym, end))
    return {**res, "query": {"symbol": sym, "end_date": str(end.date())}, "synthetic": h.synthetic, "notes": h.notes}


def lookalike_candles(st: Settings, text: str, bars: int = 20, demo: bool = False, k: int = 30) -> dict:
    df = lookalike.parse_candles(text)
    if len(df) < bars:
        raise ValueError(f"The CSV has {len(df)} candles; the search uses the last {bars}. Add more or lower bars.")
    h = _hist(st, demo)
    res = lookalike.search(h.prices, df["close"].to_numpy(), h.cutoff, bars, k)
    end = str(df["date"].iloc[-1].date()) if "date" in df and pd.notna(df["date"].iloc[-1]) else None
    return {**res, "query": {"symbol": "your candles", "end_date": end}, "synthetic": h.synthetic, "notes": h.notes}


def links_overview(st: Settings, demo: bool = False) -> dict:
    from ..links import sectors as ls

    def build():
        h = _hist(st, demo)
        ex, _ = ls.sector_returns(h.prices, h.sector)
        if ex.empty:
            return {"date": None, "notes": h.notes + ["No sector labels: import the Nifty 500 constituents file."]}
        links = ls.lead_lag(ex, h.cutoff)
        return {"date": str(ex.index[-1].date()), "synthetic": h.synthetic, "cutoff": str(h.cutoff.date()),
                "correlation": ls.correlation(ex), "links": links[:80], "proven": sum(l["proven"] for l in links),
                "pairs_tested": len(links), "ripples": ls.ripples(ex, links),
                "notes": h.notes + [
                    "Sector moves are measured net of the whole market, so a market-wide day is not a link.",
                    f"Links are found and checked on dates before {h.cutoff.date()} only. With many pairs tested, "
                    "a few will pass by luck; proven means it held in both halves."]}
    return cached(st, f"links-{'demo' if demo else 'real'}", stamp(st, demo, VERSION), build)


def peers(st: Settings, symbol: str, demo: bool = False) -> dict:
    from ..links.sectors import stock_peers
    h = _hist(st, demo)
    if symbol.upper() not in h.prices:
        raise KeyError(symbol)
    return stock_peers(h.prices, h.sector, symbol.upper())
