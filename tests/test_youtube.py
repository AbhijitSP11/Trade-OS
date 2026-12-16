import json

import pandas as pd
import pytest

from tradeos.config import load_settings
from tradeos.journal import store as jstore
from tradeos.youtube import extract, sources
from tradeos.youtube import store as yt


class Resp:
    def __init__(self, status, data):
        self.status_code, self._d = status, data
        self.text = json.dumps(data)

    def json(self):
        return self._d


class FakeHTTP:
    """Answers the YouTube Data API and Gemini like the real services would."""

    def __init__(self, gemini_answer=None, gemini_status=200):
        self.gemini_answer, self.gemini_status, self.posts = gemini_answer, gemini_status, []

    def get(self, url, params=None, timeout=None):
        if url.endswith("/channels"):
            return Resp(200, {"items": [{"id": "UC" + "a" * 22, "snippet": {"title": "Market Guru", "customUrl": "@marketguru"},
                                         "contentDetails": {"relatedPlaylists": {"uploads": "UUabc"}}}]})
        if url.endswith("/playlistItems"):
            return Resp(200, {"items": [
                {"snippet": {"title": "3 stocks to buy", "channelTitle": "Market Guru"},
                 "contentDetails": {"videoId": "AAAAAAAAAAA", "videoPublishedAt": "2026-12-10T10:00:00Z"}},
                {"snippet": {"title": "Live now"}, "contentDetails": {"videoId": "BBBBBBBBBBB", "videoPublishedAt": "2026-12-11T10:00:00Z"}},
                {"snippet": {"title": "#shorts"}, "contentDetails": {"videoId": "CCCCCCCCCCC", "videoPublishedAt": "2026-12-12T10:00:00Z"}}]})
        if url.endswith("/videos"):
            det = {"AAAAAAAAAAA": ("PT18M30S", "none"), "BBBBBBBBBBB": ("PT0S", "live"), "CCCCCCCCCCC": ("PT45S", "none")}
            ids = params["id"].split(",")
            return Resp(200, {"items": [{"id": i, "snippet": {"title": "t", "channelId": "UC" + "a" * 22, "channelTitle": "Market Guru",
                                                             "publishedAt": "2026-12-10T10:00:00Z", "liveBroadcastContent": det[i][1]},
                                         "contentDetails": {"duration": det[i][0]}, "status": {"privacyStatus": "public"}}
                                        for i in ids if i in det]})
        raise AssertionError(url)

    def post(self, url, headers=None, json=None, timeout=None):
        self.posts.append((url, json))
        if self.gemini_status != 200:
            return Resp(self.gemini_status, {"error": {"message": "quota"}})
        text = "```json\n" + __import__("json").dumps(self.gemini_answer) + "\n```"
        return Resp(200, {"candidates": [{"content": {"parts": [{"text": text}]}}], "usageMetadata": {"totalTokenCount": 1234}})


ANSWER = {"channel": "Market Guru", "language": "hi", "summary": "Three picks.", "market_view": "bullish",
          "calls": [
              {"company": "Tata Motors", "nse_symbol": "TATAMOTORS", "action": "buy", "entry": "1,000", "target": 1200, "stop": 920,
               "timeline": "6 months", "timeline_days": 180, "conviction": "high", "timestamp": "04:10", "reason": "EV growth"},
              {"company": "Some Unknown Co", "nse_symbol": "", "action": "buy", "target": 50, "timeline": "", "timestamp": "07:00"},
              {"company": "Infosys", "nse_symbol": "INFY", "action": "watch"},
              "garbage"],
          "news": [{"headline": "RBI holds rates", "companies": [], "sector": "Banks"}],
          "strategies": [{"name": "52-week high breakout", "rules": "Buy on close above 52w high with volume", "timeframe": "swing"}]}


