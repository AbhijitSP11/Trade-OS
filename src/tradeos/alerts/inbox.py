"""Alerts and the inbox.

Alerts you set live in data/manual/alerts.json (one list). Kinds:
  price_above  SYMBOL closed at or above LEVEL (fires on the day it crosses up)
  price_below  SYMBOL closed at or below LEVEL (fires on the day it crosses down)
  move         SYMBOL moved PCT % or more in a day, either way
  volume       SYMBOL traded RATIO times its 20-day average volume or more
  screen_enter a stock joined screen SCREEN (built-in preset or your saved screen)
  screen_exit  a stock left screen SCREEN

Automatic alerts (switch off in [alerts] of settings.toml):
  paper        paper desk fills, exits and time-exit warnings
  watchlist    a watched stock's verdict changed (e.g. Watch -> Buy candidate)
  radar        a radar setup triggered, hit its target or was stopped
  journal      a journal call reached its target or stop, or finished outside its range
  ripple       a sector made an unusual move and a BACKTESTED ripple pattern says another sector
               tends to follow (links/ripple.py; untested patterns never alert)
  news         a watchlist or portfolio stock got a negative headline, or far more headlines than usual
               today (news/store.py news_alerts; also added by the 15-minute market-hours news poll)
  health       part of Trade OS is broken: stale prices, a failed nightly part, no backup (health.py)

Price, move and volume alerts are checked for every session since the last check, so a crossing on a
day the PC was off still reaches you. When a stock's stored history was re-adjusted (split, bonus) after
you set a price alert, the alert asks you to look at its level instead of comparing two scales.

Everything lands in data/store/alerts/inbox.json, once (each item has a stable id), and is
evaluated on end-of-day data after `tradeos daily`. An alert source that fails becomes an item itself. Optional Telegram message for new items when
TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID are in .env and [alerts] telegram = true.
"""
from __future__ import annotations

import json
import os
import re
import uuid
from datetime import datetime
from pathlib import Path

import pandas as pd

from .. import jobs
from ..config import Settings
from ..data.bars import adjusted_bars, rebase_factor
from ..data.instruments import renames
from ..data.sessions import now_ist, today_ist
from ..data.store import Store
from ..files import guarded, write_text

KINDS = {
    "price_above": "Price closes above", "price_below": "Price closes below", "move": "Big daily move",
    "volume": "Volume spike", "screen_enter": "Stock joins a screen", "screen_exit": "Stock leaves a screen",
}
AUTO = ("paper", "watchlist", "radar", "journal", "ripple", "news", "health")
_SYM = re.compile(r"^[A-Z0-9&._-]{1,30}$")
KEEP_ITEMS = 2000
SCALE_TOLERANCE = 0.03   # a smaller change in a stored close is a correction, not a split


class AlertError(ValueError):
    pass


def _dir(st: Settings) -> Path:
    d = Store(st.data_dir).store / "alerts"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _rules_path(st: Settings) -> Path:
    return Store(st.data_dir).manual / "alerts.json"


def _read(path: Path, default):
    return json.loads(path.read_text()) if path.exists() else default


def _write(path: Path, obj) -> None:
    write_text(path, json.dumps(obj, indent=1, default=str))


def settings(st: Settings) -> dict:
    a = st.section("alerts")
    return {"telegram": bool(a.get("telegram", False)), **{k: bool(a.get(k, True)) for k in AUTO}}


# ---- rules ---------------------------------------------------------------------------------

def rules(st: Settings) -> list[dict]:
    return _read(_rules_path(st), [])


