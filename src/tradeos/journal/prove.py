"""Prove a pattern card on past data before it counts.

A pattern card (journal/changes.py) says "these numbers changed this way over N sessions". It is
usually written from one or two hits, so on its own it is an anecdote. This module replays the
card over years of stored prices:

  1. For every stock, every `step` sessions, rebuild its numbers at that day and N sessions
     earlier from the bars up to that day only (no look-ahead), plus fundamentals whose as_of date
     had passed, and check the card's changes exactly as the evening matcher does.
  2. A match is counted once per run (the next `window` sessions of the same stock are skipped), and
     the stock the card was written from is left out, so the hit that inspired it cannot prove it.
  3. What happened next: return after 20 and 63 sessions against the benchmark, for matches and
     for every sampled day (the base rate). Outcomes after `end` are not used, so the held-back
     period never leaks in.

Proven when, at 63 sessions: at least MIN_MATCHES matches, average excess above the base rate with
a t-stat of 2 or more, and better than the base rate in both the earlier and the later half of the
period (so one lucky stretch does not carry it). Otherwise it stays a lead. The result is saved on
the card (`proven`, `proof`).
"""
from __future__ import annotations

import json
from datetime import datetime, timezone

import numpy as np
import pandas as pd

from ..config import Settings
from ..data.store import Store
from ..screener.engine import snapshots_at
from .changes import CARDS, PatternError, _holds, cards
from ..files import guarded

FORWARD = {"20d": 20, "63d": 63}
MIN_MATCHES = 30
MIN_T = 2.0


def _fund_at(fund: pd.DataFrame | None, day: pd.Timestamp) -> dict:
    """The newest dated fundamentals row for one stock (fund holds only that stock) known on `day`."""
    if fund is None or fund.empty:
        return {}
    f = fund[fund["fund_as_of"] <= day]
    if f.empty:
        return {}
    r = f.iloc[-1]
    return {k: (None if pd.isna(r[k]) else float(r[k])) for k in f.columns if k not in ("symbol", "fund_as_of")}


def _bench_ret(bench: pd.Series | None, d0, d1) -> float | None:
    if bench is None or bench.empty:
        return None
    a, b = bench[bench.index <= d0], bench[bench.index <= d1]
    if a.empty or b.empty:
        return None
    return float((b.iloc[-1] / a.iloc[-1] - 1) * 100)


def _source_symbol(card: dict) -> str | None:
    """Signal ids look like 2026-01-05-claude-TCS-1; the symbol is the part after the source."""
    sid = card.get("from_signal") or ""
    parts = sid.split("-")
    return parts[4] if len(parts) >= 6 else (card.get("from_symbol") or None)


def _tstat(matches: pd.DataFrame, base: pd.DataFrame, col: str, sessions: int) -> float | None:
    """How sure the edge is, counted honestly. Matches in the same month move together and a
    63-session result overlaps the next two months' results, so a plain t-test on every match
    would be far too sure. Instead: per calendar month, the matches' average excess minus that
    month's average day; a t-stat across months; then shrunk by sqrt(months each result spans)."""
    if matches.empty or base.empty:
        return None
    mm = matches.groupby(matches["date"].dt.to_period("M"))[col].mean()
    bm = base.groupby(base["date"].dt.to_period("M"))[col].mean()
    d = (mm - bm.reindex(mm.index)).dropna()
    if len(d) < 3 or d.std(ddof=1) == 0:
        return None
    t = d.mean() / (d.std(ddof=1) / np.sqrt(len(d)))
    return float(t / np.sqrt(max(1.0, sessions / 21)))