@pytest.fixture()
def st(tmp_path, monkeypatch):
    st = load_settings()
    st.raw["paths"] = {"data_dir": str(tmp_path / "data"), "reports_dir": str(tmp_path / "reports")}
    object.__setattr__(st, "root", tmp_path)
    monkeypatch.setenv("YOUTUBE_API_KEY", "yt-test")
    monkeypatch.setenv("GEMINI_API_KEY", "gm-test")
    idx = pd.DataFrame({"symbol": ["TATAMOTORS", "INFY"], "company": ["Tata Motors Limited", "Infosys Limited"],
                        "in_nifty500": [True, True], "current": ["TATAMOTORS", "INFY"], "former": [[], []],
                        "first_date": [None, None], "last_date": [None, None]})
    monkeypatch.setattr("tradeos.lookup.build_index", lambda st: idx)
    monkeypatch.setattr(sources, "RETRY_WAITS", (0, 0))
    monkeypatch.setattr(jstore, "_context", lambda st, sym, as_of: jstore.Context("2026-12-15", 1010.0, 55.0, "Watch", "v1"))
    return st


def test_video_id_forms():
    for u in ("https://www.youtube.com/watch?v=AAAAAAAAAAA&t=10", "https://youtu.be/AAAAAAAAAAA", "AAAAAAAAAAA",
              "https://www.youtube.com/shorts/AAAAAAAAAAA", "https://www.youtube.com/live/AAAAAAAAAAA?si=x"):
        assert sources.video_id(u) == "AAAAAAAAAAA"
    with pytest.raises(sources.SourceError):
        sources.video_id("https://example.com/x")


def test_clean_keeps_good_parts_and_maps_horizons():
    ex = extract.clean(ANSWER)
    assert [c["company"] for c in ex["calls"]] == ["Tata Motors", "Some Unknown Co", "Infosys"]
    t = ex["calls"][0]
    assert t["call"] == "Buy" and t["entry"] == 1000 and t["horizon"] == "6m"
    assert ex["calls"][2]["call"] is None            # 'watch' is a mention, not a call
    assert extract.horizon_of(None) == "3m" and extract.horizon_of(400) == "1y"
    assert extract.clean("nonsense")["calls"] == []


def test_channel_discovery_skips_live_and_shorts(st):
    http = FakeHTTP()
    c = yt.add_channel(st, "https://www.youtube.com/@marketguru", http=http)
    assert c["uploads"] == "UUabc"
    d = yt.discover(st, http=http)
    v = yt.videos(st).set_index("video_id")
    assert d["new"] == 1 and v.loc["AAAAAAAAAAA", "status"] == "new"
    assert v.loc["BBBBBBBBBBB", "status"] == "skipped" and v.loc["CCCCCCCCCCC", "status"] == "skipped"
    assert yt.discover(st, http=http)["new"] == 0       # nothing new the second time


def test_process_logs_matched_calls_into_locked_journal(st):
    http = FakeHTTP(ANSWER)
    yt.add_channel(st, "@marketguru", http=http)
    yt.discover(st, http=http)
    r = yt.process(st, http=http)
    assert r["processed"] == 1 and r["logged"] == 1 and r["unmatched"] == 1
    url, body = http.posts[0]
    assert "generateContent" in url and body["contents"][0]["parts"][1]["file_data"]["file_uri"].endswith("AAAAAAAAAAA")
    sig = jstore.signals(st)
    assert len(sig) == 1 and sig[0]["source"] == "youtube" and sig[0]["author"] == "Market Guru"
    assert sig[0]["symbol"] == "TATAMOTORS" and sig[0]["target"] == 1200 and sig[0]["horizons"] == ["6m"]
    assert "t=04:10" in sig[0]["source_ref"] and jstore.verify(st) == []
    c = yt.calls(st).set_index("company")
    assert c.loc["Some Unknown Co", "status"] == "unmatched" and c.loc["Infosys", "status"] == "not a call"
    assert yt.videos(st).set_index("video_id").loc["AAAAAAAAAAA", "status"] == "done"
    ex = yt.extraction(st, "AAAAAAAAAAA")
    assert ex["strategies"][0]["name"] == "52-week high breakout" and ex["usage"]["totalTokenCount"] == 1234
    assert yt.process(st, http=http)["processed"] == 0   # not read twice


def test_alias_then_manual_video(st, monkeypatch):
    monkeypatch.delenv("YOUTUBE_API_KEY")
    yt.set_alias(st, "Some Unknown Co", "INFY")
    yt.add_video(st, "https://youtu.be/DDDDDDDDDDD")
    v = yt.videos(st).iloc[0]
    assert v["via"] == "manual" and v["status"] == "new"
    r = yt.process(st, http=FakeHTTP(ANSWER))
    assert r["logged"] == 2
    assert {s["symbol"] for s in jstore.signals(st)} == {"TATAMOTORS", "INFY"}
    assert jstore.signals(st)[0]["author"] == "Market Guru"   # channel name from Gemini when no key