@guarded('alerts')
def add_rule(st: Settings, raw: dict) -> dict:
    kind = raw.get("kind")
    if kind not in KINDS:
        raise AlertError(f"kind must be one of {', '.join(KINDS)}")
    r = {"id": uuid.uuid4().hex[:8], "kind": kind, "note": str(raw.get("note", ""))[:300], "active": True,
         "created": datetime.now().isoformat(timespec="seconds")}
    if kind.startswith("screen_"):
        from ..screener.custom import find
        sid = str(raw.get("screen", ""))
        if find(st, sid) is None:
            raise AlertError(f"unknown screen {sid!r} (tradeos screen --list)")
        r["screen"] = sid
    else:
        sym = str(raw.get("symbol", "")).strip().upper()
        if not _SYM.match(sym):
            raise AlertError("symbol is required, e.g. TCS")
        r["symbol"] = sym
        key = {"price_above": "level", "price_below": "level", "move": "pct", "volume": "ratio"}[kind]
        try:
            v = float(raw.get(key))
        except (TypeError, ValueError):
            raise AlertError(f"{key} must be a number") from None
        if v <= 0:
            raise AlertError(f"{key} must be above zero")
        r[key] = v
        if key == "level":   # the newest close says which price scale the level is on, should there be a split later
            ref = adjusted_bars(st, symbols=[sym], start=pd.Timestamp.now() - pd.Timedelta(days=45))
            if not ref.empty:
                r["ref_date"], r["ref_close"] = str(ref["date"].iloc[-1].date()), float(ref["close"].iloc[-1])
    all_ = rules(st)
    all_.append(r)
    _write(_rules_path(st), all_)
    return r


@guarded('alerts')
def drop_rule(st: Settings, rule_id: str) -> bool:
    all_ = rules(st)
    keep = [r for r in all_ if r["id"] != rule_id]
    _write(_rules_path(st), keep)
    return len(keep) < len(all_)


@guarded('alerts')
def toggle_rule(st: Settings, rule_id: str, active: bool) -> bool:
    all_ = rules(st)
    hit = False
    for r in all_:
        if r["id"] == rule_id:
            r["active"], hit = active, True
    _write(_rules_path(st), all_)
    return hit


def describe(r: dict) -> str:
    k = r["kind"]
    if k == "price_above":
        return f"{r['symbol']} closes at or above {r['level']:,.2f}"
    if k == "price_below":
        return f"{r['symbol']} closes at or below {r['level']:,.2f}"
    if k == "move":
        return f"{r['symbol']} moves {r['pct']:g}% or more in a day"
    if k == "volume":
        return f"{r['symbol']} trades {r['ratio']:g}x its 20-day volume"
    return f"a stock {'joins' if k == 'screen_enter' else 'leaves'} the screen {r['screen']}"


# ---- evaluation ----------------------------------------------------------------------------

def _item(date: str, kind: str, symbol: str | None, title: str, detail: str = "", source: str = "alert",
          key: str | None = None) -> dict:
    return {"id": f"{source}:{kind}:{key or symbol or ''}:{date}", "date": date, "kind": kind, "symbol": symbol,
            "title": title, "detail": detail, "source": source}


def _screen_hits(st: Settings, screen: pd.DataFrame, date: str) -> dict[str, list[str]]:
    """Today's members of every screen used by an alert, saved so tomorrow can compare."""
    from ..screener.custom import find
    from ..screener.engine import apply
    ids = sorted({r["screen"] for r in rules(st) if r.get("active") and r["kind"].startswith("screen_")})
    hits = {}
    for sid in ids:
        p = find(st, sid)
        if p is not None:
            hits[sid] = sorted(apply(screen, p.conditions)["symbol"])
    d = _dir(st) / "screen_hits"
    d.mkdir(exist_ok=True)
    if hits:
        _write(d / f"{date}.json", hits)
    return hits


def _on_todays_scale(st: Settings, rules_: list[dict]) -> list[dict]:
    """Price alerts with their level moved along with splits and bonuses since they were set. The saved
    alert is not changed. When it is not known how the price scale moved, the level stays. A stock
    that trades under a new name is followed there."""
    new = renames(st)
    rules_ = [{**r, "symbol": new.get(r["symbol"], r["symbol"])} if r.get("symbol") else r for r in rules_]
    mine = [r for r in rules_ if r["kind"] in ("price_above", "price_below") and r.get("ref_date")]
    if not mine:
        return rules_
    bars = adjusted_bars(st, symbols=sorted({r["symbol"] for r in mine}), start=min(r["ref_date"] for r in mine))
    by = {s: g for s, g in bars.groupby("symbol")}
    out = []
    for r in rules_:
        f = rebase_factor(by.get(r["symbol"]), r["ref_date"], r["ref_close"]) if r in mine else 1.0
        if abs(f - 1) > SCALE_TOLERANCE:
            r = {**r, "ref_close": None, "level": r["level"] * f, "note": "; ".join(x for x in (r.get("note"), f"set at {r['level']:,.2f} before a split or bonus") if x)}
        out.append(r)
    return out


