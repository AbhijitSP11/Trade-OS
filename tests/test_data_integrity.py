"""The exchange calendar, missed days and checks, provisional prices and the change log.
No network: fake Upstox and Yahoo. All names, ISINs and prices are made up."""
from datetime import date, datetime, timedelta

import numpy as np
import pandas as pd
import pytest

from tradeos.config import load_settings
from tradeos.data import crosscheck, pipeline, revisions, sessions, upstox_eod
from tradeos.data.nse_masters import parse_equity_list
from tradeos.data.store import Store
from tradeos.data.validate import VERIFIED, ValidationConfig, validate

IST = sessions.IST
SYMS = {"ALPHA": "INE000A01011", "BETA": "INE000B01012", "GAMMA": "INE000C01013"}


@pytest.fixture()
def st(tmp_path):
    st = load_settings()
    st.raw["paths"] = {"data_dir": str(tmp_path / "data"), "reports_dir": str(tmp_path / "reports")}
    object.__setattr__(st, "root", tmp_path)
    Store(st.data_dir).write_table("equity_list", parse_equity_list(
        "SYMBOL,NAME OF COMPANY,SERIES,DATE OF LISTING,PAID UP VALUE,MARKET LOT,ISIN NUMBER,FACE VALUE\n"
        + "".join(f"{s},{s.title()} Limited,EQ,01-Jan-2000,1,1,{i},1\n" for s, i in SYMS.items())))
    return st


def at(day, hh=20, mm=0):
    return datetime.fromisoformat(f"{day}T{hh:02d}:{mm:02d}:00").replace(tzinfo=IST)


def clock(monkeypatch, when):
    monkeypatch.setattr(sessions, "now_ist", lambda: when)
    monkeypatch.setattr(revisions, "now_ist", lambda: when)


class Upstox:
    """History through `official` (a day behind, as the real one), today's candle on the intraday URL."""
    def __init__(self, prices, official, today=None, skip=(), stop_after=None):
        self.prices, self.official, self.today, self.skip = prices, official, today or {}, set(skip)
        self.calls, self.stop_after = [], stop_after

    def request(self, url, params=None, label=""):
        if self.stop_after is not None and len(self.calls) >= self.stop_after:
            raise upstox_eod.upstox.UpstoxError("network down")
        self.calls.append(url)
        isin = url.split("%7C")[1].split("/")[0]
        sym = next(s for s, i in SYMS.items() if i == isin)
        row = lambda d, c: [f"{d}T00:00:00+05:30", c, c * 1.01, c * 0.99, c, 1000, 0]  # noqa: E731
        if "/intraday/" in url:
            rows = [row(d, c) for d, c in self.today.get(sym, {}).items()]
        else:
            hi, lo = url.split("/")[-2], url.split("/")[-1]
            rows = [row(d.date(), float(c)) for d, c in self.prices[sym].items()
                    if lo <= str(d.date()) <= min(hi, self.official) and (sym, str(d.date())) not in self.skip]
        return 200, {"status": "success", "data": {"candles": rows[::-1]}}


def series(start, end, base=100.0):
    days = [pd.Timestamp(d) for d in sessions.load().between(start, end)]
    return pd.Series(base + np.arange(len(days)) * 0.5, index=days)


def prices(end="2026-12-24"):
    return {s: series("2026-11-02", end, 100.0 * (i + 1)) for i, s in enumerate(SYMS)}


def fetch(st, client, end, **kw):
    store = Store(st.data_dir)
    e = date.fromisoformat(end)
    return upstox_eod.fetch_eod(st, store, list(SYMS), e - timedelta(days=5), e, date(2026, 11, 2), client=client, echo=None, **kw)


def stored(st, sym=None):
    d = Store(st.data_dir).read_partitioned("eod")
    return d if sym is None else d[d["symbol"] == sym].set_index("date")["close"]


# ---- calendar ------------------------------------------------------------------------------

