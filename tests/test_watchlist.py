import numpy as np
import pandas as pd
import pytest

from tradeos.config import load_settings
from tradeos.data.store import Store
from tradeos.rules.rulebook import RulebookError, load_rulebook, parse_rulebook, register, rules_path, save_rulebook, versions
from tradeos.rules.scoring import AVOID, BUY, WATCH, evaluate, score_all
from tradeos.rules.watchlist import SNAPSHOTS, add_manual, drop, stock_detail, update_watchlist, watchlist_view

GOOD_FUND = {"roe": 25.0, "debt_equity": 0.2, "sales_growth_3y": 18.0, "profit_growth_3y": 20.0,
             "promoter_holding_pct": 60.0, "promoter_pledge_pct": 0.0, "pe_vs_5y_avg": 0.9, "peg": 1.2}
GOOD_TECH = {"in_nifty500": True, "traded_value_cr": 50.0, "above_sma200": True, "from_52w_high_pct": -5.0,
             "sma200_rising": True, "above_sma50": True, "ret_3m": 15.0, "rsi14": 60.0, "close": 500.0}


@pytest.fixture()
def st(tmp_path):
    st = load_settings()
    st.raw["paths"] = {"data_dir": str(tmp_path / "data"), "reports_dir": str(tmp_path / "reports")}
    (tmp_path / "config").mkdir()
    real = rules_path(st)
    object.__setattr__(st, "root", tmp_path)
    (tmp_path / "config" / "rules.example.toml").write_text(real.read_text())
    return st


@pytest.fixture()
def rb(st):
    return load_rulebook(st)


def screen_rows(date, **over):
    """A screener table: GOOD passes everything, TECHONLY has no fundamentals, WEAK fails a filter."""
    rows = [{"symbol": "GOOD", **GOOD_TECH}, {"symbol": "TECHONLY", **GOOD_TECH},
            {"symbol": "WEAK", **GOOD_TECH, "above_sma200": False, "sma200_rising": False}]
    for r in rows:
        r.update({"date": date, "company": r["symbol"].title(), "sector": "Test", **over.get(r["symbol"], {})})
    return pd.DataFrame(rows)


def write_fund(st, rows):
    store = Store(st.data_dir)
    pd.DataFrame(rows).to_csv(store.manual / "fundamentals.csv", index=False)


def good_fund_csv(st):
    write_fund(st, [{"symbol": "GOOD", "as_of": "2026-12-01", **{k: v for k, v in GOOD_FUND.items() if k != "pe_vs_5y_avg"},
                     "pe": 27.0, "pe_5y_avg": 30.0}])


# ---- rulebook --------------------------------------------------------------------------------

def test_default_rulebook_adds_to_100_and_registers_v1(rb):
    assert rb.total_points == 100 and not rb.warnings and rb.version == 1
    assert {g for g in (r.group for r in rb.scores)} == {"Trend", "Quality and growth", "Valuation"}
    assert sum(r.points for r in rb.scores if r.group == "Valuation") == 20


def test_versions_follow_rules_not_comments(st, rb):
    text = rules_path(st).read_text()
    assert register(st, parse_rulebook(text + "\n# a note\n")).version == 1
    assert register(st, parse_rulebook(text.replace('name = "Default', 'name = "Renamed'))).version == 1
    changed = save_rulebook(st, text.replace("buy_min = 70", "buy_min = 75"))
    assert changed.version == 2 and (st.root / "config" / "rules.toml").exists()
    assert load_rulebook(st).version == 2 and [v["version"] for v in versions(st)] == [2, 1]


@pytest.mark.parametrize("bad, msg", [
    ('[[score]]\nid="a"\nfield="x"\nop="~"\nvalue=1\npoints=1', "op"),
    ('[[score]]\nid="a"\nfield="x"\nop=">"\nvalue=1\npoints=1\n[[filter]]\nid="a"\nfield="y"\nop=">"\nvalue=1', "unique"),
    ('[[score]]\nid="a"\nfield="x"\nop="between"\nvalue=[5,1]\npoints=1', "between"),
    ('[[score]]\nid="a"\nfield="x"\nop=">"\nvalue=1', "points"),
    ('[[filter]]\nid="a"\nfield="x"\nop=">"\nvalue=1', "at least one"),
    ('[oops]\n', "unknown section"),
])
def test_rulebook_errors_are_plain(bad, msg):
    with pytest.raises(RulebookError, match=msg):
        parse_rulebook(bad)


def test_points_not_100_are_scaled_with_a_warning():
    rb = parse_rulebook('[[score]]\nid="a"\nfield="x"\nop=">"\nvalue=1\npoints=4\n'
                        '[[score]]\nid="b"\nfield="y"\nop=">"\nvalue=1\npoints=1')
    assert rb.warnings and evaluate({"x": 2, "y": 0}, rb)["score"] == 80.0


# ---- scoring -----------------------------------------------------------------------------------

def test_full_pass_is_buy_candidate(rb):
    e = evaluate({**GOOD_TECH, **GOOD_FUND}, rb)
    assert e["score"] == 100 and e["verdict"] == BUY and e["passes_filters"] and not e["incomplete"]