def _prev_hits(st: Settings, date: str) -> dict[str, list[str]]:
    d = _dir(st) / "screen_hits"
    prior = sorted(p for p in d.glob("*.json") if p.stem < date) if d.exists() else []
    return _read(prior[-1], {}) if prior else {}


def user_alerts(st: Settings, screen: pd.DataFrame) -> list[dict]:
    if screen.empty:
        return []
    date = str(screen["date"].iloc[0])
    by = {r["symbol"]: r for r in screen.to_dict(orient="records")}
    out = []
    state = _read(_dir(st) / "state.json", {})
    checked = state.get("checked_to")
    mine = _on_todays_scale(st, rules(st))
    own = sorted({r["symbol"] for r in mine if r.get("active", True) and r.get("symbol")})
    if own:
        far = pd.Timestamp(date) - pd.Timedelta(days=400)
        bars = {k: g.reset_index(drop=True) for k, g in adjusted_bars(st, own, start=far, end=date).groupby("symbol")}
    else:
        bars = {}
    hits = _screen_hits(st, screen, date)
    prev = _prev_hits(st, date)
    for r in mine:
        if not r.get("active", True):
            continue
        k = r["kind"]
        if k.startswith("screen_"):
            if r["screen"] not in prev:
                continue  # first day this screen is tracked: nothing to compare with
            now, before = set(hits.get(r["screen"], [])), set(prev[r["screen"]])
            changed = (now - before) if k == "screen_enter" else (before - now)
            for s in sorted(changed):
                row = by.get(s, {})
                verb = "joined" if k == "screen_enter" else "left"
                out.append(_item(date, k, s, f"{s} {verb} the screen {r['screen']}",
                                 f"Close {row.get('close', 0):,.2f}, day {row.get('day_pct') or 0:+.2f}%" if row else "",
                                 key=f"{r['id']}:{s}"))
            continue
        out += _price_rule(r, bars.get(r["symbol"]), checked)
    return out


CATCH_UP = 30          # sessions a price alert looks back after a break
SCALE_MOVED = 0.02     # the stored close for the day an alert was set moved by more than this


def _price_rule(r: dict, b: pd.DataFrame | None, checked: str | None) -> list[dict]:
    """Every session after `checked` on which this rule fired (the newest session only on a first run)."""
    if b is None or len(b) < 2:
        return []
    if r.get("ref_close"):
        on = b.loc[b["date"] == pd.Timestamp(r["ref_date"]), "close"]
        if not on.empty and abs(float(on.iloc[0]) / r["ref_close"] - 1) > SCALE_MOVED:
            return [_item(r["ref_date"], "alert_scale", r["symbol"], f"{r['symbol']}: set your price alert again",
                          f"The close stored for {r['ref_date']} moved from {r['ref_close']:,.2f} to {float(on.iloc[0]):,.2f}, "
                          f"as after a split or bonus. Your level {r['level']:,.2f} is on the old scale, so it is not being checked.",
                          key=r["id"])]
    c, v = b["close"].astype(float), b["volume"].astype(float)
    first = len(b) - 1 if checked is None else max(1, len(b) - CATCH_UP, int((b["date"] <= pd.Timestamp(checked)).sum()))
    k, out = r["kind"], []
    for i in range(first, len(b)):
        close, prev = float(c.iloc[i]), float(c.iloc[i - 1])
        day = (close / prev - 1) * 100
        base = float(v.iloc[max(0, i - 20):i].mean())
        vr = float(v.iloc[i]) / base if base else None
        if k == "price_above":
            fired = prev < r["level"] <= close
        elif k == "price_below":
            fired = prev > r["level"] >= close
        elif k == "move":
            fired = abs(day) >= r["pct"]
        else:
            fired = (vr or 0) >= r["ratio"]
        if fired:
            out.append(_item(str(b["date"].iloc[i].date()), k, r["symbol"],
                             describe(r).replace(" closes", " closed").replace(" moves", " moved").replace(" trades", " traded"),
                             f"Close {close:,.2f}, day {day:+.2f}%" + (f", volume {vr:.1f}x average" if vr else "")
                             + (f". Note: {r['note']}" if r.get("note") else ""), key=r["id"]))
    return out