def test_calendar_matches_the_number_of_sessions_nse_held():
    cal = sessions.load()
    held = {2018: 246, 2019: 245, 2020: 252, 2021: 248, 2022: 248, 2023: 246, 2024: 249, 2025: 249}
    assert {y: len(cal.between(f"{y}-01-01", f"{y}-12-31")) for y in held} == held
    assert not cal.is_session("2026-12-25") and cal.why_closed("2026-12-25") == "Christmas"
    assert cal.is_session("2025-02-01") and cal.is_special("2025-02-01")       # Budget Saturday
    assert cal.is_session("2022-08-08") and not cal.is_session("2022-08-09")


def test_next_open_is_the_first_session_still_to_open():
    cal = sessions.load()
    assert cal.next_open(at("2026-12-24", 8, 0)) == date(2026, 12, 24)      # before the bell
    assert cal.next_open(at("2026-12-24", 9, 0)) == date(2026, 12, 28)      # Christmas, then a weekend
    assert cal.last_closed(at("2026-12-24", 15, 34)) == date(2026, 12, 23)
    assert cal.last_closed(at("2026-12-24", 15, 35)) == date(2026, 12, 24)


def test_a_late_holiday_can_be_added_and_bad_rows_are_refused(st):
    assert sessions.load(st).is_session("2026-12-29")
    sessions.add(st, "2026-12-29", "closed", "Local elections, Mumbai")
    assert sessions.load(st).why_closed("2026-12-29").startswith("Local elections")
    with pytest.raises(ValueError):
        sessions.add(st, "2026-12-30", "shut", "x")
    sessions.manual_path(st).write_text("date,kind,name,source\n29/12/2026,closed,x,y\n")
    with pytest.raises(ValueError, match="line 2"):
        sessions.load(st)


def test_a_year_without_a_list_never_reports_missing_days(st):
    d = pd.DataFrame({"date": pd.to_datetime(["2031-01-01", "2031-01-10"]).repeat(1), "symbol": "ALPHA", "close": 1.0})
    Store(st.data_dir).upsert_partitioned("eod", d, ["symbol", "date"])
    seen = sessions.check(st)
    assert seen["missing"] == [] and seen["unlisted"] == [2031]


# ---- missed days ---------------------------------------------------------------------------

def test_a_hole_inside_the_history_is_asked_for_again_then_given_up(st, monkeypatch):
    p = prices()
    clock(monkeypatch, at("2026-12-10"))
    fetch(st, Upstox(p, "2026-12-09", skip={("BETA", "2026-11-18")}), "2026-12-09")
    assert pd.Timestamp("2026-11-18") not in stored(st, "BETA").index
    r = fetch(st, Upstox(p, "2026-12-10"), "2026-12-10")
    assert r["gaps_asked"] == 1 and r["gaps_left"] == 0
    assert pd.Timestamp("2026-11-18") in stored(st, "BETA").index

    d = stored(st)
    gone = d[~((d["symbol"] == "GAMMA") & (d["date"] == "2026-11-20"))]
    Store(st.data_dir).write_partitioned("eod", gone)
    for day in ("2026-12-14", "2026-12-14", "2026-12-15", "2026-12-16"):   # twice on one day counts once
        clock(monkeypatch, at(day))
        assert fetch(st, Upstox(p, day, skip={("GAMMA", "2026-11-20")}), day)["gaps_asked"] == 1
    clock(monkeypatch, at("2026-12-17"))
    assert fetch(st, Upstox(p, "2026-12-17", skip={("GAMMA", "2026-11-20")}), "2026-12-17")["gaps_asked"] == 0


def test_a_stopped_run_keeps_what_it_already_fetched(st, monkeypatch):
    clock(monkeypatch, at("2026-12-10"))
    with pytest.raises(upstox_eod.upstox.UpstoxError):
        fetch(st, Upstox(prices(), "2026-12-10", stop_after=2), "2026-12-10")
    assert set(stored(st)["symbol"]) == {"ALPHA", "BETA"}


