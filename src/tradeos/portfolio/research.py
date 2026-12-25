"""Portfolio snapshots and daily research on each holding.

Everything here is measurement from stored NSE end-of-day data, not advice: returns, trend
versus moving averages, where the price sits in its 52-week and 5-year range, liquidity, data
quality, and plain flags. No AI/LLM is involved and nothing places an order.

Files (all under data/, git-ignored, private):
    data/raw/portfolio/<timestamp>-<name>     every uploaded file, untouched
    data/store/portfolio/<as_of>.parquet      one snapshot per statement date (re-upload replaces it)
    data/manual/portfolio_symbols.csv         optional isin,symbol overrides for holdings we can't match
"""
from __future__ import annotations

import json
import re
from datetime import datetime
from pathlib import Path

import numpy as np
import pandas as pd

from ..accounting import desk as accounts
from ..accounting.portfolio import since_statement
from ..config import Settings
from ..data import entered
from ..data.actions import recorded
from ..data.bars import adjusted_bars
from ..data.instruments import issuer
from ..data.pipeline import EOD, VALIDATED
from ..data.store import Store
from .statement import Statement
from ..files import read_parquet, write_bytes, write_csv, write_parquet, write_text

OVERRIDES_FILE = "portfolio_symbols.csv"
STOP_REFERENCE = 0.07      # same 7% as the swing stop rule, shown for reference only
CONCENTRATION = 0.20       # one holding above 20% of the portfolio gets a flag
STALE_DAYS = 7


def _dir(store: Store) -> Path:
    d = store.store / "portfolio"
    d.mkdir(parents=True, exist_ok=True)
    return d


# ---- symbol matching --------------------------------------------------------------------

def _words(s: str) -> str:
    s = re.sub(r"[^a-z0-9 ]", " ", str(s).lower())
    s = re.sub(r"\b(limited|ltd|the|india|inds?|industries|corp|corporation|co|company|of|and)\b", " ", s)
    return " ".join(s.split())


def match_symbols(holdings: pd.DataFrame, store: Store) -> pd.DataFrame:
    """Add symbol and match ('isin', 'override', 'name' or '') to each holding."""
    h = holdings.copy()
    lists = [t for t in (store.read_table("equity_list"), store.read_table("etf_list")) if t is not None]
    master = pd.concat(lists, ignore_index=True) if lists else pd.DataFrame(columns=["symbol", "company", "isin"])
    by_isin = dict(zip(master["isin"].astype(str).str.upper(), master["symbol"]))
    over_path = store.manual / OVERRIDES_FILE
    by_issuer: dict[str, set] = {}
    for i, s in by_isin.items():
        by_issuer.setdefault(issuer(i), set()).add(s)
    overrides = {}
    if over_path.exists():
        o = pd.read_csv(over_path, dtype=str).fillna("")
        o.columns = [c.strip().lower() for c in o.columns]
        overrides = {r["isin"].strip().upper(): r["symbol"].strip().upper() for _, r in o.iterrows() if r.get("symbol")}
    by_name = {_words(c): s for s, c in zip(master["symbol"], master["company"]) if _words(c)}
    symbols, how = [], []
    for _, r in h.iterrows():
        if r["isin"] in overrides:
            symbols.append(overrides[r["isin"]]); how.append("override")
        elif r["isin"] in by_isin:
            symbols.append(by_isin[r["isin"]]); how.append("isin")
        elif len(by_issuer.get(issuer(r["isin"]), ())) == 1:   # a split gave the share a new ISIN
            symbols.append(next(iter(by_issuer[issuer(r["isin"])]))); how.append("isin")
        elif _words(r["name"]) in by_name:
            symbols.append(by_name[_words(r["name"])]); how.append("name")
        else:
            symbols.append(None); how.append("")
    h["symbol"], h["match"] = symbols, how
    return h


# ---- snapshots ----------------------------------------------------------------------------

