"""Which days NSE trades, and what day it is in India.

Weekdays are sessions unless the yearly NSE list says closed; weekend dates are sessions only when
NSE announced one (Budget day, a Muhurat session, a drill). The list ships in nse_sessions.csv with
the circular each date came from. Late changes, such as an election holiday, go in
data/manual/nse_sessions.csv (same columns: date, kind, name, source) or `tradeos calendar --add`,
and win over the shipped list.

A year with no list is treated as every weekday open, and `covers()` says so: a missing day in such
a year is "unknown", never a fault.
"""
from __future__ import annotations

import csv
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from functools import lru_cache
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd

from ..config import Settings
from ..files import guarded, write_text

IST = ZoneInfo("Asia/Kolkata")
SHIPPED = Path(__file__).with_name("nse_sessions.csv")
MANUAL = "nse_sessions.csv"
COLUMNS = ("date", "kind", "name", "source")
OPEN, CLOSED = "open", "closed"
MARKET_OPEN = time(9, 15)
# SEBI circular of 16 Jan 2026: the opening session takes orders from 09:00 and shows the price it is
# heading for, so an order after that already knows something about the open. Since 3 Aug 2026 the
# closing auction ends at 15:35 (before that the market closed at 15:30).
ORDERS_CLOSE, MARKET_CLOSE = time(9, 0), time(15, 35)


def now_ist() -> datetime:
    """The time in India, whatever timezone the PC is set to."""
    return datetime.now(IST)


def today_ist() -> date:
    return now_ist().date()


def _day(d) -> date:
    return pd.Timestamp(d).date()


@dataclass(frozen=True)
class Sessions:
    days: dict[date, tuple[str, str]]     # date -> (open | closed, name)
    years: frozenset[int]                 # years with an official list

    def covers(self, d) -> bool:
        return _day(d).year in self.years

    def is_session(self, d) -> bool:
        d = _day(d)
        listed = self.days.get(d)
        return listed[0] == OPEN if listed else d.weekday() < 5

    def is_special(self, d) -> bool:
        """A session on a day the market is normally shut: a price source may leave it out."""
        return self.days.get(_day(d), ("", ""))[0] == OPEN

    def why_closed(self, d) -> str | None:
        d = _day(d)
        if self.is_session(d):
            return None
        return self.days[d][1] if d in self.days else "weekend"

    def between(self, start, end) -> list[date]:
        """Every session from start to end, both included."""
        a, b = _day(start), _day(end)
        return [d for d in (a + timedelta(days=i) for i in range((b - a).days + 1)) if self.is_session(d)]

    def next(self, d) -> date:
        d = _day(d) + timedelta(days=1)
        while not self.is_session(d):
            d += timedelta(days=1)
        return d

    def previous(self, d) -> date:
        d = _day(d) - timedelta(days=1)
        while not self.is_session(d):
            d -= timedelta(days=1)
        return d

    def last_closed(self, now: datetime | None = None) -> date:
        """The newest session whose close has passed."""
        now = (now or now_ist()).astimezone(IST)
        today = now.date()
        return today if self.is_session(today) and now.time() >= MARKET_CLOSE else self.previous(today)

    def next_open(self, now: datetime | None = None) -> date:
        """The first session whose opening price is not forming yet: the earliest day an order placed now can fill."""
        now = (now or now_ist()).astimezone(IST)
        today = now.date()
        return today if self.is_session(today) and now.time() < ORDERS_CLOSE else self.next(today)


def _read(path: Path) -> list[dict]:
    with open(path, newline="", encoding="utf-8-sig") as fh:
        rows = list(csv.DictReader(fh))
    for n, r in enumerate(rows, 2):
        r["kind"] = str(r.get("kind", "")).strip().lower()
        try:
            r["date"] = date.fromisoformat(str(r.get("date", "")).strip())
        except ValueError:
            raise ValueError(f"{path.name} line {n}: {r.get('date')!r} is not a YYYY-MM-DD date") from None
        if r["kind"] not in (OPEN, CLOSED):
            raise ValueError(f"{path.name} line {n}: kind must be open or closed, not {r['kind']!r}")
    return rows