def test_quota_error_stops_the_run(st, monkeypatch):
    monkeypatch.delenv("YOUTUBE_API_KEY")
    for u in ("https://youtu.be/EEEEEEEEEEE", "https://youtu.be/FFFFFFFFFFF"):
        yt.add_video(st, u)
    http = FakeHTTP(gemini_status=429)
    r = yt.process(st, http=http)
    assert r["processed"] == 0 and len(http.posts) == 1 and "free-tier" in r["errors"][0]


def test_no_keys_is_friendly(st, monkeypatch):
    monkeypatch.delenv("YOUTUBE_API_KEY")
    monkeypatch.delenv("GEMINI_API_KEY")
    assert "not set" in yt.discover(st)["errors"][0]
    assert "not set" in yt.process(st)["errors"][0]
    assert yt.add_channel(st, "@x")["pending"]            # saved, filled in once a key is set


def test_api_overview(st, monkeypatch):
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient

    from tradeos.api import create_app
    c = TestClient(create_app(st))
    o = c.get("/api/youtube").json()
    assert o["keys"] == {"youtube": True, "gemini": True} and o["channels"] == []
    assert c.post("/api/youtube/videos", json={"url": "not a link at all"}).status_code == 400
    monkeypatch.delenv("YOUTUBE_API_KEY")
    r = c.post("/api/youtube/videos", json={"url": "https://youtu.be/GGGGGGGGGGG\nhttps://youtu.be/HHHHHHHHHHH", "channel": "My Guru"}).json()
    assert len(r["added"]) == 2
    assert c.delete("/api/youtube/videos/GGGGGGGGGGG").json()["ok"]
    assert c.post("/api/youtube/videos/HHHHHHHHHHH/retry").status_code == 409
    assert c.get("/api/youtube/videos/AAAAAAAAAAA").status_code == 404


def test_channel_without_key_waits_then_resolves(st, monkeypatch):
    monkeypatch.delenv("YOUTUBE_API_KEY")
    c = yt.add_channel(st, "https://www.youtube.com/@marketguru")
    assert c["pending"] and c["handle"] == "@marketguru"
    assert yt.overview(st)["channels"][0]["pending"]
    assert yt.set_channel_active(st, "@marketguru", False) and not yt.channels(st)["active"].iloc[0]
    assert yt.set_channel_active(st, "marketguru", True)
    monkeypatch.setenv("YOUTUBE_API_KEY", "yt-test")
    d = yt.discover(st, http=FakeHTTP())
    ch = yt.channels(st)
    assert len(ch) == 1 and ch["channel_id"].iloc[0].startswith("UC") and ch["title"].iloc[0] == "Market Guru"
    assert d["new"] == 1
    assert yt.remove_channel(st, "Market Guru") and yt.channels(st).empty
    assert len(yt.videos(st)) == 3          # videos stay


def test_bulk_videos_with_channel_name_remove_and_retry(st, monkeypatch):
    monkeypatch.delenv("YOUTUBE_API_KEY")
    r = yt.add_videos(st, "https://youtu.be/AAAAAAAAAAA, https://youtu.be/BBBBBBBBBBB\nnot-a-link\nhttps://youtu.be/AAAAAAAAAAA",
                      channel="My Guru")
    assert r["added"] == ["AAAAAAAAAAA", "BBBBBBBBBBB"] and r["already"] == ["AAAAAAAAAAA"] and len(r["errors"]) == 1
    assert set(yt.videos(st)["channel_title"]) == {"My Guru"}
    assert yt.remove_video(st, "BBBBBBBBBBB") and len(yt.videos(st)) == 1
    yt.process(st, http=FakeHTTP(gemini_status=400))
    assert yt.videos(st)["status"].iloc[0] == "failed"
    assert yt.retry_video(st, "AAAAAAAAAAA") and yt.videos(st)["status"].iloc[0] == "new"
    yt.process(st, http=FakeHTTP(ANSWER))
    assert jstore.signals(st)[0]["author"] == "My Guru"      # your name wins over Gemini's
    assert not yt.remove_video(st, "AAAAAAAAAAA")             # read videos stay (locked calls)


