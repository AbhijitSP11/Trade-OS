"""The signals journal: forecasts and calls from Claude, YouTube channels and pattern detectors.

Every entry is locked when written: its content is hashed (SHA-256) and stored with the hash, and
nothing in this module can change an entry afterwards. `verify()` re-hashes every entry so any edit
made outside Trade OS shows up. That is what makes later grading honest.

Signals sit beside the rule score and never change it. Each entry records the rule score, verdict
and rulebook version of that day, so reviews can compare the signal with what the rules said.

Table: data/store/journal.parquet, one row per signal; `payload` holds the full entry as JSON.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

import pandas as pd

from ..config import Settings
from ..data.store import Store
from ..files import guarded

TABLE = "journal"
SOURCES = ("claude", "youtube", "pattern", "manual")
CALLS = ("Buy", "Hold", "Avoid", "Sell")
HORIZONS = {"3m": 63, "6m": 126, "1y": 252}        # trading days
DEFAULT_HORIZON = "3m"                               # for calls that name no timeline (YouTube)


class SignalError(ValueError):
    """The signal cannot be logged as given. The message says what to fix."""


def _num(x: Any, name: str, required: bool = False) -> float | None:
    if x is None:
        if required:
            raise SignalError(f"{name} is required")
        return None
    try:
        return float(x)
    except (TypeError, ValueError) as e:
        raise SignalError(f"{name} must be a number, got {x!r}") from e


def _range(r: Any, name: str) -> list[float] | None:
    if r is None:
        return None
    if not (isinstance(r, (list, tuple)) and len(r) == 2):
        raise SignalError(f"{name} must be [low %, high %]")
    lo, hi = _num(r[0], name, True), _num(r[1], name, True)
    if lo > hi:
        raise SignalError(f"{name}: low {lo} is above high {hi}")
    return [lo, hi]


def normalise(raw: dict) -> dict:
    """Check a signal and return it in the stored shape. Raises SignalError."""
    src = raw.get("source", "claude")
    if src not in SOURCES:
        raise SignalError(f"source must be one of {', '.join(SOURCES)}")
    sym = str(raw.get("symbol", "")).strip().upper()
    if not sym:
        raise SignalError("symbol is required")
    call = str(raw.get("call", "")).strip().title()
    if call not in CALLS:
        raise SignalError(f"call must be one of {', '.join(CALLS)}")
    forecasts = {}
    for h, f in (raw.get("forecasts") or {}).items():
        if h not in HORIZONS:
            raise SignalError(f"forecast horizon {h!r} is not one of {', '.join(HORIZONS)}")
        f = f or {}
        conf = _num(f.get("confidence"), f"{h}.confidence")
        if conf is not None and not 0.5 <= conf <= 1.0:
            raise SignalError(f"{h}.confidence is a probability from 0.5 to 1.0, got {conf}")
        beat = f.get("beat_benchmark")
        if beat is not None and not isinstance(beat, bool):
            raise SignalError(f"{h}.beat_benchmark must be true or false")
        forecasts[h] = {"return_range": _range(f.get("return_range"), f"{h}.return_range"),
                        "benchmark_range": _range(f.get("benchmark_range"), f"{h}.benchmark_range"),
                        "beat_benchmark": beat, "confidence": conf}
    horizons = list(forecasts) or [raw.get("horizon") or DEFAULT_HORIZON]
    if any(h not in HORIZONS for h in horizons):
        raise SignalError(f"horizon must be one of {', '.join(HORIZONS)}")
    entry, stop, target = (_num(raw.get(k), k) for k in ("entry", "stop", "target"))
    if call == "Buy" and stop is not None and target is not None and not stop < target:
        raise SignalError("for a Buy, stop must be below target")
    reasons = raw.get("reasons") or []
    if not isinstance(reasons, list) or not all(isinstance(r, str) for r in reasons):
        raise SignalError("reasons must be a list of sentences")
    return {
        "source": src, "source_ref": str(raw.get("source_ref", "")), "author": str(raw.get("author", "")),
        "symbol": sym, "call": call, "entry": entry, "stop": stop, "target": target,
        "horizons": horizons, "forecasts": forecasts, "reasons": reasons,
        "invalidation": str(raw.get("invalidation", "")), "news": list(raw.get("news") or []),
        "note": str(raw.get("note", "")),
    }


@dataclass(frozen=True)
class Context:
    """What Trade OS knows on the signal's day, stamped onto the entry."""
    date: str
    price: float
    rule_score: float | None
    rule_verdict: str | None
    rulebook: str | None


