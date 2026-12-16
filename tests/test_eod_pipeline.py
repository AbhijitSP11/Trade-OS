"""BRD free-EOD pipeline: providers, validation, storage. No network: NSE and Yahoo are faked."""
from datetime import date

import numpy as np
import pandas as pd
import pytest

from tradeos.config import load_settings
from tradeos.data import pipeline
from tradeos.data.nse import parse_bhavcopy_full
from tradeos.data.providers import ProviderDisabled, build_providers
from tradeos.data.providers.moneycontrol import MoneycontrolProvider
from tradeos.data.providers.nse_bhavcopy import NSEBhavcopyProvider
from tradeos.data.providers.yahoo import YahooFinanceProvider, reshape_download
from tradeos.data.store import Store
from tradeos.data.validate import (INVALID, UNVERIFIED, VERIFIED, ValidationConfig, usable_ohlcv, validate,
                                   yahoo_unadjusted_close)

HEADER = (" SYMBOL, SERIES, DATE1, PREV_CLOSE, OPEN_PRICE, HIGH_PRICE, LOW_PRICE, LAST_PRICE, CLOSE_PRICE,"
          " AVG_PRICE, TTL_TRD_QNTY, TURNOVER_LACS, NO_OF_TRADES, DELIV_QTY, DELIV_PER\n")


def bhav(day: date, rows: list[tuple]) -> str:
    """rows: (symbol, series, prev, open, high, low, close, volume)"""
    lines = [HEADER]
    for sym, ser, prev, o, h, l, c, v in rows:
        lines.append(f"{sym}, {ser}, {day:%d-%b-%Y}, {prev}, {o}, {h}, {l}, {c}, {c}, {c}, {v}, 1, 1, {v // 2}, 50.00\n")
    return "".join(lines)


def test_parse_bhavcopy_prefers_eq_and_keeps_actual_prices():
    text = bhav(date(2026, 12, 11), [("ABC", "BE", 99, 100, 101, 98, 100, 10), ("ABC", "EQ", 99, 100, 102, 97, 101, 500),
                                     ("XYZ", "N1", 1, 1, 1, 1, 1, 1)])
    df = parse_bhavcopy_full(text)
    assert list(df["symbol"]) == ["ABC"]
    r = df.iloc[0]
    assert r["series"] == "EQ" and r["close"] == 101 and r["prev_close"] == 99 and r["volume"] == 500
    assert r["source"] == "NSE" and r["date"] == pd.Timestamp("2026-12-11")


class FakeResp:
    def __init__(self, status, text=""):
        self.status_code, self.text = status, text

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(self.status_code)


class FakeNse:
    def __init__(self, files):
        self.files, self.calls = files, []

    def get(self, url):
        self.calls.append(url)
        key = url.rsplit("_", 1)[1].split(".")[0]
        return FakeResp(200, self.files[key]) if key in self.files else FakeResp(404)


def test_nse_provider_caches_raw_files_and_remembers_holidays(tmp_path):
    d1, d2 = date(2026, 12, 7), date(2026, 12, 8)  # Monday, Tuesday (Tuesday = holiday here)
    fake = FakeNse({"07122026": bhav(d1, [("ABC", "EQ", 99, 100, 101, 98, 100, 10)])})
    p = NSEBhavcopyProvider(tmp_path, session=fake, today=date(2026, 12, 12))
    bars = p.daily_bars(None, d1, date(2026, 12, 13))
    assert len(bars) == 1 and p.raw_path(d1).exists()
    assert len(fake.calls) == 5  # Mon-Fri only, no weekend requests
    fake.calls.clear()
    p.daily_bars(None, d1, date(2026, 12, 11))
    assert fake.calls == []  # raw file reused, past 404s remembered


