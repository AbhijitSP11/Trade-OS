import json

import numpy as np
import pandas as pd
import pytest

from tradeos.config import load_settings
from tradeos.data.store import Store
from tradeos.journal.changes import PatternError, add_card, match_patterns, review_events, what_changed
from tradeos.journal.grading import events, grade_all, scorecard
from tradeos.journal.store import Context, SignalError, log_signal, normalise, signals, verify
from tradeos.news.analysis import label, lexicon_sentiment, match_symbols, short_name, thread_ids
from tradeos.news.sources import parse_gdelt, parse_rss
from tradeos.news.store import ingest, news_view

D0 = "2026-01-02"


@pytest.fixture()
def st(tmp_path):
    st = load_settings()
    st.raw["paths"] = {"data_dir": str(tmp_path / "data"), "reports_dir": str(tmp_path / "reports")}
    object.__setattr__(st, "root", tmp_path)
    return st


def put_bars(st, sym, closes, start=D0, spread=0.01):
    c = np.asarray(closes, float)
    df = pd.DataFrame({"date": pd.bdate_range(start=start, periods=len(c)), "symbol": sym, "open": c,
                       "high": c * (1 + spread), "low": c * (1 - spread), "close": c, "volume": 1e6})
    Store(st.data_dir).upsert_partitioned("eod", df, ["symbol", "date"])


def ctx(price=100.0, date=D0):
    return Context(date=date, price=price, rule_score=72.0, rule_verdict="Buy candidate", rulebook="v1")


SIGNAL = {"source": "claude", "symbol": "abc", "call": "buy", "entry": 100, "stop": 93, "target": 120,
          "forecasts": {"3m": {"return_range": [5, 15], "benchmark_range": [0, 4], "beat_benchmark": True, "confidence": 0.7},
                        "6m": {"return_range": [8, 25], "beat_benchmark": True, "confidence": 0.6}},
          "reasons": ["Breakout on volume", "Earnings growth", "Sector strength"], "invalidation": "Close under 93"}


# ---- journal ----------------------------------------------------------------------------------

def test_normalise_checks_shape():
    s = normalise(SIGNAL)
    assert s["symbol"] == "ABC" and s["call"] == "Buy" and s["horizons"] == ["3m", "6m"]
    for bad, msg in [({"call": "maybe"}, "call"), ({"stop": 130}, "stop must be below"),
                     ({"forecasts": {"2y": {}}}, "horizon"), ({"forecasts": {"3m": {"confidence": 0.3}}}, "probability"),
                     ({"forecasts": {"3m": {"return_range": [9, 1]}}}, "low"), ({"source": "tv"}, "source")]:
        with pytest.raises(SignalError, match=msg):
            normalise({**SIGNAL, **bad})
    assert normalise({"symbol": "X", "call": "Hold", "source": "youtube"})["horizons"] == ["3m"]


def test_log_locks_and_refuses_replacement(st):
    e = log_signal(st, SIGNAL, ctx())
    assert e["signal_id"] == f"{D0}-claude-ABC-1" and e["rule_verdict"] == "Buy candidate" and e["price"] == 100
    with pytest.raises(SignalError, match="locked"):
        log_signal(st, SIGNAL, ctx())
    yt = log_signal(st, {**SIGNAL, "source": "youtube", "source_ref": "vid1", "author": "Channel A"}, ctx())
    assert yt["signal_id"].endswith("-2") and verify(st) == []
    store = Store(st.data_dir)
    df = store.read_table("journal")
    p = json.loads(df.at[0, "payload"]); p["target"] = 200
    df.at[0, "payload"] = json.dumps(p, sort_keys=True)
    store.write_table("journal", df)
    assert verify(st) == [e["signal_id"]]


def test_grading_target_first_and_scorecard(st):
    path = np.r_[np.linspace(100, 121, 40), np.full(100, 118.0)]       # up to target, then flat
    put_bars(st, "ABC", np.r_[100.0, path])
    put_bars(st, "NIFTYBEES", np.linspace(100, 103, 141))
    log_signal(st, SIGNAL, ctx())
    g = grade_all(st).set_index("horizon")
    r3 = g.loc["3m"]
    assert r3["status"] == "graded" and r3["first_hit"] == "target" and r3["return_pct"] == pytest.approx(18.0)
    assert not r3["in_range"] and r3["call_correct"] and r3["beat_correct"] and r3["brier"] == pytest.approx(0.09)
    r6 = g.loc["6m"]                                                    # 140 sessions after day 0: both graded
    assert r6["status"] == "graded" and r6["sessions"] == 126 and r6["in_range"]
    card = scorecard(grade_all(st))
    assert card[0]["source"] == "claude" and card[0]["graded"] == 1 and card[0]["target_first"] == 1
    ev = events(grade_all(st))
    assert ev[0]["event"] == "target_hit" and ev[0]["symbol"] == "ABC"


def test_grading_stop_first_on_same_bar(st):
    put_bars(st, "ABC", [100, 100, 100], spread=0.25)                   # day 1 range touches both levels
    log_signal(st, SIGNAL, ctx())
    g = grade_all(st)
    assert g.iloc[0]["first_hit"] == "stop" and g.iloc[0]["status"] == "open"


# ---- what changed and patterns -------------------------------------------------------------------

def put_snaps(st, sym, rows):
    df = pd.DataFrame([{"date": pd.Timestamp(d), "symbol": sym, "params": json.dumps(p)} for d, p in rows])
    Store(st.data_dir).upsert_partitioned("snapshots", df, ["date", "symbol"])


