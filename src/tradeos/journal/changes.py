"""What changed before a hit or a miss, pattern cards, and matching them across the watchlist.

1. what_changed(): compare a stock's daily snapshot on the signal date with its snapshot just
   before the event (target, stop, or a result outside the forecast range) and rank the numbers
   that moved most. Booleans that flipped (crossed the 200-day average, etc.) come first, then
   numbers by their relative change.
2. Pattern cards (data/store/patterns.parquet): a named set of changes, written by you or by
   Claude in /patterns after reading what_changed(), e.g. "delivery up 50%+ and RSI from under 50
   to over 60 within 20 sessions". Each card records the signal it came from.
3. match_patterns(): every evening, check every snapshotted stock (watchlist + Nifty 500) over the card's
   window for the same changes. A match is a lead to look at, not a signal: a card only counts as
   proven once a backtest says so (`proven` stays false until then).
"""
from __future__ import annotations

import json
from datetime import datetime, timezone

import pandas as pd

from ..config import Settings
from ..data.store import Store
from ..files import guarded

CARDS = "patterns"
CHANGES = ("rise_pct", "fall_pct", "rise_by", "fall_by", "flip_true", "flip_false", "above", "below")


class PatternError(ValueError):
    pass


def _snaps(store: Store, symbols: list[str] | None = None, start=None) -> pd.DataFrame:
    df = store.read_partitioned("snapshots", symbols=symbols, start=start)
    if df.empty:
        return df
    df["params"] = df["params"].map(json.loads)
    return df.sort_values(["symbol", "date"]).reset_index(drop=True)


def _diff(before: dict, after: dict, top: int) -> list[dict]:
    out = []
    for k in sorted(set(before) & set(after)):
        a, b = before[k], after[k]
        if isinstance(a, bool) or isinstance(b, bool):
            if a != b:
                out.append({"field": k, "before": a, "after": b, "change": "flip_true" if b else "flip_false", "rank": 1e9})
            continue
        if not isinstance(a, (int, float)) or not isinstance(b, (int, float)) or a == b:
            continue
        rel = None if a == 0 else (b - a) / abs(a) * 100
        out.append({"field": k, "before": a, "after": b, "delta": b - a, "change_pct": rel,
                    "change": "rise" if b > a else "fall", "rank": abs(rel) if rel is not None else abs(b - a)})
    out.sort(key=lambda x: -x["rank"])
    for x in out:
        x.pop("rank")
    return out[:top]


def _price_params(store: Store, symbol: str, start: str, end: str) -> tuple[str | None, str | None, dict, dict]:
    """Price and volume numbers rebuilt from stored bars on the two dates (works before snapshots began)."""
    from ..patterns.params import frame, params_on
    bars = store.read_ohlcv(symbol)
    if bars is None or len(bars) < 30:
        return None, None, {}, {}
    f = frame(bars.sort_values("date").reset_index(drop=True))
    end_ts = pd.Timestamp(end)
    before_end = f[f["date"] < end_ts] if end_ts > pd.Timestamp(start) else f[f["date"] <= end_ts]
    da, a = params_on(f, start)
    db, b = params_on(before_end, before_end["date"].max()) if not before_end.empty else (None, {})
    return da, db, a, b


def what_changed(st: Settings, symbol: str, start: str, end: str, top: int = 15) -> dict:
    """The biggest changes in a stock's numbers between two dates (nearest snapshots on or before).
    Stored snapshots come first (they hold fundamentals); price and volume numbers rebuilt from the
    stored bars fill in the rest, so this also works for dates before snapshots began."""
    store = Store(st.data_dir)
    s = _snaps(store, [symbol])
    da = db = None
    before: dict = {}
    after: dict = {}
    if not s.empty:
        a = s[s["date"] <= pd.Timestamp(start)]
        b = s[s["date"] < pd.Timestamp(end)] if pd.Timestamp(end) > pd.Timestamp(start) else s[s["date"] <= pd.Timestamp(end)]
        if not a.empty and not b.empty:
            ra, rb = a.iloc[-1], b.iloc[-1]
            da, db = str(ra["date"].date()), str(rb["date"].date())
            before, after = dict(ra["params"]), dict(rb["params"])
    pa, pb, pbefore, pafter = _price_params(store, symbol, start, end)
    rebuilt = []
    if pa and pb and pa != pb:
        for k in set(pbefore) & set(pafter):
            if k not in before or k not in after:
                before[k], after[k] = pbefore[k], pafter[k]
                rebuilt.append(k)
        da, db = da or pa, db or pb
    if not before or not after:
        note = "no snapshots or stored prices for this stock yet" if s.empty else "no snapshot on or before one of the dates"
        return {"symbol": symbol, "start": start, "end": end, "changes": [], "note": note}
    changes = _diff(before, after, top)
    for c in changes:
        c["rebuilt"] = c["field"] in rebuilt
    note = "Price and volume numbers rebuilt from stored bars; no snapshot covered these dates." if rebuilt and s.empty else ""
    return {"symbol": symbol, "start": da, "end": db, "changes": changes, "note": note}


