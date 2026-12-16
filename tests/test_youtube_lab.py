import json

import pandas as pd
import pytest

from tradeos.config import load_settings
from tradeos.data.store import Store
from tradeos.youtube import lab
from tradeos.youtube import store as yt

from test_youtube import Resp


@pytest.fixture()
def st(tmp_path, monkeypatch):
    st = load_settings()
    st.raw["paths"] = {"data_dir": str(tmp_path / "data"), "reports_dir": str(tmp_path / "reports")}
    object.__setattr__(st, "root", tmp_path)
    monkeypatch.delenv("YOUTUBE_API_KEY", raising=False)
    monkeypatch.setenv("GEMINI_API_KEY", "gm-test")
    yt.add_video(st, "https://youtu.be/ZZZZZZZZZZZ", "Guru")
    df = yt.videos(st)
    df.loc[0, ["status", "title", "published"]] = ["done", "My breakout method", "2026-12-01"]
    yt._save_videos(st, df)
    d = Store(st.data_dir).store / "youtube"
    d.mkdir(parents=True, exist_ok=True)
    (d / "ZZZZZZZZZZZ.json").write_text(json.dumps({"strategies": [
        {"name": "52-week breakout", "rules": "Buy on a close above the 55 day high with 1.5x volume when the 50 DMA is above the 200 DMA",
         "timeframe": "swing"}]}))
    return st


SID = "ZZZZZZZZZZZ-0"
RULES = {"conditions": [{"field": "breakout_55", "op": "==", "value": True},
                        {"field": "volume_ratio", "op": ">=", "value": 1.5},
                        {"field": "sma50", "op": ">", "value_field": "sma200"}],
         "sort": "volume_ratio", "exits": {"stop_pct": 0.08, "target_pct": 0.25}, "assumptions": ["55 days read as the high"]}


class GeminiRules:
    def __init__(self, answer):
        self.answer, self.posts = answer, []

    def post(self, url, headers=None, json=None, timeout=None):
        self.posts.append(json)
        text = __import__("json").dumps(self.answer)
        return Resp(200, {"candidates": [{"content": {"parts": [{"text": text}]}}]})


def test_heard_strategies_get_stable_ids(st):
    h = lab.heard(st)
    assert [x["id"] for x in h] == [SID] and h[0]["channel_title"] == "Guru"


def test_rules_are_checked_and_explained(st):
    with pytest.raises(lab.LabError) as e:
        lab.check_rules({"conditions": [{"field": "nope", "op": ">=", "value": 1}, {"field": "above_sma50", "op": ">=", "value": True},
                                        {"field": "rsi14", "op": "<=", "value": "x"}], "exits": {"stop_pct": 2}})
    msg = str(e.value)
    assert "unknown field" in msg and "yes/no" in msg and "needs a number" in msg and "stop_pct" in msg
    r = lab.save_rules(st, SID, RULES)
    assert not r["checked"] and r["exits"] == {"stop_pct": 0.08, "target_pct": 0.25}
    assert lab.describe(r)[2] == "50-day average above the 200-day average"
    with pytest.raises(lab.LabError):
        lab.save_rules(st, "AAAAAAAAAAA-0", RULES)          # not a heard strategy


def test_gemini_drafts_rules_and_bad_parts_are_dropped(st):
    http = GeminiRules({**RULES, "conditions": RULES["conditions"] + [{"field": "pe_ratio", "op": "<=", "value": 20}],
                        "cannot_test": "P/E is a fundamental"})
    r = lab.draft_rules(st, SID, http=http)
    assert len(r["conditions"]) == 3 and r["drafted_by"] == "gemini" and not r["checked"]
    assert any("dropped" in a for a in r["assumptions"]) and "fundamental" in r["cannot_test"]
    assert "breakout_55" in http.posts[0]["contents"][0]["parts"][0]["text"]       # the field list went to Gemini


def test_field_frame_matches_the_screener():
    from tradeos.runs import _demo_inputs
    from tradeos.screener.engine import snapshots_at
    prices, *_ = _demo_inputs()
    df = next(iter(prices.values())).sort_values("date").reset_index(drop=True)
    f = lab.field_frame(df).reset_index(drop=True)
    for p, snap in zip([300, len(df) - 1], snapshots_at(df, [300, len(df) - 1])):
        for k in lab.FIELDS:
            a, b = f.loc[p, k], snap[k]
            if b is None:
                assert pd.isna(a), k
            elif isinstance(b, bool):
                assert bool(a) == b, k
            else:
                assert a == pytest.approx(b, rel=1e-9), k


def test_demo_test_runs_end_to_end_with_video_exits(st):
    lab.save_rules(st, SID, {**RULES, "checked": True})
    t = lab.run_test(st, SID, start="2017-01-01", demo=True, progress=lambda m: None)
    assert t["synthetic"] and t["rules_checked"] and t["verdict"] in lab.VERDICT_TEXT
    assert t["exits"] == {"stop_pct": 0.08, "target_pct": 0.25, "time_exit_trading_days": 40, "from_video": True}
    assert t["end"] < t["holdout_start"] and t["walk_forward"]["windows"] and t["why"]
    assert (st.reports_dir / t["report"] / "summary.json").exists() or (st.reports_dir / t["report"]).exists()
    o = lab.overview(st)["items"][0]
    assert o["result"]["verdict"] == t["verdict"] and not o["stale"]
    lab.save_rules(st, SID, {**RULES, "conditions": RULES["conditions"][:2]})
    assert lab.overview(st)["items"][0]["stale"]          # rules changed since the test


def test_api_lab(st):
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient

    from tradeos.api import create_app
    c = TestClient(create_app(st))
    o = c.get("/api/youtube/lab").json()
    assert o["items"][0]["id"] == SID and any(f["id"] == "rsi14" for f in o["fields"]) and o["job"]["running"] is False
    assert c.post(f"/api/youtube/lab/{SID}/test", json={"demo": True}).status_code == 400      # no rules yet
    assert c.put(f"/api/youtube/lab/{SID}", json={"conditions": [{"field": "x", "op": ">=", "value": 1}]}).status_code == 400
    assert c.put(f"/api/youtube/lab/{SID}", json=RULES).json()["sort"] == "volume_ratio"
    assert c.put("/api/youtube/lab/bad-id", json=RULES).status_code == 400
