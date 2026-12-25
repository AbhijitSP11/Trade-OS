"""Your rulebook: filters, scoring rules and disqualifiers, read from config/rules.toml.

The rulebook is plain data. Loading checks it (unique ids, known operators, sensible points) and
gives it a version: the first time a rulebook's content is seen it is registered as the next
version number (v1, v2, ...) in data/store/rulebooks.parquet, with the full text, so any score
can be traced back to the exact rules that produced it.
"""
from __future__ import annotations

import hashlib
import json
import tomllib
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pandas as pd

from ..config import Settings
from ..data.store import Store
from ..files import write_text
from ..files import guarded

OPS = (">=", "<=", ">", "<", "==", "!=", "between")
KINDS = ("filter", "score", "disqualifier")
VERDICT_DEFAULTS: dict[str, Any] = {
    "buy_min": 70, "watch_min": 50, "missing_data": "include", "archive_after_failing_days": 10, "max_active": 50,
}
REGISTRY = "rulebooks"


class RulebookError(ValueError):
    """The rulebook file cannot be used as it stands. The message says what to fix."""


@dataclass(frozen=True)
class Rule:
    kind: str
    id: str
    label: str
    field: str
    op: str
    value: Any
    points: float = 0.0
    group: str = ""

    def check(self, x: Any) -> bool | None:
        """True / False, or None when the stock has no value for the field."""
        if x is None or (isinstance(x, float) and x != x):
            return None
        try:
            if self.op == "between":
                lo, hi = self.value
                return bool(lo <= x <= hi)
            v = self.value
            return bool({">=": x >= v, "<=": x <= v, ">": x > v, "<": x < v, "==": x == v, "!=": x != v}[self.op])
        except TypeError:
            return None

    def describe(self) -> str:
        if self.op == "between":
            return f"{self.field} between {self.value[0]} and {self.value[1]}"
        return f"{self.field} {self.op} {self.value}"


@dataclass(frozen=True)
class Rulebook:
    meta: dict
    verdict: dict
    filters: tuple[Rule, ...]
    scores: tuple[Rule, ...]
    disqualifiers: tuple[Rule, ...]
    text: str
    hash: str
    source: str
    version: int | None = None
    warnings: tuple[str, ...] = field(default_factory=tuple)

    @property
    def label(self) -> str:
        return f"v{self.version}" if self.version else f"draft-{self.hash[:6]}"

    @property
    def total_points(self) -> float:
        return float(sum(r.points for r in self.scores))

    def fields(self) -> set[str]:
        return {r.field for r in (*self.filters, *self.scores, *self.disqualifiers)}

    def to_dict(self) -> dict:
        def rules(rs):
            return [{"id": r.id, "label": r.label, "field": r.field, "op": r.op, "value": r.value,
                     "points": r.points, "group": r.group, "rule": r.describe()} for r in rs]
        return {"version": self.version, "label": self.label, "hash": self.hash, "source": self.source,
                "meta": self.meta, "verdict": self.verdict, "total_points": self.total_points,
                "filters": rules(self.filters), "scores": rules(self.scores),
                "disqualifiers": rules(self.disqualifiers), "warnings": list(self.warnings)}


def rules_path(st: Settings) -> Path:
    user = st.root / "config" / "rules.toml"
    return user if user.exists() else st.root / "config" / "rules.example.toml"


def _rule(kind: str, raw: dict, i: int) -> Rule:
    where = f"[[{kind}]] number {i + 1}"
    for k in ("id", "field", "op", "value"):
        if k not in raw:
            raise RulebookError(f"{where} has no {k!r}")
    op = raw["op"]
    if op not in OPS:
        raise RulebookError(f"{where} ({raw['id']}): op {op!r} is not one of {', '.join(OPS)}")
    value = raw["value"]
    if op == "between":
        if not (isinstance(value, list) and len(value) == 2 and value[0] <= value[1]):
            raise RulebookError(f"{where} ({raw['id']}): 'between' needs value = [low, high]")
        value = tuple(value)
    points = float(raw.get("points", 0))
    if kind == "score" and points <= 0:
        raise RulebookError(f"{where} ({raw['id']}): a score rule needs points above 0")
    return Rule(kind=kind, id=str(raw["id"]), label=str(raw.get("label", raw["id"])), field=str(raw["field"]),
                op=op, value=value, points=points, group=str(raw.get("group", "")))


