"""News feed: Zerodha Pulse / NSE RSS parsing, name matching, market-hours polling, alerts, journal context.
All feeds are mocked: the sandbox cannot reach them."""
import json
from datetime import datetime, timezone

import pandas as pd
import pytest

from tradeos.alerts import inbox
from tradeos.config import load_settings
from tradeos.data.store import Store
from tradeos.journal.store import Context, log_signal
from tradeos.news import poll
from tradeos.news.analysis import NameMatcher, norm
from tradeos.news.sources import parse_nse_rss, parse_rss, parse_time
from tradeos.news.store import add_alias, aliases, fetch_news, news_alerts, news_at, news_view, signal_news, universe_names

NIFTY = """Company Name,Industry,Symbol,Series,ISIN Code
Titan Company Ltd.,Consumer Durables,TITAN,EQ,INE280A01028
Infosys Ltd.,Information Technology,INFY,EQ,INE009A01021
Reliance Industries Ltd.,Oil Gas & Consumable Fuels,RELIANCE,EQ,INE002A01018
Larsen & Toubro Ltd.,Construction,LT,EQ,INE018A01030
Trent Ltd.,Consumer Services,TRENT,EQ,INE849A01020
Bajaj Finserv Ltd.,Financial Services,BAJAJFINSV,EQ,INE918I01026
"""

PULSE = """<?xml version="1.0" encoding="UTF-8"?><rss version="2.0"><channel><title>Pulse by Zerodha</title>
<item><title>Titan shares surge after strong Q3 profit beat</title>
<link>https://www.ndtvprofit.com/markets/titan-q3-123#publisher=newsstand</link>
<description>Jewellery demand</description><pubDate>{t1}</pubDate></item>
<item><title>Larsen and Toubro bags mega order in West Asia</title><link>https://www.thehindu.com/business/lt-order</link>
<pubDate>{t1}</pubDate></item>
<item><title>Infosys faces probe; stock falls</title><link>https://economictimes.com/infy-probe</link><pubDate>{t1}</pubDate></item>
<item><title>Monsoon update for farmers</title><link>https://x.example/monsoon</link><pubDate>{t1}</pubDate></item>
</channel></rss>"""

NSE = """<?xml version="1.0"?><rss version="2.0"><channel><title>Announcements</title>
<item><title>Trent Limited</title><link/><description>Trent Limited has informed the Exchange about the board meeting |SUBJECT: Board Meeting Intimation</description>
<pubDate>{t2}</pubDate></item>
<item><title>Some Unlisted Fund</title><link/><description>NAV declared |SUBJECT: Declaration of NAV</description><pubDate>{t2}</pubDate></item>
</channel></rss>"""


@pytest.fixture()
def st(tmp_path):
    st = load_settings()
    st.raw["paths"] = {"data_dir": str(tmp_path / "data"), "reports_dir": str(tmp_path / "reports")}
    st.raw["news"] = {"enable_business_standard": False, "enable_gdelt": False}
    object.__setattr__(st, "root", tmp_path)
    store = Store(st.data_dir)
    (store.manual / "ind_nifty500list.csv").write_text(NIFTY)
    store.write_table("watchlist", pd.DataFrame({"symbol": ["TITAN", "INFY"], "status": ["active", "active"]}))
    return st


def feeds(now: datetime):
    t1 = now.strftime("%a, %d %b %Y %H:%M:%S +0000")
    t2 = now.astimezone(poll.IST).strftime("%d-%b-%Y %H:%M:%S")
    return {"pulse": lambda: (parse_rss(PULSE.format(t1=t1), "pulse"), []),
            "nse": lambda: (parse_nse_rss(NSE.format(t2=t2), "announcements"), [])}


def test_parse_pulse_and_nse():
    items = parse_rss(PULSE.format(t1="Fri, 18 Dec 2026 00:00:01 +0530"), "pulse")
    assert items[0]["source"] == "ndtvprofit.com" and items[0]["url"].endswith("titan-q3-123")  # tracking tag dropped
    assert items[0]["published"] == "2026-12-17T18:30+00:00"
    nse = parse_nse_rss(NSE.format(t2="17-Dec-2026 09:46:00"), "announcements")
    assert nse[0]["title"] == "Trent Limited: Board Meeting Intimation" and nse[0]["company"] == "Trent Limited"
    assert nse[0]["published"] == "2026-12-17T04:16+00:00"       # IST without a zone
    assert nse[0]["url"] != nse[1]["url"]                         # empty links still give distinct ids
    assert parse_time("garbage") is None