def test_api_overview_with_waiting_channel(st, monkeypatch):
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient

    from tradeos.api import create_app
    monkeypatch.delenv("YOUTUBE_API_KEY")
    c = TestClient(create_app(st))
    assert c.post("/api/youtube/channels", json={"handle": "@someone"}).json()["pending"]
    o = c.get("/api/youtube")
    assert o.status_code == 200 and o.json()["channels"][0]["pending"] is True
    assert c.post("/api/youtube/channels/@someone/pause").json()["ok"]
    assert c.delete("/api/youtube/channels/@someone").json()["ok"]


def test_no_credits_402_is_explained_stops_run_and_can_be_retried(st, monkeypatch):
    monkeypatch.delenv("YOUTUBE_API_KEY")
    for u in ("https://youtu.be/JJJJJJJJJJJ", "https://youtu.be/KKKKKKKKKKK"):
        yt.add_video(st, u)
    seen = []
    http = FakeHTTP(gemini_status=402)
    r = yt.process(st, http=http, progress=lambda v, s, d: seen.append((v, s)))
    assert len(http.posts) == 1 and "no credits" in r["stopped"]            # second video never sent
    v = yt.videos(st).set_index("video_id")
    assert v.loc["JJJJJJJJJJJ", "status"] == "failed" and "new AI Studio project" in v.loc["JJJJJJJJJJJ", "error"]
    assert "402" in v.loc["JJJJJJJJJJJ", "error_detail"] and v.loc["KKKKKKKKKKK", "status"] == "new"
    assert ("JJJJJJJJJJJ", "watching") in seen and ("JJJJJJJJJJJ", "failed") in seen
    assert yt.retry_failed(st) == 1 and (yt.videos(st)["status"] == "new").all()


def test_progress_stages_in_order_and_counts_stored(st, monkeypatch):
    monkeypatch.delenv("YOUTUBE_API_KEY")
    yt.add_video(st, "https://youtu.be/LLLLLLLLLLL")
    seen = []
    yt.process(st, http=FakeHTTP(ANSWER), progress=lambda v, s, d: seen.append(s))
    assert seen == ["waiting", "watching", "reading", "logging", "done"]
    v = yt.videos(st).iloc[0]
    assert v["news_found"] == 1 and v["strategies_found"] == 1 and v["summary"] == "Three picks."


def test_explain_error_plain_words():
    assert "free-tier" in yt.explain_error("Gemini API 429: quota")
    assert "refused the key" in yt.explain_error("Gemini API 403: PERMISSION_DENIED")
    assert "reach Gemini" in yt.explain_error("Gemini API not reachable: timeout")


class SlowHTTP(FakeHTTP):
    """Gemini that keeps 'watching' until released, so a test can stop or remove mid-watch."""

    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        import threading
        self.watching, self.release = threading.Event(), threading.Event()

    def post(self, url, headers=None, json=None, timeout=None):
        self.watching.set()
        self.release.wait(5)
        return super().post(url, headers, json, timeout)


def _run_in_thread(st, http, control):
    import threading
    box = {}
    t = threading.Thread(target=lambda: box.update(r=yt.process(st, http=http, control=control)))
    t.start()
    assert http.watching.wait(5)
    return t, box


def test_stop_one_video_while_gemini_watches(st, monkeypatch):
    monkeypatch.delenv("YOUTUBE_API_KEY")
    yt.add_video(st, "https://youtu.be/MMMMMMMMMMM")
    http, ctl = SlowHTTP(ANSWER), yt.RunControl()
    t, box = _run_in_thread(st, http, ctl)
    ctl.request("MMMMMMMMMMM", "stop")
    t.join(5)
    http.release.set()
    v = yt.videos(st).iloc[0]
    assert box["r"]["stopped_videos"] == 1 and box["r"]["processed"] == 0
    assert v["status"] == "skipped" and v["error"] == yt.STOPPED_TEXT
    assert jstore.signals(st) == []                       # nothing logged from a stopped video
    assert yt.retry_video(st, "MMMMMMMMMMM")               # and it can go back in the queue


