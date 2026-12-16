"""Upstox fundamentals: client headers and errors, parsing each documented shape, point-in-time
public dates, derived rule fields, merging with the manual CSV, and the sync. No network:
responses follow the shapes in Upstox's docs (made-up numbers)."""
from datetime import date

import pandas as pd
import pytest

from tradeos.config import load_settings
from tradeos.data import upstox
from tradeos.data.store import Store
from tradeos.rules import upstox_fundamentals as uf
from tradeos.rules.fundamentals import fundamentals_history, load_fundamentals

YEARS = ["Mar 2026", "Mar 2025", "Mar 2024", "Mar 2023"]          # most recent first, as Upstox sends
QUARTERS = ["Sep 2026", "Jun 2026", "Mar 2026", "Dec 2025"]


def hist(labels, values):
    return [{"period": p, "value": v, "change": "+1.0%"} for p, v in zip(labels, values)]


def bodies(scale=1.0):
    rev = [1331.0 * scale, 1210.0, 1100.0, 1000.0]
    return {
        ("income-statement", "yearly"): {"status": "success", "data": {
            "type": "consolidated", "time_period": "yearly", "units_in": "crore",
            "income_statement": [{"category": "revenue", "history": hist(YEARS, rev)},
                                 {"category": "operating_profit", "history": hist(YEARS, [266.2, 240, 210, 190])},
                                 {"category": "net_profit", "history": hist(YEARS, [172.8, 150, 120, 100])}],
            "full_statement": [{"particular": "Profit After Tax", "history": hist(YEARS, [172.8, 150, 120, 100])}]}},
        ("income-statement", "quarterly"): {"status": "success", "data": {
            "income_statement": [{"category": "revenue", "history": hist(QUARTERS, [360, 340, 330, 320])},
                                 {"category": "net_profit", "history": hist(QUARTERS, [48, 45, 44, 40])}]}},
        ("balance-sheet", None): {"status": "success", "data": {
            "units_in": "crore", "history": [{"total_asset": 5000, "total_liability": 2000, "period": p} for p in YEARS],
            "full_statement": [{"particular": "Equity Capital", "history": [{"period": "Mar 2026", "value": 100}]}]}},
        ("cash-flow", None): {"status": "success", "data": {
            "cash_flow": [{"category": "operating", "history": hist(YEARS, [207.36, 160, 130, 90])},
                          {"category": "investing", "history": hist(YEARS, [-50, -40, -30, -20])}]}},
        ("share-holdings", None): {"status": "success", "data": [
            {"category": "promoters", "history": hist(QUARTERS, [50.5, 50.0, 50.0, 49.0])},
            {"category": "fii", "history": hist(QUARTERS, [20.0, 21.0, 21.0, 22.0])},
            {"category": "mutual_funds", "history": hist(QUARTERS, [10.0, 9.0, 9.0, 8.0])},
            {"category": "other_dii", "history": hist(QUARTERS, [5.0, 5.0, 5.0, 5.0])},
            {"category": "retail_and_other", "history": hist(QUARTERS, [14.5, 15.0, 15.0, 16.0])}]},
        ("key-ratios", None): {"status": "success", "data": [
            {"name": "P/E", "company_value": "25.00", "sector_value": "20.1"},
            {"name": "P/B", "company_value": "4.2", "sector_value": "3.0"},
            {"name": "ROE", "company_value": "18.5%", "sector_value": "15"},
            {"name": "ROCE", "company_value": "21", "sector_value": "-"},
            {"name": "EV/EBITDA", "company_value": "14.0", "sector_value": "12"}]},
        ("corporate-actions", None): {"status": "success", "data": [
            {"name": "Dividend", "expiry_date": "14 Aug 2025", "amount": 5.5, "ratio": None,
             "event_details": [{"name": "Dividend type", "value": "Final"}]}]},
        ("profile", None): {"status": "success", "data": {
            "company_profile": "Makes things.", "sector": "Industrials",
            "sector_market_cap_inr": {"value": 123456.7, "unit": "crore", "formatted": "1,23,456.70 Cr"}}},
    }


class FakeClient:
    def __init__(self, scale=1.0, empty_consolidated=False):
        self.calls = []
        self.b = bodies(scale)
        self.empty_consolidated = empty_consolidated

    def get(self, isin, path, params=None):
        params = params or {}
        self.calls.append((isin, path, dict(params)))
        if self.empty_consolidated and params.get("type") == "consolidated":
            return 200, {"status": "success", "data": {"income_statement": [], "history": [], "cash_flow": []}}
        return 200, self.b[(path, params.get("time_period") if path == "income-statement" else None)]