def test_first_needed_goes_back_to_a_day_only_a_few_stocks_have(st):
    days = pd.DatetimeIndex(sessions.load().between("2026-12-01", "2026-12-18"))
    rows = [{"date": d, "symbol": f"S{i:02d}", "close": 100.0} for d in days for i in range(20)
            if not (str(d.date()) == "2026-12-17" and i > 2) and str(d.date()) != "2026-12-15"]
    Store(st.data_dir).upsert_partitioned("eod", pd.DataFrame(rows), ["symbol", "date"])
    seen = sessions.check(st)
    assert seen["missing"] == ["2026-12-15"] and [p["date"] for p in seen["partial"]] == ["2026-12-17"]
    assert pipeline.first_needed(st, date(2026, 12, 18)) == date(2026, 12, 15)


# ---- provisional prices and the change log -------------------------------------------------

def test_todays_price_is_provisional_and_the_official_one_replaces_and_logs_it(st, monkeypatch):
    p = prices()
    store = Store(st.data_dir)
    clock(monkeypatch, at("2026-12-22"))
    fetch(st, Upstox(p, "2026-12-21"), "2026-12-22")
    official = float(p["ALPHA"]["2026-12-22"])
    up = Upstox(p, "2026-12-21", today={"ALPHA": {"2026-12-22": official + 1.5}})
    t = upstox_eod.fetch_today(st, store, list(SYMS), date(2026, 12, 22), client=up, echo=None)
    assert t["rows"] == 1 and sorted(t["no_candle"]) == ["BETA", "GAMMA"]
    assert stored(st, "ALPHA")["2026-12-22"] == official + 1.5

    clock(monkeypatch, at("2026-12-23"))
    r = fetch(st, Upstox(p, "2026-12-22"), "2026-12-23")
    assert stored(st, "ALPHA")["2026-12-22"] == official
    assert r["readjusted"] == [] and "ALPHA" not in r["full_history"]
    ch = revisions.load(store, "ALPHA")
    assert set(ch["kind"]) == {"finalised"} and set(ch["field"]) == {"open", "high", "low", "close"}
    n = len(revisions.load(store))
    fetch(st, Upstox(p, "2026-12-22"), "2026-12-23")
    assert len(revisions.load(store)) == n         # nothing changed, nothing logged


def test_a_split_is_logged_once_as_readjusted(st, monkeypatch):
    p = prices()
    clock(monkeypatch, at("2026-12-10"))
    fetch(st, Upstox(p, "2026-12-10"), "2026-12-10")
    p["BETA"] = p["BETA"] / 2
    clock(monkeypatch, at("2026-12-11"))
    r = fetch(st, Upstox(p, "2026-12-11"), "2026-12-11")
    assert r["readjusted"] == ["BETA"]
    ch = revisions.load(Store(st.data_dir), "BETA")
    assert len(ch) == 1 and ch["kind"].iloc[0] == "readjusted" and ch["new"].iloc[0] == pytest.approx(0.5)


def test_a_small_rights_adjustment_refetches_the_whole_history(st, monkeypatch):
    p = prices()
    clock(monkeypatch, at("2026-12-10"))
    fetch(st, Upstox(p, "2026-12-10"), "2026-12-10")
    p["GAMMA"] = p["GAMMA"] * 0.994            # below the old 1% limit, but the same on every day
    clock(monkeypatch, at("2026-12-11"))
    assert fetch(st, Upstox(p, "2026-12-11"), "2026-12-11")["readjusted"] == ["GAMMA"]
    assert stored(st, "GAMMA").iloc[0] == pytest.approx(300 * 0.994)


# ---- second source -------------------------------------------------------------------------

def _eod(days, close=100.0, sym="ALPHA"):
    return pd.DataFrame({"date": pd.to_datetime(days), "symbol": sym, "open": close, "high": close + 1, "low": close - 1,
                         "close": close, "volume": 1000, "source": "UPSTOX"})


def _yahoo(days, close=100.0, sym="ALPHA", **kw):
    d = pd.DataFrame({"date": pd.to_datetime(days), "symbol": sym, "open": close, "high": close + 1, "low": close - 1,
                      "close": close, "adj_close": close, "volume": 1000, "dividend": 0.0, "split": 0.0,
                      "fetched_at": pd.Timestamp("2026-12-20")})
    return d.assign(**kw)


