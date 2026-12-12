"""Settings loader. Reads config/settings.toml (or the example) and .env."""
from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]


def _load_dotenv(path: Path) -> None:
    """Tiny .env reader so we do not need python-dotenv. Existing env vars win."""
    if not path.exists():
        return
    for line in path.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


@dataclass(frozen=True)
class Settings:
    raw: dict[str, Any]
    root: Path = field(default=ROOT)

    def section(self, name: str) -> dict[str, Any]:
        return dict(self.raw.get(name, {}))

    @property
    def data_dir(self) -> Path:
        return self.root / self.raw["paths"]["data_dir"]

    @property
    def reports_dir(self) -> Path:
        return self.root / self.raw["paths"]["reports_dir"]

    @property
    def dhan_client_id(self) -> str | None:
        return os.environ.get("DHAN_CLIENT_ID") or None

    @property
    def dhan_access_token(self) -> str | None:
        return os.environ.get("DHAN_ACCESS_TOKEN") or None


def load_settings(path: str | Path | None = None, root: Path = ROOT) -> Settings:
    _load_dotenv(root / ".env")
    if path is None:
        user = root / "config" / "settings.toml"
        path = user if user.exists() else root / "config" / "settings.example.toml"
    with open(path, "rb") as fh:
        raw = tomllib.load(fh)
    return Settings(raw=raw, root=root)