def test_missing_fundamentals_caps_at_watch(rb):
    e = evaluate(dict(GOOD_TECH), rb)
    assert e["score"] == 40 and e["score_if_complete"] == 100 and e["incomplete"] and e["passes_filters"]
    assert e["verdict"] == AVOID  # 40 is under the Watch line of 50
    e = evaluate({**GOOD_TECH, "roe": 25.0, "sales_growth_3y": 18.0, "profit_growth_3y": 20.0}, rb)
    assert e["verdict"] == WATCH and e["score"] == 70 and "missing" in e["reason"]


def test_disqualifier_and_failed_filter_win_over_score(rb):
    e = evaluate({**GOOD_TECH, **GOOD_FUND, "promoter_pledge_pct": 12.0}, rb)
    assert e["verdict"] == AVOID and e["disqualified"] and "pledge" in e["reason"].lower()
    e = evaluate({**GOOD_TECH, **GOOD_FUND, "above_sma200": False}, rb)
    assert e["verdict"] == AVOID and not e["passes_filters"] and "200-day" in e["reason"]


def test_exclude_missing_keeps_incomplete_off(st):
    text = rules_path(st).read_text().replace('missing_data = "include"', 'missing_data = "exclude"')
    assert not evaluate(dict(GOOD_TECH), parse_rulebook(text))["passes_filters"]


def test_score_all_joins_fundamentals_file(st, rb):
    good_fund_csv(st)
    s = score_all(st, rb, screen_rows("2026-12-11")).set_index("symbol")
    assert s.at["GOOD", "verdict"] == BUY and s.at["GOOD", "score"] == 100
    assert s.at["TECHONLY", "incomplete"] and s.at["WEAK", "verdict"] == AVOID


# ---- watchlist ---------------------------------------------------------------------------------

def test_update_adds_passes_and_is_idempotent(st, rb):
    good_fund_csv(st)
    r = update_watchlist(st, rb, screen_rows("2026-12-11"))
    assert r["date"] == "2026-12-11" and r["added"] == ["GOOD", "TECHONLY"] and r["active"] == 2
    assert update_watchlist(st, rb, screen_rows("2026-12-11"))["added"] == []
    store = Store(st.data_dir)
    daily = store.read_partitioned("watchlist_daily")
    assert len(daily) == 2 and set(daily["rulebook"]) == {"v1"}
    snaps = store.read_partitioned(SNAPSHOTS)
    # watched stocks plus every Nifty 500 stock (WEAK is in the Nifty 500 but not watched)
    assert set(snaps["symbol"]) == {"GOOD", "TECHONLY", "WEAK"}
    assert '"roe": 25.0' in snaps.set_index("symbol").at["GOOD", "params"]


def test_archive_after_failing_days(st, rb):
    good_fund_csv(st)
    update_watchlist(st, rb, screen_rows("2026-12-01"))
    fail = {"TECHONLY": {"above_sma200": False}}
    days = pd.bdate_range("2026-12-02", periods=10)
    for i, d in enumerate(days):
        r = update_watchlist(st, rb, screen_rows(str(d.date()), **fail))
        assert ("TECHONLY" in r["archived"]) == (i == 9)
    v = watchlist_view(st)
    assert [x["symbol"] for x in v["active"]] == ["GOOD"]
    assert v["archived"][0]["symbol"] == "TECHONLY" and "200-day" in v["archived"][0]["archived_reason"]


def test_max_active_takes_best_complete_first(st):
    good_fund_csv(st)
    text = rules_path(st).read_text().replace("max_active = 50", "max_active = 1")
    rb = register(st, parse_rulebook(text))
    assert update_watchlist(st, rb, screen_rows("2026-12-11"))["added"] == ["GOOD"]


def test_manual_add_drop_and_view(st, rb):
    n = 260
    c = np.linspace(100, 130, n)
    dates = pd.bdate_range(end="2026-12-11", periods=n)
    bars = pd.concat([
        pd.DataFrame({"date": dates, "symbol": "ABC", "open": c, "high": c * 1.01, "low": c * 0.99, "close": c, "volume": 1e6}),
        pd.DataFrame({"date": dates, "symbol": "NIFTYBEES", "open": c, "high": c, "low": c, "close": np.linspace(100, 110, n), "volume": 1e6}),
    ])
    Store(st.data_dir).upsert_partitioned("eod", bars, ["symbol", "date"])
    e = add_manual(st, "abc", note="friend's tip")
    assert e["source"] == "manual" and e["added_price"] == pytest.approx(130.0)
    with pytest.raises(ValueError, match="already"):
        add_manual(st, "ABC")
    v = watchlist_view(st)
    row = v["active"][0]
    assert row["symbol"] == "ABC" and row["verdict"] in (AVOID, WATCH, BUY) and row["since_added_pct"] == pytest.approx(0)
    assert v["benchmark"].startswith("Nifty 50")
    d = stock_detail(st, "ABC")
    assert d["history"] and {"filters", "scores", "disqualifiers"} <= set(d["breakdown"])
    assert drop(st, "ABC") and watchlist_view(st)["active"] == []


def test_missing_values_are_none_not_nan(st, rb):
    import json
    row = screen_rows("2026-12-11").assign(rsi14=[float("nan"), 50.0, 50.0])
    s = score_all(st, rb, row)
    b = json.loads(s.iloc[0]["breakdown"])
    rsi = next(x for x in b["scores"] if x["id"] == "healthy_rsi")
    assert rsi["value"] is None and rsi["status"] == "missing"
    assert "NaN" not in s.iloc[0]["breakdown"]
