"""One-step data setup: files are recognised by content, checked before they replace anything, and what is missing is said."""
import pandas as pd
import pytest
from fastapi.testclient import TestClient

from tradeos.api import create_app
from tradeos.config import load_settings
from tradeos.data import setup
from tradeos.data.store import Store


@pytest.fixture()
def st(tmp_path, monkeypatch):
    st = load_settings()
    st.raw["paths"] = {"data_dir": str(tmp_path / "data"), "reports_dir": str(tmp_path / "reports")}
    object.__setattr__(st, "root", tmp_path)
    monkeypatch.delenv("UPSTOX_ACCESS_TOKEN", raising=False)
    return st


def nifty(first=0, n=500):
    return "Company Name,Industry,Symbol,Series,ISIN Code\n" + "".join(
        f"Company {i},Industry {i % 7},S{i:03d},EQ,INE{i:03d}A01011\n" for i in range(first, first + n))


def tri(start="2025-01-01", n=20, base=30000.0, col="Total Returns Index", name="NIFTY 50"):
    days = pd.bdate_range(start, periods=n)
    return f"Index Name,Date,{col}\n" + "".join(f"{name},{d:%d %b %Y},{base * (1 + 0.001 * i):.2f}\n" for i, d in enumerate(days))


ACTIONS = '"SYMBOL","COMPANY NAME","SERIES","PURPOSE","FACE VALUE","EX-DATE"\n"S001","Company 1","EQ","Bonus 1:1","10","05-Mar-2025"\n'
CHANGES = "effective_date,action,symbol,industry,old_symbol,source\n2025-03-28,add,S001,,,press\n2025-03-28,remove,GONE,Banks,,press\n"


def take(st, text, name="download.csv"):
    return setup.take(st, name, text.encode())


def states(st):
    return {i["key"]: i["state"] for i in setup.status(st)}


def test_nothing_here_is_said_for_every_kind_of_data(st):
    items = setup.status(st)
    assert {i["state"] for i in items} == {"missing"}
    assert all(i["how"] and i["without"] for i in items)


def test_files_are_known_by_their_columns_not_their_names(st):
    got = {setup.recognise(t) for t in (nifty(), CHANGES, ACTIONS, tri(), "\n# note\n" + CHANGES)}
    assert got == {"nifty500", "changes", "actions", "benchmark"}
    assert setup.recognise("Stock Name,ISIN,Quantity,Average buy price\n") is None and setup.recognise("") is None
    r = take(st, "Stock Name,ISIN,Quantity\nX,INE000A01011,5\n")
    assert not r["ok"] and "Portfolio" in r["text"] and not Store(st.data_dir).manual.joinpath("ind_nifty500list.csv").exists()


def test_a_wrong_list_does_not_replace_a_good_one(st):
    assert take(st, "\ufeff" + nifty())["ok"]
    path = Store(st.data_dir).manual / "ind_nifty500list.csv"
    before = path.read_text()
    assert "50 stocks" in take(st, nifty(n=50))["text"]                       # the Nifty 50 list has the same columns
    assert not take(st, nifty().replace("INE001A01011", ""))["ok"]
    assert path.read_text() == before


def test_a_new_list_names_the_stocks_whose_change_is_not_recorded(st):
    take(st, nifty())
    r = take(st, nifty(first=2))
    assert r["ok"] and "2 joined and 2 left" in r["text"] and "S000" in r["text"] and "S500" in r["text"]
    take(st, nifty())
    take(st, "effective_date,action,symbol,industry,old_symbol,source\n" + "".join(f"2025-03-28,{a},{s},,,p\n" for a, s in
             (("remove", "S000"), ("remove", "S001"), ("add", "S500"), ("add", "S501"))))
    assert "Not in your index changes" not in take(st, nifty(first=2))["text"]


def test_changes_are_added_not_overwritten_and_checked_against_500(st):
    take(st, nifty())
    assert take(st, CHANGES)["ok"] and "1 new changes, 3 in all" in take(st, CHANGES + "2024-09-30,remove,OLD,Banks,,press\n")["text"]
    assert states(st)["changes"] == "have" and [n for _, n in setup.members_by_date(st)] == [501, 500]
    take(st, "effective_date,action,symbol,industry,old_symbol,source\n" + "".join(f"2024-03-28,add,S{i:03d},,,p\n" for i in range(100, 130)))
    item = next(i for i in setup.status(st) if i["key"] == "changes")
    assert item["state"] == "partial" and "471 stocks, not 500" in item["detail"]
    assert not take(st, CHANGES.replace("add", "joined"))["ok"] and not take(st, CHANGES.replace("2025-03-28,add", ",add"))["ok"]


def test_the_price_index_or_another_index_is_not_the_benchmark(st):
    assert "leaves dividends out" in take(st, tri(col="Close"))["text"]
    assert "NIFTY 500" in take(st, tri(name="NIFTY 500"))["text"]
    assert take(st, tri())["ok"] and take(st, tri(start="2025-01-29", base=30600))["ok"]
    assert not take(st, tri(start="2025-02-26", base=12000))["ok"]              # no name given away, but it does not fit
    assert len(Store(st.data_dir).read_table("benchmark_tri")) == 40


def test_actions_are_stored_once(st):
    assert take(st, ACTIONS)["ok"] and "1 stored in all" in take(st, ACTIONS)["text"]
    assert not take(st, ACTIONS.replace("Bonus 1:1", "Annual General Meeting").replace("05-Mar-2025", "x"))["ok"]
    assert states(st)["actions"] == "partial"


def test_a_folder_and_the_page_take_several_files_and_report_each(st, tmp_path):
    folder = tmp_path / "downloads"
    folder.mkdir()
    for n, t in (("b.csv", nifty(first=1)), ("c.csv", CHANGES), ("x.csv", "a,b\n1,2\n")):
        (folder / n).write_text(t)
    (folder / "notes.txt").write_text("private")
    assert [p.name for p in setup.csv_files([str(folder)])] == ["b.csv", "c.csv", "x.csv"]
    with TestClient(create_app(st), base_url="http://127.0.0.1") as c:
        r = c.post("/api/setup/files", files=[("files", (p.name, p.read_bytes())) for p in setup.csv_files([str(folder)])],
                   headers={"origin": "http://127.0.0.1"})
        assert r.status_code == 200, r.text
        assert {f["file"]: f["ok"] for f in r.json()["files"]} == {"b.csv": True, "c.csv": True, "x.csv": False}
        assert {i["key"]: i["state"] for i in c.get("/api/setup").json()["items"]}["nifty500"] == "have"


def test_the_command_lists_what_is_missing_and_fails_on_a_refused_file(st, tmp_path, capsys):
    from argparse import Namespace
    from tradeos.cli import cmd_data_setup
    cmd_data_setup(st, Namespace(files=[], fetch=False))
    assert "[MISSING] Nifty 500 list" in capsys.readouterr().out
    (tmp_path / "x.csv").write_text(nifty(n=50))
    with pytest.raises(SystemExit):
        cmd_data_setup(st, Namespace(files=[str(tmp_path / "x.csv")], fetch=False))
    assert "[NOT ]" in capsys.readouterr().out
