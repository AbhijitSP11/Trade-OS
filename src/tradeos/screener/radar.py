"""Evening setup radar: stocks where a setup is forming, with a trigger, a stop and a target.

Runs on the day's closing data (after `tradeos daily`). A setup is a price level to watch,
not an order: nothing here trades. The stop is the setup's own invalidation level, but never
further than the configured stop (exits.stop_pct) below the trigger; the target is the
configured target (exits.target_pct) above the trigger. Each day's list is saved, and earlier
lists are followed up on later bars so you can see how the setups played out.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from ..config import Settings
from ..data.bars import rebase_factor
from ..data.store import Store
from ..files import atomic_write

MIN_TRADED_CR = 10.0     # same liquidity floor as the screener presets
EXPIRE_SESSIONS = 5      # a setup that does not trigger within this many sessions expires
FOLLOW_SESSIONS = 20     # follow up setups saved in this many recent sessions


@dataclass(frozen=True)
class Setup:
    id: str
    label: str
    description: str
    trigger_rule: str


SETUPS = [
    Setup("breakout_watch", "Breakout watch",
          "Within 3% below its 55-day closing high, in an uptrend (above rising 200-day and the 50-day), with a 10-day range under 12%.",
          "Trades above the 55-day closing high"),
    Setup("tight_base", "Tight base near high",
          "10-day range under 6%, within 8% of the 52-week high, above the 50 and 200-day averages.",
          "Trades above the 10-day high"),
    Setup("pullback", "Pullback to the 50-day",
          "Uptrend (above a rising 200-day), dipped to between the 20-day and just under the 50-day average, RSI 35 to 50.",
          "Trades above today's high"),
    Setup("rsi_turn", "Oversold turn in uptrend",
          "Above the 200-day, RSI(14) was under 35 yesterday and turned up today.",
          "Trades above today's high"),
]
SETUP_BY_ID = {s.id: s for s in SETUPS}


def _ok(r: dict, *keys) -> bool:
    return all(r.get(k) is not None and not (isinstance(r.get(k), float) and np.isnan(r.get(k))) for k in keys)


def _detect(r: dict) -> list[tuple[str, float, float]]:
    """(setup id, trigger, structural stop) for every setup this stock shows."""
    out = []
    c = r["close"]
    if _ok(r, "prior_high_55", "above_sma50", "above_sma200", "sma200_rising", "range_10_pct"):
        hi = r["prior_high_55"]
        if r["above_sma50"] and r["above_sma200"] and r["sma200_rising"] and 0.97 * hi <= c <= hi and r["range_10_pct"] <= 12:
            out.append(("breakout_watch", hi, r["low_10"]))
    if _ok(r, "range_10_pct", "from_52w_high_pct", "above_sma50", "above_sma200"):
        if r["range_10_pct"] <= 6 and r["from_52w_high_pct"] >= -8 and r["above_sma50"] and r["above_sma200"] and c < r["high_10"]:
            out.append(("tight_base", r["high_10"], r["low_10"]))
    if _ok(r, "sma20", "sma50", "rsi14", "above_sma200", "sma200_rising"):
        if r["above_sma200"] and r["sma200_rising"] and r["sma50"] * 0.98 <= c <= r["sma20"] and 35 <= r["rsi14"] <= 50:
            out.append(("pullback", r["day_high"], min(r["low_5"], r["sma50"] * 0.98)))
    if _ok(r, "rsi14", "rsi14_prev", "above_sma200"):
        if r["above_sma200"] and r["rsi14_prev"] < 35 and r["rsi14"] > r["rsi14_prev"]:
            out.append(("rsi_turn", r["day_high"], r["low_5"]))
    return out


def find_setups(screen: pd.DataFrame, stop_pct: float, target_pct: float, nifty500_only: bool = True) -> pd.DataFrame:
    if screen.empty:
        return pd.DataFrame()
    df = screen
    if nifty500_only and df["in_nifty500"].any():
        df = df[df["in_nifty500"]]
    df = df[pd.to_numeric(df["traded_value_cr"], errors="coerce") >= MIN_TRADED_CR]
    rows = []
    for r in df.to_dict("records"):
        if not _ok(r, "close", "day_high", "low_5", "low_10", "high_10"):
            continue
        for sid, trigger, structural in _detect(r):
            stop = max(structural, trigger * (1 - stop_pct))
            if not trigger > stop > 0:
                continue
            target = trigger * (1 + target_pct)
            risk = trigger - stop
            rows.append({
                "date": r["date"], "symbol": r["symbol"], "company": r.get("company") or "", "sector": r.get("sector"),
                "setup": sid, "setup_label": SETUP_BY_ID[sid].label, "close": r["close"],
                "trigger": round(trigger, 2), "stop": round(stop, 2), "target": round(target, 2),
                "to_trigger_pct": (trigger / r["close"] - 1) * 100, "risk_pct": risk / trigger * 100,
                "reward_risk": (target - trigger) / risk, "rsi14": r.get("rsi14"), "trend": r.get("trend"),
                "traded_value_cr": r.get("traded_value_cr"), "in_portfolio": bool(r.get("in_portfolio")),
            })
    out = pd.DataFrame(rows)
    if out.empty:
        return out
    return out.sort_values(["to_trigger_pct", "reward_risk"], ascending=[True, False]).reset_index(drop=True)


# ---- saving and follow-up ----------------------------------------------------------------

def _dir(store: Store):
    d = store.store / "radar"
    d.mkdir(parents=True, exist_ok=True)
    return d


def save(store: Store, setups: pd.DataFrame) -> None:
    if setups.empty:
        return
    atomic_write(_dir(store) / f"{setups['date'].iloc[0]}.parquet", lambda tmp: setups.to_parquet(tmp, index=False))


def saved_dates(store: Store) -> list[str]:
    return sorted(p.stem for p in _dir(store).glob("*.parquet"))


def follow_up(setup: dict, after: pd.DataFrame) -> dict:
    """What happened after the setup date. after: the stock's bars after that day, date-sorted.

    Triggered on the first session whose high reaches the trigger (entry at the trigger, or the
    open if it gapped above). Then the stop or the target, whichever is touched first; if both
    fall in one session the stop is assumed (the cautious reading).
    """
    trig, stop, target = setup["trigger"], setup["stop"], setup["target"]
    entry_i = None
    for i, b in enumerate(after.itertuples()):
        if entry_i is None:
            if b.high >= trig:
                entry_i, entry = i, max(b.open, trig)
            elif i + 1 >= EXPIRE_SESSIONS:
                return {"status": "Expired", "sessions": i + 1, "result_pct": None}
            else:
                continue
        if b.low <= stop:
            return {"status": "Stopped", "sessions": i + 1, "result_pct": (min(stop, b.open) / entry - 1) * 100}
        if b.high >= target:
            return {"status": "Target hit", "sessions": i + 1, "result_pct": (max(target, b.open) / entry - 1) * 100}
    if entry_i is None:
        return {"status": "Waiting", "sessions": len(after), "result_pct": None}
    last = after["close"].iloc[-1]
    return {"status": "Triggered", "sessions": len(after), "result_pct": (last / entry - 1) * 100}


def history(store: Store, bars: pd.DataFrame, latest: str) -> pd.DataFrame:
    """Follow up the setups saved before `latest`, over the most recent saved days."""
    days = [d for d in saved_dates(store) if d < latest][-FOLLOW_SESSIONS:]
    if not days or bars.empty:
        return pd.DataFrame()
    frames = [pd.read_parquet(_dir(store) / f"{d}.parquet") for d in days]
    past = pd.concat(frames, ignore_index=True).sort_values("date")
    # A setup that shows up again on later evenings with the same trigger is one setup, not several.
    past = past.assign(_t=past["trigger"].round(2)).drop_duplicates(["symbol", "setup", "_t"]).drop(columns="_t")
    by_sym = {s: g for s, g in bars[bars["symbol"].isin(set(past["symbol"]))].groupby("symbol")}
    rows = []
    for s in past.to_dict("records"):
        g = by_sym.get(s["symbol"])
        after = pd.DataFrame() if g is None else g[g["date"] > pd.Timestamp(s["date"])]
        f = rebase_factor(g, s["date"], s.get("close"))
        if f != 1:                              # split or bonus since: move the levels with the prices
            s = {**s, **{k: round(s[k] * f, 2) for k in ("trigger", "stop", "target")}}
        res = follow_up(s, after) if not after.empty else {"status": "Waiting", "sessions": 0, "result_pct": None}
        rows.append({**{k: s[k] for k in ("date", "symbol", "company", "setup", "setup_label", "trigger", "stop", "target")}, **res})
    return pd.DataFrame(rows).sort_values(["date", "symbol"], ascending=[False, True]).reset_index(drop=True)


def summarize_history(hist: pd.DataFrame) -> list[dict]:
    """Per setup type: how many triggered, hit target, stopped, and the average closed result."""
    if hist.empty:
        return []
    out = []
    for sid, g in hist.groupby("setup"):
        closed = g[g["status"].isin(["Target hit", "Stopped"])]
        out.append({"setup": sid, "label": SETUP_BY_ID[sid].label if sid in SETUP_BY_ID else sid, "total": int(len(g)),
                    "triggered": int(g["status"].isin(["Triggered", "Target hit", "Stopped"]).sum()),
                    "target_hit": int((g["status"] == "Target hit").sum()), "stopped": int((g["status"] == "Stopped").sum()),
                    "expired": int((g["status"] == "Expired").sum()),
                    "avg_closed_pct": None if closed.empty else float(closed["result_pct"].mean())})
    return out


def run_radar(st: Settings, save_today: bool = True) -> dict:
    """Today's setups (from the cached screen) plus the follow-up of earlier days."""
    from .engine import cached_screen, load_bars
    screen = cached_screen(st)
    if screen.empty:
        return {"date": None, "setups": pd.DataFrame(), "history": pd.DataFrame()}
    ex = st.section("exits")
    setups = find_setups(screen, float(ex.get("stop_pct", 0.07)), float(ex.get("target_pct", 0.20)))
    store = Store(st.data_dir)
    date = str(screen["date"].iloc[0])
    if save_today:
        save(store, setups)
    hist = history(store, load_bars(st), date) if any(d < date for d in saved_dates(store)) else pd.DataFrame()
    return {"date": date, "setups": setups, "history": hist}