def test_nse_provider_rejects_html_block_page(tmp_path):
    fake = FakeNse({"07122026": "<html>Access denied</html>"})
    p = NSEBhavcopyProvider(tmp_path, session=fake, today=date(2026, 12, 12))
    assert p.daily_bars(None, date(2026, 12, 7), date(2026, 12, 7)).empty
    assert p.failures and not p.raw_path(date(2026, 12, 7)).exists()


def fake_yahoo_frame(tickers, dates, closes, splits=None):
    cols = pd.MultiIndex.from_product([tickers, ["Open", "High", "Low", "Close", "Adj Close", "Volume",
                                                 "Dividends", "Stock Splits"]])
    df = pd.DataFrame(index=pd.DatetimeIndex(dates), columns=cols, dtype=float)
    for t in tickers:
        c = np.array(closes[t], float)
        for k in ("Open", "High", "Low", "Close", "Adj Close"):
            df[(t, k)] = c
        df[(t, "Volume")] = 1000.0
        df[(t, "Dividends")] = 0.0
        df[(t, "Stock Splits")] = (splits or {}).get(t, [0.0] * len(dates))
    return df


def test_reshape_yahoo_download_strips_suffix():
    raw = fake_yahoo_frame(["ABC.NS"], ["2026-12-07", "2026-12-08"], {"ABC.NS": [100, 101]})
    out = reshape_download(raw, ["ABC.NS", "GONE.NS"], ".NS")
    assert list(out["symbol"].unique()) == ["ABC"] and list(out["close"]) == [100, 101]


def test_yahoo_provider_reports_missing_symbols(tmp_path):
    raw = fake_yahoo_frame(["ABC.NS"], ["2026-12-07"], {"ABC.NS": [100]})
    p = YahooFinanceProvider(tmp_path, downloader=lambda t, s, e: raw, seconds_between_batches=0)
    out = p.daily_bars(["ABC", "GONE"], date(2026, 12, 7), date(2026, 12, 7))
    assert len(out) == 1 and p.failures == [(["GONE"], "no data from Yahoo")]
    assert list((tmp_path / "yahoo").glob("*.parquet"))  # raw download kept


def test_yahoo_unadjust_only_splits_known_when_fetched():
    y = pd.DataFrame({
        "date": pd.to_datetime(["2026-01-01", "2026-01-02", "2026-01-05", "2025-12-01"]),
        "symbol": ["ABC", "ABC", "ABC", "ABC"],
        "close": [20.0, 20.5, 21.0, 100.0],
        "split": [0, 0, 5.0, 0],
        "fetched_at": pd.to_datetime(["2026-01-10", "2026-01-10", "2026-01-10", "2025-12-02"]),
    })
    u = yahoo_unadjusted_close(y).set_index("date")["yahoo_close"]
    assert u[pd.Timestamp("2026-01-01")] == 100.0      # fetched after the split: undo it
    assert u[pd.Timestamp("2026-01-05")] == 21.0       # ex-date itself is post-split
    assert u[pd.Timestamp("2025-12-01")] == 100.0      # fetched before the split: already actual


def nse_rows(symbol, dates, closes, prev=None, **over):
    n = len(dates)
    c = np.array(closes, float)
    p = np.array(prev if prev is not None else np.r_[c[0], c[:-1]], float)
    df = pd.DataFrame({"date": pd.to_datetime(dates), "symbol": symbol, "series": "EQ", "prev_close": p,
                       "open": c, "high": c * 1.01, "low": c * 0.99, "close": c, "volume": 1000, "deliv_pct": 50.0})
    for k, v in over.items():
        df[k] = v
    return df


DATES = ["2026-12-07", "2026-12-08", "2026-12-09", "2026-12-10"]


