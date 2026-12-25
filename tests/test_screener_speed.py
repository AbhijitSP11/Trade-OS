"""The faster screener must give the same numbers as the plain way of working them out."""
import numpy as np
import pandas as pd
import pytest

from tradeos.screener import engine, indicators, levels, more


def market(n_stocks=6, n=320, seed=3) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    days = pd.bdate_range(end="2025-02-14", periods=n - 1).union([pd.Timestamp("2025-02-01")])   # a Saturday budget session
    out = []
    for i in range(n_stocks):
        c = np.round(100 * np.exp(np.cumsum(rng.normal(0, 0.02, n))))      # whole rupees: many equal highs and flat days
        out.append(pd.DataFrame({"date": days, "symbol": f"S{i}", "open": c, "high": c + rng.integers(0, 3, n), "low": c - rng.integers(0, 3, n),
                                 "close": c, "volume": 1000.0 + rng.integers(0, 50, n), "deliv_pct": 40.0}))
    return pd.concat(out, ignore_index=True)


def plain_swings(b, pivot):
    h, l, out = b["high"].to_numpy(float), b["low"].to_numpy(float), []
    for i in range(pivot, len(h) - pivot):
        around_h, around_l = h[i - pivot:i + pivot + 1], l[i - pivot:i + pivot + 1]
        if np.isfinite(h[i]) and h[i] >= np.nanmax(around_h) and (around_h == h[i]).sum() == 1:
            out.append((i, "high", h[i]))
        if np.isfinite(l[i]) and l[i] <= np.nanmin(around_l) and (around_l == l[i]).sum() == 1:
            out.append((i, "low", l[i]))
    return out


@pytest.mark.parametrize("seed", range(5))
def test_swings_match_a_day_by_day_search(seed):
    b = market(1, seed=seed)
    b.loc[[40, 41, 200], ["high", "low"]] = np.nan            # days without a price
    got = levels.swings(b)
    assert [tuple(x) for x in got[["pos", "kind", "price"]].itertuples(index=False)] == plain_swings(b, levels.PIVOT) != []
    assert levels.swings(b.head(8)).empty


def test_weeks_match_the_calendar_with_a_saturday_session():
    b = market(1)
    w = b.set_index("date")["close"].resample("W-FRI").last().dropna()
    got = more.weekly_fields(b)
    assert got["w_close"] == w.iloc[-1] and got["w_sma30"] == pytest.approx(w.tail(30).mean())
    assert got["w_ret_4w"] == pytest.approx((w.iloc[-1] / w.iloc[-5] - 1) * 100)
    b2 = b[b["date"] <= "2025-02-01"]                       # ends on the Saturday, the first day of a new week
    w2 = b2.set_index("date")["close"].resample("W-FRI").last().dropna()
    assert more.weekly_fields(b2)["w_sma10"] == pytest.approx(w2.tail(10).mean())


def test_rsi_by_hand():
    up = pd.Series(np.arange(1.0, 40.0))
    r = indicators.rsi(up)
    assert r.iloc[:14].isna().all() and (r.iloc[14:] == 100).all()          # never a loss
    assert (indicators.rsi(up[::-1].reset_index(drop=True)).iloc[14:] == 0).all()
    assert (indicators.rsi(pd.Series([5.0] * 30)).iloc[14:] == 100).all()   # flat: as before, no loss counts as 100
    c = pd.Series([10.0, 12, 11, 14])                                       # n = 2: gains 2, 0, 3; losses 0, 1, 0
    gain, loss = ((2 / 2 + 0) / 2 + 3 / 2), ((0 + 1 / 2) / 2 + 0)
    assert indicators.rsi(c, 2).iloc[-1] == pytest.approx(100 - 100 / (1 + gain / loss))


def test_several_processes_give_the_same_rows_in_the_same_order(monkeypatch):
    b = market()
    one = engine._rows(b)
    monkeypatch.setattr(engine, "STOCKS_PER_WORKER", 2)
    monkeypatch.setattr(engine.os, "cpu_count", lambda: 2)
    assert engine._all_rows(b) == one and [r["symbol"] for r in one] == [f"S{i}" for i in range(6)]

    def broken(*a, **k):
        raise OSError("no more processes")
    monkeypatch.setattr(engine, "ProcessPoolExecutor", broken)
    assert engine._all_rows(b) == one