def test_what_changed_ranks_flips_then_big_moves(st):
    put_snaps(st, "ABC", [("2026-01-02", {"rsi14": 45.0, "volume_ratio": 1.0, "above_sma200": False, "roe": 20.0}),
                          ("2026-02-02", {"rsi14": 66.0, "volume_ratio": 2.5, "above_sma200": True, "roe": 20.0})])
    w = what_changed(st, "ABC", "2026-01-02", "2026-02-03")
    fields = [c["field"] for c in w["changes"]]
    assert fields[0] == "above_sma200" and fields[1] == "volume_ratio" and "roe" not in fields
    assert w["changes"][1]["change_pct"] == pytest.approx(150.0)


def test_review_events_join_changes(st):
    put_bars(st, "ABC", np.r_[100.0, np.linspace(100, 125, 30)])
    log_signal(st, SIGNAL, ctx())
    put_snaps(st, "ABC", [(D0, {"rsi14": 50.0}), ("2026-01-20", {"rsi14": 70.0})])
    grade_all(st)
    ev = review_events(st)
    assert ev[0]["event"] == "target_hit" and ev[0]["changes"][0]["field"] == "rsi14"


def test_pattern_cards_match_watchlist(st):
    card = {"id": "vol-rsi", "name": "Volume and RSI wake up", "window_sessions": 5,
            "conditions": [{"field": "volume_ratio", "change": "rise_pct", "value": 50},
                           {"field": "above_sma200", "change": "flip_true"}, {"field": "rsi14", "change": "above", "value": 60}]}
    add_card(st, card)
    with pytest.raises(PatternError, match="exists"):
        add_card(st, card)
    with pytest.raises(PatternError, match="change"):
        add_card(st, {**card, "id": "x", "conditions": [{"field": "a", "change": "wiggle"}]})
    days = pd.bdate_range("2026-03-02", periods=6)
    put_snaps(st, "HIT", [(d, {"volume_ratio": 1.0 + i * 0.3, "above_sma200": i >= 3, "rsi14": 50 + i * 3}) for i, d in enumerate(days)])
    put_snaps(st, "MISS", [(d, {"volume_ratio": 1.0, "above_sma200": True, "rsi14": 65}) for d in days])
    m = match_patterns(st, ["HIT", "MISS"])
    assert [x["symbol"] for x in m] == ["HIT"] and m[0]["proven"] is False


# ---- news ----------------------------------------------------------------------------------------

RSS = """<?xml version="1.0"?><rss><channel>
<item><title>Titan shares surge after strong Q3 profit beat</title><link>https://bs.example/a</link>
<pubDate>Mon, 14 Dec 2026 09:30:00 +0530</pubDate><description>Jewellery demand</description></item>
<item><title>Infosys faces probe; stock falls</title><link>https://bs.example/b</link><pubDate>Mon, 14 Dec 2026 10:00:00 +0530</pubDate></item>
<item><title>Monsoon update</title><link>https://bs.example/c</link></item>
</channel></rss>"""


def test_parsers():
    items = parse_rss(RSS, "business_standard")
    assert len(items) == 3 and items[0]["published"] == "2026-12-14T04:00+00:00"
    g = parse_gdelt({"articles": [{"url": "https://x/1", "title": "Titan record sales", "seendate": "20261214T050000Z", "domain": "x.in"}, {"url": ""}]})
    assert g == [{"title": "Titan record sales", "url": "https://x/1", "source": "x.in", "published": "2026-12-14T05:00+00:00", "provider": "gdelt"}]


def test_matching_and_sentiment():
    assert short_name("Titan Company Limited") == "Titan" and short_name("Infosys Ltd.") == "Infosys"
    names = {"TITAN": "Titan Company Limited", "INFY": "Infosys Limited", "ITC": "ITC Ltd"}
    assert match_symbols("Titan shares surge", names) == ["TITAN"]
    assert match_symbols("Titanic movie", names) == [] and match_symbols("ITC hotels demerger", names) == ["ITC"]
    assert label(lexicon_sentiment("shares surge after strong profit beat")) == "positive"
    assert label(lexicon_sentiment("faces probe; stock falls")) == "negative"
    assert lexicon_sentiment("Monsoon update") == 0


def test_threads_group_same_story():
    items = [{"id": "a", "symbol": "X", "title": "Titan wins big jewellery order from retailer", "published": "2026-12-10T05:00"},
             {"id": "b", "symbol": "X", "title": "Titan jewellery order win lifts shares", "published": "2026-12-11T05:00"},
             {"id": "c", "symbol": "X", "title": "Board meeting scheduled", "published": "2026-12-11T06:00"},
             {"id": "d", "symbol": "Y", "title": "Titan wins big jewellery order from retailer", "published": "2026-12-11T07:00"}]
    assert thread_ids(items) == ["a", "a", "c", "d"]


def test_ingest_and_view(st):
    names = {"TITAN": "Titan Company Limited", "INFY": "Infosys Limited", "TRENT": "Trent Limited"}
    sectors = {"TITAN": "Consumer Durables", "INFY": "IT", "TRENT": "Consumer Durables"}
    now = pd.Timestamp.now(tz="UTC")
    raw = [{"title": "Titan shares surge after strong Q3 profit beat", "url": "u1", "published": now.isoformat(), "provider": "t"},
           {"title": "Infosys faces probe; stock falls", "url": "u2", "published": now.isoformat(), "provider": "t"},
           {"title": "Trent expands stores", "url": "u3", "published": now.isoformat(), "provider": "t"}]
    assert ingest(st, raw, names, sectors) == 3
    assert ingest(st, raw, names, sectors) == 0          # same links are not stored twice
    v = news_view(st, "TITAN")
    assert v["items"][0]["sentiment_label"] == "positive" and v["sector"] == "Consumer Durables"
    assert [r["symbol"] for r in v["related"]] == ["TRENT"]
    allv = news_view(st)
    assert {s["sector"] for s in allv["sectors"]} == {"Consumer Durables", "IT"}
