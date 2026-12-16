import numpy as np
import pandas as pd
import pytest

from tradeos.config import load_settings
from tradeos.patterns import library
from tradeos.patterns.spec import SpecError, matches, parse_spec, run

HAMMER = {"name": "Hammer after a fall", "direction": "bullish",
          "context": {"trend_before": {"bars": 10, "return_pct": [None, -3]}},
          "candles": [{"color": "red", "body_pct": [40, None]},
                      {"color": "any", "body_pct": [5, 35], "lower_wick_pct": [55, None], "upper_wick_pct": [None, 15]}]}


def frame(rows, start="2020-01-01"):
    o, h, l, c = zip(*rows)
    return pd.DataFrame({"date": pd.bdate_range(start, periods=len(rows)), "open": o, "high": h, "low": l, "close": c,
                         "volume": 1e6})


def falling_then_hammer(n=40):
    rows = [(200 - i + 0.5, 200 - i + 1, 200 - i - 0.5, 200 - i) for i in range(n)]   # steady fall, small red-ish bars
    last = rows[-1][3]
    rows.append((last, last + 0.2, last - 4, last - 3))                              # long red candle
    p = last - 3
    rows.append((p - 0.8, p + 0.1, p - 6, p))                                          # hammer: long lower wick
    return frame(rows)


def test_parse_errors_are_specific():
    with pytest.raises(SpecError, match="name"):
        parse_spec({"candles": [{"color": "red"}]})
    with pytest.raises(SpecError, match="unknown field"):
        parse_spec({"name": "x", "candles": [{"colour": "red"}]})
    with pytest.raises(SpecError, match="min 5.0 is above max 1.0"):
        parse_spec({"name": "x", "candles": [{"body_pct": [5, 1]}]})
    with pytest.raises(SpecError, match="first candle"):
        parse_spec({"name": "x", "candles": [{"engulfs_prev": True}]})
    with pytest.raises(SpecError, match="every day"):
        parse_spec({"name": "x", "candles": [{"color": "any"}]})
    assert parse_spec('{"name": "Big Green!", "candles": [{"color": "green"}]}')["slug"] == "big-green"


def test_hammer_found_only_on_its_bar_and_without_lookahead():
    bars = falling_then_hammer()
    spec = parse_spec(HAMMER)
    m = matches(bars, spec)
    assert m[-1] and m.sum() == 1
    more = pd.concat([bars, frame([(150, 151, 149, 150)] * 5, start=str(bars["date"].iloc[-1] + pd.Timedelta(days=3)))],
                     ignore_index=True)
    assert matches(more, spec)[len(bars) - 1]          # later bars do not change an earlier match


def test_context_must_hold():
    spec = parse_spec({**HAMMER, "context": {"trend_before": {"bars": 10, "return_pct": [3, None]}}})
    assert not matches(falling_then_hammer(), spec)[-1]


def test_engulfing_and_volume():
    rows = [(100, 101, 99, 100)] * 30 + [(101, 101.2, 98.8, 99), (98.5, 102, 98.4, 101.8)]
    b = frame(rows)
    b.loc[len(b) - 1, "volume"] = 3e6
    spec = parse_spec({"name": "e", "candles": [{"color": "red"}, {"color": "green", "engulfs_prev": True, "volume_vs_avg": [2, None]}]})
    assert matches(b, spec)[-1]
    b.loc[len(b) - 1, "volume"] = 1e6
    assert not matches(b, spec)[-1]


def test_run_finds_planted_edge_and_respects_cutoff():
    rng = np.random.default_rng(5)
    prices = {}
    for k in range(10):
        n = 900
        r = rng.normal(0, 0.012, n)
        c = 100 * np.exp(np.cumsum(r))
        o = np.r_[c[0], c[:-1]]
        b = pd.DataFrame({"date": pd.bdate_range("2018-01-01", periods=n), "open": o, "high": np.maximum(o, c) * 1.003,
                          "low": np.minimum(o, c) * 0.997, "close": c, "volume": 1e6})
        spec = parse_spec({"name": "big green", "direction": "bullish", "candles": [{"color": "green", "change_pct": [2.5, None]}]})
        m = matches(b, spec)
        for i in np.where(m)[0]:          # plant: after a big green day, +4% over the next 10 days
            if i + 11 < n:
                b.loc[i + 1:, ["open", "high", "low", "close"]] *= 1.04
        prices[f"S{k}"] = b
    cutoff = pd.Timestamp("2021-01-01")
    res = run(prices, {}, spec, cutoff)
    assert res["stats"]["10"]["edge"] > 2 and res["stats"]["holds_up"] is True
    assert all(pd.Timestamp(h["date"]) < cutoff for h in res["history"])


def test_library_and_api(tmp_path):
    st = load_settings()
    st.raw["paths"] = {"data_dir": str(tmp_path / "data"), "reports_dir": str(tmp_path / "reports")}
    object.__setattr__(st, "root", tmp_path)
    s = library.save(st, HAMMER)
    assert [x["slug"] for x in library.all_specs(st)] == [s["slug"]]
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient

    from tradeos.api import create_app
    c = TestClient(create_app(st))
    assert c.post("/api/chart-patterns", json={"text": "{bad"}).status_code == 400
    r = c.get(f"/api/chart-patterns/{s['slug']}/matches?demo=true").json()
    assert r["matches_total"] > 0 and r["synthetic"] and "10" in r["stats"]
    assert c.get("/api/chart-patterns/nope/matches?demo=true").status_code == 404
    assert c.delete(f"/api/chart-patterns/{s['slug']}").json()["ok"] and library.all_specs(st) == []
