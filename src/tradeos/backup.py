"""Back up and restore what cannot simply be downloaded again.

An archive is an ordinary zip with a manifest of SHA-256 hashes. It holds your holdings and
trades, so keep it on your own drives. API keys (.env) are never included.
"""
from __future__ import annotations

import contextlib
import hashlib
import json
import shutil
import tomllib
import zipfile
from datetime import datetime
from pathlib import Path, PurePosixPath

from .config import Settings
from .files import UNFINISHED, atomic_write, locked, write_bytes, write_text

MANIFEST = "manifest.json"
FORMAT = 1
DATA_DIRS = ("store", "manual", "logs", "raw/portfolio", "raw/upstox")  # raw price downloads are not covered
CONFIG_FILES = ("settings.toml", "rules.toml")
LOCKS = ("market", "desk", "journal", "watchlist", "fundamentals", "cards", "rulebook", "tracked", "alerts", "news",
         "links", "practice", "youtube", "deep", "variants", "calendar", "ledger", "actions", "jobs")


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


def _outside(st: Settings, path: Path) -> None:
    for folder in _roots(st).values():
        if Path(path).resolve().is_relative_to(folder.resolve()):
            raise BackupError(f"{path} is inside {folder}, which a backup covers. Use a folder outside your data.")


def backup(st: Settings, to: Path | None = None, tag: str = "") -> Path:
    """Write a new archive and check it reads back. Returns its path."""
    folder = Path(to) if to else st.root / "backups"
    _outside(st, folder)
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
                try:
                    data = file.read_bytes()
                except FileNotFoundError:  # a cache was cleared since the folder was listed
                    continue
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


def restore_into(archive: Path, folder: Path, st: Settings | None = None) -> int:
    """Unpack into an empty folder, for checking a backup or looking at old data."""
    folder = Path(folder)
    if st is not None:
        _outside(st, folder)
    if folder.exists() and any(folder.iterdir()):
        raise BackupError(f"{folder} is not empty")
    files = verify(archive)
    folder.mkdir(parents=True, exist_ok=True)
    write_text(folder / ".gitignore", "*\n")  # it holds holdings and trades: never commit a copy
    with zipfile.ZipFile(archive) as z:
        for name in files:
            out = folder / name
            out.parent.mkdir(parents=True, exist_ok=True)
            write_bytes(out, z.read(name))
    return len(files)


def restore_replace(st: Settings, archive: Path, to: Path | None = None) -> tuple[int, Path]:
    """Make the current data match the archive, or leave it as it was. The current state is backed up
    first. A marker file blocks every other writer until all files are in, also after a crash."""
    archive = Path(archive).resolve()
    _outside(st, archive)
    files = verify(archive)
    _same_folders(st, archive)
    marker = st.data_dir / UNFINISHED
    with _all_locks(st, restoring=True):
        # After a restore that was cut off, the copy made before it is the one worth keeping.
        before = Path(json.loads(marker.read_text())["before"]) if marker.exists() else backup(st, to, "before-restore")
        old = verify(before)
        _room_for(st, archive)
        write_text(marker, json.dumps({"archive": str(archive), "before": str(before.resolve())}))
        try:
            _put(st, archive, files)
        except BaseException as e:
            try:
                _put(st, before, old)
            except Exception as again:
                raise BackupError(f"The restore failed ({e}) and your data could not be put back ({again}). Close other "
                                  f"programs or free some disk space, then run: tradeos restore \"{before}\" --replace") from e
            marker.unlink()
            raise BackupError(f"The restore failed ({e}). Your data was put back as it was.") from e
        marker.unlink()
    return len(files), before


def _put(st: Settings, archive: Path, files: dict[str, str]) -> None:
    extra = [p for name, p in current_files(st).items() if name not in files]
    with zipfile.ZipFile(archive) as z:
        for name in files:
            out = _target(st, name)
            out.parent.mkdir(parents=True, exist_ok=True)
            write_bytes(out, z.read(name))
    for p in extra:
        p.unlink(missing_ok=True)


def _same_folders(st: Settings, archive: Path) -> None:
    """The archive's settings say where data lives. If that differs from here, the restored settings
    would point the app away from the restored files."""
    with zipfile.ZipFile(archive) as z:
        if "config/settings.toml" not in z.namelist():
            return
        theirs = tomllib.loads(z.read("config/settings.toml").decode("utf-8")).get("paths")
    ours = {k: st.raw["paths"][k] for k in ("data_dir", "reports_dir")}
    if theirs and {k: theirs.get(k) for k in ours} != ours:
        raise BackupError(f"This backup's settings keep data in {theirs.get('data_dir')} and reports in "
                          f"{theirs.get('reports_dir')}, but here they are in {ours['data_dir']} and {ours['reports_dir']}. "
                          "Set the same [paths] in config/settings.toml, then restore again.")


def _room_for(st: Settings, archive: Path) -> None:
    with zipfile.ZipFile(archive) as z:
        need = sum(i.file_size for i in z.infolist())
    free = shutil.disk_usage(st.data_dir).free
    if free < need:
        raise BackupError(f"Not enough disk space: the restore needs {need / 1e6:,.0f} MB and {free / 1e6:,.0f} MB is free. "
                          "Nothing was changed.")


@contextlib.contextmanager
def _all_locks(st: Settings, restoring: bool = False):
    with contextlib.ExitStack() as held:
        for name in LOCKS:
            held.enter_context(locked(st.data_dir, name, restoring=restoring))
        yield
