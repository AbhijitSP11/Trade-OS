import pandas as pd
import pytest

from tradeos import lookup
from tradeos.config import load_settings
from tradeos.data.nse_masters import (current_symbol, former_symbols, parse_equity_list,
                                      parse_symbol_changes)
from tradeos.data.store import Store

EQUITY_L = ("SYMBOL,NAME OF COMPANY, SERIES, DATE OF LISTING, PAID UP VALUE, MARKET LOT, ISIN NUMBER, FACE VALUE\n"
            "TVSMOTOR,TVS Motor Company Limited,EQ,25-Jul-2000,1,1,INE494B01023,1\n"
            "SWANDEF,Swan Defence and Heavy Industries Limited,EQ,01-Jan-2010,10,1,INE542F01012,10\n"
            "TCS,Tata Consultancy Services Limited,EQ,25-Aug-2004,1,1,INE467B01029,1\n")
CHANGES_HDR = ("SM_NAME_OF_COMPANY,SM_KEY_SYMBOL,SM_NEW_SYMBOL,SM_APPLICABLE_FROM\n"
               "Pipavav Defence,PIPAVAVYD,PIPAVAVDOC,13-JAN-2015\n"
               "Reliance Defence,PIPAVAVDOC,RNAVAL,08-MAR-2017\n"
               "Swan Defence,RNAVAL,SWANDEF,15-SEP-2025\n")


def test_parse_masters_with_and_without_header():
    el = parse_equity_list(EQUITY_L)
    assert el.loc[el["symbol"] == "TVSMOTOR", "company"].item() == "TVS Motor Company Limited"
    ch = parse_symbol_changes(CHANGES_HDR)
    assert list(ch["old_symbol"]) == ["PIPAVAVYD", "PIPAVAVDOC", "RNAVAL"]
    no_hdr = parse_symbol_changes("Swan Defence,RNAVAL,SWANDEF,15-SEP-2025\n")
    assert no_hdr.iloc[0][["old_symbol", "symbol"]].tolist() == ["RNAVAL", "SWANDEF"]
    assert former_symbols("SWANDEF", ch) == ["RNAVAL", "PIPAVAVDOC", "PIPAVAVYD"]
    assert current_symbol("pipavavyd", ch) == "SWANDEF"


def bars(symbol, dates, start):
    n = len(dates)
    c = [start + i for i in range(n)]
    return pd.DataFrame({"date": pd.to_datetime(dates), "symbol": symbol, "series": "EQ", "prev_close": c,
                         "open": c, "high": [x + 1 for x in c], "low": [x - 1 for x in c], "close": c,
                         "volume": 1000, "deliv_pct": 40.0, "source": "NSE"})


@pytest.fixture()
def st(tmp_path):
    st = load_settings()
    st.raw["paths"] = {"data_dir": str(tmp_path / "data"), "reports_dir": str(tmp_path / "reports")}
    object.__setattr__(st, "root", tmp_path)
    store = Store(st.data_dir)
    store.upsert_partitioned("eod", pd.concat([
        bars("RNAVAL", ["2025-09-10", "2025-09-11"], 30),
        bars("SWANDEF", ["2025-09-15", "2025-09-16"], 40),
        bars("TVSMOTOR", ["2025-09-15", "2025-09-16"], 2500),
        bars("TCS", ["2025-09-15"], 3000),
    ]), ["symbol", "date"])
    store.write_table("equity_list", parse_equity_list(EQUITY_L))
    store.write_table("symbol_changes", parse_symbol_changes(CHANGES_HDR))
    store.write_partitioned("eod_validated", pd.DataFrame({
        "date": pd.to_datetime(["2025-09-15"]), "symbol": ["SWANDEF"], "status": ["VERIFIED"], "reasons": [""],
        "adj_close": [40.0], "yahoo_close": [40.0], "split_factor": [1.0]}))
    return st


def test_search_by_ticker_name_and_former_symbol(st):
    idx = lookup.build_index(st)
    assert lookup.search(idx, "tvs")[0]["symbol"] == "TVSMOTOR"
    assert lookup.search(idx, "consultancy")[0]["symbol"] == "TCS"
    hit = lookup.search(idx, "RNAVAL")
    assert [h["symbol"] for h in hit] == ["SWANDEF"] and hit[0]["matched_former"] == "RNAVAL"
    assert lookup.search(idx, "swan")[0]["company"].startswith("Swan Defence")
    assert lookup.search(idx, "zzz") == []


def test_history_joins_former_symbols_and_status(st):
    h = lookup.history(st, "rnaval", lookup.build_index(st))
    assert h["symbol"] == "SWANDEF" and h["former"][0] == "RNAVAL"
    assert h["first_date"] == "2025-09-10" and h["days"] == 4
    assert h["bars"]["symbol"].tolist() == ["RNAVAL", "RNAVAL", "SWANDEF", "SWANDEF"]
    assert h["counts"] == {"NOT_CHECKED": 3, "VERIFIED": 1}
    assert lookup.history(st, "NOPE") is None


def test_stock_api(st):
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient
    from tradeos.api import create_app
    c = TestClient(create_app(st))
    assert c.get("/api/stocks", params={"q": "tvs"}).json()[0]["symbol"] == "TVSMOTOR"
    h = c.get("/api/stocks/SWANDEF").json()
    assert h["days"] == 4 and h["bars"][2]["status"] == "VERIFIED" and h["bars"][0]["status"] is None
    assert c.get("/api/stocks/NOPE").status_code == 404
