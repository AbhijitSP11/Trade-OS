"""Your own saved screens, next to the built-in presets.

A screen is a small JSON file in data/manual/screens/<id>.json:

  {"id": "quiet_pullback", "label": "Quiet pullback",
   "description": "RSI under 45 above a rising 200-day, on low volume",
   "conditions": [{"field": "rsi14", "op": "<=", "value": 45},
                  {"field": "above_sma200", "op": "==", "value": true},
                  {"field": "volume_ratio", "op": "<=", "value": 0.8}],
   "sort": "rsi14", "descending": false}

Fields are the screener's columns (`tradeos screen --fields`). /screen lets Claude write one from
plain English; it is checked here before it is saved, so a typo cannot slip in.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

from ..config import Settings
from ..data.store import Store
from .engine import PRESET_BY_ID, PRESETS, Preset

# column -> (kind, plain description). Kind: num or bool. Kept in step with engine.snapshots_at.
FIELDS: dict[str, tuple[str, str]] = {
    "close": ("num", "last close, Rs"), "day_pct": ("num", "change today, %"),
    "ret_1w": ("num", "return over 5 sessions, %"), "ret_1m": ("num", "return over 21 sessions, %"),
    "ret_3m": ("num", "return over 63 sessions, %"), "ret_1y": ("num", "return over 252 sessions, %"),
    "sma20": ("num", "20-day average, Rs"), "sma50": ("num", "50-day average, Rs"), "sma200": ("num", "200-day average, Rs"),
    "above_sma20": ("bool", "close above the 20-day average"), "above_sma50": ("bool", "close above the 50-day average"),
    "above_sma200": ("bool", "close above the 200-day average"), "sma200_rising": ("bool", "200-day average higher than 20 sessions ago"),
    "golden_cross_days": ("num", "sessions since the 50-day crossed above the 200-day"),
    "death_cross_days": ("num", "sessions since the 50-day crossed below the 200-day"),
    "rsi14": ("num", "RSI(14), 0-100"), "rsi14_prev": ("num", "yesterday's RSI(14)"),
    "macd": ("num", "MACD line"), "macd_signal": ("num", "MACD signal line"), "macd_hist": ("num", "MACD histogram"),
    "macd_above_signal": ("bool", "MACD above its signal line"), "macd_cross_days": ("num", "sessions since MACD crossed above signal"),
    "volume": ("num", "shares traded today"), "volume_ratio": ("num", "today's volume / 20-day average"),
    "traded_value_cr": ("num", "20-day average traded value, Rs crore"),
    "high_52w": ("num", "52-week high, Rs"), "low_52w": ("num", "52-week low, Rs"),
    "from_52w_high_pct": ("num", "distance from the 52-week high, % (0 or negative)"),
    "from_52w_low_pct": ("num", "distance above the 52-week low, %"),
    "breakout_55": ("bool", "close above the highest close of the previous 55 sessions"),
    "breakout_20": ("bool", "close above the highest close of the previous 20 sessions"),
    "range_10_pct": ("num", "10-session high-to-low range, %"),
    "support": ("num", "nearest support level below the close, Rs"),
    "resistance": ("num", "nearest resistance level above the close, Rs"),
    "support_dist_pct": ("num", "how far the close sits above the nearest support, %"),
    "resistance_dist_pct": ("num", "how far the close sits below the nearest resistance, %"),
    "support_touches": ("num", "swing lows that make up the nearest support"),
    "near_support": ("bool", "close within 3% above a support level"),
    "near_resistance": ("bool", "close within 3% below a resistance level"),
    "level_stop_pct": ("num", "stop just under the nearest support, % below the close"),
    "in_nifty500": ("bool", "in the Nifty 500"), "in_portfolio": ("bool", "in your holdings"),
}
OPS = (">=", "<=", "==")
_ID = re.compile(r"^[a-z0-9][a-z0-9_]{1,40}$")


class ScreenError(ValueError):
    pass


def _dir(st: Settings) -> Path:
    d = Store(st.data_dir).manual / "screens"
    d.mkdir(parents=True, exist_ok=True)
    return d


def check(raw: dict) -> Preset:
    """Validate a screen definition; raise ScreenError with every problem found."""
    errs = []
    sid = str(raw.get("id", "")).strip().lower()
    if not _ID.match(sid):
        errs.append("id: 2-41 characters, lower case letters, digits and _")
    elif sid in PRESET_BY_ID:
        errs.append(f"id {sid!r} is a built-in preset; pick another")
    label = str(raw.get("label", "")).strip()[:80]
    if not label:
        errs.append("label is required")
    conds = raw.get("conditions") or []
    if not isinstance(conds, list) or not conds:
        errs.append("conditions: at least one")
        conds = []
    out = []
    for i, c in enumerate(conds):
        f, op, v = c.get("field"), c.get("op"), c.get("value")
        if f not in FIELDS:
            errs.append(f"condition {i + 1}: unknown field {f!r} (see tradeos screen --fields)")
            continue
        if op not in OPS:
            errs.append(f"condition {i + 1}: op must be one of {', '.join(OPS)}")
            continue
        kind = FIELDS[f][0]
        if kind == "bool":
            if op != "==" or not isinstance(v, bool):
                errs.append(f"condition {i + 1}: {f} is yes/no, use \"op\": \"==\" with true or false")
                continue
        elif isinstance(v, bool) or not isinstance(v, (int, float)):
            errs.append(f"condition {i + 1}: {f} needs a number")
            continue
        out.append((f, op, v if kind == "bool" else float(v)))
    sort = raw.get("sort") or (out[0][0] if out else "traded_value_cr")
    if sort not in FIELDS:
        errs.append(f"sort: unknown field {sort!r}")
    if errs:
        raise ScreenError("; ".join(errs))
    return Preset(sid, label, str(raw.get("description", "")).strip()[:300] or label, tuple(out), sort,
                  bool(raw.get("descending", True)))


def to_dict(p: Preset, custom: bool) -> dict:
    return {"id": p.id, "label": p.label, "description": p.description, "sort": p.sort, "descending": p.descending,
            "custom": custom, "conditions": [{"field": f, "op": o, "value": v} for f, o, v in p.conditions]}


def custom_screens(st: Settings) -> list[Preset]:
    out = []
    for f in sorted(_dir(st).glob("*.json")):
        try:
            out.append(check(json.loads(f.read_text())))
        except (ScreenError, json.JSONDecodeError):
            continue
    return out


def all_screens(st: Settings) -> list[Preset]:
    return list(PRESETS) + custom_screens(st)


def find(st: Settings, sid: str) -> Preset | None:
    return next((p for p in all_screens(st) if p.id == sid), None)


def save(st: Settings, raw: dict) -> Preset:
    p = check(raw)
    (_dir(st) / f"{p.id}.json").write_text(json.dumps(to_dict(p, True), indent=2))
    return p


def drop(st: Settings, sid: str) -> bool:
    path = _dir(st) / f"{sid}.json"
    if not _ID.match(sid) or not path.exists():
        return False
    path.unlink()
    return True
