"""Phase one safety: crash-safe writes, one writer at a time, backup, and no silent loss."""
import subprocess
import sys

import pandas as pd
import pytest

from tradeos import files
from tradeos.data.store import Store
from tradeos.paper import desk

from test_borrowed import add_days, st  # noqa: F401  (fixture: a small synthetic market)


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


def test_two_processes_changing_the_same_lists_lose_nothing(st):
    """The app and the nightly run both add alerts, videos and names."""
    import json
    code = (
        "import json, sys; from pathlib import Path\n"
        "from tradeos.config import Settings; from tradeos.alerts import inbox; from tradeos.news import store as news\n"
        "from tradeos.youtube import store as yt\n"
        "from tradeos.links import ripple; import pandas as pd\n"
        "st = Settings(raw=json.loads(sys.argv[2]), root=Path(sys.argv[1])); who = sys.argv[3]\n"
        "for i in range(12):\n"
        "    n = f'{who}{i:02d}'\n"
        "    inbox.add_items(st, [{'id': n, 'date': '2025-01-01', 'kind': 'x', 'symbol': None, 'title': n, 'detail': '', 'source': 'paper'}], notify=False)\n"
        "    inbox.add_rule(st, {'kind': 'price_above', 'symbol': 'BANKA', 'level': 10})\n"
        "    news.add_alias(st, n, 'BANKA')\n"
        "    yt.set_alias(st, n, 'BANKA')\n"
        "    yt.add_video(st, 'https://youtu.be/' + n.rjust(11, 'x'))\n"
        "    ripple.record(st, [dict(id=n, pattern='p', date='2025-01-01', leader='a', direction='up', follower='b', kind='follows', expect='up', expected_pct=1.0)], pd.DataFrame())\n")
    procs = [subprocess.Popen([sys.executable, "-c", code, str(st.root), json.dumps(st.raw), w]) for w in ("a", "b")]
    assert [p.wait(timeout=120) for p in procs] == [0, 0]
    from tradeos.alerts import inbox
    from tradeos.links import ripple
    from tradeos.news import store as news
    from tradeos.youtube import store as yt
    got = {"inbox": len(inbox.inbox(st)), "rules": len(inbox.rules(st)), "videos": len(yt.videos(st)),
           "ripples": len(ripple.read_log(st)), "yt names": len(yt._aliases(st)),
           "news names": len(pd.read_csv(Store(st.data_dir).manual / "news_aliases.csv"))}
    assert got == {k: 24 for k in got}


def test_a_reader_never_sees_half_of_a_save(tmp_path):
    """Pages read while the nightly run saves. Each version writes one number into every row of two years."""
    code = ("import sys, time, pandas as pd; from tradeos.data.store import Store\n"
            "s = Store(sys.argv[1]); end = time.time() + 2; v = 0\n"
            "days = pd.to_datetime(['2023-01-02', '2024-01-02'] * 2000)\n"
            "while time.time() < end:\n"
            "    v += 1; n = 10 + 700 * (v % 6)\n"
            "    df = pd.DataFrame({'date': days[:n], 'symbol': [f'S{i}' for i in range(n)], 'v': v, 'note': ['x' * (v % 9)] * n})\n"
            "    s.write_partitioned('p', df); s.write_table('t', df)\n"
            "    if v == 1: print('ready', flush=True)\n")
    writer = subprocess.Popen([sys.executable, "-c", code, str(tmp_path)], stdout=subprocess.PIPE, text=True)
    try:
        assert writer.stdout.readline().strip() == "ready"
        store, seen = Store(tmp_path), set()
        while writer.poll() is None:
            for df in (store.read_partitioned("p"), store.read_table("t")):
                assert df["v"].nunique() == 1 and len(df) == 10 + 700 * (df["v"].iloc[0] % 6)
                seen.add(int(df["v"].iloc[0]))
        assert writer.returncode == 0 and len(seen) > 5
    finally:
        writer.kill()
        writer.wait()


def test_a_slow_telegram_does_not_hold_up_other_writers(st, monkeypatch):
    from tradeos.alerts import inbox
    seen = []
    monkeypatch.setattr(inbox, "telegram", lambda st, items: seen.append(
        [k.stem for k, h in files._held.items() if h.depth and k.parent.parent == st.data_dir.resolve()]) or len(items))
    r = inbox.add_items(st, [{"id": "x", "date": "2025-01-01", "kind": "x", "symbol": None, "title": "t", "detail": "", "source": "paper"}])
    assert r["telegram_sent"] == 1 and seen == [[]]