def test_validate_statuses_and_reasons():
    nse = pd.concat([nse_rows("ABC", DATES, [100, 101, 102, 103]),
                     nse_rows("BAD", DATES[:1], [50], high=40.0)])
    yahoo = pd.DataFrame({"date": pd.to_datetime(DATES[:3]), "symbol": "ABC", "close": [100, 101, 110],
                          "split": 0.0, "fetched_at": pd.Timestamp("2026-12-11")})
    v = validate(nse, yahoo, None, ValidationConfig()).set_index(["symbol", "date"])
    assert v.loc[("ABC", pd.Timestamp(DATES[0])), "status"] == VERIFIED
    row = v.loc[("ABC", pd.Timestamp(DATES[2]))]
    assert row["status"] == UNVERIFIED and "Yahoo close differs" in row["reasons"]
    assert "no Yahoo row" in v.loc[("ABC", pd.Timestamp(DATES[3])), "reasons"]
    bad = v.loc[("BAD", pd.Timestamp(DATES[0]))]
    assert bad["status"] == INVALID and "high below low" in bad["reasons"]


def test_validate_without_secondary_never_verifies():
    v = validate(nse_rows("ABC", DATES, [100, 101, 102, 103]), None, None, ValidationConfig(secondary_enabled=False))
    assert set(v["status"]) == {UNVERIFIED}


def test_split_inferred_from_nse_prev_close_and_adjusted():
    # 1:5 split on the third day: NSE sets PREV_CLOSE to 101/5 = 20.2
    nse = nse_rows("ABC", DATES, [100, 101, 20.4, 20.6], prev=[100, 100, 20.2, 20.4])
    yahoo = pd.DataFrame({"date": pd.to_datetime(DATES), "symbol": "ABC", "close": [20, 20.2, 20.4, 20.6],
                          "split": [0, 0, 5.0, 0], "fetched_at": pd.Timestamp("2026-12-11")})
    v = validate(nse, yahoo, None, ValidationConfig())
    assert list(v["split_factor"].round(6)) == [5, 5, 1, 1]
    assert v["status"].iloc[2] == UNVERIFIED and "ratio inferred" in v["reasons"].iloc[2]
    assert v["status"].iloc[0] == VERIFIED  # Yahoo's split-adjusted close was un-adjusted to 100
    adj = usable_ohlcv(v, [VERIFIED, UNVERIFIED])["ABC"]
    assert adj["close"].round(2).tolist() == [20.0, 20.2, 20.4, 20.6]
    assert adj["volume"].tolist() == [5000, 5000, 1000, 1000]


def test_known_split_and_dividend_adjustment():
    nse = nse_rows("ABC", DATES, [100, 101, 20.4, 20.6], prev=[100, 100, 20.2, 20.4])
    actions = pd.DataFrame({"symbol": ["ABC", "ABC"], "ex_date": pd.to_datetime([DATES[2], DATES[3]]),
                            "kind": ["split", "dividend"], "value": [5.0, 0.204], "purpose": ["", ""]})
    v = validate(nse, None, actions, ValidationConfig(secondary_enabled=False))
    assert "ratio inferred" not in v["reasons"].iloc[2]
    # dividend of 0.204 on a 20.4 close = 1% factor on every earlier day
    assert v["adj_close"].round(4).tolist() == [19.8, 19.998, 20.196, 20.6]


def test_big_move_needs_confirmation():
    nse = nse_rows("ABC", DATES[:2], [100, 130])
    v = validate(nse, None, None, ValidationConfig(secondary_enabled=False))
    assert "moved +30.0% with no corporate action" in v["reasons"].iloc[1]
    yahoo = pd.DataFrame({"date": pd.to_datetime(DATES[:2]), "symbol": "ABC", "close": [100, 130], "split": 0.0})
    v = validate(nse, yahoo, None, ValidationConfig())
    assert v["status"].iloc[1] == VERIFIED and "confirmed by Yahoo" in v["reasons"].iloc[1]


# ---- settings and providers ------------------------------------------------------------

def settings(tmp_path):
    st = load_settings()
    st.raw["paths"] = {"data_dir": str(tmp_path / "data"), "reports_dir": str(tmp_path / "reports")}
    object.__setattr__(st, "root", tmp_path)
    return st


