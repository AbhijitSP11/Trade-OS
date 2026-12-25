"""Back up and restore what cannot simply be downloaded again.

An archive is an ordinary zip with a manifest of SHA-256 hashes. It holds your holdings and
trades, so keep it on your own drives. API keys (.env) are never included.
"""
from __future__ import annotations

import hashlib
import json
import zipfile
from datetime import datetime
from pathlib import Path, PurePosixPath

from .config import Settings
from .files import atomic_write, locked, write_bytes

MANIFEST = "manifest.json"
FORMAT = 1
DATA_DIRS = ("store", "manual", "raw/portfolio", "raw/upstox")
CONFIG_FILES = ("settings.toml", "rules.toml")
LOCKS = ("market", "desk", "journal", "watchlist", "fundamentals", "cards", "rulebook", "tracked")


class BackupError(RuntimeError):
    pass


def _roots(st: Settings) -> dict[str, Path]:
    """Archive prefix -> folder on disk."""
    out = {f"data/{d}": st.data_dir / d for d in DATA_DIRS}
    out["reports"] = st.reports_dir
    return out


def current_files(st: Settings) -> dict[str, Path]:
    """Archive name -> file, for everything a backup covers."""
    out: dict[str, Path] = {}
    for prefix, folder in _roots(st).items():
        if folder.exists():
            for p in sorted(folder.rglob("*")):
                if p.is_file() and p.suffix != ".tmp":
                    out[f"{prefix}/{p.relative_to(folder).as_posix()}"] = p
    for name in CONFIG_FILES:
        p = st.root / "config" / name
        if p.exists():
            out[f"config/{name}"] = p
    return out


def backup(st: Settings, to: Path | None = None, tag: str = "") -> Path:
    """Write a new archive and check it reads back. Returns its path."""
    folder = Path(to) if to else st.root / "backups"
    folder.mkdir(parents=True, exist_ok=True)
    stem = f"tradeos-{datetime.now():%Y%m%d-%H%M%S}{'-' + tag if tag else ''}"
    path, n = folder / f"{stem}.zip", 1
    while path.exists():
        n += 1
        path = folder / f"{stem}-{n}.zip"

    def write(tmp: Path) -> None:
        hashes = {}
        with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as z:
            for name, file in current_files(st).items():
                data = file.read_bytes()
                hashes[name] = hashlib.sha256(data).hexdigest()
                z.writestr(name, data)
            z.writestr(MANIFEST, json.dumps({"format": FORMAT, "files": hashes,
                                             "created": datetime.now().isoformat(timespec="seconds")}, indent=1))

    with _all_locks(st):
        atomic_write(path, write)
    verify(path)
    return path


def verify(archive: Path) -> dict[str, str]:
    """Read every file and compare it with the manifest. Returns {name: sha256}."""
    try:
        with zipfile.ZipFile(archive) as z:
            manifest = json.loads(z.read(MANIFEST))
            if manifest.get("format") != FORMAT:
                raise BackupError(f"{archive}: made by a different version of the backup format")
            files = manifest["files"]
            if set(z.namelist()) != set(files) | {MANIFEST}:
                raise BackupError(f"{archive}: the files inside do not match the manifest")
            for name, digest in files.items():
                _check_name(name)
                if hashlib.sha256(z.read(name)).hexdigest() != digest:
                    raise BackupError(f"{archive}: {name} is damaged")
    except BackupError:
        raise
    except Exception as e:  # not a zip, truncated, bad manifest
        raise BackupError(f"{archive}: cannot be read ({e})") from e
    return files


def _check_name(name: str) -> None:
    parts = PurePosixPath(name).parts
    known = (any(name.startswith(f"data/{d}/") for d in DATA_DIRS) or name.startswith("reports/")
             or name in {f"config/{c}" for c in CONFIG_FILES})
    if not known or ".." in parts or "\\" in name or ":" in name:
        raise BackupError(f"unexpected file in archive: {name}")


def _target(st: Settings, name: str) -> Path:
    for prefix, folder in _roots(st).items():
        if name.startswith(prefix + "/"):
            return folder / name[len(prefix) + 1:]
    return st.root / name


def restore_into(archive: Path, folder: Path) -> int:
    """Unpack into an empty folder, for checking a backup or looking at old data."""
    folder = Path(folder)
    if folder.exists() and any(folder.iterdir()):
        raise BackupError(f"{folder} is not empty")
    files = verify(archive)
    with zipfile.ZipFile(archive) as z:
        for name in files:
            out = folder / name
            out.parent.mkdir(parents=True, exist_ok=True)
            write_bytes(out, z.read(name))
    return len(files)


def restore_replace(st: Settings, archive: Path, to: Path | None = None) -> tuple[int, Path]:
    """Make the current data match the archive. The current state is backed up first."""
    files = verify(archive)
    with _all_locks(st):
        safety = backup(st, to, tag="before-restore")
        extra = [p for name, p in current_files(st).items() if name not in files]
        with zipfile.ZipFile(archive) as z:
            for name in files:
                out = _target(st, name)
                out.parent.mkdir(parents=True, exist_ok=True)
                write_bytes(out, z.read(name))
        for p in extra:
            p.unlink(missing_ok=True)
    return len(files), safety


class _all_locks:
    def __init__(self, st: Settings) -> None:
        self.held = [locked(st.data_dir, name) for name in LOCKS]

    def __enter__(self):
        for lock in self.held:
            lock.__enter__()

    def __exit__(self, *exc):
        for lock in reversed(self.held):
            lock.__exit__(None, None, None)
