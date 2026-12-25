"""The data report: every count worked out by hand on a small made-up market."""
import json
from datetime import datetime

import pandas as pd
import pytest

from test_setup import CHANGES, nifty, st  # noqa: F401
from tradeos.data import report, sessions, setup
from tradeos.data.store import Store

NOW = datetime(2025, 2, 14, 22, 0, tzinfo=sessions.IST)
DAYS = [str(d) for d in sessions.load().between("2024-11-01", "2025-02-14")]


def fill(st, skip=()):  # noqa: F811
    """S000-S009 trade every day but `skip`; S010 stopped on 30 Dec; S011 started on 2 Jan and lacks 10 Jan."""
    rows = [(d, f"S{i:03d}") for d in DAYS if d not in skip for i in range(10)]
    rows += [(d, "S010") for d in DAYS if d <= "2024-12-30"] + [(d, "S011") for d in DAYS if d >= "2025-01-02" and d != "2025-01-10"]
    df = pd.DataFrame(rows, columns=["date", "symbol"]).assign(open=10.0, high=10.0, low=10.0, close=10.0, volume=1.0, source="UPSTOX")
    df["date"] = pd.to_datetime(df["date"])
    s = Store(st.data_dir)
    s.write_partitioned("eod", df)
    s.write_partitioned("eod_validated", df[["date", "symbol"]].assign(status=["VERIFIED" if x == "S000" else "UNVERIFIED" for x in df["symbol"]]))
    return df


def run_log(st, day, hour=20, finished=True):  # noqa: F811
    p = Store(st.data_dir).data_dir / "logs" / f"eod-{day.replace('-', '')}-{hour:02d}0000.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps({"kind": "eod", "finished": f"{day}T{hour:02d}:10:00+05:30"} if finished else {"kind": "eod"}))


def test_counts_match_a_count_by_hand(st):  # noqa: F811
    df = fill(st, skip={"2025-01-21"})
    r = report.build(st, NOW)
    assert (r["stocks"], r["rows"], r["first"], r["last"]) == (12, len(df), "2024-11-01", "2025-02-14")
    # 21 Jan: only S011 traded. 10 Jan: 10 of the 12 stocks that traded in the days before, under nine tenths
    assert r["missing"] == [] and [p["date"] for p in r["partial"]] == ["2025-01-10", "2025-01-21"]
    assert r["stocks_with_holes"] == 11 and r["holes"] == 11                                   # ten miss the 21st, S011 the 10th
    assert r["stopped"] == 1 and [(y["year"], y["stopped"]) for y in r["years"]] == [(2024, 1), (2025, 0)]
    assert r["unverified_pct"] == pytest.approx(100 * (1 - (len(DAYS) - 1) / len(df)), abs=0.06)
    assert r["history"] == {"five_years": 0, "one_year": 0, "under_one_year": 12}
    assert r["index"] is None and "unknown" in "\n".join(report.lines(r))


def test_a_day_without_any_price_is_missing_not_a_holiday(st):  # noqa: F811
    fill(st)
    s = Store(st.data_dir)
    e = s.read_partitioned("eod")
    s.write_partitioned("eod", e[e["date"] != "2025-01-21"])
    r = report.build(st, NOW)
    assert r["missing"] == ["2025-01-21"] and "2024-12-25" not in r["missing"]
    assert next(y for y in r["years"] if y["year"] == 2025)["missing_days"] == 1


def test_index_members_without_prices_are_counted(st):  # noqa: F811
    fill(st)
    setup.take(st, "a", nifty().encode())
    setup.take(st, "b", (CHANGES + "2025-01-05,remove,S010,,,p\n").encode())
    r = report.build(st, NOW)["index"]
    assert r == {"ever": 501, "without_prices": 489, "stopped": 1}


def test_evenings_count_only_finished_runs_on_whole_days(st):  # noqa: F811
    fill(st)
    x = lambda: report.build(st, NOW)["evenings"]  # noqa: E731
    assert x()["streak"] == 0 and x()["ran"] == 0
    for d in DAYS[-6:]:
        run_log(st, d)
    assert x()["streak"] == 6 and x()["ran"] == 6
    run_log(st, DAYS[-7], finished=False)               # broken off: not a finished run
    run_log(st, DAYS[-7], hour=12)                      # before the close: it had no closing prices
    assert x()["streak"] == 6
    run_log(st, DAYS[-7], hour=21)
    assert x()["streak"] == 7
    e = Store(st.data_dir).read_partitioned("eod")
    Store(st.data_dir).write_partitioned("eod", e[~((e["date"] == DAYS[-3]) & (e["symbol"] < "S005"))])
    assert x()["streak"] == 2                           # the run finished, but the day is only half there


def test_sessions_after_the_newest_price_are_not_whole(st):  # noqa: F811
    """A run that finished without fetching anything new must not count as a good evening."""
    fill(st)
    later = [str(d) for d in sessions.load(st).between("2025-02-17", "2025-02-19")]
    for d in DAYS[-20:] + later:
        run_log(st, d)
    x = report.build(st, datetime(2025, 2, 19, 22, 0, tzinfo=sessions.IST))["evenings"]
    assert x["streak"] == 0 and [d["whole"] for d in x["days"][:4]] == [False, False, False, True]


def test_no_prices_is_said(st):  # noqa: F811
    assert report.lines(report.build(st, NOW)) == ["No prices are stored."]