def write_report(st: Settings, res: dict) -> str:
    """reports/radar/<date>.md and .csv; returns the markdown path."""
    out = st.reports_dir / "radar"
    out.mkdir(parents=True, exist_ok=True)
    s = res["setups"]
    path = out / f"{res['date']}.md"
    lines = [f"# Setup radar, close of {res['date']}", "",
             "Levels to watch, not orders. Trigger: a trade at or above the trigger price.", ""]
    if s.empty:
        lines.append("No setups today.")
    else:
        s.to_csv(out / f"{res['date']}.csv", index=False)
        for sid in s["setup"].unique():
            g = s[s["setup"] == sid]
            lines += [f"## {SETUP_BY_ID[sid].label} ({len(g)})", "", SETUP_BY_ID[sid].description, "",
                      "| Stock | Close | Trigger | Stop | Target | To trigger | Risk | R:R |", "|---|---:|---:|---:|---:|---:|---:|---:|"]
            for r in g.itertuples():
                lines.append(f"| {r.symbol} | {r.close:.2f} | {r.trigger:.2f} | {r.stop:.2f} | {r.target:.2f} | "
                             f"{r.to_trigger_pct:+.1f}% | {r.risk_pct:.1f}% | {r.reward_risk:.1f} |")
            lines.append("")
    path.write_text("\n".join(lines) + "\n")
    return str(path)