@pytest.fixture()
def st(tmp_path):
    st = load_settings()
    st.raw["paths"] = {"data_dir": str(tmp_path / "data"), "reports_dir": str(tmp_path / "reports")}
    object.__setattr__(st, "root", tmp_path)
    store = Store(st.data_dir)
    store.write_table("equity_list", pd.DataFrame({"symbol": ["ACME", "BETA"], "company": ["Acme", "Beta"],
                                                   "isin": ["INE000A01011", "INE000B01011"]}))
    return st


# ---- client -----------------------------------------------------------------------------------

class Resp:
    def __init__(self, status, body):
        self.status_code, self._body, self.text = status, body, str(body)

    def json(self):
        if isinstance(self._body, str):
            raise ValueError
        return self._body


class Session:
    def __init__(self, answers):
        self.headers, self.answers, self.urls = {}, list(answers), []

    def get(self, url, params=None, timeout=None):
        self.urls.append((url, params))
        return self.answers.pop(0)


class NoWait:
    def wait(self):
        pass


def test_client_sends_browser_user_agent_and_bearer_token_and_retries_429():
    s = Session([Resp(429, {"status": "error"}), Resp(200, {"status": "success", "data": []})])
    c = upstox.UpstoxClient("tok123", limiter=NoWait(), session=s, sleep=lambda x: None)
    status, body = c.get("INE002A01018", "key-ratios")
    assert status == 200 and len(s.urls) == 2
    assert s.urls[0][0] == "https://api.upstox.com/v2/fundamentals/INE002A01018/key-ratios"
    assert s.headers["Authorization"] == "Bearer tok123" and "Mozilla" in s.headers["User-Agent"]


def test_client_stops_on_bad_token_and_explains_cloudflare_block():
    c = upstox.UpstoxClient("t", limiter=NoWait(), session=Session([Resp(401, {"status": "error"})]))
    with pytest.raises(upstox.UpstoxAuthError):
        c.get("X", "profile")
    c = upstox.UpstoxClient("t", limiter=NoWait(), session=Session([Resp(403, "error code: 1010")]))
    with pytest.raises(upstox.UpstoxError, match="1010"):
        c.get("X", "profile")
    with pytest.raises(upstox.UpstoxAuthError):
        upstox.UpstoxClient("")


# ---- parsing ----------------------------------------------------------------------------------

def rec(endpoint, body, day="2026-12-16"):
    return {"symbol": "ACME", "isin": "I", "endpoint": endpoint, "basis": "consolidated",
            "fetched_at": f"{day}T18:00:00", "status": 200, "body": body}


def test_parses_every_documented_shape():
    b = bodies()
    inc = pd.DataFrame(uf.parse_record(rec("income_yearly", b[("income-statement", "yearly")])))
    assert set(inc["item"]) == {"revenue", "operating_profit", "net_profit", "fs_profit_after_tax"}
    assert inc["period"].min() == pd.Timestamp("2023-03-31") and len(inc) == 16
    bal = pd.DataFrame(uf.parse_record(rec("balance_sheet", b[("balance-sheet", None)])))
    assert {"total_asset", "total_liability", "fs_equity_capital"} <= set(bal["item"])
    sh = pd.DataFrame(uf.parse_record(rec("share_holdings", b[("share-holdings", None)])))
    assert sh["period"].nunique() == 4 and "promoters" in set(sh["item"])
    kr = {r["item"]: r["value"] for r in uf.parse_record(rec("key_ratios", b[("key-ratios", None)]))}
    assert kr["pe"] == 25.0 and kr["roe"] == 18.5 and kr["ev_ebitda"] == 14.0 and "sector_roce" not in kr
    prof = uf.parse_record(rec("profile", b[("profile", None)]))
    assert prof[0]["item"] == "sector_market_cap_cr"
    assert uf.period_end("Mar-26") == pd.Timestamp("2026-03-31") and uf.period_end("Dec 2025") == pd.Timestamp("2025-12-31")


