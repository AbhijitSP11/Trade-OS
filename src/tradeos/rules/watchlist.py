"""The watchlist: stocks that pass your filters, added automatically each evening, tracked daily.

Tables (data/store, private, never committed):
  watchlist          one row per entry: entry_id (symbol-added_date), source (rules/manual), added
                     date and price, the rulebook version it joined under, status (active/archived)
  watchlist_daily/   per day and entry: close, score, verdict, flags, rulebook version, breakdown
  snapshots/         per day, for each watched stock and every Nifty 500 stock: every screener and
                     fundamentals number (JSON), the history that later lets Trade OS see which numbers changed before a move

A rules-added stock that fails a filter for `archive_after_failing_days` sessions in a row is
archived (never deleted, so later grading still sees it). Manual entries stay until you drop them.
Running the update twice for the same day changes nothing.
"""
from __future__ import annotations

import json

import pandas as pd

from ..config import Settings
from ..data.bars import adjusted_bars, rebase_factor
from ..data.instruments import renames
from ..data.store import Store
from .rulebook import Rulebook, load_rulebook
from .scoring import params_of, score_all, scoring_frame
from ..files import guarded

TABLE, DAILY, SNAPSHOTS = "watchlist", "watchlist_daily", "snapshots"
COLUMNS = ["entry_id", "symbol", "source", "added_date", "added_price", "added_rulebook", "status",
           "fail_days", "last_seen", "archived_date", "archived_reason", "note"]


def _read(store: Store) -> pd.DataFrame:
    wl = store.read_table(TABLE)
    if wl is None:
        return pd.DataFrame(columns=COLUMNS)
    for c in COLUMNS:
        if c not in wl:
            wl[c] = None
    return wl[COLUMNS]


def _new_entry(symbol: str, source: str, date: str, price, rb: Rulebook, note: str = "") -> dict:
    return {"entry_id": f"{symbol}-{date}", "symbol": symbol, "source": source, "added_date": date,
            "added_price": price, "added_rulebook": rb.label, "status": "active", "fail_days": 0,
            "last_seen": None, "archived_date": None, "archived_reason": None, "note": note}


@guarded('watchlist')
def update_watchlist(st: Settings, rb: Rulebook | None = None, screen: pd.DataFrame | None = None) -> dict:
    """Score everything, add new passes, track active entries, archive persistent failures."""
    rb = rb or load_rulebook(st)
    if screen is None:
        from ..screener.engine import cached_screen
        screen = cached_screen(st)
    scored = score_all(st, rb, screen)
    if scored.empty:
        return {"date": None, "added": [], "archived": [], "active": 0, "rulebook": rb.label}
    date = str(scored["date"].iloc[0])
    store = Store(st.data_dir)
    wl = _read(store)
    wl["symbol"] = wl["symbol"].replace(renames(st))
    by_sym = scored.set_index("symbol")
    active = wl[wl["status"] == "active"]
    active_syms = set(active["symbol"])

    # 1. New entries: stocks that pass the filters, not disqualified, best scores first.
    room = max(0, int(rb.verdict["max_active"]) - len(active))
    cands = scored[scored["passes_filters"] & ~scored["disqualified"] & ~scored["symbol"].isin(active_syms)]
    cands = cands.sort_values(["incomplete", "score"], ascending=[True, False]).head(room)
    new = [_new_entry(r.symbol, "rules", date, r.close, rb) for r in cands.itertuples()]
    if new:
        wl = pd.concat([wl, pd.DataFrame(new)], ignore_index=True)

    # 2. Track active entries once per day; archive rules entries that keep failing a filter.
    archived = []
    limit = int(rb.verdict["archive_after_failing_days"])
    for i in wl.index[wl["status"] == "active"]:
        sym = wl.at[i, "symbol"]
        if wl.at[i, "last_seen"] == date:
            continue
        wl.at[i, "last_seen"] = date
        if sym not in by_sym.index:
            continue  # did not trade today; nothing to judge
        failing = not bool(by_sym.at[sym, "passes_filters"]) or bool(by_sym.at[sym, "disqualified"])
        wl.at[i, "fail_days"] = int(wl.at[i, "fail_days"] or 0) + 1 if failing else 0
        if wl.at[i, "source"] == "rules" and wl.at[i, "fail_days"] >= limit:
            wl.at[i, "status"] = "archived"
            wl.at[i, "archived_date"] = date
            wl.at[i, "archived_reason"] = by_sym.at[sym, "reason"]
            archived.append(sym)
    store.write_table(TABLE, wl[COLUMNS])

    # 3. Daily rows and parameter snapshots for every entry still active (and today's archives).
    watched = wl[(wl["status"] == "active") | (wl["archived_date"] == date)]
    _record_day(st, store, date, watched, scored, screen)
    return {"date": date, "added": [e["symbol"] for e in new], "archived": archived,
            "active": int((wl["status"] == "active").sum()), "rulebook": rb.label}


