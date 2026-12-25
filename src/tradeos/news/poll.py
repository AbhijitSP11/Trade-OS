"""Poll the RSS news feeds every few minutes during market hours.

While `tradeos dev` / `tradeos serve` is open, a background thread runs a "quick" fetch (Zerodha Pulse,
NSE filings, Business Standard RSS) every [news] poll_minutes (default 15) on weekdays between
market_open and market_close IST (09:15-15:30), skipping NSE holidays and any date in [news] holidays. New
headlines are matched, scored and stored; news alerts for tracked stocks go to the Inbox straight away.
`tradeos news-watch` does the same from a terminal and stops after the close.
"""
from __future__ import annotations

import json
import logging
import threading
import time
from datetime import datetime, timedelta, timezone

from ..config import Settings
from ..data import sessions
from ..data.store import Store
from ..files import write_text

log = logging.getLogger(__name__)
IST = sessions.IST
DEFAULTS = {"poll_in_app": True, "poll_minutes": 15, "market_open": "09:15", "market_close": "15:30", "holidays": []}
STATE = "news_poll.json"


def settings(st: Settings) -> dict:
    return {**DEFAULTS, **st.section("news")}


def _hm(s: str) -> tuple[int, int]:
    h, m = (int(x) for x in str(s).split(":"))
    return h, m


def in_market_hours(st: Settings, now: datetime | None = None) -> tuple[bool, str]:
    cfg = settings(st)
    t = (now or datetime.now(timezone.utc)).astimezone(IST)
    shut = sessions.load(st).why_closed(t.date())
    if shut:
        return False, shut if shut == "weekend" else f"market holiday ({shut})"
    if t.date().isoformat() in {str(d) for d in cfg["holidays"]}:
        return False, "market holiday"
    o, c = t.replace(hour=_hm(cfg["market_open"])[0], minute=_hm(cfg["market_open"])[1], second=0, microsecond=0), \
        t.replace(hour=_hm(cfg["market_close"])[0], minute=_hm(cfg["market_close"])[1], second=0, microsecond=0)
    if t < o:
        return False, f"before the open ({cfg['market_open']} IST)"
    if t > c:
        return False, f"after the close ({cfg['market_close']} IST)"
    return True, "market open"


def last_poll(st: Settings) -> dict:
    p = Store(st.data_dir).store / STATE
    return json.loads(p.read_text()) if p.exists() else {}


def _save(st: Settings, info: dict) -> None:
    write_text((Store(st.data_dir).store / STATE), json.dumps(info, indent=1, default=str))


def due(st: Settings, now: datetime | None = None) -> tuple[bool, str]:
    now = now or datetime.now(timezone.utc)
    ok, why = in_market_hours(st, now)
    if not ok:
        return False, why
    last = last_poll(st).get("at")
    if last:
        gap = now - datetime.fromisoformat(last)
        if gap < timedelta(minutes=int(settings(st)["poll_minutes"])) - timedelta(seconds=30):
            return False, f"polled {int(gap.total_seconds() // 60)} min ago"
    return True, "due"


_lock = threading.Lock()


def poll_once(st: Settings, now: datetime | None = None, force: bool = False, fetchers: dict | None = None,
              notify: bool = True) -> dict:
    """One quick fetch if due (or forced); new tracked-stock news alerts go to the Inbox."""
    now = now or datetime.now(timezone.utc)
    if not force:
        ok, why = due(st, now)
        if not ok:
            return {"ran": False, "reason": why}
    from ..alerts import inbox
    from .store import fetch_news, news_alerts
    with _lock:
        r = fetch_news(st, mode="quick", fetchers=fetchers)
        alerts = inbox.add_items(st, news_alerts(st, now), notify=notify) if r["new"] and inbox.settings(st)["news"] else {"new": []}
        info = {"at": now.isoformat(timespec="seconds"), "fetched": r["fetched"], "new": r["new"], "errors": r["errors"],
                "alerts": len(alerts["new"])}
        _save(st, info)
    return {"ran": True, **info}


def status(st: Settings, now: datetime | None = None) -> dict:
    ok, why = in_market_hours(st, now)
    cfg = settings(st)
    return {"market_open": ok, "reason": why, "every_minutes": int(cfg["poll_minutes"]), "in_app": bool(cfg["poll_in_app"]),
            "hours": f"{cfg['market_open']}-{cfg['market_close']} IST", "last": last_poll(st), "running": _started.is_set()}


_started = threading.Event()


def start_scheduler(st: Settings) -> bool:
    """Background poller for the local server. Starts once per process."""
    if not settings(st)["poll_in_app"] or _started.is_set():
        return False
    _started.set()

    def loop() -> None:
        while True:
            try:
                poll_once(st)
            except Exception:  # noqa: BLE001 - never let the thread die
                log.exception("news poll failed")
            time.sleep(60)

    threading.Thread(target=loop, name="news-poll", daemon=True).start()
    return True


def watch(st: Settings, echo=print, sleep=time.sleep, clock=lambda: datetime.now(timezone.utc)) -> int:
    """Terminal loop: poll while the market is open, then return the number of polls run."""
    runs = 0
    while True:
        now = clock()
        ok, why = in_market_hours(st, now)
        if not ok:
            if why.startswith("before the open"):
                echo(f"news-watch: waiting, {why}")
                sleep(60)
                continue
            echo(f"news-watch: stopping, {why}")
            return runs
        r = poll_once(st, now)
        if r["ran"]:
            runs += 1
            t = now.astimezone(IST).strftime("%H:%M")
            echo(f"{t} IST: {r['fetched']} headlines read, {r['new']} new, {r['alerts']} alerts"
                 + (f" (problems: {'; '.join(r['errors'])})" if r["errors"] else ""))
        sleep(60)