def test_matcher_variants_fuzzy_and_longest_wins():
    m = NameMatcher({"RELIANCE": "Reliance Industries Limited", "RPOWER": "Reliance Power Limited",
                     "LT": "Larsen & Toubro Limited", "BAJAJFINSV": "Bajaj Finserv Limited", "BSE": "BSE Limited",
                     "SUNPHARMA": "Sun Pharmaceutical Industries Limited", "TRENT": "Trent Limited"},
                    aliases={"Westside": "TRENT"})
    assert m.match("Reliance Power shares jump 10%") == ["RPOWER"]
    assert m.match("RIL and L&T lead the Sensex") == ["RELIANCE", "LT"]
    assert m.match("Larsen and Toubro wins order") == ["LT"]
    assert m.match("Bajaj Finserve Q3 numbers") == ["BAJAJFINSV"]            # fuzzy
    assert m.match("Sun Pharma recalls drug") == ["SUNPHARMA"]               # Pharmaceuticals -> Pharma
    assert m.match("BSE Sensex falls 500 points") == []                       # market word, not the company
    assert m.match("BSE shares hit a record") == ["BSE"]
    assert m.match("Westside opens 20 stores") == ["TRENT"]                   # your alias
    assert m.company("Trent Limited") == "TRENT" and norm("Dr. Reddy's & Co") == "dr reddy and co"


def test_fetch_matches_nifty500_and_tracks_portfolio(st):
    now = datetime.now(timezone.utc)
    r = fetch_news(st, mode="quick", fetchers=feeds(now))
    assert r["errors"] == [] and r["universe"] >= 6
    got = {x["symbol"] for x in r["new_rows"]}
    assert got == {"TITAN", "LT", "INFY", "TRENT"}                            # LT and TRENT are not watched, still stored
    assert fetch_news(st, mode="quick", fetchers=feeds(now))["new"] == 0      # same links not stored twice
    tracked = news_view(st, scope="tracked")
    assert {i["symbol"] for i in tracked["items"]} == {"TITAN", "INFY"} and all(i["tracked"] for i in tracked["items"])
    allv = news_view(st)
    assert len(allv["items"]) == 4 and "Construction" in allv["filters"]["sectors"]
    assert [i["symbol"] for i in news_view(st, sector="Construction")["items"]] == ["LT"]
    assert [i["symbol"] for i in news_view(st, sentiment="negative")["items"]] == ["INFY"]
    one = news_view(st, "titan")
    assert one["items"][0]["sentiment_label"] == "positive" and one["sector"] == "Consumer Durables"
    names, sectors = universe_names(st)
    assert names["LT"] == "Larsen & Toubro Ltd." and sectors["TRENT"] == "Consumer Services"


def test_full_mode_uses_tracked_only_sources(st):
    now = datetime.now(timezone.utc)
    seen = {}

    def fake_gdelt(names):
        seen["names"] = names
        return [{"title": "Titan record sales", "url": "https://g/1", "source": "g.in", "published": now.isoformat(), "provider": "gdelt"}], []
    st.raw["news"]["enable_gdelt"] = True
    r = fetch_news(st, mode="full", fetchers={**feeds(now), "gdelt": fake_gdelt})
    assert seen["names"] == ["Infosys", "Titan"] and r["new"] == 5
    fetch_news(st, mode="quick", fetchers={"pulse": lambda: ([], ["Zerodha Pulse pulse: 503"]), "nse": lambda: ([], [])})


def test_market_hours_and_poll(st):
    ist = poll.IST
    assert poll.in_market_hours(st, datetime(2026, 12, 17, 10, 0, tzinfo=ist))[0]
    assert not poll.in_market_hours(st, datetime(2026, 12, 17, 9, 0, tzinfo=ist))[0]
    assert not poll.in_market_hours(st, datetime(2026, 12, 17, 15, 45, tzinfo=ist))[0]
    assert poll.in_market_hours(st, datetime(2026, 12, 19, 11, 0, tzinfo=ist))[1] == "weekend"
    assert poll.in_market_hours(st, datetime(2026, 12, 25, 11, 0, tzinfo=ist))[1] == "market holiday (Christmas)"
    st.raw["news"]["holidays"] = ["2026-12-22"]   # a day you add yourself
    assert poll.in_market_hours(st, datetime(2026, 12, 22, 11, 0, tzinfo=ist))[1] == "market holiday"
    t = datetime(2026, 12, 17, 10, 0, tzinfo=ist).astimezone(timezone.utc)
    r = poll.poll_once(st, now=t, fetchers=feeds(t), notify=False)
    assert r["ran"] and r["new"] == 4
    again = poll.poll_once(st, now=t.replace(minute=t.minute + 5), fetchers=feeds(t), notify=False)
    assert not again["ran"] and "polled 5 min ago" in again["reason"]
    later = datetime(2026, 12, 17, 10, 15, tzinfo=ist).astimezone(timezone.utc)
    assert poll.poll_once(st, now=later, fetchers=feeds(t), notify=False)["ran"]
    # the negative INFY headline went to the inbox from the poll
    assert any(i["source"] == "news" and i["symbol"] == "INFY" for i in inbox.inbox(st))


