import pandas as pd

from tradeos.data.universe import PointInTimeUniverse, parse_changes, parse_constituents

CONST = """Company Name,Industry,Symbol,Series,ISIN Code
Alpha Ltd.,Capital Goods,ALPHA,EQ,INE000A01011
Beta Ltd.,Information Technology,BETA,EQ,INE000B01011
Newco Ltd.,Healthcare,NEWCO,EQ,INE000C01011
"""
CHANGES = """# comment
effective_date,action,symbol,industry,old_symbol,source
2022-03-31,add,NEWCO,,,press release
2022-03-31,remove,GONE,Chemicals,,press release
2021-06-01,rename,BETA,,BETAOLD,symbol change
2020-09-25,add,BETAOLD,,,press release
"""


def make():
    return PointInTimeUniverse(parse_constituents(CONST), parse_changes(CHANGES))


def test_today_matches_current_list():
    assert make().members("2026-12-01") == {"ALPHA", "BETA", "NEWCO"}


def test_before_reconstitution_restores_removed_and_drops_added():
    u = make()
    assert u.members("2022-03-30") == {"ALPHA", "BETA", "GONE"}
    assert u.members("2022-03-31") == {"ALPHA", "BETA", "NEWCO"}  # effective that day


def test_rename_maps_old_symbol_to_current():
    u = make()
    assert u.members("2020-09-24") == {"ALPHA", "GONE"}  # BETA (as BETAOLD) not yet added
    assert "BETA" in u.members("2020-09-25")


def test_industry_for_removed_stock_comes_from_changes():
    assert make().industry("GONE") == "Chemicals"
    assert make().industry("UNKNOWNSYM") == "UNKNOWN"