def test_public_date_uses_lodr_deadline_or_first_seen():
    far = pd.Timestamp("2030-01-01")
    assert uf.public_date("income_yearly", pd.Timestamp("2026-03-31"), far) == pd.Timestamp("2026-05-30")
    assert uf.public_date("income_quarterly", pd.Timestamp("2026-09-30"), far) == pd.Timestamp("2026-11-14")
    assert uf.public_date("income_quarterly", pd.Timestamp("2026-03-31"), far) == pd.Timestamp("2026-05-30")
    assert uf.public_date("share_holdings", pd.Timestamp("2026-09-30"), far) == pd.Timestamp("2026-10-21")
    assert uf.public_date("income_quarterly", pd.Timestamp("2026-09-30"), pd.Timestamp("2026-10-20")) == pd.Timestamp("2026-10-20")
    assert uf.public_date("key_ratios", pd.Timestamp("2026-12-16"), pd.Timestamp("2026-12-16")) == pd.Timestamp("2026-12-16")


# ---- sync, facts and rule fields --------------------------------------------------------------

def test_sync_saves_raw_files_and_builds_point_in_time_rows(st):
    r = uf.sync(st, symbols=["ACME"], client=FakeClient(), progress=None, today=date(2026, 12, 16))
    assert r["fetched"] == ["ACME"] and not r["errors"]
    store = Store(st.data_dir)
    files = sorted(p.name for p in (store.raw / "upstox" / "ACME" / "2026-12-16").glob("*.json"))
    assert len(files) == len(upstox.ENDPOINTS)
    rows = uf.load_rows(store)
    last = rows.iloc[-1]
    assert last["fund_as_of"] == pd.Timestamp("2026-12-16")
    assert last["sales_growth_3y"] == pytest.approx(10.0, abs=0.01)     # 1000 -> 1331 over 3 years
    assert last["profit_growth_3y"] == pytest.approx(20.0, abs=0.01)    # 100 -> 172.8
    assert last["sales_growth_1y"] == pytest.approx(10.0, abs=0.01)
    assert last["operating_margin_pct"] == pytest.approx(20.0, abs=0.01)
    assert last["cfo_to_profit"] == pytest.approx(1.2, abs=0.01)
    assert last["promoter_holding_pct"] == 50.5 and last["promoter_change_qoq"] == pytest.approx(0.5)
    assert last["fii_change_qoq"] == pytest.approx(-1.0) and last["dii_holding_pct"] == 15.0
    assert last["sales_growth_qoq"] == pytest.approx(5.88, abs=0.01)
    assert pd.isna(last["sales_growth_yoy_q"])                          # needs a 5th quarter
    assert last["pe"] == 25.0 and last["roe"] == 18.5 and last["peg"] == pytest.approx(1.25)
    # Point in time: the Mar 2026 annual numbers were public from 30 May 2026, not before.
    before = rows[rows["fund_as_of"] < pd.Timestamp("2026-05-30")].iloc[-1]
    assert pd.isna(before["sales_growth_3y"]) and pd.isna(before["pe"])
    # Ratios expire after 45 days with no new snapshot.
    facts = store.read_table(uf.FACTS)
    assert pd.isna(uf.fields_known(facts, pd.Timestamp("2027-03-01"))["pe"])
    assert rows["fund_as_of"].max() == pd.Timestamp("2026-12-16")  # expiry day after the last fetch is not a row yet


def test_falls_back_to_standalone_when_consolidated_is_empty(st):
    c = FakeClient(empty_consolidated=True)
    uf.sync(st, symbols=["ACME"], client=c, progress=None, today=date(2026, 12, 16))
    types = [p.get("type") for _, path, p in c.calls if path == "income-statement"]
    assert types == ["consolidated", "standalone", "consolidated", "standalone"]
    assert uf.load_rows(Store(st.data_dir)).iloc[-1]["sales_growth_3y"] == pytest.approx(10.0, abs=0.01)