def save_statement(st: Settings, stmt: Statement, raw: bytes, filename: str) -> dict:
    store = Store(st.data_dir)
    raw_dir = store.raw / "portfolio"
    raw_dir.mkdir(parents=True, exist_ok=True)
    safe = re.sub(r"[^A-Za-z0-9._-]", "_", Path(filename).name)[-80:]
    write_bytes((raw_dir / f"{datetime.now():%Y%m%d-%H%M%S}-{safe}"), raw)
    h = match_symbols(stmt.holdings, store)
    h["as_of"] = pd.Timestamp(stmt.as_of)
    path = _dir(store) / f"{stmt.as_of:%Y-%m-%d}.parquet"
    replaced = path.exists()
    meta = {"as_of": str(stmt.as_of), "summary": stmt.summary, "warnings": stmt.warnings, "file": filename,
            "uploaded": datetime.now().isoformat(timespec="seconds")}
    write_text((_dir(store) / f"{stmt.as_of:%Y-%m-%d}.json"), json.dumps(meta, indent=2))
    write_parquet(path, h)  # last: a statement is listed once this file exists
    return {"as_of": str(stmt.as_of), "holdings": int(len(h)), "replaced": replaced,
            "unmatched": h.loc[h["symbol"].isna(), "name"].tolist(), "warnings": stmt.warnings}


def snapshots(store: Store) -> list[str]:
    return sorted(p.stem for p in _dir(store).glob("*.parquet"))


def load_snapshot(store: Store, as_of: str) -> tuple[pd.DataFrame, dict]:
    d = _dir(store)
    h = read_parquet(d / f"{as_of}.parquet")
    meta_path = d / f"{as_of}.json"
    meta = json.loads(meta_path.read_text()) if meta_path.exists() else {}
    # Re-match on read, so a later nse-masters download or an override fixes old snapshots too.
    h = match_symbols(h.drop(columns=["symbol", "match"], errors="ignore"), store)
    return h, meta


def changes(prev: pd.DataFrame | None, cur: pd.DataFrame) -> list[dict]:
    if prev is None:
        return []
    # by company and kind of share: a face value split gives a new ISIN, which is not a sale and a purchase
    a, b = (h.groupby(h["isin"].map(issuer))["qty"].sum() for h in (prev, cur))
    old, new = (dict(zip(h["isin"].map(issuer), h["isin"])) for h in (prev, cur))
    names = {**dict(zip(prev["isin"], prev["name"])), **dict(zip(cur["isin"], cur["name"]))}
    out = []
    for key in sorted(set(a.index) | set(b.index)):
        q0, q1 = float(a.get(key, 0)), float(b.get(key, 0))
        isin = new.get(key) or old[key]
        moved = key in old and key in new and old[key] != new[key]
        if q0 == q1 and not moved:
            continue
        kind = "new ISIN" if moved else "new" if q0 == 0 else "sold" if q1 == 0 else "added" if q1 > q0 else "reduced"
        out.append({"isin": isin, "name": names.get(isin, isin), "kind": kind, "qty_before": q0, "qty_after": q1})
    return out


# ---- research -------------------------------------------------------------------------------

def _ret(c: pd.Series, days: int) -> float | None:
    if len(c) <= days:
        return None
    return float((c.iloc[-1] / c.iloc[-1 - days] - 1) * 100)