def _unexplained_drops(st: Settings) -> list[dict]:
    """A stock you hold or follow that opened 10% or more lower this week with nothing listed for it."""
    from ..data.actions import recorded
    from ..data.entered import unexplained_drops
    from ..paper import desk
    from ..portfolio.tracking import _holdings
    store = Store(st.data_dir)
    wl = store.read_table("watchlist")
    syms = {p["symbol"] for p in (desk.load(st, create=False) or {"positions": []})["positions"] if p["status"] == "open"} | set(_holdings(st))
    syms |= set() if wl is None or wl.empty else set(wl.loc[wl["status"] == "active", "symbol"])
    if not syms:
        return []
    bars = adjusted_bars(st, symbols=sorted(syms), start=pd.Timestamp.today() - pd.Timedelta(days=20))
    if bars.empty:
        return []
    drops = unexplained_drops(st, bars, recorded(st, sorted(syms)), bars["date"].max() - pd.Timedelta(days=7))
    return [_item(d["date"], "unexplained_drop", d["symbol"], f"{d['symbol']} opened {-d['pct']:.0f}% lower and nothing is listed for it",
                  "It may be a rights issue, merger or demerger. Enter it on the Portfolio page, or say it was a real fall", "watchlist") for d in drops]


def auto_alerts(st: Settings, screen: pd.DataFrame) -> list[dict]:
    cfg = settings(st)
    out: list[dict] = []
    date = str(screen["date"].iloc[0]) if not screen.empty else None
    if cfg["paper"]:
        from ..paper import desk
        led = desk.load(st, create=False)
        for e in (led or {}).get("events", [])[-200:]:
            out.append({"id": e["id"], "date": e["date"], "kind": f"paper_{e['kind']}", "symbol": e["symbol"],
                        "title": e["text"], "detail": "", "source": "paper"})
    out += _unexplained_drops(st)
    if cfg["watchlist"]:
        from ..rules.watchlist import DAILY
        store = Store(st.data_dir)
        d = store.read_partitioned(DAILY, columns=["date", "entry_id", "symbol", "verdict", "score"],
                                   start=pd.Timestamp.today() - pd.Timedelta(days=30))
        if not d.empty:
            days = sorted(d["date"].unique())[-2:]
            if len(days) == 2:
                a = d[d["date"] == days[0]].set_index("entry_id")
                b = d[d["date"] == days[1]].set_index("entry_id")
                for eid in b.index.intersection(a.index):
                    va, vb = a.loc[eid, "verdict"], b.loc[eid, "verdict"]
                    if va != vb:
                        day = str(pd.Timestamp(days[1]).date())
                        out.append(_item(day, "verdict", b.loc[eid, "symbol"],
                                         f"{b.loc[eid, 'symbol']}: {va} -> {vb}",
                                         f"Score {a.loc[eid, 'score']:.0f} -> {b.loc[eid, 'score']:.0f}", "watchlist", key=eid))
    if cfg["radar"] and date:
        try:
            from ..screener.engine import load_bars
            from ..screener.radar import history
            hist = history(Store(st.data_dir), load_bars(st), date)
            for h in hist.to_dict(orient="records") if not hist.empty else []:
                if h["status"] in ("Target hit", "Stopped", "Triggered"):
                    res = "" if h["result_pct"] is None else f", {h['result_pct']:+.1f}%"
                    out.append({"id": f"radar:{h['status']}:{h['symbol']}:{h['setup']}:{h['date']}", "date": date,
                                "kind": "radar", "symbol": h["symbol"],
                                "title": f"{h['symbol']} {h['setup_label']} setup from {h['date']}: {h['status'].lower()}{res}",
                                "detail": f"Trigger {h['trigger']:,.2f}, stop {h['stop']:,.2f}, target {h['target']:,.2f}",
                                "source": "radar"})
        except Exception as e:  # noqa: BLE001 - one source failing must not hide the others
            out.append(_fault("radar", e))
    if cfg["journal"]:
        from ..journal.grading import TABLE, events
        g = Store(st.data_dir).read_table(TABLE)
        if g is not None and not g.empty:
            words = {"target_hit": "reached its target", "stop_hit": "hit its stop",
                     "above_range": "finished above its forecast range", "below_range": "finished below its forecast range"}
            for e in events(g):
                out.append({"id": f"journal:{e['event']}:{e['signal_id']}", "date": str(e["event_date"])[:10],
                            "kind": "journal", "symbol": e["symbol"],
                            "title": f"{e['symbol']} call from {str(e['signal_date'])[:10]} {words.get(e['event'], e['event'])}",
                            "detail": "Run /review to see what changed before it.", "source": "journal"})
    if cfg["ripple"]:
        try:
            from ..patterns.service import ripple_daily
            out.extend(ripple_daily(st))
        except Exception as e:  # noqa: BLE001
            out.append(_fault("ripple", e))
    if cfg["news"]:
        try:
            from ..news.store import news_alerts
            out.extend(news_alerts(st))
        except Exception as e:  # noqa: BLE001
            out.append(_fault("news", e))
    if cfg["health"]:
        from ..health import alerts
        out.extend(alerts(st))
    return out


