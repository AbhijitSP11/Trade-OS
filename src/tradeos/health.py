"""Is Trade OS working? One list of checks for the command line, the Data quality page, the header and the inbox.

Each check says ok, warn, bad or unknown, what was measured, and what to do. "unknown" means the thing
has never run or cannot be measured, never that it is fine. The limits are fixed here so they cannot
drift to make a check pass.
"""
from __future__ import annotations

import base64
import json
import os
from datetime import date, datetime, time, timedelta

import pandas as pd

from . import jobs
from .config import Settings
from .data import sessions
from .data.store import Store

OK, WARN, BAD, UNKNOWN = "ok", "warn", "bad", "unknown"
RANK = {OK: 0, UNKNOWN: 1, WARN: 2, BAD: 3}
PRICES_BY = time(21, 0)          # tonight's prices are expected from this time on
CHECK_DAYS = 60                  # how far back missing days are looked for
CONFIRMED_MIN = 0.90             # share of recent prices a second source should confirm
CONFIRMED_SESSIONS = 10
MASTERS_MAX_DAYS = 30            # NSE symbol and ISIN lists
FUNDAMENTALS_MAX_DAYS = 45       # median age of the stored fundamentals
BACKUP_WARN, BACKUP_BAD = 14, 45
STUCK_HOURS = 6
TOKEN_WARN_DAYS = 14


def _c(key: str, label: str, state: str, detail: str, fix: str = "") -> dict:
    return {"key": key, "label": label, "state": state, "detail": detail, "fix": "" if state == OK else fix}


def _prices(st: Settings, cal: sessions.Sessions, now: datetime) -> list[dict]:
    from .data.bars import latest_date
    last = latest_date(st)
    if last is None:
        return [_c("prices", "Daily prices", BAD, "No prices are stored.", "tradeos eod --backfill")]
    due = cal.last_closed(now)
    if due == now.date() and now.time() < PRICES_BY:
        due = cal.previous(due)
    have = last.date()
    behind = len(cal.between(have, due)) - 1 if have < due else 0
    text = f"Complete to {have:%d %b %Y}"
    out = [_c("prices", "Daily prices", OK if behind <= 0 else WARN if behind == 1 else BAD,
              text if behind <= 0 else f"{text}, {behind} trading day{'s' if behind > 1 else ''} behind ({due:%d %b} is due).",
              "tradeos daily")]
    seen = sessions.check(st, start=now.date() - timedelta(days=CHECK_DAYS))
    gone = [d for d in seen["missing"] if d <= str(due)]
    part = [p for p in seen["partial"] if p["date"] <= str(due) and p["date"] <= str(have)]
    bits = ([f"no prices on {', '.join(gone[:3])}{' and more' if len(gone) > 3 else ''}"] if gone else []) \
        + ([f"{p['stocks']} of {p['expected']} stocks on {p['date']}" for p in part[:3]]) \
        + [f"{c['date']}: {c['why']}" for c in seen["conflicts"][:2]]
    out.append(_c("gaps", f"Days inside the last {CHECK_DAYS}", BAD if gone else WARN if bits else OK,
                  "; ".join(bits) or "Every trading day has prices.", "tradeos eod (asks again for missing days)"))
    return out


def _calendar(cal: sessions.Sessions, now: datetime) -> dict:
    if not cal.covers(now.date()):
        return _c("calendar", "Holiday calendar", BAD, f"No NSE holiday list for {now.year}: every weekday counts as open.",
                  "tradeos calendar --add DATE closed NAME for each NSE holiday")
    if now.month == 12 and now.day >= 15 and (now.year + 1) not in cal.years:
        return _c("calendar", "Holiday calendar", WARN, f"NSE's {now.year + 1} holiday list is not in yet.",
                  "tradeos calendar --add DATE closed NAME for each NSE holiday")
    return _c("calendar", "Holiday calendar", OK, f"NSE lists to {max(cal.years)}; next session {cal.next_open(now):%a %d %b}.")


def _confirmed(st: Settings, cal: sessions.Sessions, now: datetime) -> dict:
    label = "Second source agrees"
    start = pd.Timestamp(now.date()) - pd.Timedelta(days=30)
    v = Store(st.data_dir).read_partitioned("eod_validated", start=start, columns=["date", "symbol", "status"])
    days = sorted(v["date"].unique())[:-1][-CONFIRMED_SESSIONS:] if not v.empty else []   # Yahoo lags a day
    v = v[v["date"].isin(days)] if days else v.iloc[0:0]
    if v.empty:
        return _c("confirmed", label, UNKNOWN, "No recent prices were checked.", "tradeos eod")
    share = float((v["status"] == "VERIFIED").mean())
    bad = int((v["status"] == "INVALID").sum())
    return _c("confirmed", label, OK if share >= CONFIRMED_MIN else WARN,
              f"Yahoo confirms {share * 100:.0f}% of prices over {len(days)} sessions" + (f"; {bad} are invalid" if bad else "") + ".",
              "Open Rows to review below, or run tradeos eod to ask Yahoo again")