def research_symbol(bars: pd.DataFrame, status: pd.DataFrame | None) -> dict:
    """Measurements for one stock from its stored daily bars (actual prices, split-adjusted here)."""
    if bars is None or bars.empty:
        return {"has_data": False}
    b = bars.sort_values("date").drop_duplicates("date", keep="last").copy()
    if status is not None and not status.empty:
        b = b.merge(status, on=["date", "symbol"], how="left")
        good = b[b["status"] != "INVALID"].copy()
    else:
        b["status"] = None
        good = b
    if good.empty:
        return {"has_data": False}
    f = good["split_factor"].fillna(1.0) if "split_factor" in good else 1.0
    c = (good["close"] / f).reset_index(drop=True)
    hi = (good["high"] / f).reset_index(drop=True)
    lo = (good["low"] / f).reset_index(drop=True)
    last = good.iloc[-1]
    year = slice(max(0, len(c) - 252), len(c))
    ma50 = c.rolling(50).mean().iloc[-1] if len(c) >= 50 else None
    ma200 = c.rolling(200).mean().iloc[-1] if len(c) >= 200 else None
    ma200_prev = c.rolling(200).mean().iloc[-21] if len(c) >= 221 else None
    yrs = (good["date"].iloc[-1] - good["date"].iloc[0]).days / 365.25
    cagr = float(((c.iloc[-1] / c.iloc[0]) ** (1 / yrs) - 1) * 100) if yrs >= 1 and c.iloc[0] > 0 else None
    peak = c.iloc[year].cummax()
    dd = float(((c.iloc[year] / peak) - 1).min() * 100)
    tv = (good["close"] * good["volume"]).tail(20).mean() / 1e7  # Rs crore a day
    counts = b["status"].fillna("NOT_CHECKED").value_counts().to_dict()
    day = float((c.iloc[-1] / c.iloc[-2] - 1) * 100) if len(c) > 1 else None
    return {
        "has_data": True,
        "last_date": str(pd.Timestamp(last["date"]).date()), "last_close": float(last["close"]),
        "last_status": last.get("status") if isinstance(last.get("status"), str) else None,
        "day_pct": day, "ret_1m": _ret(c, 21), "ret_3m": _ret(c, 63), "ret_1y": _ret(c, 252),
        "cagr_5y": cagr, "history_years": round(yrs, 1),
        "high_52w": float(hi.iloc[year].max()), "low_52w": float(lo.iloc[year].min()),
        "from_high_pct": float((c.iloc[-1] / hi.iloc[year].max() - 1) * 100),
        "above_50dma": None if ma50 is None else bool(c.iloc[-1] > ma50),
        "above_200dma": None if ma200 is None else bool(c.iloc[-1] > ma200),
        "ma200_rising": None if ma200_prev is None else bool(ma200 > ma200_prev),
        "max_drawdown_1y": dd, "traded_value_cr": float(tv) if pd.notna(tv) else None,
        "pct_in_5y_range": float((c.iloc[-1] - c.min()) / (c.max() - c.min()) * 100) if c.max() > c.min() else None,
        "verified_days": int(counts.get("VERIFIED", 0)), "days": int(len(b)),
    }


def trend_label(r: dict) -> str:
    if not r.get("has_data") or r.get("above_200dma") is None:
        return "Not enough history"
    if r["above_200dma"] and r.get("above_50dma") and r.get("ma200_rising"):
        return "Uptrend"
    if not r["above_200dma"] and not r.get("above_50dma") and r.get("ma200_rising") is False:
        return "Downtrend"
    return "Mixed"


