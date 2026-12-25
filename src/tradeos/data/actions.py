"""Splits, bonuses and dividends as recorded by NSE's file (imported by hand) and Upstox, in one list.

  kind   shares    value = shares held after for each share before (2 for a 1:1 bonus or a 1:2 split)
         dividend  value = rupees a share, on the shares as they were on the ex-date
         other     rights, mergers and the like: nothing here says what they did to a holding
  problem  why a row is not used: the two sources differ, or the ratio cannot be read. Such a row is
           shown, never applied.

The same event from both sources counts once, also when their dates are a few days apart. What you
entered yourself (entered.py) wins over both.
"""
from __future__ import annotations

import logging
import re

import pandas as pd

from ..config import Settings
from . import entered
from .instruments import renames
from .store import Store

log = logging.getLogger(__name__)

COLUMNS = ["symbol", "ex_date", "kind", "value", "source", "problem"]
SAME_EVENT_DAYS = 7
VALUE_TOLERANCE = 0.01
CLEAR_RATIO = 1.25      # below this a day's own move can pass for the split, so the open cannot prove it
OPEN_TOLERANCE = 0.08   # how far the open may be from the last close divided by the ratio


def _upstox_value(action: str, ratio, amount) -> tuple[str, float | None, str]:
    a = str(action or "").lower()
    if "dividend" in a:
        ok = amount is not None and pd.notna(amount) and amount > 0
        return "dividend", float(amount) if ok else None, "" if ok else "no amount given"
    if "bonus" not in a and "split" not in a:
        return "other", None, "enter by hand what it did to your shares"
    m = re.fullmatch(r"\s*(\d+(?:\.\d+)?)\s*:\s*(\d+(?:\.\d+)?)\s*", str(ratio or ""))
    if not m or not float(m[1]) or not float(m[2]):
        return "shares", None, f"the ratio {ratio!r} cannot be read"
    x, y = float(m[1]), float(m[2])
    # a bonus is new:held. Upstox does not say if a split is 10:2 (face value) or 1:5 (shares); both are five for one
    return "shares", (x + y) / y if "bonus" in a else max(x, y) / min(x, y), ""


def _one_source(rows: list[dict], source: str) -> pd.DataFrame:
    """One row per stock, day and kind: a final and a special dividend are added, a split and a bonus multiplied."""
    df = pd.DataFrame(rows, columns=["symbol", "ex_date", "kind", "value", "problem"])
    if df.empty:
        return pd.DataFrame(columns=COLUMNS)
    out = []
    for (sym, ex, kind), g in df.groupby(["symbol", "ex_date", "kind"]):
        bad = next((p for p in g["problem"] if p), "")
        out.append({"symbol": sym, "ex_date": ex, "kind": kind, "source": source, "problem": bad,
                    "value": None if bad else float(g["value"].prod() if kind == "shares" else g["value"].sum())})
    return pd.DataFrame(out, columns=COLUMNS)


def recorded(st: Settings, symbols: list[str] | None = None) -> pd.DataFrame:
    store = Store(st.data_dir)
    nse, ups = store.read_table("corporate_actions"), store.read_table("upstox_corp_actions")
    rows_n, rows_u = [], []
    if nse is not None:
        for r in nse.itertuples():
            rows_n.append({"symbol": r.symbol, "ex_date": pd.Timestamp(r.ex_date).normalize(), "value": float(r.value), "problem": "",
                           "kind": "shares" if r.kind in ("split", "bonus") else r.kind})
    if ups is not None:
        for r in ups.itertuples():
            ex = pd.to_datetime(r.date, errors="coerce", dayfirst=True)
            if pd.isna(ex):
                log.warning("%s: %s has no readable date (%r)", r.symbol, r.action, r.date)
                continue
            kind, value, problem = _upstox_value(r.action, r.ratio, r.amount)
            rows_u.append({"symbol": r.symbol, "ex_date": ex.normalize(), "kind": kind, "value": value, "problem": problem})
    if symbols is not None:
        # an event listed under a stock's new name also belongs to what you hold under the old one
        new = renames(st)
        olds: dict[str, list[str]] = {}
        for s in symbols:
            olds.setdefault(new.get(s, s), []).append(s)
        for s in symbols:
            if s in new:
                olds.setdefault(s, []).append(s)

        def mine(rows: list[dict]) -> list[dict]:
            out = [{**r, "symbol": s} for r in rows for s in olds.get(r["symbol"], ())]
            return [r for i, r in enumerate(out) if r["symbol"] not in new or r not in out[:i]]
        rows_n, rows_u = mine(rows_n), mine(rows_u)
    a, b = _one_source(rows_n, "NSE"), _one_source(rows_u, "Upstox")
    out, used = [], set()
    by = {k: g for k, g in b.groupby(["symbol", "kind"])}
    for r in a.to_dict("records"):
        near = by.get((r["symbol"], r["kind"]))
        if near is not None:
            near = near[~near.index.isin(used) & ((near["ex_date"] - r["ex_date"]).abs() <= pd.Timedelta(days=SAME_EVENT_DAYS))]
        if near is not None and len(near):
            i = (near["ex_date"] - r["ex_date"]).abs().idxmin()
            u = near.loc[i]
            used.add(i)
            if not u["problem"]:     # an unreadable Upstox row does not cast doubt on NSE's own
                r["source"] = "NSE and Upstox"
                if abs(u["value"] / r["value"] - 1) > VALUE_TOLERANCE:
                    r["problem"] = f"NSE says {r['value']:g}, Upstox says {u['value']:g}"
        out.append(r)
    out += b[~b.index.isin(used)].to_dict("records")
    yours = [{"symbol": s, "ex_date": pd.Timestamp(e["ex_date"]), "kind": e["kind"], "value": e.get("ratio") or e.get("amount"),
              "source": "you", "problem": ""} for e in entered.load(st) if e["kind"] in ("shares", "dividend")
             for s in ([e["symbol"]] if symbols is None else [x for x in symbols if x == e["symbol"]])]
    out = [r for r in out if not any((r["symbol"], r["kind"]) == (y["symbol"], y["kind"])
                                     and abs((r["ex_date"] - y["ex_date"]).days) <= SAME_EVENT_DAYS for y in yours)] + yours
    return pd.DataFrame(out, columns=COLUMNS).sort_values(["symbol", "ex_date", "kind"]).reset_index(drop=True)


