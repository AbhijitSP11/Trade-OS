"""Entry points used by the CLI, the API and the daily update (results cached on the stored data)."""
from __future__ import annotations

import pandas as pd

from ..config import Settings
from . import candles, lookalike
from .history import History, cached, load_history, stamp

VERSION = "p5.3"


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
                    "t counts each month once: stocks that move together on the same days are not separate proof."]}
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


LINKS_VERSION = "l2.1"


def _links_inputs(st: Settings, demo: bool):
    from ..links import correlation as lc
    from ..links import sectors as ls
    h = _hist(st, demo)
    ex, _ = ls.sector_returns(h.prices, h.sector)
    return h, ex, lc.stock_excess(h.prices)


def links_overview(st: Settings, demo: bool = False) -> dict:
    """Sector links: rolling correlations, who moves first, and backtested ripple alerts."""
    from ..links import correlation as lc
    from ..links import leadlag as ll
    from ..links import ripple as rp
    from ..links import sectors as ls
    cfg = rp.config(st)

    def build():
        h, ex, wide = _links_inputs(st, demo)
        if ex.empty:
            return {"date": None, "notes": h.notes + ["No sector labels: import the Nifty 500 constituents file."]}
        links = ls.lead_lag(ex, h.cutoff)
        patterns = rp.backtest(ex, links, h.cutoff, cfg, wide, h.sector)
        return {"date": str(ex.index[-1].date()), "synthetic": h.synthetic, "cutoff": str(h.cutoff.date()),
                "correlation": ls.correlation(ex), "rolling": lc.matrices(ex), "cohesion": lc.cohesion(wide, h.sector),
                "leaders": ll.leader_board(ex, links, h.cutoff),
                "links": links[:80], "proven": sum(l["proven"] for l in links), "pairs_tested": len(links),
                "patterns": patterns, "today": rp.current(ex, patterns), "ripples": ls.ripples(ex, links),
                "recent": {str(d.date()): {k: (None if pd.isna(v) else float(v)) for k, v in row.items()}
                           for d, row in ex.tail(40).iterrows()},
                "rules": cfg,
                "notes": h.notes + [
                    "Sector moves are measured net of the whole market, so a market-wide day is not a link.",
                    f"Links and ripple patterns are found and checked on dates before {h.cutoff.date()} only. With many "
                    "pairs tested, a few will pass by luck; a pattern alerts only after it held in both halves and "
                    "passed the backtest rules.",
                    "Follow-through is measured close to close from the day of the move, so part of it can happen "
                    "overnight before you could act. 'After day 1' shows what was left from the next close."]}
    out = cached(st, f"links-{'demo' if demo else 'real'}", stamp(st, demo, f"{LINKS_VERSION}|{sorted(cfg.items())}"), build)
    if not out.get("date"):
        return out
    log = [] if demo else rp.read_log(st)
    rp.apply_live(out["patterns"], log, cfg)
    paused = {p["id"] for p in out["patterns"] if p["status"] == "paused"}
    today = out["today"]
    today["alerts"] = [a for a in today["alerts"] if a["pattern"] not in paused]
    out["active"] = sum(p["status"] == "active" for p in out["patterns"])
    out["log"] = log[-60:][::-1]
    return out


def ripple_daily(st: Settings) -> list[dict]:
    """Log today's ripple alerts, grade old ones, and return inbox items for active patterns only."""
    from ..links import ripple as rp
    o = links_overview(st)
    if not o.get("date"):
        return []
    recent = pd.DataFrame(o["recent"]).T
    recent.index = pd.to_datetime(recent.index)
    alerts = o["today"]["alerts"]
    rp.record(st, alerts, recent.sort_index())
    return rp.inbox_items(alerts)


def sector_links(st: Settings, name: str, demo: bool = False) -> dict:
    """Inside one sector: stock correlation heatmap and which stocks move first."""
    from ..links import correlation as lc
    from ..links import leadlag as ll

    def build():
        h, _, wide = _links_inputs(st, demo)
        syms = lc.members(h.prices, h.sector, name)
        if len(syms) < 3:
            raise KeyError(name)
        return {"sector": name, "matrix": lc.stock_matrix(wide, syms), "matrix_60": lc.stock_matrix(wide, syms, 60),
                "first_movers": ll.first_movers(wide, syms, h.cutoff), "cutoff": str(h.cutoff.date()),
                "synthetic": h.synthetic, "stocks_total": sum(1 for v in h.sector.values() if v == name)}
    safe = "".join(c if c.isalnum() else "_" for c in name)[:60]
    return cached(st, f"links-sector-{'demo' if demo else 'real'}-{safe}", stamp(st, demo, f"{LINKS_VERSION}|{name}"), build)


def pair_links(st: Settings, a: str, b: str, demo: bool = False, window: int = 60) -> dict:
    """One sector pair: rolling correlation over time and the lag profile."""
    from ..links import correlation as lc
    from ..links import leadlag as ll
    h, ex, _ = _links_inputs(st, demo)
    return {"a": a, "b": b, "window": window, "series": lc.pair_series(ex, a, b, window),
            "a_leads_b": ll.lag_profile(ex, a, b, h.cutoff), "cutoff": str(h.cutoff.date())}


def peers(st: Settings, symbol: str, demo: bool = False) -> dict:
    from ..links.sectors import stock_peers
    h = _hist(st, demo)
    if symbol.upper() not in h.prices:
        raise KeyError(symbol)
    return stock_peers(h.prices, h.sector, symbol.upper())