def portfolio_report(st: Settings, as_of: str | None = None, use_events: bool | None = None) -> dict | None:
    use_events = accounts.use_events(st) if use_events is None else use_events
    store = Store(st.data_dir)
    snaps = snapshots(store)
    if not snaps:
        return None
    as_of = as_of or snaps[-1]
    h, meta = load_snapshot(store, as_of)
    i = snaps.index(as_of)
    prev = load_snapshot(store, snaps[i - 1])[0] if i > 0 else None

    yours = entered.load(st, "portfolio")
    syms = [s for s in h["symbol"].dropna().unique() if isinstance(s, str)]
    syms += sorted({e["new_symbol"] for e in yours if e.get("new_symbol")} - set(syms)) if syms else []
    bars = store.read_partitioned(EOD, symbols=syms) if syms else pd.DataFrame()
    val = store.read_partitioned(VALIDATED, symbols=syms, columns=["date", "symbol", "status", "split_factor"]) if syms else pd.DataFrame()
    sectors = {}
    from ..runs import CONSTITUENTS_FILE
    cpath = store.manual / CONSTITUENTS_FILE
    if cpath.exists():
        from ..data.universe import parse_constituents
        c = parse_constituents(cpath.read_text())
        sectors = dict(zip(c["symbol"], c["industry"]))
    latest_market = None if bars.empty else pd.Timestamp(bars["date"].max())
    adjusted, listed = (adjusted_bars(st, symbols=syms), recorded(st, syms)) if syms else (pd.DataFrame(), None)
    drops: dict[str, list[str]] = {}
    for d in entered.unexplained_drops(st, adjusted, listed, as_of) if syms else []:
        drops.setdefault(d["symbol"], []).append(f"Opened {-d['pct']:.0f}% lower on {d['date']} with nothing listed. If it was a rights issue, merger or "
                                                 "demerger, enter it; if it was a real fall, say so")

    def look(sym) -> dict:
        res = {"has_data": False}
        if isinstance(sym, str) and not bars.empty:
            bsym = bars[bars["symbol"] == sym]
            vsym = val[val["symbol"] == sym] if not val.empty else None
            if vsym is not None and not vsym.empty:
                bsym = bsym.merge(vsym[["date", "symbol", "split_factor"]], on=["date", "symbol"], how="left")
                vsym = vsym[["date", "symbol", "status"]]
            res = research_symbol(bsym, vsym)
        if res.get("has_data"):   # on one price scale, also on the evening of a split
            res["day_pct"] = _ret(adjusted.loc[adjusted["symbol"] == sym, "close"], 1)
        return res

    rows = []
    for _, r in h.iterrows():
        sym, qty = r["symbol"], float(r["qty"] or 0)
        cost = float(r["buy_value"] or 0) if r["cost_known"] else None
        now = {"lots": [{"symbol": sym, "qty": qty, "cost": cost, "dividends": 0.0}], "notes": [], "unsure": False}
        if use_events and isinstance(sym, str) and not bars.empty:
            now = since_statement(sym, qty, cost, r["close"], as_of, adjusted[adjusted["symbol"] == sym], listed, yours, latest_market)
        for k, lot in enumerate(now["lots"]):
            res = look(lot["symbol"])
            if now["unsure"]:     # the old quantity at a new price would be a false loss
                res = {**res, "last_close": r["close"] or None, "last_date": str(as_of), "day_pct": None}
            moved = lot["symbol"] != sym
            qty, cost = lot["qty"], lot["cost"]
            price = res.get("last_close") if res.get("has_data") else None if moved else (r["close"] or None)
            live_value = qty * price if price else 0.0
            row = {
                "name": f"{lot['symbol']}, from {r['name']}" if moved else r["name"], "isin": f"{r['isin']}-{k}" if k else r["isin"],
                "symbol": lot["symbol"], "match": r["match"], "sector": sectors.get(lot["symbol"]),
                "qty": qty, "avg_price": cost / qty if cost and qty else None, "cost": cost,
                "statement_qty": 0.0 if k else float(r["qty"] or 0), "dividends_since": lot["dividends"],
                "notes": now["notes"] + (["Not priced yet, so its value and loss are not real"] if moved and price is None else [])
                + drops.get(lot["symbol"], []),
                "statement_close": r["close"], "statement_value": 0.0 if k else r["value"],
                "price": price, "price_date": res.get("last_date") or str(as_of), "value": live_value,
                "pnl": None if cost is None or price is None else live_value - cost,
                "pnl_pct": None if not cost or price is None else (live_value / cost - 1) * 100,
                "day_change": None if res.get("day_pct") is None else live_value - live_value / (1 + res["day_pct"] / 100),
                "trend": trend_label(res), **{k_: v for k_, v in res.items() if k_ not in ("last_close", "last_date")},
            }
            rows.append(row)
    df = pd.DataFrame(rows)
    total = float(df["value"].sum())
    df["weight_pct"] = df["value"] / total * 100 if total else 0.0

    # Flags: plain facts worth a look. Not buy/sell advice.
    flags = []
    for _, r in df.iterrows():
        f = list(r["notes"])
        if not isinstance(r["symbol"], str):
            f.append("Not found on NSE (delisted, suspended or BSE-only?)")
        elif not r["has_data"]:
            f.append("No NSE price data stored; run tradeos eod")
        if r["qty"] > 0 and pd.isna(r["cost"]):
            f.append("Buy price unknown, so P&L is not real")
        if pd.notna(r.get("pnl_pct")) and r["pnl_pct"] <= -STOP_REFERENCE * 100:
            f.append(f"Down {abs(r['pnl_pct']):.0f}% from your buy price")
        if r["trend"] == "Downtrend":
            f.append("Below falling 200-day average")
        if r.get("weight_pct", 0) > CONCENTRATION * 100:
            f.append(f"{r['weight_pct']:.0f}% of the portfolio")
        tv = r.get("traded_value_cr")
        if tv is not None and not pd.isna(tv) and tv < 1:
            f.append(f"Thinly traded (Rs {tv:.2f} cr a day)")
        if r.get("has_data") and latest_market is not None and r.get("price_date"):
            if (latest_market - pd.Timestamp(r["price_date"])).days > STALE_DAYS:
                f.append(f"No trades since {r['price_date']}")
        if isinstance(r.get("last_status"), str) and r["last_status"] != "VERIFIED":
            f.append(f"Latest price is {str(r['last_status']).lower()}")
        flags.append(f)
    df["flags"] = flags

    costed = df[df["cost"].notna()]
    sector_mix = (df[df["value"] > 0].assign(sector=df["sector"].fillna("Not in Nifty 500 list"))
                  .groupby("sector")["value"].sum().sort_values(ascending=False))
    totals = {
        "statement_invested": meta.get("summary", {}).get("invested"),
        "statement_value": meta.get("summary", {}).get("closing_value"),
        "statement_pnl": meta.get("summary", {}).get("unrealised_pnl"),
        "value": total,
        "cost_known_value": float(costed["value"].sum()), "cost": float(costed["cost"].sum()),
        "pnl": float(costed["value"].sum() - costed["cost"].sum()),
        "pnl_pct": float((costed["value"].sum() / costed["cost"].sum() - 1) * 100) if costed["cost"].sum() else None,
        "unknown_cost_value": float(df.loc[df["cost"].isna(), "value"].sum()),
        "day_change": float(df["day_change"].fillna(0).sum()), "dividends_since": float(df["dividends_since"].sum()),
        "holdings": int((df["qty"] > 0).sum()), "flagged": int(sum(1 for f in flags if f)),
        "market_date": None if latest_market is None else str(latest_market.date()),
    }
    return {"as_of": as_of, "snapshots": snaps, "meta": meta, "totals": totals,
            "sectors": [{"sector": k, "value": float(v), "weight_pct": float(v / total * 100) if total else 0}
                        for k, v in sector_mix.items()],
            "changes": changes(prev, h), "previous": snaps[i - 1] if i > 0 else None,
            "holdings": df.replace({np.nan: None})}


