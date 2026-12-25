"""Read a broker holdings statement (the Groww "Holdings statement for stocks" export).

Layout, found by labels rather than fixed rows so small layout changes don't break it:

    Holdings statement for stocks as on DD-MM-YYYY
    Summary
    Invested Value      <n>
    Closing Value       <n>
    Unrealised P&L      <n>
    Stock Name | ISIN | Quantity | Average buy price | Buy value | Closing price | Closing value | Unrealised P&L
    ...one row per holding...

Accepts .xlsx/.xls and .csv. Personal data: the file and everything derived from it stay
under data/ (git-ignored) and are never sent anywhere.
"""
from __future__ import annotations

import io
import re
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

import pandas as pd

from ..data.sessions import today_ist

COLUMNS = {
    "stock name": "name", "isin": "isin", "quantity": "qty", "average buy price": "avg_price",
    "buy value": "buy_value", "closing price": "close", "closing value": "value", "unrealised p&l": "pnl",
}
SUMMARY = {"invested value": "invested", "closing value": "closing_value", "unrealised p&l": "unrealised_pnl"}
ISIN_RE = re.compile(r"^IN[A-Z0-9]{10}$")


class StatementError(ValueError):
    """The file is not a holdings statement we can read (message is shown to the user)."""


@dataclass
class Statement:
    as_of: date | None
    holdings: pd.DataFrame
    summary: dict = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)


def _grid(data: bytes, filename: str) -> pd.DataFrame:
    name = filename.lower()
    try:
        if name.endswith((".xlsx", ".xlsm", ".xls")):
            return pd.read_excel(io.BytesIO(data), header=None, dtype=object, keep_default_na=False)
        if name.endswith(".csv") or name.endswith(".txt"):
            import csv
            text = data.decode("utf-8-sig", errors="replace")
            rows = list(csv.reader(io.StringIO(text)))
            width = max((len(r) for r in rows), default=0)
            return pd.DataFrame([r + [None] * (width - len(r)) for r in rows], dtype=object)
    except Exception as exc:  # noqa: BLE001
        raise StatementError(f"Could not open {filename}: {exc}") from exc
    raise StatementError("Upload the statement as .xlsx or .csv (a photo or PDF can't be read reliably).")


def _norm(v) -> str:
    return re.sub(r"\s+", " ", str(v)).strip().lower() if v is not None and not (isinstance(v, float) and pd.isna(v)) else ""


def _num(v) -> float | None:
    if v is None or (isinstance(v, float) and pd.isna(v)):
        return None
    s = str(v).replace(",", "").replace("₹", "").strip()
    if s in ("", "-", "NA", "N/A"):
        return None
    if s.startswith("(") and s.endswith(")"):
        s = "-" + s[1:-1]
    try:
        return float(s)
    except ValueError:
        return None


def parse_statement(data: bytes, filename: str) -> Statement:
    g = _grid(data, filename)
    cells = g.map(_norm)
    warnings: list[str] = []

    as_of = None
    for v in g.astype(str).values.ravel():
        m = re.search(r"as on\s+(\d{1,2})[-/.](\d{1,2})[-/.](\d{4})", v, re.I)
        if m:
            as_of = date(int(m.group(3)), int(m.group(2)), int(m.group(1)))
            break
    if as_of is None:
        warnings.append("No 'as on' date found; using today's date.")

    header_row = next((i for i in range(len(cells)) if {"stock name", "isin"} <= set(cells.iloc[i])), None)
    if header_row is None:
        raise StatementError("Could not find the holdings table (a row with 'Stock Name' and 'ISIN').")
    hdr = list(cells.iloc[header_row])
    colmap = {COLUMNS[h]: j for j, h in enumerate(hdr) if h in COLUMNS}
    missing = {"name", "isin", "qty"} - set(colmap)
    if missing:
        raise StatementError(f"The holdings table is missing columns: {', '.join(sorted(missing))}.")

    summary = {}
    for i in range(header_row):
        label = cells.iloc[i, 0]
        if label in SUMMARY:
            vals = [_num(x) for x in g.iloc[i, 1:]]
            summary[SUMMARY[label]] = next((x for x in vals if x is not None), None)

    rows = []
    for i in range(header_row + 1, len(g)):
        isin = _norm(g.iloc[i, colmap["isin"]]).upper()
        name = str(g.iloc[i, colmap["name"]]).strip() if g.iloc[i, colmap["name"]] is not None else ""
        if name.lower() in ("nan", "none"):
            name = ""
        if not isin and not name:
            continue
        if not ISIN_RE.match(isin):
            if isin or name:
                warnings.append(f"Skipped row {i + 1}: '{name}' has no valid ISIN ({isin or 'blank'}).")
            continue
        r = {"name": name, "isin": isin}
        for k in ("qty", "avg_price", "buy_value", "close", "value", "pnl"):
            r[k] = _num(g.iloc[i, colmap[k]]) if k in colmap else None
        rows.append(r)
    if not rows:
        raise StatementError("The holdings table has no rows with an ISIN.")
    h = pd.DataFrame(rows)
    h["qty"] = h["qty"].fillna(0)
    # A zero average price means the broker doesn't know the cost (transfers, old bonus shares).
    h["cost_known"] = h["avg_price"].fillna(0) > 0
    dup = h["isin"].duplicated(keep=False)
    if dup.any():
        warnings.append(f"Combined {int(dup.sum())} rows that share an ISIN.")
        h = (h.groupby("isin", as_index=False)
              .agg(name=("name", "first"), qty=("qty", "sum"), buy_value=("buy_value", "sum"), close=("close", "last"),
                   value=("value", "sum"), pnl=("pnl", "sum"), cost_known=("cost_known", "all")))
        h["avg_price"] = (h["buy_value"] / h["qty"]).where(h["qty"] > 0)
    return Statement(as_of=as_of or today_ist(), holdings=h, summary=summary, warnings=warnings)