def test_later_fetch_keeps_first_seen_and_skips_recent_stocks(st):
    uf.sync(st, symbols=["ACME"], client=FakeClient(), progress=None, today=date(2026, 12, 10))
    todo, missing = uf.plan(st, ["ACME", "BETA", "NOPE"], None, 7, today=date(2026, 12, 16))
    assert [s for s, _ in todo] == ["ACME", "BETA"] and missing == ["NOPE"]   # explicit symbols always fetched
    # Default targets come from the watchlist/portfolio/Nifty 500; with a watchlist entry only:
    Store(st.data_dir).write_table("watchlist", pd.DataFrame({"symbol": ["ACME", "BETA"], "status": ["active", "active"]}))
    todo, _ = uf.plan(st, None, None, 7, today=date(2026, 12, 16))
    assert [s for s, _ in todo] == ["BETA"]                                   # ACME fetched 6 days ago
    uf.sync(st, symbols=["ACME"], client=FakeClient(scale=1.1), progress=None, today=date(2026, 12, 16))
    facts = Store(st.data_dir).read_table(uf.FACTS)
    f = facts[(facts["item"] == "revenue") & (facts["endpoint"] == "income_yearly") & (facts["period"] == pd.Timestamp("2026-03-31"))]
    assert len(f) == 1 and f["value"].iloc[0] == pytest.approx(1464.1)       # restated number wins
    assert f["first_seen"].iloc[0] == pd.Timestamp("2026-12-10")
    # Rebuilding from the saved files gives the same facts.
    uf.update_facts(st)
    again = Store(st.data_dir).read_table(uf.FACTS)
    assert len(again) == len(facts)


# ---- merging with the manual CSV --------------------------------------------------------------

def test_rule_fields_merge_upstox_with_manual_csv(st):
    uf.sync(st, symbols=["ACME"], client=FakeClient(), progress=None, today=date(2026, 12, 16))
    store = Store(st.data_dir)
    pd.DataFrame([
        {"symbol": "ACME", "as_of": "2026-12-01", "roe": 30.0, "debt_equity": 0.3, "promoter_pledge_pct": 0.0,
         "pe": 40.0, "pe_5y_avg": 50.0},
        {"symbol": "BETA", "as_of": "2026-11-01", "roe": 12.0},
    ]).to_csv(store.manual / "fundamentals.csv", index=False)
    live = load_fundamentals(st).set_index("symbol")
    a = live.loc["ACME"]
    assert a["roe"] == 18.5 and a["pe"] == 25.0                 # Upstox snapshot (16 Dec) is newer than the CSV
    assert a["debt_equity"] == 0.3 and a["promoter_pledge_pct"] == 0.0   # only the CSV has these
    assert a["pe_vs_5y_avg"] == pytest.approx(0.5)              # Upstox P/E over your 5-year average
    assert live.loc["BETA", "roe"] == 12.0
    hist = fundamentals_history(st)
    on = hist[(hist["symbol"] == "ACME") & (hist["fund_as_of"] == pd.Timestamp("2026-12-01"))].iloc[0]
    assert on["roe"] == 30.0 and on["promoter_holding_pct"] == 50.5   # CSV newest on that day; Upstox fills the rest


def test_manual_only_behaviour_is_unchanged(st):
    store = Store(st.data_dir)
    pd.DataFrame([{"symbol": "ACME", "as_of": "2026-01-01", "roe": 10.0},
                  {"symbol": "ACME", "as_of": "2026-06-01", "roe": 20.0}]).to_csv(store.manual / "fundamentals.csv", index=False)
    assert load_fundamentals(st).iloc[0]["roe"] == 20.0
    assert len(fundamentals_history(st)) == 2


def test_daily_skips_without_token(st, monkeypatch, capsys):
    from tradeos.cli_extra import upstox_daily
    monkeypatch.delenv("UPSTOX_ACCESS_TOKEN", raising=False)
    upstox_daily(st)
    assert "skipped" in capsys.readouterr().out


# ---- daily candles (primary prices) -----------------------------------------------------------

from tradeos.data import upstox_eod  # noqa: E402
from tradeos.data.validate import VERIFIED, ValidationConfig, validate  # noqa: E402


class CandleClient:
    """Serves daily candles for ACME from a price table; `factor` divides every price (a split)."""
    def __init__(self, closes: dict[str, float], factor=1.0):
        self.closes, self.factor, self.urls = closes, factor, []

    def request(self, url, params=None, label=""):
        self.urls.append(url)
        if url.endswith("/v2/news"):
            return 200, {"status": "success", "data": {"NSE_EQ|INE000A01011": [
                {"heading": "Acme wins order", "summary": "s", "article_link": "https://www.example.com/a",
                 "published_time": 1765900000000, "thumbnail": ""}]}, "metadata": {"page": {"total_pages": 1}}}
        parts = url.split("/")
        hi, lo = parts[-2], parts[-1]
        rows = [[f"{d}T00:00:00+05:30", c / self.factor, c / self.factor * 1.01, c / self.factor * 0.99, c / self.factor, 1000, 0]
                for d, c in self.closes.items() if lo <= d <= hi]
        return 200, {"status": "success", "data": {"candles": rows[::-1]}}   # newest first, as Upstox sends


