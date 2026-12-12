"""Stock lookup: search stored NSE symbols by ticker, company name or former symbol, and read
one stock's daily history with each day's data-quality status. Read-only."""
from __future__ import annotations

import pandas as pd

from .config import Settings
from .data.nse_masters import current_symbol, former_symbols
from .data.pipeline import EOD, VALIDATED
from .data.store import Store
from .data.universe import parse_constituents
from .runs import CONSTITUENTS_FILE


def _changes(store: Store) -> pd.DataFrame | None:
    return store.read_table("symbol_changes")


def build_index(st: Settings) -> pd.DataFrame:
    """One row per stored symbol: symbol, company, first_date, last_date, days, in_nifty500, former."""
    store = Store(st.data_dir)
    eod = store.read_partitioned(EOD, columns=["symbol", "date"])
    if eod.empty:
        idx = pd.DataFrame(columns=["symbol", "first_date", "last_date", "days"])
    else:
        idx = eod.groupby("symbol")["date"].agg(first_date="min", last_date="max", days="count").reset_index()
    names = {}
    for table in ("etf_list", "equity_list"):
        el = store.read_table(table)
        if el is not None:
            names.update(dict(zip(el["symbol"], el["company"])))
    nifty = set()
    cpath = store.manual / CONSTITUENTS_FILE
    if cpath.exists():
        c = parse_constituents(cpath.read_text())
        names.update({k: v for k, v in zip(c["symbol"], c["company"]) if v})
        nifty = set(c["symbol"])
    ch = _changes(store)
    if ch is not None and not ch.empty:
        for _, r in ch.iterrows():
            names.setdefault(r["symbol"], r["company"])
    idx["company"] = idx["symbol"].map(names).fillna("")
    idx["in_nifty500"] = idx["symbol"].isin(nifty)
    idx["former"] = [former_symbols(s, ch) for s in idx["symbol"]]
    # Old symbols point at today's symbol, so a search for an old ticker lands on the live stock.
    idx["current"] = [current_symbol(s, ch) for s in idx["symbol"]]
    return idx


def search(idx: pd.DataFrame, q: str, limit: int = 12) -> list[dict]:
    q = q.strip().upper()
    if idx.empty:
        return []
    live = idx[idx["symbol"] == idx["current"]].copy()
    if not q:
        pick = live[live["in_nifty500"]] if live["in_nifty500"].any() else live
        pick = pick.sort_values("symbol").head(limit)
        return [_item(r, None) for _, r in pick.iterrows()]
    comp = live["company"].str.upper()
    scored = []
    for i, r in live.iterrows():
        sym, name = r["symbol"], comp[i]
        match = None
        if sym == q:
            score = 0
        elif sym.startswith(q):
            score = 1
        elif any(f == q or f.startswith(q) for f in r["former"]):
            score, match = 2, next(f for f in r["former"] if f == q or f.startswith(q))
        elif any(w.startswith(q) for w in name.split()):
            score = 3
        elif q in sym or q in name:
            score = 4
        elif any(q in f for f in r["former"]):
            score, match = 5, next(f for f in r["former"] if q in f)
        else:
            continue
        scored.append((score, 0 if r["in_nifty500"] else 1, sym, r, match))
    scored.sort(key=lambda t: t[:3])
    return [_item(r, m) for *_, r, m in scored[:limit]]


def _item(r, matched_former) -> dict:
    return {
        "symbol": r["symbol"], "company": r["company"], "in_nifty500": bool(r["in_nifty500"]),
        "first_date": None if pd.isna(r["first_date"]) else str(pd.Timestamp(r["first_date"]).date()),
        "last_date": None if pd.isna(r["last_date"]) else str(pd.Timestamp(r["last_date"]).date()),
        "former": list(r["former"]), "matched_former": matched_former,
    }


def history(st: Settings, symbol: str, idx: pd.DataFrame | None = None) -> dict | None:
    store = Store(st.data_dir)
    ch = _changes(store)
    sym = current_symbol(symbol, ch)
    names = [sym] + former_symbols(sym, ch)
    rows = store.read_partitioned(EOD, symbols=names)
    if rows.empty:
        return None
    rows = rows.sort_values("date").drop_duplicates("date", keep="last")
    v = store.read_partitioned(VALIDATED, symbols=names, columns=["date", "symbol", "status", "reasons", "adj_close",
                                                                 "yahoo_close", "split_factor"])
    if not v.empty:
        rows = rows.merge(v, on=["date", "symbol"], how="left")
    for c in ("status", "reasons", "adj_close", "yahoo_close", "split_factor"):
        if c not in rows:
            rows[c] = None
    rows["split_factor"] = rows["split_factor"].fillna(1.0).astype(float)
    counts = rows["status"].fillna("NOT_CHECKED").value_counts().to_dict()
    company = ""
    if idx is not None and not idx.empty:
        hit = idx[idx["symbol"] == sym]
        company = hit["company"].iloc[0] if len(hit) else ""
    bars = pd.DataFrame({
        "date": rows["date"].dt.strftime("%Y-%m-%d"),
        "symbol": rows["symbol"],
        "open": rows["open"], "high": rows["high"], "low": rows["low"], "close": rows["close"],
        "volume": rows["volume"], "deliv_pct": rows.get("deliv_pct"),
        "split_adj_close": rows["close"] / rows["split_factor"], "adj_close": rows["adj_close"],
        "yahoo_close": rows["yahoo_close"], "status": rows["status"], "reasons": rows["reasons"],
    })
    return {
        "symbol": sym, "company": company, "former": names[1:],
        "first_date": bars["date"].iloc[0], "last_date": bars["date"].iloc[-1], "days": int(len(bars)),
        "counts": {k: int(n) for k, n in counts.items()},
        "has_splits": bool((rows["split_factor"] != 1).any()),
        "bars": bars,
    }