def parse_rulebook(text: str, source: str = "<text>") -> Rulebook:
    """Parse and check rulebook TOML. Raises RulebookError with a plain message."""
    try:
        raw = tomllib.loads(text)
    except tomllib.TOMLDecodeError as e:
        raise RulebookError(f"not valid TOML: {e}") from e
    unknown = set(raw) - {"meta", "verdict", *KINDS}
    if unknown:
        raise RulebookError(f"unknown section(s): {', '.join(sorted(unknown))}")
    verdict = {**VERDICT_DEFAULTS, **raw.get("verdict", {})}
    if verdict["missing_data"] not in ("include", "exclude"):
        raise RulebookError("verdict.missing_data must be \"include\" or \"exclude\"")
    if not verdict["watch_min"] <= verdict["buy_min"]:
        raise RulebookError("verdict.watch_min must be at or below verdict.buy_min")
    groups = {k: tuple(_rule(k, r, i) for i, r in enumerate(raw.get(k, []))) for k in KINDS}
    ids = [r.id for rs in groups.values() for r in rs]
    dupes = sorted({i for i in ids if ids.count(i) > 1})
    if dupes:
        raise RulebookError(f"rule ids must be unique: {', '.join(dupes)}")
    if not groups["score"]:
        raise RulebookError("the rulebook needs at least one [[score]] rule")
    warnings = []
    total = sum(r.points for r in groups["score"])
    if abs(total - 100) > 1e-9:
        warnings.append(f"score points add up to {total:g}, not 100; scores are scaled to 0-100")
    canon = json.dumps({"verdict": verdict, **{k: [r.__dict__ for r in v] for k, v in groups.items()}},
                       sort_keys=True, default=list)
    return Rulebook(meta=dict(raw.get("meta", {})), verdict=verdict, filters=groups["filter"],
                    scores=groups["score"], disqualifiers=groups["disqualifier"], text=text,
                    hash=hashlib.sha256(canon.encode()).hexdigest()[:16], source=source,
                    warnings=tuple(warnings))


@guarded('rulebook')
def register(st: Settings, rb: Rulebook) -> Rulebook:
    """Give the rulebook its version number, registering it if its rules are new.

    The version follows the rules only (meta and comments do not count), so editing a note does
    not start a new version, while changing any threshold, point or verdict setting does.
    """
    store = Store(st.data_dir)
    reg = store.read_table(REGISTRY)
    if reg is not None and (reg["hash"] == rb.hash).any():
        version = int(reg.loc[reg["hash"] == rb.hash, "version"].iloc[0])
    else:
        version = 1 if reg is None or reg.empty else int(reg["version"].max()) + 1
        row = pd.DataFrame([{"version": version, "hash": rb.hash, "name": str(rb.meta.get("name", "")),
                             "created": datetime.now(timezone.utc).isoformat(timespec="seconds"), "text": rb.text}])
        store.write_table(REGISTRY, row if reg is None else pd.concat([reg, row], ignore_index=True))
    return Rulebook(**{**rb.__dict__, "version": version})


def load_rulebook(st: Settings, register_version: bool = True) -> Rulebook:
    path = rules_path(st)
    rb = parse_rulebook(path.read_text(encoding="utf-8"), source=str(path.relative_to(st.root)))
    return register(st, rb) if register_version else rb


def versions(st: Settings) -> list[dict]:
    reg = Store(st.data_dir).read_table(REGISTRY)
    if reg is None:
        return []
    return reg.drop(columns=["text"]).sort_values("version", ascending=False).to_dict(orient="records")


def save_rulebook(st: Settings, text: str) -> Rulebook:
    """Check the text, then write it to config/rules.toml and register it."""
    rb = parse_rulebook(text, source="config/rules.toml")
    write_text((st.root / "config" / "rules.toml"), text, encoding="utf-8")
    return register(st, rb)