def closes(days, start=100.0):
    return {str(d.date()): start + i for i, d in enumerate(days)}


def test_candles_url_and_chunks_by_decade():
    c = CandleClient({"2010-01-04": 10.0, "2024-01-01": 20.0})
    got, err = upstox.daily_candles(c, "INE000A01011", date(2005, 1, 1), date(2026, 12, 15))
    assert err is None and [g[4] for g in got] == [10.0, 20.0]
    assert c.urls[0] == "https://api.upstox.com/v3/historical-candle/NSE_EQ%7CINE000A01011/days/1/2026-12-15/2016-12-18"
    assert len(c.urls) == 3


def test_first_upstox_fetch_replaces_old_nse_rows_and_later_runs_are_incremental(st):
    store = Store(st.data_dir)
    days = pd.bdate_range("2026-11-02", "2026-12-15")
    store.upsert_partitioned("eod", pd.DataFrame({"date": days[:5], "symbol": "ACME", "open": 1, "high": 1, "low": 1,
                                                  "close": 1.0, "volume": 1, "source": "NSE"}), ["symbol", "date"])
    c = CandleClient(closes(days))
    r = upstox_eod.fetch_eod(st, store, ["ACME"], date(2026, 12, 1), date(2026, 12, 10), date(2026, 11, 1),
                             client=c, echo=None)
    assert r["full_history"] == ["ACME"]
    eod = store.read_partitioned("eod", symbols=["ACME"])
    assert (eod["source"] == "UPSTOX").all() and eod["date"].min() == days[0] and eod["close"].iloc[0] == 100.0
    r = upstox_eod.fetch_eod(st, store, ["ACME"], date(2026, 12, 11), date(2026, 12, 15), date(2026, 11, 1),
                             client=c, echo=None)
    assert r["full_history"] == [] and r["readjusted"] == []
    assert c.urls[-1].endswith("/2026-12-15/2026-11-30")       # last stored day minus 10 days of overlap
    assert store.read_partitioned("eod", symbols=["ACME"])["date"].max() == pd.Timestamp("2026-12-15")


def test_split_detected_from_overlap_refetches_whole_history(st):
    store = Store(st.data_dir)
    days = pd.bdate_range("2026-11-02", "2026-12-15")
    upstox_eod.fetch_eod(st, store, ["ACME"], date(2026, 11, 2), date(2026, 12, 10), date(2026, 11, 1),
                         client=CandleClient(closes(days)), echo=None)
    r = upstox_eod.fetch_eod(st, store, ["ACME"], date(2026, 12, 11), date(2026, 12, 15), date(2026, 11, 1),
                             client=CandleClient(closes(days), factor=2.0), echo=None)
    assert r["readjusted"] == ["ACME"]
    eod = store.read_partitioned("eod", symbols=["ACME"]).sort_values("date")
    assert eod["close"].iloc[0] == 50.0 and len(eod) == len(days)   # every day now on the new basis


def test_upstox_rows_get_no_split_factor_and_are_checked_against_yahoo_adjusted_close():
    d = pd.to_datetime(["2026-12-10", "2026-12-11"])
    rows = pd.DataFrame({"date": d, "symbol": "ACME", "open": 50.0, "high": 51.0, "low": 49.0, "close": 50.0,
                         "volume": 10, "source": "UPSTOX"})
    # Yahoo fetched after a 2:1 split on 11 Dec serves 50 for both days (adjusted), with the split marked.
    yahoo = pd.DataFrame({"date": d, "symbol": "ACME", "close": 50.0, "split": [0.0, 2.0],
                          "fetched_at": pd.Timestamp("2026-12-12")})
    actions = pd.DataFrame({"symbol": ["ACME"], "kind": ["split"], "ex_date": ["2026-12-11"], "value": [2.0]})
    v = validate(rows, yahoo, actions, ValidationConfig())
    assert (v["status"] == VERIFIED).all() and (v["split_factor"] == 1.0).all()


def test_news_from_upstox_is_tagged_with_the_stock(st):
    from tradeos.news.store import upstox_news
    items, errors = upstox_news(st, ["ACME"], client=CandleClient({}))
    assert not errors and items[0]["symbols"] == ["ACME"] and items[0]["source"] == "example.com"
    assert items[0]["provider"] == "upstox" and items[0]["published"].startswith("2025-12-16")