def _nightly(st: Settings, cal: sessions.Sessions, now: datetime) -> list[dict]:
    all_ = jobs.read(st)
    n = all_.get(jobs.NIGHTLY)
    label = "Nightly run"
    if not n:
        return [_c("nightly", label, UNKNOWN, "Has not run since this check was added.", "tradeos daily-schedule --install")]
    started = datetime.fromisoformat(n["started"])
    if n.get("running"):
        stuck = now - started > timedelta(hours=STUCK_HOURS)
        return [_c("nightly", label, BAD if stuck else OK,
                   f"Started {started:%d %b %H:%M} and never finished." if stuck else f"Running since {started:%H:%M}.", "tradeos daily")]
    failed = {k: v["error"] for k, v in all_.items() if v.get("error") and k not in (jobs.NIGHTLY, "telegram")}
    due = cal.last_closed(now)
    if due == now.date() and now.time() < PRICES_BY:
        due = cal.previous(due)
    late = started.date() < due
    out = [_c("nightly", label, BAD if late else OK, f"Last run {started:%d %b %H:%M}" + (f", before the {due:%d %b} session." if late else "."),
              "tradeos daily-schedule --install, or run tradeos daily")]
    if failed:
        out.append(_c("parts", "Parts that failed", BAD, "; ".join(f"{k}: {str(e)[:120]}" for k, e in failed.items()), "tradeos daily"))
    return out


def _age(now: datetime, stamp: float) -> int:
    return (now - datetime.fromtimestamp(stamp, sessions.IST)).days


def _sources(st: Settings, now: datetime) -> list[dict]:
    store, out = Store(st.data_dir), []
    p = store.store / "equity_list.parquet"
    if not p.exists():
        out.append(_c("masters", "NSE symbol list", BAD, "Not downloaded: stocks cannot be matched to prices.", "tradeos nse-masters"))
    else:
        d = _age(now, p.stat().st_mtime)
        out.append(_c("masters", "NSE symbol list", OK if d <= MASTERS_MAX_DAYS else WARN,
                      f"{d} days old." + (" New listings, renames and changed ISINs are missed." if d > MASTERS_MAX_DAYS else ""), "tradeos nse-masters"))
    from .rules.upstox_fundamentals import LOG
    f = store.read_table(LOG)
    if f is None or f.empty:
        out.append(_c("fundamentals", "Fundamentals", UNKNOWN, "None fetched.", "tradeos upstox-fund"))
    else:
        latest = pd.to_datetime(f.groupby("symbol")["fetched_on"].max())
        d = int((pd.Timestamp(now.date()) - latest).dt.days.median())
        out.append(_c("fundamentals", "Fundamentals", OK if d <= FUNDAMENTALS_MAX_DAYS else WARN,
                      f"{len(latest)} stocks, half are at most {d} days old.", "tradeos upstox-fund"))
    return out


def _token(st: Settings, now: datetime) -> dict:
    """The Upstox token says when it expires (it is a JWT). Only the date is read; the token stays here."""
    from .data import upstox
    label, tok = "Upstox key", upstox.token()
    if st.data("PRIMARY_EOD_PROVIDER").upper() != "UPSTOX":
        return _c("key", label, WARN, "Prices come from NSE files, whose terms do not allow simulated trading.",
                  "Set PRIMARY_EOD_PROVIDER=UPSTOX in .env")
    if not tok:
        return _c("key", label, BAD, f"{upstox.TOKEN_ENV} is not set.", "Create an Analytics token at Upstox and put it in .env")
    try:
        part = tok.split(".")[1]
        exp = datetime.fromtimestamp(json.loads(base64.urlsafe_b64decode(part + "=" * (-len(part) % 4)))["exp"], sessions.IST)
    except (IndexError, KeyError, ValueError, TypeError):
        return _c("key", label, OK, "Set; its expiry date cannot be read.")
    left = (exp - now).days
    return _c("key", label, BAD if exp <= now else WARN if left <= TOKEN_WARN_DAYS else OK,
              f"{'Expired' if exp <= now else 'Expires'} {exp:%d %b %Y}.", "Create a new Analytics token at Upstox and put it in .env")


