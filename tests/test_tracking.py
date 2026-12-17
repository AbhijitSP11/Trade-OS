"""Portfolio daily tracking: switching it on/off, when it is due, recording today's Upstox close,
holidays, and the API. No network: a fake client answers like Upstox's documented endpoints.
All names, ISINs and numbers are made up."""
from datetime import datetime
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient

from tradeos.api import create_app
from tradeos.config import load_settings
from tradeos.data.nse_masters import parse_equity_list
from tradeos.data.store import Store
from tradeos.portfolio import tracking

IST = ZoneInfo("Asia/Kolkata")
TODAY = "2026-12-17"          # a Thursday


class FakeUpstox:
    """Historical daily candles up to yesterday, and today's candle on the intraday endpoint."""
    def __init__(self, today_close: dict[str, float] | None, closes: dict[str, pd.Series]):
        self.today_close, self.closes, self.urls = today_close, closes, []
        self.isin_sym = {"INE000A01011": "ALPHA", "INE000B01012": "BETA"}

    def request(self, url, params=None, label=""):
        self.urls.append(url)
        isin = url.split("%7C")[1].split("/")[0]
        sym = self.isin_sym[isin]
        if "/intraday/" in url:
            if not self.today_close:
                return 200, {"status": "success", "data": {"candles": []}}
            c = self.today_close[sym]
            return 200, {"status": "success", "data": {"candles": [
                [f"{TODAY}T00:00:00+05:30", c, c * 1.02, c * 0.97, c, 5_000_000, 0]]}}
        hi, lo = url.split("/")[-2], url.split("/")[-1]
        s = self.closes[sym]
        rows = [[f"{d.date()}T00:00:00+05:30", v, v * 1.01, v * 0.99, v, 1_000_000, 0]
                for d, v in s.items() if lo <= str(d.date()) <= hi]
        return 200, {"status": "success", "data": {"candles": rows[::-1]}}


@pytest.fixture()
def st(tmp_path):
    st = load_settings()
    st.raw["paths"] = {"data_dir": str(tmp_path / "data"), "reports_dir": str(tmp_path / "reports")}
    object.__setattr__(st, "root", tmp_path)
    store = Store(st.data_dir)
    store.write_table("equity_list", parse_equity_list(
        "SYMBOL,NAME OF COMPANY,SERIES,DATE OF LISTING,PAID UP VALUE,MARKET LOT,ISIN NUMBER,FACE VALUE\n"
        "ALPHA,Alpha Motors Limited,EQ,01-Jan-2000,1,1,INE000A01011,1\n"
        "BETA,Beta Bank Limited,EQ,01-Jan-2000,1,1,INE000B01012,1\n"))
    return st


def history():
    days = pd.bdate_range("2025-10-01", "2026-12-16")
    return {"ALPHA": pd.Series(100 * np.exp(np.arange(len(days)) * 0.001), index=days),
            "BETA": pd.Series(np.full(len(days), 50.0), index=days)}


def at(hh, mm, day=TODAY):
    return datetime.fromisoformat(f"{day}T{hh:02d}:{mm:02d}:00").replace(tzinfo=IST)


def test_track_on_off_needs_an_isin(st):
    tracking.set_tracking(st, "alpha", True)
    assert tracking.tracked(st)["ALPHA"]["isin"] == "INE000A01011"
    with pytest.raises(ValueError, match="no ISIN"):
        tracking.set_tracking(st, "NOPE", True)
    tracking.set_tracking(st, "ALPHA", False)
    assert tracking.tracked(st) == {}


def test_due_only_on_weekdays_after_the_close_and_once(st):
    assert tracking.due(st, at(16, 0))[1] == "nothing tracked"
    tracking.set_tracking(st, "ALPHA", True)
    assert tracking.due(st, at(15, 0)) == (False, "waiting for 15:45")
    assert tracking.due(st, at(16, 0, "2026-12-19"))[1] == "weekend"
    assert tracking.due(st, at(15, 46))[0]
    tracking._save_run(st, {"market_date": TODAY, "status": "ok"})
    assert tracking.due(st, at(18, 0))[1] == "already ran today"


