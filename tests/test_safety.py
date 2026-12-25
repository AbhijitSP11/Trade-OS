"""Phase one safety: crash-safe writes, one writer at a time, backup, and no silent loss."""
import subprocess
import sys

import pandas as pd
import pytest

from tradeos import files
from tradeos.data.store import Store
from tradeos.paper import desk

from test_borrowed import st  # noqa: F401  (fixture: a small synthetic market)


def frame(symbol, dates, close=10.0):
    return pd.DataFrame({"date": pd.to_datetime(dates), "symbol": symbol, "close": close})


def test_failed_write_keeps_the_old_file(tmp_path):
    p = tmp_path / "a.json"
    files.write_text(p, "old")

    def boom(tmp):
        tmp.write_text("half")
        raise OSError("disk full")

    with pytest.raises(OSError):
        files.atomic_write(p, boom)
    assert p.read_text() == "old"
    assert [x.name for x in tmp_path.iterdir()] == ["a.json"]


def test_replacing_a_table_never_leaves_it_empty(tmp_path, monkeypatch):
    store = Store(tmp_path)
    store.write_partitioned("t", frame("A", ["2023-01-02", "2024-01-02"]))

    def boom(df, path):
        raise OSError("disk full")

    monkeypatch.setattr("tradeos.data.store._write_parquet", boom)
    with pytest.raises(OSError):
        store.write_partitioned("t", frame("A", ["2025-01-02"]))
    assert len(store.read_partitioned("t")) == 2


def test_replace_symbol_keeps_history_if_interrupted(tmp_path, monkeypatch):
    store = Store(tmp_path)
    store.upsert_partitioned("t", pd.concat([frame("A", ["2023-01-02", "2024-01-02"]),
                                             frame("B", ["2024-01-02"])]), ["symbol", "date"])

    def boom(df, path):
        raise OSError("disk full")

    monkeypatch.setattr("tradeos.data.store._write_parquet", boom)
    with pytest.raises(OSError):
        store.replace_symbol("t", "A", frame("A", ["2023-01-02", "2024-01-02"], 5.0))
    monkeypatch.undo()
    assert len(store.read_partitioned("t", symbols=["A"])) == 2
    store.replace_symbol("t", "A", frame("A", ["2024-01-03"], 5.0))
    assert list(store.read_partitioned("t", symbols=["A"])["close"]) == [5.0]
    assert len(store.read_partitioned("t", symbols=["B"])) == 1


def test_two_processes_appending_both_survive(tmp_path):
    code = ("import sys, pandas as pd; from tradeos.data.store import Store\n"
            "s = Store(sys.argv[1])\n"
            "for i in range(15):\n"
            "    s.append_table('log', pd.DataFrame([{'who': sys.argv[2], 'i': i}]), ['who', 'i'])\n")
    procs = [subprocess.Popen([sys.executable, "-c", code, str(tmp_path), w]) for w in ("a", "b")]
    assert [p.wait(timeout=120) for p in procs] == [0, 0]
    assert len(Store(tmp_path).read_table("log")) == 30


def test_lock_held_elsewhere_times_out(tmp_path):
    code = ("import sys, time; from tradeos.files import locked\n"
            "with locked(sys.argv[1], 'x'):\n"
            "    print('held', flush=True); time.sleep(30)\n")
    p = subprocess.Popen([sys.executable, "-c", code, str(tmp_path)], stdout=subprocess.PIPE, text=True)
    try:
        assert p.stdout.readline().strip() == "held"
        with pytest.raises(files.LockTimeout):
            with files.locked(tmp_path, "x", timeout=0.3):
                pass
    finally:
        p.kill()
        p.wait()
    with files.locked(tmp_path, "x", timeout=5):  # released when the process died
        pass


def test_stale_copy_of_the_ledger_is_refused(st):
    first = desk.load(st)
    desk.place_buy(st, "BANKA")
    with pytest.raises(desk.DeskError):
        desk.save(st, first)
    assert [o["symbol"] for o in desk.load(st)["orders"]] == ["BANKA"]
