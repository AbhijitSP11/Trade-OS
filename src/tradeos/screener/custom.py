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
    # averages beyond 20/50/200 and EMAs
    "sma5": ("num", "5-day simple average, Rs"), "sma10": ("num", "10-day simple average, Rs"),
    "sma100": ("num", "100-day simple average, Rs"),
    "ema5": ("num", "5-day exponential average, Rs"), "ema10": ("num", "10-day exponential average, Rs"),
    "ema20": ("num", "20-day exponential average, Rs"), "ema50": ("num", "50-day exponential average, Rs"),
    "ema100": ("num", "100-day exponential average, Rs"), "ema200": ("num", "200-day exponential average, Rs"),
    # trend
    "supertrend": ("num", "Supertrend (10, 3) line, Rs"), "supertrend_up": ("bool", "Supertrend (10, 3) in an up trend"),
    "supertrend_flip_days": ("num", "sessions since Supertrend last changed direction"),
    "adx14": ("num", "ADX(14) trend strength, 0-100 (above 25 = trending)"),
    "plus_di": ("num", "+DI(14), buying pressure"), "minus_di": ("num", "-DI(14), selling pressure"),
    "donchian_high_20": ("num", "highest high of the previous 20 sessions, Rs"),
    "donchian_low_20": ("num", "lowest low of the previous 20 sessions, Rs"),
    # oscillators
    "stoch_k": ("num", "Stochastic %K (14, 3), 0-100"), "stoch_d": ("num", "Stochastic %D (14, 3, 3), 0-100"),
    "cci20": ("num", "CCI(20) (above 100 strong, below -100 weak)"), "williams_r": ("num", "Williams %R(14), -100 to 0"),
    "mfi14": ("num", "Money Flow Index(14), 0-100 (volume-weighted RSI)"),
    # volatility and volume
    "atr14": ("num", "Average True Range(14), Rs"), "atr_pct": ("num", "ATR(14) as % of price"),
    "bb_upper": ("num", "Bollinger upper band (20, 2), Rs"), "bb_lower": ("num", "Bollinger lower band (20, 2), Rs"),
    "bb_pctb": ("num", "Bollinger %B (0 = lower band, 1 = upper band)"), "bb_width_pct": ("num", "Bollinger band width, % of the middle"),
    "bb_squeeze": ("bool", "Bollinger bands at their narrowest in 120 sessions (squeeze)"),
    "obv_rising": ("bool", "On-Balance Volume above its 20-day average"),
    # returns and relative strength
    "ret_6m": ("num", "return over 126 sessions, %"), "ret_ytd": ("num", "return this calendar year, %"),
    "ret_3y": ("num", "return over 3 years, %"), "ret_5y": ("num", "return over 5 years, %"),
    "ath": ("num", "highest price in the stored history, Rs"),
    "from_ath_pct": ("num", "distance from the highest stored price, % (0 or negative)"),
    "rs_3m": ("num", "3-month return minus the Nifty 50's, % points"), "rs_6m": ("num", "6-month return minus the Nifty 50's, % points"),
    "rs_1y": ("num", "1-year return minus the Nifty 50's, % points"),
    "rs_rating": ("num", "relative strength rating 0-99 among all screened stocks (99 = strongest year)"),
    # candles
    "gap_pct": ("num", "today's open vs yesterday's close, %"), "inside_bar": ("bool", "today's range inside yesterday's"),
    "nr4": ("bool", "narrowest range of the last 4 sessions"), "nr7": ("bool", "narrowest range of the last 7 sessions"),
    "up_streak": ("num", "closes higher in a row"), "down_streak": ("num", "closes lower in a row"),
    "in_nifty500": ("bool", "in the Nifty 500"), "in_portfolio": ("bool", "in your holdings"),
    # weekly timeframe (weeks end Friday; this week counts even if unfinished)
    "w_close": ("num", "weekly close, Rs"), "w_rsi14": ("num", "weekly RSI(14), 0-100"),
    "w_sma10": ("num", "10-week average, Rs"), "w_sma30": ("num", "30-week average, Rs"),
    "w_above_sma30": ("bool", "weekly close above the 30-week average (stage 2 test)"),
    "w_sma30_rising": ("bool", "30-week average higher than 4 weeks ago"),
    "w_macd_hist": ("num", "weekly MACD histogram"), "w_macd_above_signal": ("bool", "weekly MACD above its signal line"),
    "w_breakout_52": ("bool", "weekly close above the highest weekly close of the previous 52 weeks"),
    "w_ret_4w": ("num", "return over the last 4 weeks, %"),
    # delivery (NSE full bhavcopy rows only)
    "deliv_pct": ("num", "delivery % today (shares taken into demat / traded)"),
    "deliv_pct_avg20": ("num", "average delivery % of the previous 20 sessions"),
    "deliv_ratio": ("num", "today's delivery % / its 20-day average"),
}
from ..patterns.candles import PATTERNS as _CANDLES  # noqa: E402
from .more import fundamental_labels as _fund_labels  # noqa: E402
FIELDS.update({f"cdl_{k}": ("bool", f"candle today: {v[0].lower()} ({v[1]})") for k, v in _CANDLES.items()})
FIELDS.update({"cdl_bullish_any": ("bool", "candle today: any bullish pattern"),
               "cdl_bearish_any": ("bool", "candle today: any bearish pattern")})