@lru_cache(maxsize=8)
def _load(manual: Path | None, _stamp: float) -> Sessions:
    shipped = _read(SHIPPED)
    rows = shipped + (_read(manual) if manual else [])
    closed_years = {r["date"].year for r in rows if r["kind"] == CLOSED}
    listed = {y for y in closed_years if sum(r["date"].year == y and r["kind"] == CLOSED for r in rows) >= 5}
    return Sessions({r["date"]: (r["kind"], str(r.get("name") or "").strip()) for r in rows}, frozenset(listed))


def manual_path(st: Settings) -> Path:
    return st.data_dir / "manual" / MANUAL


def load(st: Settings | None = None) -> Sessions:
    p = manual_path(st) if st is not None else None
    return _load(p, p.stat().st_mtime) if p is not None and p.exists() else _load(None, 0.0)


@guarded("calendar")
def add(st: Settings, day: str, kind: str, name: str, source: str = "added by you") -> Sessions:
    """Record a change NSE announced after the yearly list, such as an election holiday."""
    d = date.fromisoformat(day)
    if kind not in (OPEN, CLOSED):
        raise ValueError("kind must be open or closed")
    if not name.strip():
        raise ValueError("Say why, for example: Maharashtra elections")
    p = manual_path(st)
    rows = {r["date"]: r for r in (_read(p) if p.exists() else [])}
    rows[d] = {"date": d, "kind": kind, "name": name.strip(), "source": source}
    clean = [{c: str(r.get(c) or "").replace(",", " ").replace("\n", " ") for c in COLUMNS} for _, r in sorted(rows.items())]
    p.parent.mkdir(parents=True, exist_ok=True)
    write_text(p, "\n".join([",".join(COLUMNS)] + [",".join(r[c] for c in COLUMNS) for r in clean]) + "\n")
    return load(st)


def check(st: Settings, start=None, end=None, table: str = "eod") -> dict:
    """Compare the calendar with the stored prices.

    missing:   sessions between the first and last stored day with no prices at all
    partial:   sessions with prices for fewer than 90% of the stocks trading around them
    conflicts: days the list says were closed that have a full market of prices, or the reverse
    unlisted:  years with no official list, where a gap cannot be told from a holiday
    """
    from .bars import COMPLETE_SHARE, asked_stocks, expected_on
    from .store import Store
    cal = load(st)
    d = Store(st.data_dir).read_partitioned(table, start=start, end=end, columns=["date", "symbol"])
    out = {"first": None, "last": None, "sessions": 0, "missing": [], "partial": [], "conflicts": [], "unlisted": []}
    if d.empty:
        return out
    by_day = {k.date(): set(g) for k, g in d.groupby("date")["symbol"]}
    first, last = min(by_day), max(by_day)
    expected = cal.between(first, last)
    out.update(first=str(first), last=str(last), sessions=len(expected),
               unlisted=sorted({x.year for x in (first, last)} - cal.years
                               | {y for y in range(first.year, last.year + 1) if y not in cal.years}))
    days = sorted(by_day)
    pos = {x: i for i, x in enumerate(days)}
    asked = asked_stocks(st)
    for x in expected:
        if x not in by_day:
            if cal.covers(x):
                out["conflicts" if cal.is_special(x) else "missing"].append(
                    {"date": str(x), "why": f"no prices for the special session ({cal.days[x][1]})"} if cal.is_special(x) else str(x))
            continue
        due = expected_on(by_day, days, pos[x], asked)
        if len(by_day[x] & due) < COMPLETE_SHARE * len(due):
            out["partial"].append({"date": str(x), "stocks": len(by_day[x]), "expected": len(due)})
    typical = pd.Series([len(v) for v in by_day.values()]).median()
    for x in days:
        if not cal.is_session(x) and cal.covers(x) and len(by_day[x]) >= 0.5 * typical:
            out["conflicts"].append({"date": str(x), "why": f"prices exist, but the list says closed ({cal.why_closed(x)})"})
    return out
