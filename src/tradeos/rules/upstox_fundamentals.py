"""Upstox fundamentals -> dated facts -> point-in-time rows for the rulebook.

Three steps, all local and private (data/, never committed):

1. fetch    data/raw/upstox/SYMBOL/DATE/<endpoint>.json, one folder per stock per fetch day
2. facts    store/upstox_facts.parquet: one row per stock, endpoint, line item and period, with the
            day we first saw it and its public date (see below)
3. rows     store/fundamentals_upstox.parquet: per stock, one row each time something new became
            public, holding every rulebook field known on that day. rules/fundamentals.py merges it
            with your own data/manual/fundamentals.csv.

Public date (point in time). A result is only used from the day it was public:
    the earlier of the day we first fetched it, and the period end plus the SEBI LODR deadline:
    quarterly results 45 days (Reg 33), annual (March) results 60 days, shareholding 21 days
    (Reg 31). Ratios and the profile are snapshots: public on the day we fetched them.
A period first seen in a later fetch with a different number (a restatement) keeps the latest
number; the restatement is rare and noted, not modelled.

What Upstox gives and what it does not (so these rule fields stay empty unless your CSV has them):
debt/equity, promoter pledge and the 5-year average P/E are not in the API.
"""
from __future__ import annotations

import json
import logging
import re
from datetime import date, timedelta
from pathlib import Path

import numpy as np
import pandas as pd

from ..config import Settings
from ..data import instruments
from ..data.sessions import today_ist
from ..data.store import Store
from ..files import guarded

log = logging.getLogger(__name__)

FACTS, ROWS, LOG = "upstox_facts", "fundamentals_upstox", "upstox_fetch_log"
FACT_COLS = ["symbol", "isin", "endpoint", "basis", "item", "period", "value", "first_seen", "last_seen", "public_date"]

# Rule fields this module fills (labels are shown in the rules editor and `tradeos rules --fields`).
UPSTOX_FIELDS = {
    "roe": "Return on equity, %",
    "sales_growth_3y": "Sales growth, % a year over 3 years",
    "profit_growth_3y": "Net profit growth, % a year over 3 years",
    "promoter_holding_pct": "Promoter holding, %",
    "pe": "Price / earnings",
    "peg": "PEG ratio",
    "pb": "Price / book",
    "roce": "Return on capital employed, %",
    "roa": "Return on assets, %",
    "ev_ebitda": "EV / EBITDA",
    "sales_growth_1y": "Sales growth over the last financial year, %",
    "profit_growth_1y": "Net profit growth over the last financial year, %",
    "operating_margin_pct": "Operating profit / revenue in the last financial year, %",
    "cfo_to_profit": "Operating cash flow / net profit, last financial year",
    "sales_growth_yoy_q": "Latest quarter's revenue vs the same quarter a year before, %",
    "profit_growth_yoy_q": "Latest quarter's net profit vs the same quarter a year before, %",
    "sales_growth_qoq": "Latest quarter's revenue vs the quarter before, %",
    "fii_holding_pct": "Foreign institutions' holding, %",
    "mf_holding_pct": "Mutual funds' holding, %",
    "dii_holding_pct": "Domestic institutions' holding (mutual funds and others), %",
    "promoter_change_qoq": "Promoter holding change over the last quarter, % points",
    "fii_change_qoq": "Foreign institutions' holding change over the last quarter, % points",
}
RATIO_NAMES = {"p/e": "pe", "pe": "pe", "p/b": "pb", "pb": "pb", "roe": "roe", "roce": "roce", "roa": "roa",
               "ev/ebitda": "ev_ebitda"}
HOLDER_NAMES = {"promoters": "promoter", "promoter": "promoter", "fii": "fii", "fiis": "fii",
                "mutual_funds": "mf", "other_dii": "other_dii", "diis": "dii", "dii": "dii"}
RATIO_MAX_AGE_DAYS = 45   # price-based ratios older than this are treated as unknown
QUARTERLY = {"income_quarterly", "share_holdings"}
SNAPSHOT = {"key_ratios", "profile"}