def source_trees():
    import ast
    from pathlib import Path
    import tradeos
    root = Path(tradeos.__file__).parent
    for p in sorted(root.rglob("*.py")):
        yield p.relative_to(root).as_posix(), ast.parse(p.read_text(encoding="utf-8"))


def test_a_backup_waits_for_every_kind_of_writer():
    import ast
    from tradeos.backup import LOCKS
    names = set()
    for _, tree in source_trees():
        for n in ast.walk(tree):
            if isinstance(n, ast.Call) and getattr(n.func, "id", "") in ("guarded", "locked"):
                arg = n.args[0 if n.func.id == "guarded" else 1]
                if isinstance(arg, ast.Constant):
                    names.add(arg.value)
    assert names and names <= set(LOCKS), f"add to backup.LOCKS: {sorted(names - set(LOCKS))}"


def test_every_file_is_saved_in_one_step():
    """A plain write can be cut off half way. files.py does it safely; `init` only copies templates."""
    import ast
    bad = []
    for name, tree in source_trees():
        if name in ("files.py",):
            continue
        for n in ast.walk(tree):
            if not isinstance(n, ast.Call):
                continue
            attr = n.func.attr if isinstance(n.func, ast.Attribute) else getattr(n.func, "id", "")
            to_file = attr in ("to_csv", "to_parquet") and n.args and not (isinstance(n.args[0], ast.Name) and n.args[0].id == "tmp")
            if to_file or (isinstance(n.func, ast.Attribute) and attr in ("write_text", "write_bytes")
                           and getattr(n.func.value, "id", "") != "files"):
                bad.append(f"{name}:{n.lineno} {attr}")
            if attr == "open" and any(isinstance(a, ast.Constant) and isinstance(a.value, str) and a.value[:1] in "wax"
                                      and len(a.value) < 4 for a in n.args):
                bad.append(f"{name}:{n.lineno} open for writing")
    assert not bad, bad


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


def test_backup_restores_every_file_and_leaves_secrets_out(st, tmp_path):
    from tradeos import backup
    desk.place_buy(st, "BANKA")
    (st.root / "config").mkdir(exist_ok=True)
    (st.root / ".env").write_text("UPSTOX_TOKEN=secret")
    archive = backup.backup(st, tmp_path / "out")
    names = backup.verify(archive)
    assert "data/store/paper/desk.json" in names and not any(".env" in n for n in names)

    check = tmp_path / "check"
    backup.restore_into(archive, check)
    for name, file in backup.current_files(st).items():
        assert (check / name).read_bytes() == file.read_bytes(), name
    with pytest.raises(backup.BackupError):
        backup.restore_into(archive, check)  # not empty

    before = desk._path(st).read_bytes()
    desk.reset(st)
    n, safety = backup.restore_replace(st, archive)
    assert desk._path(st).read_bytes() == before
    assert not list(desk._path(st).parent.glob("desk-*.json"))  # the reset copy came after the backup
    assert any("desk-" in name for name in backup.verify(safety))  # and is kept in the safety copy