def review_events(st: Settings) -> list[dict]:
    """Every hit or miss in the graded journal, with what changed before it."""
    from .grading import events
    store = Store(st.data_dir)
    g = store.read_table("grades")
    if g is None:
        return []
    out = []
    for e in events(g):
        out.append({**e, **{k: v for k, v in what_changed(st, e["symbol"], e["signal_date"], e["event_date"]).items()
                            if k in ("changes", "note")}})
    return out


# ---- pattern cards --------------------------------------------------------------------------

def _check_card(raw: dict) -> dict:
    for k in ("id", "name", "conditions"):
        if k not in raw:
            raise PatternError(f"pattern card needs {k!r}")
    window = int(raw.get("window_sessions", 20))
    if not 1 <= window <= 250:
        raise PatternError("window_sessions must be 1 to 250")
    conds = []
    for c in raw["conditions"]:
        if c.get("change") not in CHANGES:
            raise PatternError(f"condition change must be one of {', '.join(CHANGES)}")
        if c["change"] not in ("flip_true", "flip_false") and "value" not in c:
            raise PatternError(f"condition on {c.get('field')} needs a value")
        if not c.get("field"):
            raise PatternError("each condition needs a field")
        conds.append({"field": str(c["field"]), "change": c["change"], "value": c.get("value")})
    if not conds:
        raise PatternError("a pattern card needs at least one condition")
    return {"id": str(raw["id"]), "name": str(raw["name"]), "description": str(raw.get("description", "")),
            "window_sessions": window, "conditions": conds, "from_signal": str(raw.get("from_signal", "")),
            "from_event": str(raw.get("from_event", "")), "proven": False}


@guarded('cards')
def add_card(st: Settings, raw: dict) -> dict:
    card = _check_card(raw)
    store = Store(st.data_dir)
    df = store.read_table(CARDS)
    if df is not None and (df["id"] == card["id"]).any():
        raise PatternError(f"a pattern card with id {card['id']!r} already exists")
    row = pd.DataFrame([{"id": card["id"], "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                         "card": json.dumps(card)}])
    store.write_table(CARDS, row if df is None else pd.concat([df, row], ignore_index=True))
    return card


def cards(st: Settings) -> list[dict]:
    df = Store(st.data_dir).read_table(CARDS)
    return [] if df is None else [json.loads(c) for c in df["card"]]


def _holds(cond: dict, first: dict, last: dict) -> bool:
    f, ch, v = cond["field"], cond["change"], cond["value"]
    a, b = first.get(f), last.get(f)
    if b is None:
        return False
    if ch == "flip_true":
        return a is False and b is True
    if ch == "flip_false":
        return a is True and b is False
    if isinstance(b, bool):
        return False
    if ch == "above":
        return isinstance(b, (int, float)) and b > v
    if ch == "below":
        return isinstance(b, (int, float)) and b < v
    if not isinstance(a, (int, float)) or not isinstance(b, (int, float)) or isinstance(a, bool):
        return False
    if ch == "rise_by":
        return b - a >= v
    if ch == "fall_by":
        return a - b >= v
    if a == 0:
        return False
    rel = (b - a) / abs(a) * 100
    return rel >= v if ch == "rise_pct" else -rel >= v


def match_patterns(st: Settings, symbols: list[str] | None = None) -> list[dict]:
    """Stocks whose last `window_sessions` snapshots show every change on a card: every stock with
    snapshots (watched stocks and the whole Nifty 500), or just `symbols`. `watched` marks yours."""
    cs = cards(st)
    if not cs:
        return []
    store = Store(st.data_dir)
    wl = store.read_table("watchlist")
    watched = set() if wl is None else set(wl.loc[wl["status"] == "active", "symbol"])
    years = sorted(int(f.stem) for f in store._part_dir("snapshots").glob("*.parquet"))
    if not years:
        return []
    s = _snaps(store, symbols, start=pd.Timestamp(year=years[-1] - 1, month=1, day=1))  # windows are <= 250 sessions
    if s.empty:
        return []
    out = []
    for sym, g in s.groupby("symbol"):
        for c in cs:
            w = g.iloc[-(c["window_sessions"] + 1):]
            if len(w) < 2:
                continue
            first, last = w.iloc[0]["params"], w.iloc[-1]["params"]
            if all(_holds(cond, first, last) for cond in c["conditions"]):
                out.append({"symbol": sym, "pattern": c["id"], "name": c["name"], "date": str(w.iloc[-1]["date"].date()),
                            "since": str(w.iloc[0]["date"].date()), "from_signal": c["from_signal"], "proven": c["proven"],
                            "watched": sym in watched})
    return out