def replay_card(card: dict, prices: dict[str, pd.DataFrame], bench: pd.Series | None, start, end,
                fundamentals: pd.DataFrame | None = None, step: int = 5, progress=None) -> pd.DataFrame:
    """One row per sampled (stock, day): matched or not, forward returns and excess."""
    w = int(card["window_sessions"])
    skip = _source_symbol(card)
    start, end = pd.Timestamp(start), pd.Timestamp(end)
    by_sym = {} if fundamentals is None or fundamentals.empty else \
        {s: g.sort_values("fund_as_of") for s, g in fundamentals.groupby("symbol")}
    rows = []
    for k, (sym, p) in enumerate(sorted(prices.items())):
        if progress and k % 50 == 0:
            progress(f"checking {k}/{len(prices)} stocks")
        if sym == skip:
            continue
        p = p.sort_values("date").reset_index(drop=True)
        dates = pd.DatetimeIndex(pd.to_datetime(p["date"]))
        idx = [i for i in range(max(w, 29), len(p), step) if start <= dates[i] <= end]
        if not idx:
            continue
        need = sorted(set(idx) | {i - w for i in idx})
        snaps = dict(zip(need, snapshots_at(p, need)))
        close = p["close"].to_numpy(float)
        last_match = -10**9
        for i in idx:
            a, b = snaps.get(i - w), snaps.get(i)
            if a is None or b is None:
                continue
            d = dates[i]
            if sym in by_sym:
                a = {**a, **_fund_at(by_sym[sym], dates[i - w])}
                b = {**b, **_fund_at(by_sym[sym], d)}
            hit = all(_holds(c, a, b) for c in card["conditions"])
            if hit and i - last_match <= w:
                hit = None            # same run as the previous match: neither a match nor a base-rate day
            elif hit:
                last_match = i
            out = {"date": d, "symbol": sym, "match": hit}
            for h, n in FORWARD.items():
                if i + n < len(close) and dates[i + n] <= end:
                    r = (close[i + n] / close[i] - 1) * 100
                    bb = _bench_ret(bench, d, dates[i + n])
                    out[f"ret_{h}"] = r
                    out[f"excess_{h}"] = r - bb if bb is not None else r
            rows.append(out)
    return pd.DataFrame(rows)


def summarise(panel: pd.DataFrame, card: dict, used_fields: set[str]) -> dict:
    missing = sorted(f for f in {c["field"] for c in card["conditions"]} if f not in used_fields)
    base = {"card": card["id"], "matches": 0, "sampled": int(len(panel)), "proven": False,
            "untestable_fields": missing, "left_out": _source_symbol(card)}
    if missing:
        return {**base, "verdict": "untestable",
                "reason": "No past values for " + ", ".join(missing) + ": only price, volume and dated fundamentals "
                          "can be rebuilt for past days. The card stays a lead."}
    if panel.empty:
        return {**base, "verdict": "no data", "reason": "No stock had enough stored history in this period."}
    m = panel[panel["match"] == True]  # noqa: E712 - match is True/False/None
    allrows = panel[panel["match"].notna()]
    out = {**base, "matches": int(len(m)), "stocks_matched": int(m["symbol"].nunique()),
           "start": str(panel["date"].min().date()), "end": str(panel["date"].max().date()), "horizons": {}}
    for h in FORWARD:
        col = f"excess_{h}"
        if col not in panel:
            continue
        mx = m.assign(**{col: pd.to_numeric(m[col], errors="coerce")}).dropna(subset=[col])
        bx = allrows.assign(**{col: pd.to_numeric(allrows[col], errors="coerce")}).dropna(subset=[col])
        x, y = mx[col].to_numpy(), bx[col].to_numpy()
        out["horizons"][h] = {"n": int(len(x)), "avg_excess": None if not len(x) else float(x.mean()),
                              "beat_pct": None if not len(x) else float((x > 0).mean() * 100),
                              "base_avg_excess": None if not len(y) else float(y.mean()),
                              "base_beat_pct": None if not len(y) else float((y > 0).mean() * 100),
                              "t_stat": _tstat(mx, bx, col, FORWARD[h])}
    main = out["horizons"].get("63d") or {}
    # both halves of the period must beat the base rate
    halves = []
    if len(m):
        mid = panel["date"].min() + (panel["date"].max() - panel["date"].min()) / 2
        for part in (allrows[allrows["date"] <= mid], allrows[allrows["date"] > mid]):
            pm = pd.to_numeric(part.loc[part["match"] == True, "excess_63d"], errors="coerce").dropna() if "excess_63d" in part else pd.Series(dtype=float)  # noqa: E712
            pb = pd.to_numeric(part["excess_63d"], errors="coerce").dropna() if "excess_63d" in part else pd.Series(dtype=float)
            halves.append({"n": int(len(pm)), "avg_excess": None if pm.empty else float(pm.mean()),
                           "base_avg_excess": None if pb.empty else float(pb.mean())})
    out["halves"] = halves
    n, t = main.get("n", 0), main.get("t_stat")
    better = main.get("avg_excess") is not None and main.get("base_avg_excess") is not None and main["avg_excess"] > main["base_avg_excess"]
    both = len(halves) == 2 and all(hv["avg_excess"] is not None and hv["base_avg_excess"] is not None
                                    and hv["avg_excess"] > hv["base_avg_excess"] for hv in halves)
    if n < MIN_MATCHES:
        out.update(verdict="too few", reason=f"{n} matches with a 63-session result; {MIN_MATCHES} needed before it can count.")
    elif better and t is not None and t >= MIN_T and both:
        out.update(verdict="proven", proven=True,
                   reason=f"Beat the base rate by {main['avg_excess'] - main['base_avg_excess']:.1f} points over 63 sessions "
                          f"(t {t:.1f}) in both halves of the period.")
    elif better and both:
        out.update(verdict="weak", reason=f"Better than the base rate in both halves, but t {t if t is None else round(t, 1)} is under {MIN_T}: could be luck.")
    elif better:
        out.update(verdict="unstable", reason="Better than the base rate overall but not in both halves: one stretch carries it.")
    else:
        out.update(verdict="no edge", reason="Did no better than an average day for these stocks.")
    return out