def test_watch_loop_stops_after_close(st):
    ist = poll.IST
    clock = iter([datetime(2026, 12, 17, 15, 20, tzinfo=ist), datetime(2026, 12, 17, 15, 40, tzinfo=ist)])
    lines = []
    st.raw["news"]["enable_pulse"] = st.raw["news"]["enable_nse"] = False
    assert poll.watch(st, echo=lines.append, sleep=lambda s: None, clock=lambda: next(clock)) == 1
    assert "stopping" in lines[-1]


def test_news_alerts_negative_and_volume(st):
    now = datetime.now(timezone.utc)
    fetch_news(st, mode="quick", fetchers=feeds(now))
    burst = [{"title": f"Titan update number {i} on jewellery", "url": f"https://t/{i}", "source": "t.in",
              "published": now.isoformat(), "provider": "pulse"} for i in range(4)]
    fetch_news(st, mode="quick", fetchers={"pulse": lambda: (burst, []), "nse": lambda: ([], [])})
    items = news_alerts(st, now)
    kinds = {(i["kind"], i["symbol"]) for i in items}
    assert ("news_negative", "INFY") in kinds and ("news_volume", "TITAN") in kinds
    assert not any(i["symbol"] == "LT" for i in items)                       # not tracked: no alert
    st.raw["alerts"] = {"news": False}
    assert inbox.settings(st)["news"] is False


def test_journal_call_freezes_news(st):
    now = datetime.now(timezone.utc)
    fetch_news(st, mode="quick", fetchers=feeds(now))
    ctx = Context(date=now.date().isoformat(), price=100.0, rule_score=60.0, rule_verdict="Watch", rulebook="v1")
    e = log_signal(st, {"source": "claude", "symbol": "TITAN", "call": "buy", "reasons": ["a"],
                        "forecasts": {"3m": {"return_range": [1, 5]}}}, context=ctx)
    snap = json.loads((Store(st.data_dir).store / "journal_news.json").read_text())
    assert [x["title"] for x in snap[e["signal_id"]]["items"]] == ["Titan shares surge after strong Q3 profit beat"]
    later = [{"title": "Titan shares slump on weak guidance", "url": "https://t/late", "source": "t.in",
              "published": (pd.Timestamp(now) + pd.Timedelta(minutes=5)).isoformat(), "provider": "pulse"}]
    fetch_news(st, mode="quick", fetchers={"pulse": lambda: (later, []), "nse": lambda: ([], [])})
    v = signal_news(st, e)
    assert v["frozen"] and len(v["before"]) == 1 and [x["title"] for x in v["after"]] == ["Titan shares slump on weak guidance"]
    assert news_at(st, "TITAN", now.astimezone(poll.IST).date().isoformat(), days=3)   # a date means that IST day


def test_aliases_file(st):
    add_alias(st, "Tanishq", "titan")
    assert aliases(st)["Tanishq"] == "TITAN"
    now = datetime.now(timezone.utc)
    item = [{"title": "Tanishq festive sales jump", "url": "https://t/tq", "source": "t.in", "published": now.isoformat(), "provider": "pulse"}]
    r = fetch_news(st, mode="quick", fetchers={"pulse": lambda: (item, []), "nse": lambda: ([], [])})
    assert [x["symbol"] for x in r["new_rows"]] == ["TITAN"]


def test_api_news_endpoints(st):
    from fastapi.testclient import TestClient

    from tradeos.api import create_app
    now = datetime.now(timezone.utc)
    fetch_news(st, mode="quick", fetchers=feeds(now))
    c = TestClient(create_app(st))
    r = c.get("/api/news", params={"scope": "tracked", "days": 3}).json()
    assert {i["symbol"] for i in r["items"]} == {"TITAN", "INFY"}
    assert [i["symbol"] for i in c.get("/api/news", params={"sector": "Construction"}).json()["items"]] == ["LT"]
    s = c.get("/api/news/poll").json()
    assert s["every_minutes"] == 15 and s["hours"] == "09:15-15:30 IST"
    assert c.get("/api/journal/nope/news").status_code == 404


def test_other_nse_names_block_wrong_matches():
    m = NameMatcher({"RELIANCE": "Reliance Industries Limited", "TITAN": "Titan Company Limited"},
                    others={"RPOWER": "Reliance Power Limited", "RELIANCE": "Reliance Industries Limited"})
    assert m.match("Reliance Power shares jump on debt deal") == []
    assert m.match("Reliance and Titan lead gains") == ["RELIANCE", "TITAN"]