_MONTHS = {m: i for i, m in enumerate(["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1)}


# ---- parsing --------------------------------------------------------------------------------

def num(v) -> float | None:
    """1234.5, "1,234.5", "12.5%", "+3.1%", "-" -> float or None."""
    if v is None or isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return None if (isinstance(v, float) and np.isnan(v)) else float(v)
    s = str(v).strip().replace(",", "").replace("%", "").replace("₹", "").strip()
    try:
        return float(s)
    except ValueError:
        return None


def period_end(label: str) -> pd.Timestamp | None:
    """'Mar 2026', 'Mar-26', 'March 2026', '2026-03-31' -> the month's last day."""
    s = str(label).strip()
    m = re.match(r"^([A-Za-z]{3})[A-Za-z]*[\s\-']*(\d{2}|\d{4})$", s)
    if m and m.group(1).lower() in _MONTHS:
        y = int(m.group(2))
        y = y + 2000 if y < 100 else y
        return pd.Timestamp(year=y, month=_MONTHS[m.group(1).lower()], day=1) + pd.offsets.MonthEnd(0)
    try:
        return pd.Timestamp(s).normalize()
    except (ValueError, TypeError):
        return None


def slug(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", str(s).strip().lower()).strip("_")


def _series(node, prefix: str = ""):
    """Yield (item, period label, value) from any shape Upstox uses for periodic numbers:
    [{category|particular|name, history: [{period, value}]}], or [{period, field1, field2}]."""
    if isinstance(node, dict):
        label = node.get("category") or node.get("particular") or node.get("name")
        hist = node.get("history")
        if label is not None and isinstance(hist, list):
            for h in hist:
                if isinstance(h, dict) and "period" in h:
                    yield prefix + slug(label), h["period"], num(h.get("value"))
            return
        for k, v in node.items():
            if k == "full_statement":
                yield from _series(v, "fs_")
            elif isinstance(v, (list, dict)):
                yield from _series(v, prefix)
    elif isinstance(node, list):
        if node and all(isinstance(x, dict) and "period" in x for x in node):
            for x in node:
                for k, v in x.items():
                    if k not in ("period", "change") and num(v) is not None:
                        yield prefix + slug(k), x["period"], num(v)
            return
        for x in node:
            yield from _series(x, prefix)


def parse_record(rec: dict) -> list[dict]:
    """One saved endpoint file -> fact rows (without public_date)."""
    body = rec.get("body")
    if rec.get("status") != 200 or not isinstance(body, dict):
        return []
    data = body.get("data")
    ep, day = rec["endpoint"], pd.Timestamp(rec["fetched_at"][:10])
    base = {"symbol": rec["symbol"], "isin": rec.get("isin", ""), "endpoint": ep, "basis": rec.get("basis") or ""}
    out = []
    if ep == "key_ratios":
        for r in data if isinstance(data, list) else []:
            key = RATIO_NAMES.get(str(r.get("name", "")).strip().lower(), slug(r.get("name", "")))
            for item, v in ((key, r.get("company_value")), (f"sector_{key}", r.get("sector_value"))):
                if num(v) is not None:
                    out.append({**base, "item": item, "period": day, "value": num(v)})
        return out
    if ep == "profile":
        if isinstance(data, dict):
            cap = data.get("sector_market_cap_inr")
            v = num(cap.get("value")) if isinstance(cap, dict) else None
            if v is not None:
                out.append({**base, "item": "sector_market_cap_cr", "period": day, "value": v})
        return out
    if ep == "corporate_actions":
        return []  # kept as events, see corporate_actions()
    for item, label, v in _series(data):
        p = period_end(label)
        if p is not None and v is not None:
            out.append({**base, "item": item, "period": p, "value": v})
    return out


def public_date(endpoint: str, period: pd.Timestamp, first_seen: pd.Timestamp) -> pd.Timestamp:
    if endpoint in SNAPSHOT:
        return first_seen
    if endpoint == "share_holdings":
        lag = 21
    elif endpoint == "income_quarterly" and period.month != 3:
        lag = 45
    else:
        lag = 60
    return min(period + timedelta(days=lag), first_seen)


def facts_from_files(files: list[Path]) -> pd.DataFrame:
    rows = []
    for f in files:
        try:
            rec = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError) as e:
            log.warning("skipped %s: %s", f, e)
            continue
        day = pd.Timestamp(rec.get("fetched_at", "")[:10] or f.parent.name)
        for r in parse_record(rec):
            rows.append({**r, "first_seen": day, "last_seen": day})
    if not rows:
        return pd.DataFrame(columns=FACT_COLS)
    return pd.DataFrame(rows)


def merge_facts(old: pd.DataFrame | None, new: pd.DataFrame) -> pd.DataFrame:
    """Union of facts. Same stock/endpoint/item/period: latest number, earliest first_seen."""
    df = new if old is None or old.empty else pd.concat([old[new.columns.intersection(old.columns)], new])
    if df.empty:
        return pd.DataFrame(columns=FACT_COLS)
    keys = ["symbol", "endpoint", "item", "period"]
    df = df.sort_values("last_seen")
    first = df.groupby(keys)["first_seen"].min()
    df = df.drop_duplicates(keys, keep="last").set_index(keys)
    df["first_seen"] = first
    df = df.reset_index()
    df["public_date"] = [public_date(e, p, f) for e, p, f in zip(df["endpoint"], df["period"], df["first_seen"])]
    return df[FACT_COLS].sort_values(["symbol", "endpoint", "item", "period"]).reset_index(drop=True)


def corporate_actions(files: list[Path]) -> pd.DataFrame:
    """Dividends, bonuses, splits and rights from saved corporate-actions files (read by data/actions.py)."""
    rows = []
    for f in files:
        rec = json.loads(f.read_text(encoding="utf-8"))
        data = (rec.get("body") or {}).get("data") if isinstance(rec.get("body"), dict) else None
        for a in data if isinstance(data, list) else []:
            details = {str(d.get("name")): d.get("value") for d in a.get("event_details") or [] if isinstance(d, dict)}
            rows.append({"symbol": rec["symbol"], "action": a.get("name"), "date": a.get("expiry_date"),
                         "amount": num(a.get("amount")), "ratio": a.get("ratio"), "details": json.dumps(details)})
    df = pd.DataFrame(rows, columns=["symbol", "action", "date", "amount", "ratio", "details"])
    return df.drop_duplicates().reset_index(drop=True)


# ---- point-in-time rows ---------------------------------------------------------------------

def _pick(f: pd.DataFrame, endpoint: str, *items: str) -> pd.Series:
    """Period -> value for the first of `items` present in this endpoint (latest periods last)."""
    for it in items:
        s = f[(f["endpoint"] == endpoint) & (f["item"] == it)]
        if not s.empty:
            return s.set_index("period")["value"].sort_index()
    return pd.Series(dtype=float)


def _growth(s: pd.Series, years: int, cagr: bool) -> float | None:
    if s.empty:
        return None
    p1 = s.index[-1]
    p0 = p1 - pd.DateOffset(years=years) + pd.offsets.MonthEnd(0)
    if p0 not in s.index:
        return None
    a, b = s[p0], s.iloc[-1]
    if cagr:
        return float(((b / a) ** (1 / years) - 1) * 100) if a > 0 and b > 0 else None
    return float((b / a - 1) * 100) if a > 0 else None


def _qoq(s: pd.Series, months: int) -> float | None:
    if len(s) < 2:
        return None
    p1 = s.index[-1]
    p0 = p1 - pd.DateOffset(months=months) + pd.offsets.MonthEnd(0)
    if p0 not in s.index or s[p0] <= 0:
        return None
    return float((s.iloc[-1] / s[p0] - 1) * 100)


def _r(v: float | None, d: int = 2) -> float:
    return np.nan if v is None or not np.isfinite(v) else round(float(v), d)


def fields_known(f: pd.DataFrame, day: pd.Timestamp) -> dict[str, float]:
    """Every rule field for one stock from the facts public on `day`."""
    f = f[f["public_date"] <= day]
    out: dict[str, float | None] = {}
    rev = _pick(f, "income_yearly", "revenue", "total_revenue", "fs_revenue")
    pat = _pick(f, "income_yearly", "net_profit", "fs_profit_after_tax")
    op = _pick(f, "income_yearly", "operating_profit")
    out["sales_growth_3y"], out["sales_growth_1y"] = _growth(rev, 3, True), _growth(rev, 1, False)
    out["profit_growth_3y"], out["profit_growth_1y"] = _growth(pat, 3, True), _growth(pat, 1, False)
    if not rev.empty and not op.empty and op.index[-1] == rev.index[-1] and rev.iloc[-1] > 0:
        out["operating_margin_pct"] = op.iloc[-1] / rev.iloc[-1] * 100
    cfo = _pick(f, "cash_flow", "operating")
    if not cfo.empty and not pat.empty and cfo.index[-1] == pat.index[-1] and pat.iloc[-1] > 0:
        out["cfo_to_profit"] = cfo.iloc[-1] / pat.iloc[-1]
    qrev, qpat = _pick(f, "income_quarterly", "revenue"), _pick(f, "income_quarterly", "net_profit")
    out["sales_growth_yoy_q"], out["profit_growth_yoy_q"] = _qoq(qrev, 12), _qoq(qpat, 12)
    out["sales_growth_qoq"] = _qoq(qrev, 3)
    sh = f[f["endpoint"] == "share_holdings"]
    if not sh.empty:
        last = sh["period"].max()
        prev = last - pd.DateOffset(months=3) + pd.offsets.MonthEnd(0)
        cur = {HOLDER_NAMES.get(i, i): v for i, v in sh[sh["period"] == last][["item", "value"]].values}
        old = {HOLDER_NAMES.get(i, i): v for i, v in sh[sh["period"] == prev][["item", "value"]].values}
        out["promoter_holding_pct"] = cur.get("promoter")
        out["fii_holding_pct"] = cur.get("fii")
        out["mf_holding_pct"] = cur.get("mf")
        if "dii" in cur:
            out["dii_holding_pct"] = cur["dii"]
        elif "mf" in cur or "other_dii" in cur:
            out["dii_holding_pct"] = (cur.get("mf") or 0) + (cur.get("other_dii") or 0)
        for k in ("promoter", "fii"):
            if k in cur and k in old:
                out[f"{k}_change_qoq"] = cur[k] - old[k]
    kr = f[(f["endpoint"] == "key_ratios") & (f["period"] >= day - timedelta(days=RATIO_MAX_AGE_DAYS))]
    if not kr.empty:
        kr = kr[kr["period"] == kr["period"].max()]
        vals = dict(kr[["item", "value"]].values)
        for k in ("pe", "pb", "roe", "roce", "roa", "ev_ebitda"):
            out[k] = vals.get(k)
    pe, g = out.get("pe"), out.get("profit_growth_3y")
    if pe and g and pe > 0 and g > 0:
        out["peg"] = pe / g
    return {k: _r(out.get(k)) for k in UPSTOX_FIELDS}


def pit_rows(facts: pd.DataFrame, symbols: list[str] | None = None, today: date | None = None) -> pd.DataFrame:
    """One row per stock and public date (and on the day ratios expire, if that has passed), each
    with every field."""
    now = pd.Timestamp(today or today_ist())
    cols = ["symbol", "fund_as_of", *UPSTOX_FIELDS]
    if facts.empty:
        return pd.DataFrame(columns=cols)
    rows = []
    for sym, f in facts.groupby("symbol"):
        if symbols and sym not in symbols:
            continue
        days = set(f["public_date"])
        days |= {d + timedelta(days=RATIO_MAX_AGE_DAYS + 1) for d in f.loc[f["endpoint"] == "key_ratios", "period"]
                 if d + timedelta(days=RATIO_MAX_AGE_DAYS + 1) <= now}
        for d in sorted(days):
            rows.append({"symbol": sym, "fund_as_of": pd.Timestamp(d), **fields_known(f, pd.Timestamp(d))})
    df = pd.DataFrame(rows, columns=cols)
    # Drop rows identical to the one before (an expiry day with nothing to expire, for example).
    vals = df[list(UPSTOX_FIELDS)].fillna(-9.99e99)
    same = (vals == vals.groupby(df["symbol"]).shift()).all(axis=1)
    return df[~same].reset_index(drop=True)


def load_rows(store: Store) -> pd.DataFrame:
    df = store.read_table(ROWS)
    if df is None:
        return pd.DataFrame(columns=["symbol", "fund_as_of", *UPSTOX_FIELDS])
    df["fund_as_of"] = pd.to_datetime(df["fund_as_of"])
    return df


# ---- sync -----------------------------------------------------------------------------------

def isin_map(st: Settings) -> dict[str, str]:
    """Symbol -> ISIN from the NSE equity and ETF lists, the Nifty 500 file and your portfolio statements."""
    store = Store(st.data_dir)
    m: dict[str, str] = {}
    for t in ("etf_list", "equity_list"):
        eq = store.read_table(t)
        if eq is not None and "isin" in eq:
            m.update({s: i for s, i in zip(eq["symbol"], eq["isin"]) if isinstance(i, str) and i.startswith("IN")})
    try:
        from ..runs import load_universe
        cur = load_universe(store, "current").current
        m.update({s: i for s, i in zip(cur["symbol"], cur["isin"]) if isinstance(i, str) and i.startswith("IN")})
    except Exception:  # noqa: BLE001 - no Nifty 500 file yet
        pass
    for s, i in _portfolio(st):
        m.setdefault(s, i)
    m.update(instruments.listed_now(st))     # fetched daily: a face value split gives a share a new ISIN
    for old, new in instruments.renames(st).items():
        if new in m:
            m[old] = m[new]                  # what you hold or follow under the old name keeps its prices
    return m


def _portfolio(st: Settings) -> list[tuple[str, str]]:
    from ..portfolio.research import load_snapshot, snapshots
    store = Store(st.data_dir)
    snaps = snapshots(store)
    if not snaps:
        return []
    h, _ = load_snapshot(store, snaps[-1])
    return [(s, i) for s, i in zip(h["symbol"], h["isin"]) if isinstance(s, str) and isinstance(i, str)]


def default_targets(st: Settings) -> list[str]:
    """Watchlist (active), portfolio, paper desk and journal first, then the Nifty 500."""
    store = Store(st.data_dir)
    out: list[str] = []
    wl = store.read_table("watchlist")
    if wl is not None and not wl.empty:
        out += wl.loc[wl["status"] == "active", "symbol"].tolist()
    out += [s for s, _ in _portfolio(st)]
    from ..journal.store import signals
    from ..paper.desk import load
    led = load(st, create=False) or {"positions": [], "orders": []}
    out += [p["symbol"] for p in led["positions"] if p["status"] == "open"] + [o["symbol"] for o in led["orders"] if o["status"] == "pending"]
    out += [s["symbol"] for s in signals(st)]
    try:
        from ..runs import load_universe
        out += load_universe(store, "current").current["symbol"].tolist()
    except Exception:  # noqa: BLE001
        pass
    return list(dict.fromkeys(out))


def fetch_log(store: Store) -> pd.DataFrame:
    df = store.read_table(LOG)
    return df if df is not None else pd.DataFrame(columns=["symbol", "isin", "fetched_on", "ok", "errors"])


def plan(st: Settings, symbols: list[str] | None, limit: int | None, max_age_days: int,
         today: date | None = None) -> tuple[list[tuple[str, str]], list[str]]:
    """(symbol, isin) pairs to fetch now, stalest first, and symbols with no ISIN."""
    store = Store(st.data_dir)
    today = today or today_ist()
    imap = isin_map(st)
    want = [s.strip().upper() for s in symbols] if symbols else default_targets(st)
    missing = [s for s in want if s not in imap]
    want = [s for s in want if s in imap]
    lg = fetch_log(store)
    last = lg.groupby("symbol")["fetched_on"].max().to_dict() if not lg.empty else {}
    if not symbols:  # explicit symbols are always fetched
        cutoff = (today - timedelta(days=max_age_days)).isoformat()
        want = [s for s in want if str(last.get(s, "")) <= cutoff or s not in last]
        order = {s: k for k, s in enumerate(want)}
        want.sort(key=lambda s: (str(last.get(s, "")), order[s]))  # never fetched first, then oldest
    if limit:
        want = want[:limit]
    return [(s, imap[s]) for s in want], missing


def sync(st: Settings, symbols: list[str] | None = None, limit: int | None = None,
         max_age_days: int | None = None, client=None, progress=print, today: date | None = None) -> dict:
    """Fetch the planned stocks, update facts and point-in-time rows. Stops on a token problem."""
    from ..data import upstox
    cfg = {"basis": "consolidated", "seconds_between_requests": 1.0, "max_age_days": 7, **st.section("upstox")}
    store = Store(st.data_dir)
    todo, missing = plan(st, symbols, limit, int(max_age_days if max_age_days is not None else cfg["max_age_days"]), today)
    if client is None:
        from ..data.ratelimit import MinInterval
        client = upstox.UpstoxClient(upstox.token() or "", limiter=MinInterval(float(cfg["seconds_between_requests"])))
    raw = store.raw / "upstox"
    snaps, errors = [], {}
    for k, (sym, isin) in enumerate(todo, 1):
        try:
            snap = upstox.fetch_snapshot(client, sym, isin, raw, basis=cfg["basis"], today=today)
        except upstox.UpstoxAuthError:
            raise
        except upstox.UpstoxError as e:
            errors[sym] = str(e)
            continue
        snaps.append(snap)
        if snap.errors:
            errors[sym] = "; ".join(f"{n}: {m}" for n, m in snap.errors.items())
        if progress and (k % 25 == 0 or k == len(todo)):
            progress(f"upstox: {k}/{len(todo)} stocks fetched")
    if snaps:
        store.append_table(LOG, pd.DataFrame([{"symbol": s.symbol, "isin": s.isin, "fetched_on": s.fetched_on,
                                               "ok": ",".join(s.ok), "errors": json.dumps(s.errors)} for s in snaps]),
                           keys=["symbol", "fetched_on"])
        update_facts(st, [f for s in snaps for f in s.folder.glob("*.json")], today)
    return {"fetched": [s.symbol for s in snaps], "errors": errors, "no_isin": missing}


@guarded('fundamentals')
def update_facts(st: Settings, files: list[Path] | None = None, today: date | None = None) -> pd.DataFrame:
    """Merge saved files into the facts table and rebuild rows for the stocks they cover.
    files=None re-reads every saved file (tradeos upstox-fund --rebuild)."""
    store = Store(st.data_dir)
    root = store.raw / "upstox"
    rebuild = files is None
    if rebuild:
        files = sorted(root.glob("*/*/*.json"))
    new = facts_from_files([f for f in files if f.name != "corporate_actions.json"])
    facts = merge_facts(None if rebuild else store.read_table(FACTS), new)
    store.write_table(FACTS, facts)
    ca = corporate_actions([f for f in files if f.name == "corporate_actions.json"])
    if not ca.empty:
        # what Upstox says now replaces what it said before for the same stock and days, so a changed
        # amount is not kept next to the old one; older events it no longer lists stay
        old = store.read_table("upstox_corp_actions")
        if old is not None:
            first = pd.to_datetime(ca["date"], errors="coerce", dayfirst=True).groupby(ca["symbol"]).min()
            old = old[~(pd.to_datetime(old["date"], errors="coerce", dayfirst=True) >= old["symbol"].map(first))]
            ca = pd.concat([old, ca], ignore_index=True)
        store.write_table("upstox_corp_actions", ca)
    touched = sorted(set(new["symbol"])) if not new.empty else []
    rows = pit_rows(facts, touched, today)
    old = load_rows(store)
    if not rebuild:
        rows = pd.concat([old[~old["symbol"].isin(touched)], rows]) if not old.empty else rows
    store.write_table(ROWS, rows.sort_values(["symbol", "fund_as_of"]).reset_index(drop=True))
    return rows


def describe(st: Settings, symbol: str) -> dict:
    """What is stored for one stock: latest fields, their history, and the periods per endpoint."""
    store = Store(st.data_dir)
    symbol = symbol.strip().upper()
    facts = store.read_table(FACTS)
    f = facts[facts["symbol"] == symbol] if facts is not None else pd.DataFrame(columns=FACT_COLS)
    rows = load_rows(store)
    rows = rows[rows["symbol"] == symbol]
    cover = []
    for ep, g in f.groupby("endpoint"):
        cover.append({"endpoint": ep, "periods": int(g["period"].nunique()),
                      "first": g["period"].min().strftime("%b %Y"), "last": g["period"].max().strftime("%b %Y"),
                      "items": sorted(g["item"].unique().tolist())})
    return {"symbol": symbol, "coverage": cover, "rows": rows}
