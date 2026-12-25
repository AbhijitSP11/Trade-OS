"""The health check, the nightly run's bookkeeping, and alerts that must not go missing."""
import base64
import json
from datetime import date, datetime, timedelta

import pandas as pd
import pytest

from tradeos import health, jobs
from tradeos.alerts import inbox
from tradeos.config import load_settings
from tradeos.data import sessions
from tradeos.data.store import Store

IST = sessions.IST
NOW = datetime(2026, 12, 23, 22, 0, tzinfo=IST)      # a Wednesday, after tonight's prices are due


@pytest.fixture()
def st(tmp_path, monkeypatch):
    st = load_settings()
    st.raw["paths"] = {"data_dir": str(tmp_path / "data"), "reports_dir": str(tmp_path / "reports")}
    object.__setattr__(st, "root", tmp_path)
    monkeypatch.setattr(sessions, "now_ist", lambda: NOW)
    monkeypatch.setattr(jobs, "now_ist", lambda: NOW)
    return st


def store_days(st, last="2026-12-23", skip=(), n=20, first="2026-10-15"):
    days = [d for d in sessions.load().between(first, last) if str(d) not in skip]
    rows = [{"date": pd.Timestamp(d), "symbol": f"S{i:02d}", "open": 100.0 + k, "high": 101.0 + k, "low": 99.0 + k,
             "close": 100.0 + k, "volume": 1000.0, "source": "UPSTOX"} for k, d in enumerate(days) for i in range(n)]
    Store(st.data_dir).upsert_partitioned("eod", pd.DataFrame(rows), ["symbol", "date"])


def by_key(st, now=NOW):
    return {c["key"]: c for c in health.check(st, now)["checks"]}


def test_an_empty_install_is_never_called_healthy(st):
    h = health.check(st, NOW)
    assert h["state"] == "bad"
    c = by_key(st)
    assert c["prices"]["state"] == "bad" and c["backup"]["state"] == "bad" and c["nightly"]["state"] == "unknown"


def test_prices_are_judged_against_the_exchange_calendar(st):
    store_days(st, last="2026-12-24")
    c = by_key(st, datetime(2026, 12, 27, 12, 0, tzinfo=IST))      # Christmas and a weekend: nothing is due
    assert c["prices"]["state"] == "ok" and c["gaps"]["state"] == "ok"
    c = by_key(st, datetime(2026, 12, 30, 22, 0, tzinfo=IST))
    assert c["prices"]["state"] == "bad" and "3 trading days behind" in c["prices"]["detail"]


def test_a_missing_day_in_the_middle_is_found(st):
    store_days(st, skip={"2026-12-02"})
    c = by_key(st)
    assert c["prices"]["state"] == "ok"
    assert c["gaps"]["state"] == "bad" and "2026-12-02" in c["gaps"]["detail"]


def test_before_tonights_prices_are_due_yesterday_is_enough(st):
    store_days(st, last="2026-12-22")
    assert by_key(st, NOW.replace(hour=17))["prices"]["state"] == "ok"
    assert by_key(st)["prices"]["state"] == "warn"


def test_one_failing_part_does_not_stop_the_others(st, capsys):
    ran = []

    def bad():
        raise RuntimeError("Yahoo is down")

    def refuses():
        raise SystemExit("no symbol list")
    failed = jobs.run_parts(st, [("prices", bad), ("radar", refuses), ("inbox", lambda: ran.append(1))])
    assert ran == [1] and failed == {"prices": "RuntimeError: Yahoo is down", "radar": "no symbol list"}
    c = by_key(st)
    assert c["parts"]["state"] == "bad" and "Yahoo is down" in c["parts"]["detail"]
    jobs.run_parts(st, [("prices", lambda: None), ("radar", lambda: None)])
    assert "parts" not in by_key(st) and by_key(st)["nightly"]["state"] == "ok"


def test_a_run_that_never_finished_and_a_run_that_never_started_are_seen(st):
    with pytest.raises(KeyboardInterrupt):
        jobs.run_part(st, "prices", lambda: (_ for _ in ()).throw(KeyboardInterrupt()))
    assert jobs.read(st)["prices"]["error"] == "stopped before it finished"
    jobs.note(st, jobs.NIGHTLY, started=(NOW - timedelta(hours=8)).isoformat(), running=True)
    assert by_key(st)["nightly"]["state"] == "bad"
    jobs.note(st, jobs.NIGHTLY, started=(NOW - timedelta(days=3)).isoformat(), running=False, error=None)
    assert "before the 23 Dec session" in by_key(st)["nightly"]["detail"]


