import pandas as pd
import pytest

from tradeos.data.benchmark import parse_tri
from tradeos.data.dhan import nse_equity_ids, parse_candles
from tradeos.data.nse import classify_purpose, find_unadjusted_splits, parse_corporate_actions, parse_delivery


def test_parse_candles_epoch_to_ist_date():
    # 2024-01-01 00:00 IST == 2023-12-31 18:30 UTC
    payload = {"open": [10], "high": [11], "low": [9], "close": [10.5], "volume": [1000],
               "timestamp": [1704047400]}
    df = parse_candles(payload)
    assert df["date"].iloc[0] == pd.Timestamp("2024-01-01")
    assert parse_candles({}).empty


def test_scrip_master_mapping_prefers_eq():
    m = pd.DataFrame({
        "SEM_EXM_EXCH_ID": ["NSE", "NSE", "BSE", "NSE"],
        "SEM_SEGMENT": ["E", "E", "E", "D"],
        "SEM_SMST_SECURITY_ID": [1333, 9999, 500180, 5555],
        "SEM_INSTRUMENT_NAME": ["EQUITY", "EQUITY", "EQUITY", "FUTSTK"],
        "SEM_TRADING_SYMBOL": ["HDFCBANK", "HDFCBANK", "HDFCBANK", "HDFCBANK-FUT"],
        "SEM_SERIES": ["EQ", "BL", "A", "NA"],
    })
    ids = nse_equity_ids(m)
    assert ids.set_index("symbol").loc["HDFCBANK", "security_id"] == "1333"
    assert len(ids) == 1


def test_parse_delivery_strips_padding():
    text = (" SYMBOL, SERIES, DATE1, PREV_CLOSE, OPEN_PRICE, HIGH_PRICE, LOW_PRICE, LAST_PRICE, CLOSE_PRICE,"
            " AVG_PRICE, TTL_TRD_QNTY, TURNOVER_LACS, NO_OF_TRADES, DELIV_QTY, DELIV_PER\n"
            "RELIANCE, EQ, 11-Dec-2026, 1500, 1501, 1510, 1490, 1505, 1504.5, 1502, 1000000, 15020.5, 50000, 550000, 55.00\n"
            "RELIANCE, N1, 11-Dec-2026, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, -, -\n")
    df = parse_delivery(text)
    assert len(df) == 1
    r = df.iloc[0]
    assert r["symbol"] == "RELIANCE" and r["deliv_pct"] == 55.0 and r["date"] == pd.Timestamp("2026-12-11")


@pytest.mark.parametrize("purpose,expected", [
    ("Interim Dividend - Rs 5 Per Share", [("dividend", 5.0)]),
    ("Dividend - Rs 2.50 Per Share / Special Dividend - Rs 1 Per Share", [("dividend", 2.5), ("dividend", 1.0)]),
    ("Face Value Split (Sub-Division) - From Rs 10/- Per Share To Rs 2/- Per Share", [("split", 5.0)]),
    ("Bonus 1:1", [("bonus", 2.0)]),
    ("Annual General Meeting", []),
])
def test_classify_purpose(purpose, expected):
    assert [(e["kind"], e["value"]) for e in classify_purpose(purpose)] == expected


def test_parse_corporate_actions_and_split_check():
    text = ('"SYMBOL","COMPANY NAME","SERIES","PURPOSE","FACE VALUE","EX-DATE","RECORD DATE"\n'
            '"ABC","Abc Ltd","EQ","Face Value Split (Sub-Division) - From Rs 10/- Per Share To Rs 2/- Per Share","10","15-Mar-2024","15-Mar-2024"\n'
            '"ABC","Abc Ltd","EQ","Dividend - Rs 3 Per Share","2","10-Jul-2024","10-Jul-2024"\n')
    ca = parse_corporate_actions(text)
    assert list(ca["kind"]) == ["split", "dividend"]
    assert ca["ex_date"].iloc[0] == pd.Timestamp("2024-03-15")
    unadjusted = pd.DataFrame({"date": pd.to_datetime(["2024-03-14", "2024-03-15"]),
                               "open": [1000, 201], "high": [1000, 205], "low": [990, 199],
                               "close": [1000, 202], "volume": [1, 1]})
    assert find_unadjusted_splits(unadjusted, ca, "ABC") == [pd.Timestamp("2024-03-15")]
    adjusted = unadjusted.assign(open=[200, 201], close=[200, 202])
    assert find_unadjusted_splits(adjusted, ca, "ABC") == []


def test_parse_tri_flexible_headers():
    text = "Index Name,Date,Total Returns Index\nNIFTY 50,02 Jan 2024,32000.5\nNIFTY 50,01 Jan 2024,\"31,900.25\"\n"
    df = parse_tri(text)
    assert list(df["tri"]) == [31900.25, 32000.5]