def test_remove_while_watching_and_queued_video_removed_elsewhere(st, monkeypatch):
    monkeypatch.delenv("YOUTUBE_API_KEY")
    for u in ("https://youtu.be/NNNNNNNNNNN", "https://youtu.be/OOOOOOOOOOO"):
        yt.add_video(st, u)
    http, ctl = SlowHTTP(ANSWER), yt.RunControl()
    t, box = _run_in_thread(st, http, ctl)
    assert yt.remove_video(st, "OOOOOOOOOOO")               # removed from the tab while the first is watched
    yt.add_video(st, "https://youtu.be/PPPPPPPPPPP")        # and a new one queued mid-run
    ctl.request("NNNNNNNNNNN", "remove")
    t.join(5)
    http.release.set()
    left = set(yt.videos(st)["video_id"])
    assert left == {"PPPPPPPPPPP"} and box["r"]["removed_videos"] == 1
    assert len(http.posts) <= 1 and jstore.signals(st) == []


def test_stop_the_whole_run_keeps_videos_waiting(st, monkeypatch):
    monkeypatch.delenv("YOUTUBE_API_KEY")
    for u in ("https://youtu.be/QQQQQQQQQQQ", "https://youtu.be/RRRRRRRRRRR"):
        yt.add_video(st, u)
    http, ctl = SlowHTTP(ANSWER), yt.RunControl()
    t, box = _run_in_thread(st, http, ctl)
    ctl.stop_run()
    t.join(5)
    http.release.set()
    assert "stopped the run" in box["r"]["cancelled"] and box["r"]["processed"] == 0
    assert (yt.videos(st)["status"] == "new").all() and len(http.posts) <= 1


def test_api_stop_and_remove_need_a_run(st, monkeypatch):
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient

    from tradeos.api import create_app
    monkeypatch.delenv("YOUTUBE_API_KEY")
    c = TestClient(create_app(st))
    c.post("/api/youtube/videos", json={"url": "https://youtu.be/SSSSSSSSSSS"})
    assert c.post("/api/youtube/stop").status_code == 409
    assert c.post("/api/youtube/videos/SSSSSSSSSSS/stop").status_code == 409
    j = c.get("/api/youtube").json()["job"]
    assert j["asks"] == {} and j["stopping"] is False
    assert c.delete("/api/youtube/videos/SSSSSSSSSSS").json() == {"ok": True}


class FlakyHTTP(FakeHTTP):
    """Gemini that answers with the given statuses (or raises for 'drop') before answering properly."""

    def __init__(self, first, *a, **k):
        super().__init__(*a, **k)
        self.first = list(first)

    def post(self, url, headers=None, json=None, timeout=None):
        if self.first:
            s = self.first.pop(0)
            self.posts.append((url, json))
            if s == "drop":
                import requests
                raise requests.ConnectionError("Remote end closed connection without response")
            return Resp(s, {"error": {"message": "This model is currently experiencing high demand."}})
        return super().post(url, headers, json, timeout)


def test_busy_gemini_and_dropped_connection_are_retried(st, monkeypatch):
    monkeypatch.delenv("YOUTUBE_API_KEY")
    yt.add_video(st, "https://youtu.be/TTTTTTTTTTT")
    seen = []
    http = FlakyHTTP([503, "drop"], ANSWER)
    r = yt.process(st, http=http, progress=lambda v, s, d: seen.append(d))
    assert r["processed"] == 1 and len(http.posts) == 3
    assert any("trying again" in d and "try 2 of 3" in d for d in seen)
    assert yt.videos(st)["status"].iloc[0] == "done"


def test_gemini_busy_all_along_keeps_videos_queued_and_stops_run(st, monkeypatch):
    monkeypatch.delenv("YOUTUBE_API_KEY")
    for u in ("https://youtu.be/UUUUUUUUUUU", "https://youtu.be/VVVVVVVVVVV", "https://youtu.be/WWWWWWWWWWW"):
        yt.add_video(st, u)
    http = FakeHTTP(gemini_status=503)
    r = yt.process(st, http=http)
    v = yt.videos(st)
    assert (v["status"] == "new").all() and r["requeued"] == 2 and len(http.posts) == 6   # 2 videos x 3 tries, third never sent
    assert "too busy" in r["stopped"] and r["errors"] == []
    assert "busy" in v.set_index("video_id").loc["UUUUUUUUUUU", "error"]