def test_the_upstox_key_expiry_is_read_but_the_key_is_never_shown(st, monkeypatch):
    monkeypatch.setenv("PRIMARY_EOD_PROVIDER", "UPSTOX")
    body = base64.urlsafe_b64encode(json.dumps({"exp": (NOW + timedelta(days=5)).timestamp()}).encode()).decode().rstrip("=")
    monkeypatch.setenv("UPSTOX_ACCESS_TOKEN", f"head.{body}.sig")
    c = by_key(st)["key"]
    assert c["state"] == "warn" and "28 Dec 2026" in c["detail"]
    assert body not in json.dumps(health.check(st, NOW))


def test_nightly_schedule_starts_a_missed_run_and_checks_its_time(st):
    s = jobs.schedule_script(st, exe=r"C:\it's here\tradeos.exe", at="19:30")
    assert "-StartWhenAvailable" in s and "'C:\\it''s here\\tradeos.exe'" in s and "-Argument 'daily'" in s
    with pytest.raises(ValueError):
        jobs.schedule_script(st, exe="x", at="19:30; Remove-Item x")


# ---- alerts --------------------------------------------------------------------------------

def _bars(closes, last="2026-12-23"):
    cal, d, days = sessions.load(), date.fromisoformat(last), []
    while len(days) < len(closes):
        days.insert(0, d)
        d = cal.previous(d)
    return pd.DataFrame({"date": pd.to_datetime(days), "close": closes, "volume": 1000.0})


def test_a_crossing_on_a_day_the_pc_was_off_is_still_reported():
    b = _bars([100, 101, 111, 112, 113])
    r = {"id": "r1", "kind": "price_above", "symbol": "ALPHA", "level": 110.0}
    assert inbox._price_rule(r, b, "2026-12-22") == []
    hit = inbox._price_rule(r, b, "2026-12-18")
    assert [h["date"] for h in hit] == ["2026-12-21"]
    assert inbox._price_rule(r, b, None) == []          # the first check looks at the newest day only


def test_a_price_alert_is_not_compared_across_a_split():
    b = _bars([50, 50.5, 51, 51.5, 52])
    r = {"id": "r1", "kind": "price_below", "symbol": "ALPHA", "level": 90.0, "ref_date": "2026-12-18", "ref_close": 101.0}
    hit = inbox._price_rule(r, b, "2026-12-18")
    assert len(hit) == 1 and hit[0]["kind"] == "alert_scale"


def test_a_failed_telegram_message_shows_in_the_health_check(st, monkeypatch):
    import requests
    st.raw["alerts"]["telegram"] = True
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "secret-token")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "1")

    def down(*a, **k):
        raise requests.ConnectionError("https://api.telegram.org/botsecret-token/sendMessage")
    monkeypatch.setattr(requests, "post", down)
    assert inbox.telegram(st, [{"title": "x"}]) == 0
    c = by_key(st)["telegram"]
    assert c["state"] == "bad" and "secret-token" not in json.dumps(c)
    assert "secret-token" not in (st.data_dir / "store" / "jobs.json").read_text()


def test_what_is_broken_reaches_the_inbox_once_a_week(st):
    a = health.alerts(st, NOW)
    b = health.alerts(st, NOW + timedelta(days=1))
    assert {x["id"] for x in a} == {x["id"] for x in b} and any("backup" in x["id"] for x in a)
    assert {x["id"] for x in health.alerts(st, NOW + timedelta(days=7))}.isdisjoint({x["id"] for x in a})


def test_a_damaged_event_list_is_a_fault_not_silence(tmp_path, monkeypatch):
    import test_borrowed as tb
    from tradeos.accounting import desk as accounts
    from tradeos.accounting import ledger
    from tradeos.paper import desk
    st = tb.st.__wrapped__(tmp_path) if hasattr(tb.st, "__wrapped__") else tb.st._get_wrapped_function()(tmp_path)
    keys = lambda: {c["key"]: c for c in health.check(st)["checks"]}  # noqa: E731
    assert not any(k.startswith("sums_") for k in keys())          # no trade yet: nothing is claimed
    desk.place_buy(st, "BANKA")
    day = str(sessions.load(st).next(desk.load(st)["processed_through"]))
    tb.add_days(st, [("BANKA", day, 100, 100, 100, 100), ("NIFTYBEES", day, 130, 130, 130, 130)])
    desk.update(st)
    assert keys()["sums_paper_desk"]["state"] == "ok"
    ledger._path(st, accounts.book_name(desk.load(st))).write_text("damaged")
    assert keys()["sums_paper_desk"]["state"] == "bad"
