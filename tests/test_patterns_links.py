import numpy as np
import pandas as pd
import pytest

from tradeos.links import sectors as ls
from tradeos.patterns import candles, lookalike


def frame(o, h, l, c, v=None, start="2020-01-01"):
    n = len(c)
    return pd.DataFrame({"date": pd.bdate_range(start, periods=n), "open": o, "high": h, "low": l, "close": c,
                         "volume": v if v is not None else np.full(n, 1e6)})


def falling(n=30):
    c = np.linspace(200, 150, n)
    return list(c + 1), list(c + 2), list(c - 1), list(c)


def test_hammer_and_engulfing_detected_after_a_fall():
    o, h, l, c = falling()
    # hammer: open 150, close 150.5, high 150.6, low 145
    d = candles.detect(frame(o + [150], h + [150.6], l + [145], c + [150.5]))
    assert d["hammer"].iloc[-1] and not d["hammer"].iloc[:-1].any()
    # bullish engulfing: previous red 151->149, today green 148.5->152
    d = candles.detect(frame(o + [151, 148.5], h + [151.5, 152.5], l + [148.8, 148], c + [149, 152]))
    assert d["bullish_engulfing"].iloc[-1]
    assert not d["bearish_engulfing"].any()


def test_breakout_needs_volume():
    n = 40
    c = np.r_[np.full(n - 1, 100.0), 110.0]
    v_low, v_high = np.full(n, 1e6), np.r_[np.full(n - 1, 1e6), 3e6]
    assert not candles.detect(frame(c, c + 1, c - 1, c, v_low))["breakout_20d"].iloc[-1]
    assert candles.detect(frame(c, c + 1, c - 1, c, v_high))["breakout_20d"].iloc[-1]


def planted_prices(n_stocks=12, n=900, seed=1):
    """Random walks where every 20-day breakout on volume is followed by a 3% rise over 10 days."""
    rng = np.random.default_rng(seed)
    out = {}
    for i in range(n_stocks):
        r = rng.normal(0, 0.015, n)
        c = 100 * np.exp(np.cumsum(r))
        v = 1e6 * np.exp(rng.normal(0, 0.3, n))
        for t in range(25, n - 12):
            if c[t] > c[t - 20:t].max() * 1.002 and v[t] > 1.5 * v[t - 20:t].mean():
                c[t + 1:] *= 1.03
        out[f"S{i}"] = frame(c, c * 1.002, c * 0.998, c, v)
    return out


def test_pattern_stats_find_planted_edge_and_respect_cutoff():
    prices = planted_prices()
    ev = candles.events(prices)
    cutoff = pd.Timestamp("2022-12-01")
    stats = {s["id"]: s for s in candles.pattern_stats(ev, cutoff, 10)}
    b = stats["breakout_20d"]
    assert b["all_edge"] > 1.5 and b["holds_up"] is True
    assert pd.Timestamp(b["period"]["to"]) < cutoff
    known = ev[ev["fwd_10_date"] < cutoff]
    assert b["all_n"] == int(known["breakout_20d"].sum() - known.loc[known["breakout_20d"], "fwd_10"].isna().sum())


def test_lookalike_finds_the_same_shape_before_cutoff():
    prices = planted_prices(6, 600)
    src = prices["S3"]
    q = src["close"].to_numpy()[100:130] * 7.0           # same shape, different price level
    res = lookalike.search(prices, q, pd.Timestamp("2021-06-01"), bars=30, k=5)
    top = res["matches"][0]
    assert top["symbol"] == "S3" and top["distance"] < 1e-6 and top["end_date"] == str(src["date"].iloc[129].date())
    assert all(pd.Timestamp(m["end_date"]) + pd.Timedelta(days=40) < pd.Timestamp("2021-06-01") for m in res["matches"])
    assert set(res["summary"]) == {"5", "10", "20"}
    assert sum(m["symbol"] == "S3" for m in res["matches"]) <= 3


def test_lookalike_csv_parse():
    df = lookalike.parse_candles("Date,Open,High,Low,Close\n02-01-2024,1,2,1,1.5\n01-01-2024,1,2,1,1.2\n")
    assert list(df["close"]) == [1.2, 1.5]
    with pytest.raises(ValueError):
        lookalike.parse_candles("date,price\n2024-01-01,1\n")


def planted_sectors(lag=True, n=1500, seed=3):
    rng = np.random.default_rng(seed)
    dates = pd.bdate_range("2015-01-01", periods=n)
    shocks = rng.normal(0, 0.01, n)
    shocks[rng.random(n) < 0.03] *= 4                     # occasional big moves in sector A
    prices, sector = {}, {}
    # ten sectors, like real data has many: with only a few, the market average itself carries B's move
    for s, name in enumerate(["A", "B", "C", "D", "E", "F", "G", "H", "I", "J"]):
        for k in range(4):
            idio = rng.normal(0, 0.01, n)
            if name == "A":
                r = shocks + idio
            elif name == "B" and lag:
                r = np.r_[0, 0.6 * shocks[:-1]] + idio      # B follows A the next day
            else:
                r = idio
            c = 100 * np.exp(np.cumsum(r))
            sym = f"{name}{k}"
            prices[sym] = pd.DataFrame({"date": dates, "open": c, "high": c, "low": c, "close": c, "volume": 1e6})
            sector[sym] = name
    return prices, sector


def test_lead_lag_proves_planted_link_and_ripples_name_it():
    prices, sector = planted_sectors()
    ex, _ = ls.sector_returns(prices, sector)
    links = ls.lead_lag(ex, pd.Timestamp("2025-01-01"))
    ab = next(l for l in links if l["leader"] == "A" and l["follower"] == "B")
    assert ab["proven"] and ab["kind"] == "follows"
    assert not next(l for l in links if l["leader"] == "A" and l["follower"] == "C")["proven"]
    z = ls.zscores(ex)
    big = z["A"].abs().idxmax()
    rp = ls.ripples(ex, links, big)
    mover = next(m for m in rp["movers"] if m["sector"] == "A")
    assert any(f["sector"] == "B" and f["proven"] for f in mover["followers"])


def test_no_lag_no_proof():
    prices, sector = planted_sectors(lag=False)
    ex, _ = ls.sector_returns(prices, sector)
    assert not any(l["proven"] for l in ls.lead_lag(ex, pd.Timestamp("2025-01-01")) if l["leader"] == "A")


def test_peers_rank_same_sector_first():
    prices, sector = planted_sectors()
    p = ls.stock_peers(prices, sector, "A0", k=3)
    assert [x["sector"] for x in p["peers"]] == ["A", "A", "A"]


def test_api_patterns_and_links_demo(tmp_path):
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient

    from tradeos.api import create_app
    from tradeos.config import load_settings
    st = load_settings()
    st.raw["paths"] = {"data_dir": str(tmp_path / "data"), "reports_dir": str(tmp_path / "reports")}
    object.__setattr__(st, "root", tmp_path)
    c = TestClient(create_app(st))
    p = c.get("/api/patterns?demo=true").json()
    assert p["stats"] and p["synthetic"] and all(pd.Timestamp(s["period"]["to"]) < pd.Timestamp(p["cutoff"]) for s in p["stats"])
    assert c.get("/api/lookalike?symbol=SYN010&demo=true").json()["matches"]
    assert c.get("/api/lookalike?symbol=NOPE&demo=true").status_code == 404
    assert c.get("/api/links?demo=true").json()["correlation"]["sectors"]
    assert c.get("/api/patterns").status_code == 400      # no real data yet: friendly message