def write_daily_report(st: Settings, rep: dict) -> Path:
    """Save today's research as CSV + Markdown under reports/portfolio/ (git-ignored)."""
    out = st.reports_dir / "portfolio"
    out.mkdir(parents=True, exist_ok=True)
    stamp = rep["totals"]["market_date"] or rep["as_of"]
    df = rep["holdings"].copy()
    df["flags"] = df["flags"].map("; ".join)
    write_csv(out / f"{stamp}.csv", df)
    t = rep["totals"]
    lines = [f"# Portfolio research, prices to {stamp}", "",
             f"Holdings statement: {rep['as_of']}. Measurements from NSE data, not advice.", "",
             f"- Value: Rs {t['value']:,.0f} (statement: Rs {t['statement_value'] or 0:,.0f})",
             f"- Unrealised P&L on holdings with a known buy price: Rs {t['pnl']:,.0f}"
             + (f" ({t['pnl_pct']:+.1f}%)" if t["pnl_pct"] is not None else ""),
             f"- Today: Rs {t['day_change']:+,.0f}", f"- Holdings with flags: {t['flagged']} of {t['holdings']}", "",
             "| Stock | Weight | P&L % | 1M | 1Y | Trend | Flags |", "|---|---|---|---|---|---|---|"]
    fmt = lambda v: "–" if v is None or pd.isna(v) else f"{v:+.1f}%"  # noqa: E731
    for _, r in rep["holdings"].sort_values("value", ascending=False).iterrows():
        lines.append(f"| {r['symbol'] or r['name']} | {r['weight_pct']:.1f}% | {fmt(r['pnl_pct'])} | {fmt(r.get('ret_1m'))} "
                     f"| {fmt(r.get('ret_1y'))} | {r['trend']} | {'; '.join(r['flags']) or '–'} |")
    write_text((out / f"{stamp}.md"), "\n".join(lines) + "\n")
    return out / f"{stamp}.md"