def _context(st: Settings, symbol: str, as_of: str | None) -> Context:
    from ..rules.rulebook import load_rulebook
    from ..rules.scoring import score_all
    from ..screener.engine import cached_screen
    screen = cached_screen(st)
    row = screen[screen["symbol"] == symbol] if not screen.empty else screen
    if row.empty:
        raise SignalError(f"{symbol}: no recent NSE data stored, so the signal has no price to start from")
    date = str(row["date"].iloc[0])
    if as_of and as_of != date:
        raise SignalError(f"signal is dated {as_of} but the latest stored close is {date}; signals are logged on the latest close")
    rb = load_rulebook(st)
    s = score_all(st, rb, row).iloc[0]
    return Context(date=date, price=float(row["close"].iloc[0]), rule_score=float(s["score"]),
                   rule_verdict=str(s["verdict"]), rulebook=rb.label)


def _hash(payload: dict) -> str:
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()


def _read(store: Store) -> pd.DataFrame:
    df = store.read_table(TABLE)
    return df if df is not None else pd.DataFrame(columns=["signal_id", "created_at", "date", "source", "symbol", "call", "hash", "payload"])


@guarded('journal')
def log_signal(st: Settings, raw: dict, context: Context | None = None) -> dict:
    """Check, stamp and lock one signal. Returns the stored entry."""
    sig = normalise(raw)
    ctx = context or _context(st, sig["symbol"], raw.get("date"))
    store = Store(st.data_dir)
    df = _read(store)
    dup = df[(df["date"] == ctx.date) & (df["source"] == sig["source"]) & (df["symbol"] == sig["symbol"])]
    if sig["source_ref"]:
        dup = dup[[json.loads(p).get("source_ref") == sig["source_ref"] for p in dup["payload"]]]
    if not dup.empty:
        raise SignalError(f"a {sig['source']} signal for {sig['symbol']} from {sig['source_ref'] or 'this source'} "
                          f"is already logged for {ctx.date}; entries are locked and cannot be replaced")
    created = datetime.now(timezone.utc).isoformat(timespec="seconds")
    n = int((df["date"] == ctx.date).sum()) + 1
    signal_id = f"{ctx.date}-{sig['source']}-{sig['symbol']}-{n}"
    payload = {**sig, "signal_id": signal_id, "created_at": created, "date": ctx.date, "price": ctx.price,
               "rule_score": ctx.rule_score, "rule_verdict": ctx.rule_verdict, "rulebook": ctx.rulebook}
    row = {"signal_id": signal_id, "created_at": created, "date": ctx.date, "source": sig["source"],
           "symbol": sig["symbol"], "call": sig["call"], "hash": _hash(payload), "payload": json.dumps(payload, sort_keys=True)}
    store.write_table(TABLE, pd.concat([df, pd.DataFrame([row])], ignore_index=True))
    try:  # freeze the headlines that were out, for the review (stored apart, so the locked hash is unchanged)
        from ..news.store import snapshot_signal
        snapshot_signal(st, payload)
    except Exception:  # noqa: BLE001 - news is context, never a reason to lose a signal
        pass
    return payload


def signals(st: Settings) -> list[dict]:
    df = _read(Store(st.data_dir))
    return [json.loads(p) for p in df.sort_values(["date", "signal_id"])["payload"]]


def verify(st: Settings) -> list[str]:
    """Signal ids whose stored content no longer matches its lock hash (empty = all intact)."""
    df = _read(Store(st.data_dir))
    return [r.signal_id for r in df.itertuples() if _hash(json.loads(r.payload)) != r.hash
            or json.loads(r.payload).get("signal_id") != r.signal_id]
