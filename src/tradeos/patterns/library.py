"""Your saved chart patterns: data/manual/chart_patterns/<slug>.json (git-ignored, yours)."""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

from ..config import Settings
from ..data.store import Store
from .spec import SpecError, parse_spec, run
from ..files import write_text


def _dir(st: Settings) -> Path:
    d = Store(st.data_dir).manual / "chart_patterns"
    d.mkdir(parents=True, exist_ok=True)
    return d


def save(st: Settings, raw) -> dict:
    spec = parse_spec(raw)
    spec["saved_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    write_text((_dir(st) / f"{spec['slug']}.json"), json.dumps(spec, indent=1))
    return spec


def load(st: Settings, slug_or_file: str) -> dict:
    p = Path(slug_or_file)
    if p.suffix == ".json" and p.exists():
        return parse_spec(p.read_text(encoding="utf-8"))
    f = _dir(st) / f"{slug_or_file}.json"
    if not f.exists():
        raise SpecError(f"no saved pattern called {slug_or_file} (tradeos chart-pattern list)")
    return {**parse_spec(f.read_text()), "saved_at": json.loads(f.read_text()).get("saved_at")}


def all_specs(st: Settings) -> list[dict]:
    out = []
    for f in sorted(_dir(st).glob("*.json")):
        try:
            out.append({**parse_spec(f.read_text()), "saved_at": json.loads(f.read_text()).get("saved_at")})
        except (SpecError, ValueError) as e:
            out.append({"slug": f.stem, "name": f.stem, "error": str(e)})
    return out


def delete(st: Settings, slug: str) -> bool:
    f = _dir(st) / f"{slug}.json"
    if not f.exists():
        return False
    f.unlink()
    return True


def match(st: Settings, spec: dict, demo: bool = False) -> dict:
    from .history import load_history
    h = load_history(st, demo)
    return {**run(h.prices, h.sector, spec, h.cutoff), "synthetic": h.synthetic, "notes": h.notes,
            "stocks_searched": len(h.prices)}