FUNDAMENTAL_FIELDS = frozenset(_fund_labels())
FIELDS.update({k: ("num", f"{v} (company numbers)") for k, v in _fund_labels().items() if k not in FIELDS})
OPS = (">=", "<=", "==", ">", "<", "crosses_above", "crosses_below")
# Fields measured only for today (not for past days), so the YouTube strategy lab leaves them out.
from .extra import CROSSABLE  # noqa: E402
from ..files import write_text
TODAY_ONLY = frozenset({
    "support", "resistance", "support_dist_pct", "resistance_dist_pct", "support_touches", "near_support",
    "near_resistance", "level_stop_pct", "sma5", "sma10", "sma100", "ema5", "ema10", "ema20", "ema50", "ema100", "ema200",
    "supertrend", "supertrend_up", "supertrend_flip_days", "adx14", "plus_di", "minus_di", "donchian_high_20",
    "donchian_low_20", "stoch_k", "stoch_d", "cci20", "williams_r", "mfi14", "atr14", "atr_pct", "bb_upper", "bb_lower",
    "bb_pctb", "bb_width_pct", "bb_squeeze", "obv_rising", "ret_6m", "ret_ytd", "ret_3y", "ret_5y", "ath", "from_ath_pct",
    "rs_3m", "rs_6m", "rs_1y", "rs_rating", "gap_pct", "inside_bar", "nr4", "nr7", "up_streak", "down_streak"})
TODAY_ONLY = TODAY_ONLY | {k for k in FIELDS if k.startswith(("w_", "cdl_", "deliv_"))} | FUNDAMENTAL_FIELDS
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
            out.append((f, op, v))
            continue
        if op == "==":
            errs.append(f"condition {i + 1}: use >=, <=, > or < with a number field")
            continue
        if isinstance(v, str):                                   # compare with another field
            if v not in FIELDS or FIELDS[v][0] != "num":
                errs.append(f"condition {i + 1}: {v!r} is not a number field")
                continue
        elif isinstance(v, bool) or not isinstance(v, (int, float)):
            errs.append(f"condition {i + 1}: {f} needs a number or another number field")
            continue
        if op.startswith("crosses") and (f not in CROSSABLE or (isinstance(v, str) and v not in CROSSABLE)):
            errs.append(f"condition {i + 1}: crossing works with price, averages, Supertrend, Bollinger, Stochastic, DI, RSI, MACD")
            continue
        out.append((f, op, v if isinstance(v, str) else float(v)))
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
    write_text((_dir(st) / f"{p.id}.json"), json.dumps(to_dict(p, True), indent=2))
    return p


def drop(st: Settings, sid: str) -> bool:
    path = _dir(st) / f"{sid}.json"
    if not _ID.match(sid) or not path.exists():
        return False
    path.unlink()
    return True