def _record_day(st: Settings, store: Store, date: str, watched: pd.DataFrame, scored: pd.DataFrame,
                screen: pd.DataFrame) -> None:
    """Daily rows for watched entries, and a snapshot of every number for each watched stock and
    every Nifty 500 stock (so "what changed" and setup scans work for stocks you never watched)."""
    watched_syms: set = set()
    if not watched.empty:
        day = watched[["entry_id", "symbol"]].merge(scored, on="symbol", how="inner")
        if not day.empty:
            day["date"] = pd.Timestamp(date)
            cols = ["date", "entry_id", "symbol", "close", "score", "score_if_complete", "verdict", "reason",
                    "passes_filters", "incomplete", "disqualified", "rulebook", "breakdown"]
            store.upsert_partitioned(DAILY, day[cols], ["date", "entry_id"])
            watched_syms = set(day["symbol"])
    frame = scoring_frame(st, screen)
    if frame.empty:
        return
    keep = frame["symbol"].isin(watched_syms)
    if "in_nifty500" in frame:
        keep |= frame["in_nifty500"].fillna(False).astype(bool)
    frame = frame[keep]
    snaps = pd.DataFrame([{"date": pd.Timestamp(date), "symbol": r["symbol"], "params": params_of(r)}
                          for r in frame.to_dict(orient="records")])
    if not snaps.empty:
        store.upsert_partitioned(SNAPSHOTS, snaps, ["date", "symbol"])


@guarded('watchlist')
def add_manual(st: Settings, symbol: str, note: str = "") -> dict:
    """Put a stock on the list by hand. It is tracked like the others but never auto-archived."""
    symbol = symbol.strip().upper()
    rb = load_rulebook(st)
    store = Store(st.data_dir)
    wl = _read(store)
    if ((wl["symbol"] == symbol) & (wl["status"] == "active")).any():
        raise ValueError(f"{symbol} is already on the watchlist")
    from ..screener.engine import cached_screen
    screen = cached_screen(st)
    row = screen[screen["symbol"] == symbol] if not screen.empty else screen
    if row.empty:
        raise ValueError(f"{symbol}: no recent NSE data stored for this symbol")
    date, price = str(row["date"].iloc[0]), float(row["close"].iloc[0])
    entry = _new_entry(symbol, "manual", date, price, rb, note)
    if (wl["entry_id"] == entry["entry_id"]).any():   # dropped and re-added on the same day
        wl = wl[wl["entry_id"] != entry["entry_id"]]
    wl = pd.concat([wl, pd.DataFrame([entry])], ignore_index=True)
    store.write_table(TABLE, wl[COLUMNS])
    _record_day(st, store, date, pd.DataFrame([entry]), score_all(st, rb, row), screen)
    return entry


@guarded('watchlist')
def drop(st: Settings, symbol: str, reason: str = "Removed by you") -> bool:
    store = Store(st.data_dir)
    wl = _read(store)
    m = (wl["symbol"] == symbol.strip().upper()) & (wl["status"] == "active")
    if not m.any():
        return False
    wl.loc[m, "status"] = "archived"
    wl.loc[m, "archived_reason"] = reason
    wl.loc[m, "archived_date"] = wl.loc[m, "last_seen"].fillna(wl.loc[m, "added_date"])
    store.write_table(TABLE, wl[COLUMNS])
    return True


def _records(df: pd.DataFrame) -> list[dict]:
    """Rows as plain dicts with NaN turned into None (JSON has no NaN)."""
    return [] if df.empty else df.astype(object).where(df.notna(), None).to_dict(orient="records")


def _benchmark(st: Settings, since: str) -> tuple[pd.Series | None, str]:
    from ..screener.sectors import BENCH_ETF, benchmark_series
    store = Store(st.data_dir)
    start = pd.Timestamp(since) - pd.Timedelta(days=30)   # a little before, so day one has a base
    bars = store.read_partitioned("eod", symbols=[BENCH_ETF], start=start, columns=["date", "symbol", "close"])
    s, name, _ = benchmark_series(st, bars)
    return s, name


