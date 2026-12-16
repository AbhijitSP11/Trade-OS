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


# Defaults for the BRD data keys, used when an older settings.toml has no [data] section.
DATA_DEFAULTS: dict[str, Any] = {
    "DATA_MODE": "EOD",
    "PRIMARY_EOD_PROVIDER": "UPSTOX",
    "SECONDARY_EOD_PROVIDER": "YAHOO",
    "ENABLE_MONEYCONTROL": False,
    "ENABLE_DHAN": False,
    "REALTIME_DATA_ENABLED": False,
    "MARKET_TIMEZONE": "Asia/Kolkata",
    "HISTORICAL_DATA_RANGE": "5y",
    "DATA_REFRESH_SCHEDULE": "18:30",
}
VALIDATION_DEFAULTS: dict[str, Any] = {
    "close_tolerance_pct": 0.5,
    "max_unexplained_move_pct": 20.0,
    "usable_statuses": ["VERIFIED"],
}
YAHOO_DEFAULTS: dict[str, Any] = {"batch_size": 50, "seconds_between_batches": 2.0, "symbol_suffix": ".NS"}

_TRUE = {"1", "true", "yes", "on"}
_FALSE = {"0", "false", "no", "off", ""}


def _coerce(value: Any, like: Any) -> Any:
    """Turn an environment string into the type of the default (bool or str)."""
    if isinstance(like, bool) and isinstance(value, str):
        v = value.strip().lower()
        if v in _TRUE:
            return True
        if v in _FALSE:
            return False
        raise ValueError(f"expected true/false, got {value!r}")
    return value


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

    def data(self, key: str) -> Any:
        """A BRD data key: environment variable first, then [data] in settings, then the default."""
        default = DATA_DEFAULTS[key]
        if key in os.environ:
            return _coerce(os.environ[key], default)
        return _coerce(self.raw.get("data", {}).get(key, default), default)

    def data_config(self) -> dict[str, Any]:
        return {k: self.data(k) for k in DATA_DEFAULTS}

    def validation(self) -> dict[str, Any]:
        return {**VALIDATION_DEFAULTS, **self.raw.get("validation", {})}

    def yahoo(self) -> dict[str, Any]:
        return {**YAHOO_DEFAULTS, **self.raw.get("yahoo", {})}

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