def test_env_overrides_brd_keys(tmp_path, monkeypatch):
    st = settings(tmp_path)
    monkeypatch.delenv("PRIMARY_EOD_PROVIDER", raising=False)
    assert st.data("ENABLE_DHAN") is False and st.data("PRIMARY_EOD_PROVIDER") == "UPSTOX"
    monkeypatch.setenv("PRIMARY_EOD_PROVIDER", "NSE")
    assert st.data("PRIMARY_EOD_PROVIDER") == "NSE"
    monkeypatch.setenv("ENABLE_DHAN", "true")
    assert st.data("ENABLE_DHAN") is True
    monkeypatch.setenv("ENABLE_DHAN", "maybe")
    with pytest.raises(ValueError):
        st.data("ENABLE_DHAN")


def test_paid_and_unofficial_providers_are_off_by_default(tmp_path, monkeypatch):
    st = settings(tmp_path)
    ps = build_providers(st)
    assert ps["NSE"].enabled and ps["YAHOO"].enabled
    assert not ps["DHAN"].enabled and not ps["MONEYCONTROL"].enabled
    with pytest.raises(ProviderDisabled):
        ps["DHAN"].daily_bars(["ABC"], date(2026, 1, 1), date(2026, 1, 2))
    with pytest.raises(ProviderDisabled):
        MoneycontrolProvider(requested=True).daily_bars(["ABC"], date(2026, 1, 1), date(2026, 1, 2))
    monkeypatch.setenv("REALTIME_DATA_ENABLED", "true")
    with pytest.raises(ValueError, match="ENABLE_DHAN"):
        build_providers(st)


def test_parse_range():
    assert pipeline.parse_range("5y", date(2026, 12, 12)) == date(2021, 12, 12)
    with pytest.raises(ValueError):
        pipeline.parse_range("five years", date(2026, 12, 12))


# ---- end to end -----------------------------------------------------------------------------

def test_run_eod_end_to_end(tmp_path, monkeypatch):
    monkeypatch.setenv("PRIMARY_EOD_PROVIDER", "NSE")
    st = settings(tmp_path)
    days = [date(2026, 12, d) for d in (7, 8, 9, 10, 11)]
    files = {f"{d:%d%m%Y}": bhav(d, [("ABC", "EQ", 100 + i, 100 + i, 102 + i, 99 + i, 101 + i, 1000),
                                     ("XYZ", "EQ", 50, 50, 49, 51, 50, 10)])  # XYZ: high below low
             for i, d in enumerate(days)}
    yraw = fake_yahoo_frame(["ABC.NS", "XYZ.NS"], [str(d) for d in days],
                            {"ABC.NS": [101, 102, 103, 104, 105], "XYZ.NS": [50] * 5})

    real = build_providers

    def fake_build(s):
        ps = real(s)
        ps["NSE"] = NSEBhavcopyProvider(s.data_dir / "raw", session=FakeNse(files), today=date(2026, 12, 12))
        ps["YAHOO"] = YahooFinanceProvider(s.data_dir / "raw", downloader=lambda t, a, b: yraw, seconds_between_batches=0)
        return ps

    monkeypatch.setattr(pipeline, "build_providers", fake_build)
    out = pipeline.run_eod(st, start=days[0], end=days[-1], symbols=["ABC", "XYZ"], echo=lambda *_: None)
    assert out["counts"] == {VERIFIED: 5, UNVERIFIED: 0, INVALID: 5}
    store = Store(st.data_dir)
    assert len(store.read_partitioned("eod")) == 10
    assert store.read_ohlcv("ABC")["close"].tolist() == [101, 102, 103, 104, 105]
    assert store.read_ohlcv("XYZ") is None  # INVALID rows never reach the backtester
    assert pipeline.latest_log(store)["steps"][0]["step"] == "nse_fetch"
    assert store.read_table("delivery") is not None
