"""The numbers behind a deep research note, worked out in Python so Gemini only interprets them.

Tables (each {title, columns, rows, note}, every cell a number or text, never computed by the model):
  annual        revenue, operating profit and margin, net profit and margin, growth year on year,
                operating cash flow and its cover of profit, from Upstox yearly statements
  quarterly     the last 8 quarters: revenue, net profit, margin, growth on the same quarter a year before
  shareholding  promoters, foreign and domestic institutions over the last quarters
  valuation     the latest P/E, P/B, ROE, ROCE, EV/EBITDA snapshot
  peers         the stock against the other stocks of its industry that have Upstox data:
                its value, the industry median, its rank, and up to 6 peers
"""
from __future__ import annotations

import math

import pandas as pd

from ..config import Settings

PEER_FIELDS = {
    "roe": "ROE %", "roce": "ROCE %", "operating_margin_pct": "Operating margin %", "sales_growth_3y": "Sales growth 3y %",
    "profit_growth_3y": "Profit growth 3y %", "sales_growth_yoy_q": "Sales growth, last quarter YoY %", "pe": "P/E", "pb": "P/B",
    "cfo_to_profit": "Cash flow / profit",
}
LOWER_BETTER = {"pe", "pb"}


def _v(x, d: int = 1):
    try:
        f = float(x)
    except (TypeError, ValueError):
        return None
    return None if not math.isfinite(f) else round(f, d)


def _pct(a, b):
    """a over b - 1, in %; None when b is missing or not positive."""
    if a is None or b is None or b <= 0:
        return None
    return round((a / b - 1) * 100, 1)


def _facts(st: Settings, symbol: str) -> pd.DataFrame:
    from ..data.store import Store
    from ..rules.upstox_fundamentals import FACTS
    f = Store(st.data_dir).read_table(FACTS)
    if f is None or f.empty:
        return pd.DataFrame()
    f = f[f["symbol"] == symbol].copy()
    if "basis" in f and f["basis"].notna().any():
        # Prefer consolidated figures where a line item has both.
        f["basis"] = f["basis"].fillna("")
        f["_rank"] = f["basis"].str.lower().map(lambda b: 0 if "consol" in b else 1)
        f = f.sort_values("_rank").drop_duplicates(["endpoint", "item", "period"]).drop(columns="_rank")
    return f


def _series(f: pd.DataFrame, endpoint: str, *items: str) -> pd.Series:
    for it in items:
        s = f[(f["endpoint"] == endpoint) & (f["item"] == it)]
        if not s.empty:
            return s.set_index("period")["value"].astype(float).sort_index()
    return pd.Series(dtype=float)


def _label(p: pd.Timestamp, quarterly: bool) -> str:
    if quarterly:
        return p.strftime("%b %y")
    return f"FY{(p.year if p.month <= 3 else p.year + 1) % 100:02d}"


def _table(title: str, periods: list[pd.Timestamp], rows: list[tuple[str, list]], quarterly: bool, note: str = "") -> dict | None:
    rows = [(name, vals) for name, vals in rows if any(v is not None for v in vals)]
    if not rows:
        return None
    return {"title": title, "columns": ["", *[_label(p, quarterly) for p in periods]],
            "rows": [[name, *vals] for name, vals in rows], "note": note}


def annual(f: pd.DataFrame) -> dict | None:
    rev = _series(f, "income_yearly", "revenue", "total_revenue", "fs_revenue")
    op = _series(f, "income_yearly", "operating_profit")
    pat = _series(f, "income_yearly", "net_profit", "fs_profit_after_tax")
    cfo = _series(f, "cash_flow", "operating")
    periods = sorted(set(rev.index) | set(pat.index))[-6:]
    if not periods:
        return None
    g = lambda s, p: _v(s.get(p))  # noqa: E731
    prev = {p: periods[i - 1] if i else None for i, p in enumerate(periods)}
    rows = [
        ("Revenue", [g(rev, p) for p in periods]),
        ("Revenue growth YoY %", [_pct(g(rev, p), g(rev, prev[p])) if prev[p] else None for p in periods]),
        ("Operating profit", [g(op, p) for p in periods]),
        ("Operating margin %", [_v(op[p] / rev[p] * 100) if p in op and p in rev and rev[p] > 0 else None for p in periods]),
        ("Net profit", [g(pat, p) for p in periods]),
        ("Net profit growth YoY %", [_pct(g(pat, p), g(pat, prev[p])) if prev[p] else None for p in periods]),
        ("Net margin %", [_v(pat[p] / rev[p] * 100) if p in pat and p in rev and rev[p] > 0 else None for p in periods]),
        ("Operating cash flow", [g(cfo, p) for p in periods]),
        ("Cash flow / net profit", [_v(cfo[p] / pat[p], 2) if p in cfo and p in pat and pat[p] > 0 else None for p in periods]),
    ]
    return _table("Annual results (Upstox, ₹ crore as reported)", periods, rows, False,
                  "Growth and margins computed by Trade OS from the reported figures; consolidated where available.")


def quarterly(f: pd.DataFrame) -> dict | None:
    rev = _series(f, "income_quarterly", "revenue")
    pat = _series(f, "income_quarterly", "net_profit")
    periods = sorted(set(rev.index) | set(pat.index))[-8:]
    if not periods:
        return None

    def yoy(s, p):
        p0 = p - pd.DateOffset(years=1) + pd.offsets.MonthEnd(0)
        return _pct(_v(s.get(p)), _v(s.get(p0))) if p0 in s.index else None

    rows = [
        ("Revenue", [_v(rev.get(p)) for p in periods]),
        ("Revenue YoY %", [yoy(rev, p) for p in periods]),
        ("Net profit", [_v(pat.get(p)) for p in periods]),
        ("Net profit YoY %", [yoy(pat, p) for p in periods]),
        ("Net margin %", [_v(pat[p] / rev[p] * 100) if p in pat and p in rev and rev[p] > 0 else None for p in periods]),
    ]
    return _table("Quarterly results (Upstox)", periods, rows, True, "YoY = against the same quarter a year before.")