def test_a_day_yahoo_missed_is_asked_for_again_with_growing_waits(st):
    store, days = Store(st.data_dir), ["2026-12-14", "2026-12-15", "2026-12-16"]
    store.upsert_partitioned("eod", _eod(days), ["symbol", "date"])
    store.upsert_partitioned("yahoo", _yahoo([days[0], days[2]]), ["symbol", "date"])
    open_ = crosscheck.open_days(store, ["ALPHA"], 0.5)
    assert [str(d.date()) for d in open_["date"]] == ["2026-12-15"]
    today = date(2026, 12, 17)
    assert crosscheck.plan(open_, {}, today) == [(["ALPHA"], date(2026, 12, 15), date(2026, 12, 15))]
    crosscheck.record(store, open_, open_, ["ALPHA"], {"ALPHA": date(2026, 12, 16)}, today)   # Yahoo had nothing
    assert crosscheck.plan(open_, crosscheck.asks(store), today + timedelta(days=1)) == []
    assert crosscheck.plan(open_, crosscheck.asks(store), today + timedelta(days=2))
    crosscheck.record(store, open_, open_, ["ALPHA"], {"ALPHA": date(2026, 12, 16)}, today + timedelta(days=2))
    assert crosscheck.asks(store)["ALPHA"]["tries"] == 2
    new = pd.concat([open_, pd.DataFrame({"symbol": ["ALPHA"], "date": [pd.Timestamp("2026-12-21")]})])
    assert crosscheck.plan(new, crosscheck.asks(store), date(2026, 12, 20))      # a new day never waits


def test_a_disagreeing_price_is_asked_for_again(st):
    store = Store(st.data_dir)
    store.upsert_partitioned("eod", _eod(["2026-12-14"]), ["symbol", "date"])
    store.upsert_partitioned("yahoo", _yahoo(["2026-12-14"], close=103.0), ["symbol", "date"])
    assert len(crosscheck.open_days(store, ["ALPHA"], 0.5)) == 1


def test_a_wrong_low_is_reported_without_undoing_the_verified_close():
    d = ["2026-12-14", "2026-12-15"]
    y = _yahoo(d)
    y.loc[1, "low"] = 90.0
    v = validate(_eod(d), y, None, ValidationConfig()).set_index("date")
    assert (v["status"] == VERIFIED).all()
    assert v["range_ok"].tolist() == [1.0, 0.0]
    assert "Yahoo low differs by -9.09%" in v["reasons"].iloc[1]


def test_run_eod_retries_yahoo_and_fetches_the_same_evening(st, monkeypatch):
    """The whole evening run twice: Yahoo is down the first night, and the second night asks for both days."""
    p = prices()
    monkeypatch.setenv("PRIMARY_EOD_PROVIDER", "UPSTOX")
    monkeypatch.setenv("UPSTOX_ACCESS_TOKEN", "x")
    asked = []

    class Yahoo:
        enabled, up = True, False

        def daily_bars(self, symbols, start, end, progress=None):
            asked.append((tuple(symbols), start, end))
            self.failures = [] if self.up else [(symbols, "timed out")]
            if not self.up:
                return pd.DataFrame()
            frames = [_yahoo([d], float(c), s) for s in symbols for d, c in p[s].items() if start <= d.date() <= end]
            return pd.concat(frames, ignore_index=True)

        def info(self):
            return None
    yahoo = Yahoo()
    real = pipeline.build_providers
    monkeypatch.setattr(pipeline, "build_providers", lambda s: {**real(s), "YAHOO": yahoo})

    def night(day):
        clock(monkeypatch, at(day))
        prev = str(sessions.load().previous(day))
        up = Upstox(p, prev, today={s: {day: float(p[s][day])} for s in SYMS})
        monkeypatch.setattr(upstox_eod, "_client", lambda st: up)
        return pipeline.run_eod(st, symbols=list(SYMS), echo=lambda *_: None)
    first = night("2026-12-22")
    assert first["last_date"] == "2026-12-22" and first["counts"][VERIFIED] == 0
    yahoo.up = True
    second = night("2026-12-23")
    assert second["last_date"] == "2026-12-23"
    assert second["counts"][VERIFIED] == second["rows"]            # last night's days are confirmed too
    assert asked[-1][1] <= date(2026, 12, 22)
