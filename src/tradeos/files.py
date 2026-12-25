"""Crash-safe file writes, and one writer at a time across processes.

A write goes to a temporary file next to the target, is flushed to disk and then swapped in, so a
reader or a crash sees the old file or the new one, never half of one. A lock is an operating
system file lock, so it is released if the process dies and cannot go stale.
"""
from __future__ import annotations

import contextlib
import functools
import json
import os
import threading
import time
import uuid
from pathlib import Path
from typing import Callable

import pandas as pd
import pyarrow as pa

LOCK_TIMEOUT = 600.0
# Windows refuses while another program has the file open
_REPLACE_WAITS = (0.05, 0.1, 0.2, 0.5, 1.0, 2.0, 4.0, 8.0)


UNFINISHED = "restore-unfinished.json"  # in the data folder while backup.restore_replace changes files


class LockTimeout(RuntimeError):
    pass


class UnfinishedRestore(LockTimeout):
    pass


def _patiently(change: Callable[[], object]) -> None:
    """Windows refuses to swap or delete a file while another program has it open, usually for a moment."""
    for wait in _REPLACE_WAITS:
        try:
            change()
            return
        except PermissionError:
            time.sleep(wait)
    change()


def _replace(src: Path, dst: Path) -> None:
    _patiently(lambda: os.replace(src, dst))


def remove(path: Path) -> None:
    _patiently(lambda: Path(path).unlink(missing_ok=True))


def atomic_write(path: Path, write: Callable[[Path], object]) -> Path:
    """Call write(temporary_path), then swap the result in as `path`."""
    path = Path(path)
    tmp = path.with_name(f".{path.name}.{uuid.uuid4().hex[:8]}.tmp")
    try:
        write(tmp)
        with open(tmp, "rb+") as fh:
            os.fsync(fh.fileno())
        _replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)
    return path


def write_text(path: Path, text: str, encoding: str | None = None) -> Path:
    return atomic_write(path, lambda tmp: tmp.write_text(text, encoding=encoding))


def write_bytes(path: Path, data: bytes) -> Path:
    return atomic_write(path, lambda tmp: tmp.write_bytes(data))


def write_csv(path: Path, df: pd.DataFrame, **kwargs) -> Path:
    return atomic_write(path, lambda tmp: df.to_csv(tmp, index=False, **kwargs))


def write_parquet(path: Path, df: pd.DataFrame) -> Path:
    return atomic_write(path, lambda tmp: df.to_parquet(tmp, index=False))


def read_parquet(path: Path, **kwargs) -> pd.DataFrame:
    """Read a table through one open file. Given a path, pandas opens the file twice, and if a save lands
    in between it mixes the old and the new version."""
    with pa.OSFile(str(path), "rb") as fh:
        return pd.read_parquet(fh, **kwargs)


# ---- locks ---------------------------------------------------------------------------------

try:  # Windows
    import msvcrt

    def _try_lock(fh) -> bool:
        fh.seek(0)
        try:
            msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
            return True
        except OSError:
            return False

    def _unlock(fh) -> None:
        fh.seek(0)
        msvcrt.locking(fh.fileno(), msvcrt.LK_UNLCK, 1)

except ImportError:  # Linux, macOS
    import fcntl

    def _try_lock(fh) -> bool:
        try:
            fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            return True
        except OSError:
            return False

    def _unlock(fh) -> None:
        fcntl.flock(fh.fileno(), fcntl.LOCK_UN)


class _Held:
    def __init__(self) -> None:
        self.threads = threading.RLock()
        self.depth = 0
        self.fh = None


_held: dict[Path, _Held] = {}
_held_guard = threading.Lock()


@contextlib.contextmanager
def locked(data_dir: Path, name: str, timeout: float | None = None, restoring: bool = False):
    """Hold the named lock for this data folder. Safe to take again while already holding it.
    Refused after a restore was cut off, because the files are then a mix of old and new."""
    path = Path(data_dir).resolve() / "locks" / f"{name}.lock"
    timeout = LOCK_TIMEOUT if timeout is None else timeout
    with _held_guard:
        held = _held.setdefault(path, _Held())
    busy = f"Trade OS is busy: another run is writing ({name}). Wait for it to finish and try again."
    start = time.monotonic()
    if not held.threads.acquire(timeout=timeout):
        raise LockTimeout(busy)
    try:
        if held.depth == 0:
            path.parent.mkdir(parents=True, exist_ok=True)
            fh = open(path, "a+b")
            while not _try_lock(fh):
                if time.monotonic() - start >= timeout:
                    fh.close()
                    raise LockTimeout(busy)
                time.sleep(0.05)
            left = path.parent.parent / UNFINISHED
            if left.exists() and not restoring:
                _unlock(fh)
                fh.close()
                cut = json.loads(left.read_text())
                raise UnfinishedRestore(f"A restore was cut off, so your data is part old and part new. Finish it with: "
                                        f"tradeos restore \"{cut['archive']}\" --replace. To go back instead, restore "
                                        f"\"{cut['before']}\" the same way.")
            held.fh = fh
        held.depth += 1
        try:
            yield
        finally:
            held.depth -= 1
            if held.depth == 0:
                _unlock(held.fh)
                held.fh.close()
                held.fh = None
    finally:
        held.threads.release()


def guarded(name: str):
    """Decorator for functions whose first argument is Settings: run them holding the named lock."""
    def deco(fn):
        @functools.wraps(fn)
        def inner(st, *args, **kwargs):
            with locked(st.data_dir, name):
                return fn(st, *args, **kwargs)
        return inner
    return deco