def test_damaged_archive_is_refused_before_anything_changes(st, tmp_path):
    from tradeos import backup
    desk.load(st)
    archive = backup.backup(st, tmp_path / "out")
    raw = bytearray(archive.read_bytes())
    raw[len(raw) // 3] ^= 0xFF
    archive.write_bytes(bytes(raw))
    ledger = desk._path(st).read_bytes()
    with pytest.raises(backup.BackupError):
        backup.restore_replace(st, archive)
    assert desk._path(st).read_bytes() == ledger


def snapshot(st):
    from tradeos import backup
    return {name: file.read_bytes() for name, file in backup.current_files(st).items()}


def test_a_restore_that_fails_half_way_puts_everything_back(st, tmp_path, monkeypatch):
    from tradeos import backup
    archive = backup.backup(st, tmp_path / "out")
    desk.place_buy(st, "BANKA")
    before = snapshot(st)
    real, calls = backup.write_bytes, []

    def full_disk(path, data):
        calls.append(path)
        if len(calls) == 3:
            raise OSError("no space left on device")
        return real(path, data)

    monkeypatch.setattr(backup, "write_bytes", full_disk)
    with pytest.raises(backup.BackupError, match="put back"):
        backup.restore_replace(st, archive)
    assert len(calls) > 3 and snapshot(st) == before
    assert desk.load(st)["orders"][0]["symbol"] == "BANKA"


def test_a_restore_cut_off_by_a_crash_blocks_every_writer_until_it_is_finished(st, tmp_path):
    from tradeos import backup
    desk.place_buy(st, "BANKA")
    archive = backup.backup(st, tmp_path / "out")
    wanted = snapshot(st)
    desk.reset(st)
    before = snapshot(st)
    code = ("import os, sys; from pathlib import Path; from tradeos import backup; from tradeos.config import Settings\n"
            "import json; st = Settings(raw=json.loads(sys.argv[2]), root=Path(sys.argv[1]))\n"
            "real, n = backup.write_bytes, [0]\n"
            "def die(path, data):\n"
            "    n[0] += 1\n"
            "    if n[0] == 3: os._exit(9)\n"
            "    return real(path, data)\n"
            "backup.write_bytes = die\n"
            "backup.restore_replace(st, Path(sys.argv[3]))\n")
    import json
    p = subprocess.run([sys.executable, "-c", code, str(st.root), json.dumps(st.raw), str(archive)], timeout=120)
    assert p.returncode == 9
    with pytest.raises(files.LockTimeout, match="restore"):
        desk.place_buy(st, "ITA")
    with pytest.raises(files.LockTimeout, match="restore"):
        backup.backup(st, tmp_path / "out")              # half-restored data is not worth keeping
    from fastapi.testclient import TestClient
    from tradeos.api import create_app
    r = TestClient(create_app(st)).post("/api/paper/buy", json={"symbol": "ITA"})
    assert r.status_code == 503 and "restore" in r.json()["detail"]
    n, safety = backup.restore_replace(st, archive)       # finish it
    assert snapshot(st) == wanted
    backup.restore_into(safety, tmp_path / "old")         # and the data from before the crash is still whole
    assert {k: (tmp_path / "old" / k).read_bytes() for k in before} == before
    desk.place_buy(st, "ITA")


def test_a_busy_file_does_not_leave_the_other_locks_held(st, tmp_path, monkeypatch):
    from tradeos import backup
    code = ("import sys, time; from tradeos.files import locked\n"
            "with locked(sys.argv[1], 'journal'):\n"
            "    print('held', flush=True); time.sleep(30)\n")
    p = subprocess.Popen([sys.executable, "-c", code, str(st.data_dir)], stdout=subprocess.PIPE, text=True)
    try:
        assert p.stdout.readline().strip() == "held"
        monkeypatch.setattr(files, "LOCK_TIMEOUT", 0.3)
        with pytest.raises(files.LockTimeout) as kept:   # noqa: F841 - an error report keeps the frames alive
            backup.backup(st, tmp_path / "out")
        take = "import sys; from tradeos.files import locked\nwith locked(sys.argv[1], 'desk', timeout=1): pass"
        assert subprocess.run([sys.executable, "-c", take, str(st.data_dir)], timeout=60).returncode == 0
    finally:
        p.kill()
        p.wait()


def test_a_restore_that_does_not_fit_changes_nothing(st, tmp_path, monkeypatch):
    from collections import namedtuple
    from tradeos import backup
    archive = backup.backup(st, tmp_path / "out")
    desk.place_buy(st, "BANKA")
    before = snapshot(st)
    monkeypatch.setattr(backup.shutil, "disk_usage", lambda p: namedtuple("U", "total used free")(10, 9, 1))
    with pytest.raises(backup.BackupError, match="disk space"):
        backup.restore_replace(st, archive)
    assert snapshot(st) == before
    desk.place_buy(st, "ITA")


def test_backups_stay_out_of_the_data_they_cover(st, tmp_path):
    from tradeos import backup
    with pytest.raises(backup.BackupError, match="inside"):
        backup.backup(st, st.data_dir / "store" / "backups")   # every later backup would hold the earlier ones
    with pytest.raises(backup.BackupError, match="inside"):
        backup.backup(st, st.reports_dir)
    archive = backup.backup(st, tmp_path / "out")
    with pytest.raises(backup.BackupError, match="inside"):
        backup.restore_into(archive, st.data_dir / "manual" / "check", st)
    moved = st.data_dir / "store" / archive.name
    moved.write_bytes(archive.read_bytes())
    with pytest.raises(backup.BackupError, match="inside"):
        backup.restore_replace(st, moved)                      # it would delete the archive it reads from
    backup.restore_into(archive, tmp_path / "check")
    assert (tmp_path / "check" / ".gitignore").read_text() == "*\n"   # an unpacked copy can never be committed


def test_a_backup_from_another_data_folder_setting_is_refused(st, tmp_path):
    from tradeos import backup
    (st.root / "config").mkdir(exist_ok=True)
    cfg = st.root / "config" / "settings.toml"
    cfg.write_text('[paths]\ndata_dir = "elsewhere"\nreports_dir = "reports"\n')
    archive = backup.backup(st, tmp_path / "out")
    before = snapshot(st)
    with pytest.raises(backup.BackupError, match="elsewhere"):
        backup.restore_replace(st, archive)
    assert snapshot(st) == before


def test_run_logs_are_kept_too(st, tmp_path):
    from tradeos import backup
    (st.data_dir / "logs").mkdir(exist_ok=True)
    (st.data_dir / "logs" / "eod-20250101-190000.json").write_text("{}")
    assert "data/logs/eod-20250101-190000.json" in backup.verify(backup.backup(st, tmp_path / "out"))


def test_backup_command_explains_itself(st, tmp_path, monkeypatch, capsys):
    from argparse import Namespace
    from tradeos import backup, cli_extra
    from tradeos.config import Settings
    empty = Settings(raw={**st.raw, "paths": {"data_dir": "data", "reports_dir": "reports"}}, root=tmp_path / "wrong-folder")
    with pytest.raises(SystemExit, match="no data"):
        cli_extra.cmd_backup(empty, Namespace(to=None))
    monkeypatch.setattr(backup, "backup", lambda *a, **k: (_ for _ in ()).throw(OSError("no space left on device")))
    with pytest.raises(SystemExit, match="no space left"):
        cli_extra.cmd_backup(st, Namespace(to=None))


def test_restoring_on_a_new_computer(st, tmp_path):
    from tradeos import backup
    from tradeos.config import Settings
    desk.place_buy(st, "BANKA")
    archive = backup.backup(st, tmp_path / "out")
    fresh = Settings(raw={**st.raw, "paths": {"data_dir": "data", "reports_dir": "reports"}}, root=tmp_path / "new-pc")
    n, _ = backup.restore_replace(fresh, archive)
    assert n == len(backup.verify(archive)) and snapshot(fresh) == snapshot(st)
    assert desk.load(fresh)["orders"][0]["symbol"] == "BANKA"


def test_checking_one_stock_keeps_the_others(st):
    from tradeos.data.pipeline import EOD, VALIDATED, run_validate
    store = Store(st.data_dir)
    assert not store.read_partitioned(EOD, symbols=["BANKA"]).empty
    run_validate(st, ["BANKA", "ITA"], echo=lambda *a: None)
    before = store.read_partitioned(VALIDATED, symbols=["BANKA"])
    run_validate(st, ["ITA"], echo=lambda *a: None)
    after = store.read_partitioned(VALIDATED, symbols=["BANKA"])
    assert len(before) > 0
    pd.testing.assert_frame_equal(before.reset_index(drop=True), after.reset_index(drop=True))
    assert set(store.read_partitioned(VALIDATED)["symbol"]) == {"BANKA", "ITA"}


def holding(st, symbol="BANKA"):
    """A desk that bought `symbol` at 100 on 1 Jan 2025."""
    desk.place_buy(st, symbol)
    add_days(st, [(symbol, "2025-01-01", 100, 101, 99.5, 100)])
    desk.update(st)
    return desk.load(st)["positions"][0]


def test_a_late_price_still_triggers_the_stop(st):
    holding(st)
    add_days(st, [("NIFTYBEES", "2025-01-02", 130, 130, 130, 130)])   # the day exists, the stock does not yet
    led = desk.update(st)["ledger"]
    pos = led["positions"][0]
    assert pos["status"] == "open" and pos["waiting_for"] == "2025-01-02" and pos["days_held"] == 1
    assert any(e["kind"] == "waiting" for e in led["events"])
    assert desk.update(st)["events"] == []

    add_days(st, [("BANKA", "2025-01-02", 99, 99, 79, 80)])           # arrives after the day was processed
    r = desk.update(st)
    pos = r["ledger"]["positions"][0]
    assert r["processed"] == 0 and pos["status"] == "closed" and pos["exit_date"] == "2025-01-02"
    assert pos["exit_reason"] == "stop" and pos["recorded_late"] and pos["days_held"] == 2
    row = r["ledger"]["equity"][-1]
    assert row["positions"] == 0 and row["equity"] == pytest.approx(r["ledger"]["cash"], abs=0.01)
    assert any(e["kind"] == "correction" for e in r["events"])


def test_a_gap_is_not_jumped_over_by_a_later_price(st):
    holding(st)
    add_days(st, [("NIFTYBEES", "2025-01-02", 130, 130, 130, 130)])
    desk.update(st)
    add_days(st, [("BANKA", "2025-01-03", 101, 102, 100, 101), ("NIFTYBEES", "2025-01-03", 130, 130, 130, 130)])
    pos = desk.update(st)["ledger"]["positions"][0]
    assert pos["waiting_for"] == "2025-01-02" and pos["days_held"] == 1
    assert pos["last_close"] == 101 and pos["last_close_date"] == "2025-01-03"   # valued at the newest price
    add_days(st, [("BANKA", "2025-01-02", 99, 99, 90, 95)])            # the missing day breached the stop
    pos = desk.update(st)["ledger"]["positions"][0]
    assert pos["status"] == "closed" and pos["exit_date"] == "2025-01-02"


def test_new_buys_wait_until_held_stocks_are_checked(st):
    holding(st)
    add_days(st, [("ITA", "2025-01-02", 50, 50, 50, 50)])
    blocked = desk.place_buy(st, "ITA")
    assert blocked["status"] == "rejected" and "priced and checked" in blocked["reason"]
    assert desk.place_buy(st, "ITA", ignore_stale=True)["status"] == "pending"


def test_confirming_no_trade_lets_the_checks_continue(st):
    holding(st)
    add_days(st, [("NIFTYBEES", "2025-01-02", 130, 130, 130, 130),
                  ("NIFTYBEES", "2025-01-03", 130, 130, 130, 130), ("BANKA", "2025-01-03", 101, 102, 100, 101)])
    desk.update(st)
    pos = desk.confirm_no_trade(st, "BANKA")
    assert "waiting_for" not in pos and pos["no_trade"] == ["2025-01-02"]
    assert pos["checked_through"] == "2025-01-03" and pos["days_held"] == 2


def test_other_websites_cannot_use_the_local_api(st):
    from fastapi.testclient import TestClient
    from tradeos.api import create_app
    client = TestClient(create_app(st))
    csv = {"file": ("h.csv", b"Stock Name,ISIN,Quantity\n", "text/csv")}
    r = client.post("/api/portfolio/upload", files=csv, headers={"Origin": "https://evil.example"})
    assert r.status_code == 403
    assert client.get("/api/health", headers={"Host": "evil.example"}).status_code == 400
    for headers in ({}, {"Origin": "http://testserver"}, {"Origin": "http://localhost:5199"},
                    {"Host": "127.0.0.1:8000", "Origin": "http://localhost:5173"}):
        r = client.post("/api/paper/buy", json={"symbol": "BANKA"}, headers=headers)
        assert r.status_code == 200, headers
    assert client.post("/api/paper/buy", json={"symbol": "BANKA"}, headers={"Origin": "null"}).status_code == 403


def test_network_host_option():
    from tradeos.local_only import allowed_host
    assert allowed_host("192.168.1.5:8000", "0.0.0.0") and not allowed_host("evil.example", "0.0.0.0")
    assert allowed_host("192.168.1.5:8000", "192.168.1.5") and not allowed_host("192.168.1.5:8000", "127.0.0.1")


def test_resolve_and_no_trade_over_the_api(st):
    from fastapi.testclient import TestClient
    from tradeos.api import create_app
    pos = holding(st)
    add_days(st, [("BANKA", "2024-12-31", 50, 50, 50, 50), ("BANKA", "2025-01-01", 50, 50, 50, 50)])
    client = TestClient(create_app(st))
    assert client.get("/api/paper").json()["positions"][0]["hold"]
    r = client.post(f"/api/paper/positions/{pos['id']}/resolve", json={"action": "split", "shares_per_share": 5, "ex_date": "2025-01-02"})
    assert r.status_code == 400
    r = client.post(f"/api/paper/positions/{pos['id']}/no-trade")
    assert r.status_code == 400
    r = client.post(f"/api/paper/positions/{pos['id']}/resolve", json={"action": "correction"})
    assert r.status_code == 200 and "hold" not in r.json()


def test_a_part_filled_day_is_not_treated_as_today(st):
    from tradeos.data.bars import latest_date
    from tradeos.screener.engine import cached_screen
    full = cached_screen(st)
    add_days(st, [("BANKA", "2025-01-01", 100, 101, 99, 100)])      # only a tracked stock so far
    assert str(latest_date(st).date()) == "2024-12-31"
    assert len(cached_screen(st)) == len(full)
    add_days(st, [(s, "2025-01-01", 100, 101, 99, 100) for s in ("BANKB", "ITA", "ITB", "NIFTYBEES")])
    assert str(latest_date(st).date()) == "2025-01-01" and cached_screen(st)["date"].iloc[0] == "2025-01-01"


def many_old_stocks(st, n=40):
    """What NSE's files leave behind: far more stocks than Upstox is asked for."""
    days = [str(d.date()) for d in pd.bdate_range(end="2024-12-31", periods=15)]
    add_days(st, [(f"OLD{i}", d, 100, 101, 99, 100) for i in range(n) for d in days])


FIVE = ("BANKA", "BANKB", "ITA", "ITB", "NIFTYBEES")


def test_moving_from_nse_files_to_upstox_does_not_freeze_the_screens(st):
    from tradeos.data import sessions
    from tradeos.data.bars import latest_date
    from tradeos.screener.engine import cached_screen
    many_old_stocks(st)
    add_days(st, [("BANKA", "2025-01-01", 100, 101, 99, 100)])                       # "Track daily" only
    assert str(latest_date(st).date()) == "2024-12-31"
    assert [p["date"] for p in sessions.check(st, start="2024-12-20")["partial"]] == ["2025-01-01"]
    add_days(st, [(s, "2025-01-01", 100, 101, 99, 100) for s in FIVE])               # every stock Upstox is asked for
    assert str(latest_date(st).date()) == "2025-01-01"
    assert set(cached_screen(st)["date"]) == {"2025-01-01"} and not sessions.check(st, start="2024-12-20")["partial"]


@pytest.mark.parametrize("why", ["nse_files", "no_stock_list"])
def test_a_handful_of_stocks_is_not_a_full_day(st, why, monkeypatch):
    from tradeos.data.bars import latest_date
    many_old_stocks(st)
    if why == "nse_files":
        monkeypatch.setenv("PRIMARY_EOD_PROVIDER", "NSE")
    else:
        (Store(st.data_dir).manual / "ind_nifty500list.csv").unlink()
    add_days(st, [(s, "2025-01-01", 100, 101, 99, 100) for s in FIVE])
    assert str(latest_date(st).date()) == "2024-12-31"


def test_pattern_and_sector_pages_ignore_a_part_filled_day(st):
    from tradeos.data.bars import adjusted_bars
    from tradeos.patterns.history import load_history
    store = Store(st.data_dir)
    for sym, g in adjusted_bars(st).groupby("symbol"):
        store.write_ohlcv(sym, g.drop(columns="symbol"), merge=False)
    late = pd.DataFrame({"date": [pd.Timestamp("2025-01-01")], "open": [100.0], "high": [101.0], "low": [99.0],
                         "close": [100.0], "volume": [1000]})
    store.write_ohlcv("BANKA", late)
    assert {str(p["date"].max().date()) for p in load_history(st).prices.values()} == {"2024-12-31"}
    for sym in FIVE[1:4]:
        store.write_ohlcv(sym, late)
    assert {str(p["date"].max().date()) for p in load_history(st).prices.values()} == {"2025-01-01"}


def test_prices_that_fail_a_later_check_leave_the_backtests(st, monkeypatch):
    from tradeos.data import pipeline
    monkeypatch.setitem(st.raw, "validation", {**st.validation(), "usable_statuses": ["UNVERIFIED", "VERIFIED"]})
    store = Store(st.data_dir)
    pipeline.run_validate(st, symbols=["BANKA", "BANKB"], echo=lambda *_: None)
    assert store.read_ohlcv("BANKA") is not None
    monkeypatch.setitem(st.raw, "validation", {**st.validation(), "usable_statuses": ["VERIFIED"]})
    pipeline.run_validate(st, symbols=["BANKA"], echo=lambda *_: None)
    assert store.read_ohlcv("BANKA") is None
    assert store.read_ohlcv("BANKB") is not None            # it was not checked in that run
