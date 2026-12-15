import pytest

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient

from tradeos.api import create_app
from tradeos.config import load_settings


@pytest.fixture()
def client(tmp_path):
    st = load_settings()
    st.raw["paths"] = {"data_dir": str(tmp_path / "data"), "reports_dir": str(tmp_path / "reports")}
    object.__setattr__(st, "root", tmp_path)
    return TestClient(create_app(st))


def test_health_and_status(client):
    assert client.get("/api/health").json()["paper_only"] is True
    s = client.get("/api/status").json()
    assert s["price_symbols"] == 0 and s["constituents"] == 0


def test_backtest_without_data_is_friendly_400(client):
    r = client.post("/api/backtests", json={"start": "2020-01-01", "end": "2021-01-01"})
    assert r.status_code == 400 and "Nifty 500" in r.json()["detail"]


def test_demo_run_then_read_report(client):
    r = client.post("/api/backtests", json={"start": "2022-01-01", "end": "2023-06-30", "demo": True})
    assert r.status_code == 200
    rid = r.json()["id"]
    assert client.get("/api/reports").json()[0]["id"] == rid
    rep = client.get(f"/api/reports/{rid}").json()
    assert rep["start"] == "2022-01-03"
    eq = client.get(f"/api/reports/{rid}/equity").json()
    assert "benchmark" in eq[0] and "drawdown_pct" in eq[0]
    assert isinstance(client.get(f"/api/reports/{rid}/trades").json(), list)
    assert client.get("/api/reports/../etc").status_code == 404


def test_providers_and_quality_endpoints(client):
    p = client.get("/api/providers").json()
    names = {x["name"]: x for x in p["providers"]}
    assert names["NSE"]["enabled"] and not names["DHAN"]["enabled"] and not names["MONEYCONTROL"]["enabled"]
    assert p["config"]["ENABLE_DHAN"] is False
    q = client.get("/api/quality").json()
    assert q["rows"] == 0 and q["usable_statuses"] == ["VERIFIED"]
    assert client.get("/api/quality/rows").json() == []


def test_rules_and_watchlist_endpoints(tmp_path):
    from tradeos.config import ROOT
    st = load_settings()
    st.raw["paths"] = {"data_dir": str(tmp_path / "data"), "reports_dir": str(tmp_path / "reports")}
    object.__setattr__(st, "root", tmp_path)
    (tmp_path / "config").mkdir()
    text = (ROOT / "config" / "rules.example.toml").read_text()
    (tmp_path / "config" / "rules.example.toml").write_text(text)
    c = TestClient(create_app(st))
    r = c.get("/api/rules").json()
    assert r["rulebook"]["label"] == "v1" and r["rulebook"]["total_points"] == 100 and "roe" in r["fundamentals_fields"]
    bad = c.post("/api/rules", json={"text": text.replace('op = "between"', 'op = "~"')})
    assert bad.status_code == 400 and "op" in bad.json()["detail"]
    ok = c.post("/api/rules", json={"text": text.replace("buy_min = 70", "buy_min = 72")})
    assert ok.json()["label"] == "v2" and (tmp_path / "config" / "rules.toml").exists()
    w = c.get("/api/watchlist").json()
    assert w["active"] == [] and w["rulebook"]["label"] == "v2"
    assert c.post("/api/watchlist", json={"symbol": "NOPE"}).status_code == 400
    assert c.post("/api/watchlist/NOPE/drop").status_code == 404
    assert c.get("/api/watchlist/NOPE").status_code == 404


def test_journal_and_news_endpoints(client):
    j = client.get("/api/journal").json()
    assert j["signals"] == [] and j["scorecard"] == [] and j["tampered"] == []
    n = client.get("/api/news?symbol=TITAN").json()
    assert n["items"] == []