def shareholding(f: pd.DataFrame) -> dict | None:
    from ..rules.upstox_fundamentals import HOLDER_NAMES
    sh = f[f["endpoint"] == "share_holdings"]
    if sh.empty:
        return None
    periods = sorted(sh["period"].unique())[-6:]
    names = {"promoter": "Promoters %", "fii": "Foreign institutions %", "mf": "Mutual funds %", "dii": "Domestic institutions %",
             "other_dii": "Other domestic institutions %", "public": "Public %"}
    rows = []
    for key, label in names.items():
        vals = []
        for p in periods:
            cur = {HOLDER_NAMES.get(i, i): v for i, v in sh[sh["period"] == p][["item", "value"]].values}
            vals.append(_v(cur.get(key), 2))
        rows.append((label, vals))
    return _table("Shareholding pattern", [pd.Timestamp(p) for p in periods], rows, True)


def valuation(f: pd.DataFrame) -> dict | None:
    kr = f[f["endpoint"] == "key_ratios"]
    if kr.empty:
        return None
    last = kr["period"].max()
    vals = dict(kr[kr["period"] == last][["item", "value"]].values)
    labels = {"pe": "P/E", "pb": "P/B", "roe": "ROE %", "roce": "ROCE %", "roa": "ROA %", "ev_ebitda": "EV/EBITDA",
              "dividend_yield": "Dividend yield %"}
    rows = [[lab, _v(vals.get(k), 2)] for k, lab in labels.items() if _v(vals.get(k), 2) is not None]
    if not rows:
        return None
    return {"title": f"Valuation and returns (Upstox, {pd.Timestamp(last):%d %b %Y})", "columns": ["", "Value"], "rows": rows, "note": ""}


def peers(st: Settings, symbol: str) -> dict | None:
    """The stock against its industry: value, median, rank (1 = best), and the closest peers."""
    try:
        from ..rules.fundamentals import load_fundamentals
        from ..screener.engine import cached_screen
        scr = cached_screen(st)
        fd = load_fundamentals(st)
    except Exception:  # noqa: BLE001 - no data yet
        return None
    if scr.empty or fd.empty or "sector" not in scr:
        return None
    sectors = dict(zip(scr["symbol"], scr["sector"]))
    sector = sectors.get(symbol)
    if not sector:
        return None
    group = fd[fd["symbol"].map(sectors) == sector]
    if symbol not in set(group["symbol"]) or len(group) < 3:
        return None
    me = group[group["symbol"] == symbol].iloc[0]
    rows = []
    for k, label in PEER_FIELDS.items():
        if k not in group:
            continue
        col = pd.to_numeric(group[k], errors="coerce").dropna()
        mine = _v(me.get(k), 2)
        if mine is None or len(col) < 3:
            continue
        rank = int((col < mine).sum() + 1) if k in LOWER_BETTER else int((col > mine).sum() + 1)
        rows.append([label, mine, _v(col.median(), 2), f"{rank} of {len(col)}"])
    if not rows:
        return None
    # Up to 6 other stocks of the industry, those with the most fields filled first.
    others = group[group["symbol"] != symbol].copy()
    keys = [k for k in ("roe", "operating_margin_pct", "sales_growth_3y", "pe") if k in others]
    others["_n"] = others[keys].notna().sum(axis=1)
    others = others.sort_values("_n", ascending=False).head(6)
    peer_rows = [[r["symbol"], *[_v(r.get(k), 1) for k in keys]] for _, r in others.iterrows()]
    return {"title": f"Against its industry: {sector} ({len(group)} stocks with Upstox data)",
            "columns": ["", symbol, "Industry median", "Rank (1 = best)"], "rows": rows,
            "note": "Rank: higher is better, except P/E and P/B where lower is better.",
            "peers": {"columns": ["Peer", *[PEER_FIELDS[k] for k in keys]], "rows": peer_rows}}


def tables(st: Settings, symbol: str) -> dict[str, dict]:
    """Every table there is data for, by key."""
    out: dict[str, dict] = {}
    try:
        f = _facts(st, symbol)
    except Exception:  # noqa: BLE001
        f = pd.DataFrame()
    if not f.empty:
        for key, fn in (("annual", annual), ("quarterly", quarterly), ("shareholding", shareholding), ("valuation", valuation)):
            try:
                t = fn(f)
            except Exception:  # noqa: BLE001 - one odd table should not lose the rest
                t = None
            if t:
                out[key] = t
    p = peers(st, symbol)
    if p:
        out["peers"] = p
    return out


def as_text(t: dict) -> str:
    """A table as a pipe table, for the prompt and the research pack."""
    def cell(v):
        return "–" if v is None else (f"{v:,}" if isinstance(v, (int, float)) else str(v))
    lines = [f"**{t['title']}**", "| " + " | ".join(t["columns"]) + " |", "|" + "---|" * len(t["columns"])]
    lines += ["| " + " | ".join(cell(v) for v in r) + " |" for r in t["rows"]]
    if t.get("peers"):
        pr = t["peers"]
        lines += ["", "| " + " | ".join(pr["columns"]) + " |", "|" + "---|" * len(pr["columns"])]
        lines += ["| " + " | ".join(cell(v) for v in r) + " |" for r in pr["rows"]]
    if t.get("note"):
        lines.append(f"_{t['note']}_")
    return "\n".join(lines)