def prove(st: Settings, card_id: str, start: str = "2016-01-01", end: str | None = None, demo: bool = False,
          use_holdout: bool = False, step: int = 5, progress=None) -> dict:
    """Test one card on history and save the result on the card."""
    from ..runs import history_inputs
    found = [c for c in cards(st) if c["id"] == card_id]
    if not found:
        raise PatternError(f"no pattern card with id {card_id!r}")
    card = found[0]
    end = end or str(pd.Timestamp.today().date())
    inp, s0, e0, used_holdout = history_inputs(st, start, end, "pit", demo, use_holdout)
    panel = replay_card(card, inp.prices, inp.bench, s0, e0, inp.fundamentals, step, progress)
    probe = next((p for p in inp.prices.values() if len(p) > 300), None)
    fields = set(snapshots_at(probe.sort_values("date").reset_index(drop=True), [len(probe) - 1])[0] or {}) if probe is not None else set()
    if inp.fundamentals is not None and not inp.fundamentals.empty:
        fields |= {c for c in inp.fundamentals.columns if c not in ("symbol", "fund_as_of")}
    res = summarise(panel, card, fields)
    res.update({"tested_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "step_sessions": step,
                "synthetic": demo, "used_holdout": used_holdout, "notes": inp.notes})
    if not demo:
        _save_proof(st, card_id, res)
    return res


@guarded('cards')
def _save_proof(st: Settings, card_id: str, res: dict) -> None:
    store = Store(st.data_dir)
    df = store.read_table(CARDS)
    if df is None:
        return
    def upd(raw: str) -> str:
        c = json.loads(raw)
        if c["id"] != card_id:
            return raw
        c["proven"] = bool(res.get("proven"))
        c["proof"] = {k: res.get(k) for k in ("verdict", "reason", "matches", "stocks_matched", "start", "end",
                                               "horizons", "halves", "tested_at", "used_holdout", "untestable_fields")}
        return json.dumps(c, default=float)
    df["card"] = df["card"].map(upd)
    store.write_table(CARDS, df)