def _backup(st: Settings, now: datetime) -> dict:
    folder = st.root / "backups"
    files = sorted(folder.glob("tradeos-*.zip"), key=lambda p: p.stat().st_mtime) if folder.exists() else []
    if not files:
        return _c("backup", "Backup", BAD, "There is no backup in the backups folder.", "tradeos backup")
    d = _age(now, files[-1].stat().st_mtime)
    return _c("backup", "Backup", OK if d <= BACKUP_WARN else WARN if d <= BACKUP_BAD else BAD,
              f"Newest is {d} days old. Keep a copy on another drive too.", "tradeos backup")


def _desk(st: Settings) -> dict:
    from .paper import desk
    led = desk.load(st, create=False)
    if not led:
        return _c("desk", "Paper desk", UNKNOWN, "Not started.")
    held = [p["symbol"] for p in led["positions"] if p.get("hold")]
    wait = [p["symbol"] for p in led["positions"] if p.get("waiting_for")]
    bits = ([f"On hold, stops paused: {', '.join(held)}"] if held else []) + ([f"{'waiting' if held else 'Waiting'} for a price: {', '.join(wait)}"] if wait else [])
    return _c("desk", "Paper desk", BAD if bits else OK, "; ".join(bits) + "." if bits else
              f"{len(led['positions'])} open, processed to {led.get('processed_through') or 'nothing yet'}.", "Open Paper desk and answer the question on the stock")


def _books(st: Settings) -> list[dict]:
    """Do the old and the new sums still agree (accounting/reconcile.py)?"""
    from .accounting import reconcile
    return [_c("sums_" + r["book"].replace(" ", "_"), f"Sums of the {r['book']}", OK if r["clean"] else BAD, r["text"] + ".",
               "tradeos reconcile lists every difference") for r in reconcile.everything(st) if r["clean"] is not None]


def _telegram(st: Settings) -> dict | None:
    if not st.section("alerts").get("telegram"):
        return None
    if not (os.environ.get("TELEGRAM_BOT_TOKEN") and os.environ.get("TELEGRAM_CHAT_ID")):
        return _c("telegram", "Telegram", BAD, "Switched on, but the bot token or chat id is missing in .env.", "Add both to .env")
    t = jobs.read(st).get("telegram")
    if not t:
        return _c("telegram", "Telegram", UNKNOWN, "Nothing was sent yet.")
    return _c("telegram", "Telegram", BAD if t.get("error") else OK, t.get("error") or f"Last sent {t.get('last_ok', '')[:16].replace('T', ' ')}.",
              "Check the bot token, the chat id and the internet connection")


def check(st: Settings, now: datetime | None = None) -> dict:
    """Every check, and the worst state among them."""
    now = (now or sessions.now_ist()).astimezone(sessions.IST)
    cal = sessions.load(st)
    out: list[dict] = []
    for name, fn in (("Daily prices", lambda: _prices(st, cal, now)), ("Nightly run", lambda: _nightly(st, cal, now)),
                     ("Second source agrees", lambda: _confirmed(st, cal, now)), ("Paper desk", lambda: _desk(st)),
                     ("Upstox key", lambda: _token(st, now)), ("Sums", lambda: _books(st)), ("Data lists", lambda: _sources(st, now)),
                     ("Holiday calendar", lambda: _calendar(cal, now)), ("Backup", lambda: _backup(st, now)),
                     ("Telegram", lambda: _telegram(st))):
        try:
            r = fn()
        except Exception as e:  # noqa: BLE001 - a check that cannot run is itself a finding
            r = _c(name.lower().replace(" ", "_"), name, BAD, f"This check failed: {type(e).__name__}: {e}", "tradeos health")
        out += r if isinstance(r, list) else [r] if r else []
    return {"checked_at": now.isoformat(timespec="seconds"), "state": max((c["state"] for c in out), key=RANK.get),
            "bad": sum(c["state"] == BAD for c in out), "warn": sum(c["state"] == WARN for c in out), "checks": out}


def alerts(st: Settings, now: datetime | None = None) -> list[dict]:
    """Inbox items for what is broken now. One per problem per week, so a lasting fault keeps coming back."""
    h = check(st, now)
    day = date.fromisoformat(h["checked_at"][:10])
    week = "{}-W{:02d}".format(*day.isocalendar()[:2])
    return [{"id": f"health:{c['key']}:{week}", "date": str(day), "kind": "health", "symbol": None,
             "title": f"{c['label']}: {c['detail']}", "detail": f"To fix: {c['fix']}" if c["fix"] else "", "source": "health"}
            for c in h["checks"] if c["state"] == BAD]