def _fault(source: str, e: Exception) -> dict:
    day = str(today_ist())
    return _item(day, "fault", None, f"The {source} alerts could not be checked", f"{type(e).__name__}: {e}", "health", key=source)


def inbox(st: Settings) -> list[dict]:
    return _read(_dir(st) / "inbox.json", [])


def run(st: Settings, notify: bool = True) -> dict:
    """Evaluate every alert on the latest data; add new items to the inbox. Returns the new items."""
    from ..screener.engine import cached_screen
    screen = cached_screen(st)
    out = add_items(st, user_alerts(st, screen) + auto_alerts(st, screen), notify)
    if not screen.empty:
        _write(_dir(st) / "state.json", {"checked_to": str(screen["date"].iloc[0])[:10]})
    return out


def add_items(st: Settings, found: list[dict], notify: bool = True) -> dict:
    """Add items to the inbox, skipping ids already there. Used by run() and by the intraday news poll."""
    new, items = _add(st, found)
    sent = telegram(st, new) if notify and new else 0
    return {"new": new, "total": len(items), "unread": sum(1 for i in items if not i["read"]), "telegram_sent": sent}


@guarded('alerts')
def _add(st: Settings, found: list[dict]) -> tuple[list[dict], list[dict]]:
    items = inbox(st)
    seen = {i["id"] for i in items}
    now = datetime.now().isoformat(timespec="seconds")
    new = []
    for f in found:
        if f["id"] in seen:
            continue
        seen.add(f["id"])
        new.append({**f, "read": False, "created": now})
    items = (items + new)[-KEEP_ITEMS:]
    _write(_dir(st) / "inbox.json", items)
    return new, items


@guarded('alerts')
def mark_read(st: Settings, ids: list[str] | None = None) -> int:
    items = inbox(st)
    n = 0
    for i in items:
        if not i["read"] and (ids is None or i["id"] in ids):
            i["read"], n = True, n + 1
    _write(_dir(st) / "inbox.json", items)
    return n


def telegram(st: Settings, items: list[dict]) -> int:
    """Send new items to your own Telegram bot chat. Off unless configured; a failure shows in the health check."""
    token, chat = os.environ.get("TELEGRAM_BOT_TOKEN"), os.environ.get("TELEGRAM_CHAT_ID")
    if not settings(st)["telegram"] or not token or not chat:
        return 0
    import requests
    text = "Trade OS alerts\n" + "\n".join(f"- {i['title']}" for i in items[:30])
    if len(items) > 30:
        text += f"\n... and {len(items) - 30} more in the Inbox tab"
    try:
        r = requests.post(f"https://api.telegram.org/bot{token}/sendMessage", data={"chat_id": chat, "text": text}, timeout=15)
        err = None if r.ok else f"Telegram refused the message (HTTP {r.status_code})"
    except requests.RequestException as e:   # the message can hold the address, which holds the token
        err = f"Telegram could not be reached ({type(e).__name__})"
    now = now_ist().isoformat(timespec="seconds")
    jobs.note(st, "telegram", finished=now, error=err, **({} if err else {"last_ok": now}))
    return 0 if err else len(items)
