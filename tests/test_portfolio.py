"""Portfolio import and research. All names, ISINs and numbers here are made up."""
import io

import numpy as np
import pandas as pd
import pytest

from tradeos.config import load_settings
from tradeos.data.nse_masters import parse_equity_list
from tradeos.data.store import Store
from tradeos.portfolio.research import changes, portfolio_report, save_statement, write_daily_report
from tradeos.portfolio.statement import StatementError, parse_statement

HDR = ["Stock Name", "ISIN", "Quantity", "Average buy price", "Buy value", "Closing price", "Closing value", "Unrealised P&L"]


def statement_rows(day="11-12-2026", holdings=None):
    holdings = holdings or [
        ["ALPHA MOTORS LTD", "INE000A01011", 10, 100, 1000, 120, 1200, 200],
        ["BETA BANK LIMITED", "INE000B01012", 20, 50, 1000, 45, 900, -100],
        ["Old Bonus Shares", "INE000C01013", 100, 0, 0, 10, 1000, 1000],
        ["NA", "INE000D01014", 50, 0, 0, 0, 0, 0],
    ]
    pad = [None] * 7
    return [[f"Holdings statement for stocks as on {day}"] + pad, ["Summary"] + pad,
            ["Invested Value", 2000] + pad[1:], ["Closing Value", 4100] + pad[1:], ["Unrealised P&L", 1100] + pad[1:],
            HDR] + holdings


def xlsx(rows) -> bytes:
    b = io.BytesIO()
    pd.DataFrame(rows).to_excel(b, header=False, index=False)
    return b.getvalue()


def csv(rows) -> bytes:
    return pd.DataFrame(rows).to_csv(header=False, index=False).encode()


def test_parse_xlsx_and_csv_the_same():
    for data, name in ((xlsx(statement_rows()), "h.xlsx"), (csv(statement_rows()), "h.csv")):
        s = parse_statement(data, name)
        assert str(s.as_of) == "2026-12-11" and s.summary["invested"] == 2000
        assert len(s.holdings) == 4
        assert s.holdings.set_index("isin").loc["INE000C01013", "cost_known"] == False  # noqa: E712


def test_parse_rejects_photos_and_other_files():
    with pytest.raises(StatementError, match="xlsx or .csv"):
        parse_statement(b"\xff\xd8", "IMG.jpeg")
    with pytest.raises(StatementError, match="holdings table"):
        parse_statement(b"a,b\n1,2\n", "x.csv")


@pytest.fixture()
def st(tmp_path):
    st = load_settings()
    st.raw["paths"] = {"data_dir": str(tmp_path / "data"), "reports_dir": str(tmp_path / "reports")}
    object.__setattr__(st, "root", tmp_path)
    store = Store(st.data_dir)
    store.write_table("equity_list", parse_equity_list(
        "SYMBOL,NAME OF COMPANY,SERIES,DATE OF LISTING,PAID UP VALUE,MARKET LOT,ISIN NUMBER,FACE VALUE\n"
        "ALPHA,Alpha Motors Limited,EQ,01-Jan-2000,1,1,INE000A01011,1\n"
        "BETABANK,Beta Bank Limited,EQ,01-Jan-2000,1,1,INE999Z01019,1\n"   # ISIN differs: name match
        "OLDB,Old Bonus Shares Limited,EQ,01-Jan-2000,1,1,INE000C01013,1\n"))
    dates = pd.bdate_range("2025-06-02", "2026-12-11")
    frames = []
    for sym, start, drift in (("ALPHA", 80, 0.002), ("BETABANK", 60, -0.002), ("OLDB", 10, 0.0)):
        c = start * np.exp(np.arange(len(dates)) * drift)
        frames.append(pd.DataFrame({"date": dates, "symbol": sym, "series": "EQ", "prev_close": c, "open": c,
                                    "high": c * 1.01, "low": c * 0.99, "close": c, "volume": 100000, "source": "NSE"}))
    store.upsert_partitioned("eod", pd.concat(frames, ignore_index=True), ["symbol", "date"])
    return st


def test_import_research_and_changes(st):
    data = xlsx(statement_rows())
    out = save_statement(st, parse_statement(data, "h.xlsx"), data, "h.xlsx")
    assert out["unmatched"] == ["NA"] and not out["replaced"]
    rep = portfolio_report(st)
    h = rep["holdings"].set_index("isin")
    assert h.loc["INE000A01011", "symbol"] == "ALPHA" and h.loc["INE000B01012", "match"] == "name"
    assert h.loc["INE000A01011", "trend"] == "Uptrend" and h.loc["INE000B01012", "trend"] == "Downtrend"
    assert h.loc["INE000A01011", "price_date"] == "2026-12-11"
    assert "Buy price unknown, so P&L is not real" in h.loc["INE000C01013", "flags"]
    assert any("Not found on NSE" in f for f in h.loc["INE000D01014", "flags"])
    assert any("Down" in f for f in h.loc["INE000B01012", "flags"])
    t = rep["totals"]
    assert t["cost"] == 2000 and t["unknown_cost_value"] > 0 and t["holdings"] == 4
    assert write_daily_report(st, rep).exists()

    # a later statement: sold BETA, bought more ALPHA
    rows2 = statement_rows("12-12-2026", [["ALPHA MOTORS LTD", "INE000A01011", 15, 100, 1500, 120, 1800, 300]])
    data2 = csv(rows2)
    save_statement(st, parse_statement(data2, "h2.csv"), data2, "h2.csv")
    rep2 = portfolio_report(st)
    kinds = {c["name"]: c["kind"] for c in rep2["changes"]}
    assert rep2["as_of"] == "2026-12-12" and rep2["previous"] == "2026-12-11"
    assert kinds["ALPHA MOTORS LTD"] == "added" and kinds["BETA BANK LIMITED"] == "sold"


def test_reupload_same_date_replaces(st):
    data = xlsx(statement_rows())
    save_statement(st, parse_statement(data, "h.xlsx"), data, "h.xlsx")
    out = save_statement(st, parse_statement(data, "h.xlsx"), data, "h.xlsx")
    assert out["replaced"] and portfolio_report(st)["snapshots"] == ["2026-12-11"]


def test_portfolio_api_upload(st):
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient
    from tradeos.api import create_app
    c = TestClient(create_app(st))
    assert c.get("/api/portfolio").json()["snapshots"] == []
    r = c.post("/api/portfolio/upload", files={"file": ("h.xlsx", xlsx(statement_rows()), "application/octet-stream")})
    assert r.status_code == 200 and r.json()["holdings"] == 4
    p = c.get("/api/portfolio").json()
    assert p["as_of"] == "2026-12-11" and isinstance(p["holdings"][0]["flags"], list)
    bad = c.post("/api/portfolio/upload", files={"file": ("x.jpeg", b"\xff\xd8", "image/jpeg")})
    assert bad.status_code == 400


def test_changes_helper():
    a = pd.DataFrame({"isin": ["X"], "name": ["x"], "qty": [5]})
    b = pd.DataFrame({"isin": ["Y"], "name": ["y"], "qty": [1]})
    assert {c["kind"] for c in changes(a, b)} == {"sold", "new"}
