"""When each part of the nightly run last worked, and the nightly run itself.

`tradeos daily` is a list of parts. One failing part (Yahoo down, a bad file) must not stop the rest,
and must not go unseen: each part's last start, last success and last error are kept in
data/store/jobs.json, which the health check reads. The exit code is 1 when any part failed.
"""
from __future__ import annotations

import json
import logging
import sys
import time
from typing import Callable

from .config import Settings
from .data.sessions import now_ist
from .files import locked, write_text

log = logging.getLogger(__name__)
NIGHTLY = "nightly"
TASK = "TradeOS nightly run"


def _path(st: Settings):
    return st.data_dir / "store" / "jobs.json"


def read(st: Settings) -> dict[str, dict]:
    p = _path(st)
    try:
        return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}
    except (ValueError, OSError):
        return {}


def note(st: Settings, name: str, **fields) -> None:
    with locked(st.data_dir, "jobs"):
        all_ = read(st)
        all_[name] = {**all_.get(name, {}), **fields}
        p = _path(st)
        p.parent.mkdir(parents=True, exist_ok=True)
        write_text(p, json.dumps(all_, indent=1), encoding="utf-8")


def _now() -> str:
    return now_ist().isoformat(timespec="seconds")


def run_part(st: Settings, name: str, fn: Callable[[], object]) -> str | None:
    """Run one part and record how it went. Returns the error, or None."""
    t0 = time.monotonic()
    note(st, name, started=_now(), running=True)
    try:
        fn()
        err = None
    except SystemExit as e:              # a command's own "cannot continue" message
        err = str(e.code) if e.code else None
    except Exception as e:  # noqa: BLE001 - one part must not stop the others; the error is recorded and shown
        log.exception("%s failed", name)
        err = f"{type(e).__name__}: {e}"
    except BaseException:                # Ctrl+C or shutdown: leave a trace, then stop
        note(st, name, running=False, error="stopped before it finished", finished=_now())
        raise
    done = {"running": False, "finished": _now(), "seconds": round(time.monotonic() - t0, 1), "error": err}
    note(st, name, **done, **({} if err else {"last_ok": done["finished"]}))
    return err


def run_parts(st: Settings, parts: list[tuple[str, Callable[[], object]]], echo=print) -> dict[str, str]:
    """Run every part in order. Returns the errors by part."""
    failed: dict[str, str] = {}

    def everything() -> None:
        for name, fn in parts:
            err = run_part(st, name, fn)
            if err:
                failed[name] = err
                echo(f"{name} failed: {err}")
        if failed:
            sys.exit(f"{len(failed)} of {len(parts)} parts failed: {', '.join(failed)}")
    run_part(st, NIGHTLY, everything)
    return failed


def schedule_script(st: Settings, exe: str | None = None, at: str | None = None) -> str:
    """PowerShell that registers the nightly run. Unlike plain schtasks it can start a missed run when
    the PC is next on. Every day, not weekdays: weekend special sessions exist, and a run on a closed
    day only retries what is missing."""
    import shutil
    from pathlib import Path
    exe = exe or shutil.which("tradeos") or str(Path(sys.executable).with_name("tradeos.exe"))
    at = at or str(st.section("nightly").get("run_at", "19:30"))
    hh, _, mm = at.partition(":")
    if not (hh.isdigit() and mm.isdigit() and int(hh) < 24 and int(mm) < 60):
        raise ValueError(f"[nightly] run_at must look like 19:30, not {at!r}")
    q = lambda s: "'" + str(s).replace("'", "''") + "'"  # noqa: E731
    root = Path(st.data_dir).resolve().parent
    return (f"$a = New-ScheduledTaskAction -Execute {q(exe)} -Argument 'daily' -WorkingDirectory {q(root)}; "
            f"$t = New-ScheduledTaskTrigger -Daily -At {q(at)}; "
            "$s = New-ScheduledTaskSettingsSet -StartWhenAvailable -RunOnlyIfNetworkAvailable "
            "-AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -MultipleInstances IgnoreNew "
            "-ExecutionTimeLimit (New-TimeSpan -Hours 4); "
            f"Register-ScheduledTask -TaskName {q(TASK)} -Action $a -Trigger $t -Settings $s -Force")