def _change(s: pd.Series | None, start: str, end: str) -> float | None:
    if s is None or s.empty:
        return None
    a, b = s[s.index <= pd.Timestamp(start)], s[s.index <= pd.Timestamp(end)]
    if a.empty or b.empty:
        return None
    return float((b.iloc[-1] / a.iloc[-1] - 1) * 100)


def watchlist_view(st: Settings) -> dict:
    """Active and archived entries with today's score and verdict, and change since added."""
    store = Store(st.data_dir)
    wl = _read(store)
    rb = load_rulebook(st)
    if wl.empty:
        return {"date": None, "rulebook": rb.to_dict(), "benchmark": None, "active": [], "archived": []}
    daily = store.read_partitioned(DAILY, start=pd.Timestamp(wl["added_date"].min()))
    bench, bench_name = _benchmark(st, wl["added_date"].min())
    prices = adjusted_bars(st, symbols=sorted(set(wl["symbol"])), start=wl["added_date"].min())
    prices = {s: g for s, g in prices.groupby("symbol")}
    rows = []
    for e in wl.to_dict(orient="records"):
        d = daily[daily["entry_id"] == e["entry_id"]].sort_values("date") if not daily.empty else daily
        last = d.iloc[-1].to_dict() if len(d) else {}
        prev = d.iloc[-6].to_dict() if len(d) >= 6 else (d.iloc[0].to_dict() if len(d) else {})
        last_date = str(pd.Timestamp(last["date"]).date()) if last else None
        close = last.get("close")
        # a split or bonus since moved the price scale; the price written down when it was added stays as it was
        mine = prices.get(e["symbol"])
        base = e["added_price"] and e["added_price"] * rebase_factor(mine, e["added_date"], e["added_price"])
        if close and mine is not None:
            close = close * rebase_factor(mine, last_date, close)
        row = {**e, "date": last_date, "close": close, "score": last.get("score"),
               "score_if_complete": last.get("score_if_complete"), "verdict": last.get("verdict"),
               "reason": last.get("reason"), "incomplete": last.get("incomplete"), "rulebook": last.get("rulebook"),
               "score_change_5d": None if not last or not prev else last["score"] - prev["score"],
               "days_on_list": int(len(d)),
               "added_price_now": base, "since_added_pct": None if not close or not base else (close / base - 1) * 100,
               "bench_since_added_pct": _change(bench, e["added_date"], last_date) if last_date else None}
        rows.append(row)
    df = pd.DataFrame(rows)
    scr = None
    try:
        from ..screener.engine import cached_screen
        scr = cached_screen(st)
    except Exception:  # noqa: BLE001 - names are a nicety
        pass
    if scr is not None and not scr.empty:
        df = df.merge(scr[["symbol", "company", "sector"]], on="symbol", how="left")
    df["vs_bench_pct"] = df["since_added_pct"] - df["bench_since_added_pct"]
    # Claude's newest signal beside the rule verdict. It never changes the score.
    from ..journal.insights import latest_signals
    sigs = latest_signals(st)
    df["claude"] = [sigs.get(s) for s in df["symbol"]]
    act = df[df["status"] == "active"].sort_values("score", ascending=False, na_position="last")
    arc = df[df["status"] == "archived"].sort_values("archived_date", ascending=False)
    date = None if daily.empty else str(daily["date"].max().date())
    return {"date": date, "rulebook": rb.to_dict(), "benchmark": bench_name,
            "active": _records(act), "archived": _records(arc)}


def stock_detail(st: Settings, symbol: str) -> dict:
    """Today's full breakdown for one stock plus its score history on the list."""
    symbol = symbol.strip().upper()
    rb = load_rulebook(st)
    from ..screener.engine import cached_screen
    screen = cached_screen(st)
    row = screen[screen["symbol"] == symbol] if not screen.empty else screen
    if row.empty:
        raise KeyError(symbol)
    s = _records(score_all(st, rb, row))[0]
    s["breakdown"] = json.loads(s["breakdown"])
    store = Store(st.data_dir)
    daily = store.read_partitioned(DAILY, symbols=[symbol], columns=["date", "entry_id", "score", "verdict", "rulebook"])
    hist = [] if daily.empty else [{**r, "date": str(pd.Timestamp(r["date"]).date())}
                                    for r in daily.sort_values("date").to_dict(orient="records")]
    wl = _read(store)
    from ..journal.insights import latest_signals
    return {**s, "history": hist, "entries": _records(wl[wl["symbol"] == symbol]),
            "claude": latest_signals(st).get(symbol)}