def usable(st: Settings, kind: str, symbols: list[str] | None = None) -> pd.DataFrame:
    a = recorded(st, symbols)
    return a[(a["kind"] == kind) & (a["problem"] == "")].reset_index(drop=True)


def shares_ratio(actions: pd.DataFrame, symbol: str, after, upto) -> tuple[float, str | None]:
    """Shares after for each share before, from every split and bonus with after < ex-date <= upto, and the last ex-date."""
    a = actions[(actions["symbol"] == symbol) & (actions["kind"] == "shares") & (actions["problem"] == "")
                & (actions["ex_date"] > pd.Timestamp(after)) & (actions["ex_date"] <= pd.Timestamp(upto))]
    return (float(a["value"].prod()), str(a["ex_date"].max().date())) if len(a) else (1.0, None)


def rescale_unadjusted(bars: pd.DataFrame, actions: pd.DataFrame) -> pd.DataFrame:
    """On the evening of an ex-date the stored history is still on the old scale; Upstox restates it a
    day later. Until then, put the earlier days on the new scale. Only for a recorded split or bonus
    of at least 5 for 4 that the open on the ex-date confirms, so it can never be done twice."""
    a = actions[(actions["kind"] == "shares") & (actions["problem"] == "") & ((actions["value"] >= CLEAR_RATIO) | (actions["value"] <= 1 / CLEAR_RATIO))]
    if bars.empty or a.empty:
        return bars
    a = a[a["symbol"].isin(set(bars["symbol"].unique())) & (a["ex_date"] > bars["date"].min()) & (a["ex_date"] <= bars["date"].max())]
    copied = False
    for r in a.sort_values("ex_date").itertuples():
        mine = bars.index[bars["symbol"] == r.symbol]
        b = bars.loc[mine]
        before, on = b[b["date"] < r.ex_date], b[b["date"] >= r.ex_date]
        if before.empty or on.empty:
            continue
        move = on.sort_values("date")["open"].iloc[0] / before.sort_values("date")["close"].iloc[-1]
        if not abs(move * r.value - 1) <= OPEN_TOLERANCE:
            continue
        if not copied:
            bars, copied = bars.copy(), True
        cols = [c for c in ("open", "high", "low", "close") if c in bars]
        bars[cols + ["volume"]] = bars[cols + ["volume"]].astype(float)
        bars.loc[before.index, cols] = bars.loc[before.index, cols] / r.value
        bars.loc[before.index, "volume"] = bars.loc[before.index, "volume"] * r.value
    return bars


def dividends_on_adjusted(st: Settings) -> pd.DataFrame:
    """Dividends per share as today's adjusted prices count shares. A dividend of Rs 20 before a later
    1:10 split is Rs 2 on each adjusted share; uncorrected, a backtest would credit ten times too much."""
    a = recorded(st)
    a = a[a["problem"] == ""]
    if a.empty:
        return pd.DataFrame(columns=["symbol", "ex_date", "kind", "value"])
    shares = {s: g for s, g in a[a["kind"] == "shares"].groupby("symbol")}
    d = a[a["kind"] == "dividend"].copy()
    today = pd.Timestamp.today().normalize()
    # for NSE's files the validation also finds splits that no list has; the prices were divided by those too
    val = Store(st.data_dir).read_partitioned("eod_validated", symbols=sorted(set(d["symbol"])), columns=["date", "symbol", "split_factor"])
    val = val[val["split_factor"].fillna(1.0) != 1.0].sort_values("date") if not val.empty else val
    found = {s: g for s, g in val.groupby("symbol")} if not val.empty else {}

    def later(r) -> float:
        v = found.get(r["symbol"])
        v = None if v is None else v[v["date"] < r["ex_date"]]
        if v is not None and len(v):
            return float(v["split_factor"].iloc[-1])
        g = shares.get(r["symbol"])
        return 1.0 if g is None else float(g.loc[(g["ex_date"] >= r["ex_date"]) & (g["ex_date"] <= today), "value"].prod())
    if not d.empty:
        d["value"] = d["value"] / d.apply(later, axis=1)
    return d[["symbol", "ex_date", "kind", "value"]].reset_index(drop=True)