def test_run_records_todays_close_and_writes_it_to_eod(st):
    tracking.set_tracking(st, "ALPHA", True, today=pd.Timestamp("2026-12-10").date())
    tracking.set_tracking(st, "BETA", True)
    h = history()
    c = FakeUpstox({"ALPHA": float(h["ALPHA"].iloc[-1]) * 1.06, "BETA": 50.0}, h)
    r = tracking.run(st, now=at(16, 0), client=c, echo=None)
    assert r["status"] == "ok" and sorted(r["recorded"]) == ["ALPHA", "BETA"]
    assert any("/intraday/NSE_EQ%7CINE000A01011/days/1" in u for u in c.urls)
    rows = tracking.history(st).set_index("symbol")
    a = rows.loc["ALPHA"]
    assert str(a["date"].date()) == TODAY and a["day_pct"] == pytest.approx(6.0)
    assert "Up 6.0% today" in a["notes"] and "Volume 5.0x" in a["notes"]
    assert a["since_tracking_pct"] > 6       # measured from the close before tracking began (9 Dec)
    eod = Store(st.data_dir).read_partitioned("eod", symbols=["ALPHA"])
    assert eod["date"].max() == pd.Timestamp(TODAY) and (eod["source"] == "UPSTOX").all()
    # second run the same day is not due; forced, it replaces (no duplicate rows)
    assert not tracking.due(st, at(17, 0))[0]
    tracking.run(st, now=at(17, 0), client=c, force=True, echo=None)
    assert len(tracking.history(st)) == 2
    s = tracking.summary(st, now=at(17, 0))
    assert s["state"] == "already ran today" and s["stocks"][0]["latest"]["date"] == TODAY


def test_holiday_and_market_open_are_not_recorded(st):
    tracking.set_tracking(st, "ALPHA", True)
    r = tracking.run(st, now=at(16, 0), client=FakeUpstox(None, history()), echo=None)
    assert r["status"] == "no_session" and tracking.history(st).empty
    r = tracking.run(st, now=at(11, 0), client=FakeUpstox({"ALPHA": 1.0}, history()), force=True, echo=None)
    assert r["status"] == "skipped" and "still open" in r["message"]


def test_no_token_is_reported(st, monkeypatch):
    monkeypatch.delenv("UPSTOX_ACCESS_TOKEN", raising=False)
    tracking.set_tracking(st, "ALPHA", True)
    r = tracking.run(st, now=at(16, 0), echo=None)
    assert r["status"] == "error" and "UPSTOX_ACCESS_TOKEN" in r["message"]
    assert tracking.last_run(st)["status"] == "error"


def test_api_toggle_and_summary(st):
    c = TestClient(create_app(st))
    r = c.post("/api/portfolio/tracking/ALPHA", json={"on": True})
    assert r.status_code == 200 and r.json()["stocks"][0]["symbol"] == "ALPHA"
    assert c.post("/api/portfolio/tracking/NOPE", json={"on": True}).status_code == 400
    assert c.get("/api/portfolio/tracking").json()["run_after"] == "15:45"
    assert c.get("/api/portfolio/tracking/ALPHA").json()["rows"] == []
    assert c.post("/api/portfolio/tracking/ALPHA", json={"on": False}).json()["stocks"] == []


def test_schedule_command_is_a_weekday_task(st):
    cmd = tracking.schedule_command(st, exe=r"C:\py\Scripts\tradeos.exe")
    assert cmd[:2] == ["schtasks", "/Create"] and "MON,TUE,WED,THU,FRI" in cmd and "15:45" in cmd
    assert cmd[cmd.index("/TR") + 1] == '"C:\\py\\Scripts\\tradeos.exe" track-run'
