"""Match headlines to stocks, score sentiment, group them into story threads."""
from __future__ import annotations

import re

POSITIVE = {
    "beat", "beats", "surge", "surges", "soar", "soars", "jump", "jumps", "rally", "rallies", "gain", "gains", "rise", "rises",
    "record", "high", "upgrade", "upgrades", "upgraded", "outperform", "buy", "bag", "bags", "win", "wins", "won", "order",
    "orders", "approval", "approved", "expand", "expands", "expansion", "growth", "strong", "robust", "profit", "dividend",
    "bonus", "buyback", "acquire", "acquires", "launch", "launches", "boost", "boosts", "upside", "rebound", "recovers",
}
NEGATIVE = {
    "miss", "misses", "fall", "falls", "plunge", "plunges", "slump", "slumps", "drop", "drops", "decline", "declines", "crash",
    "loss", "losses", "downgrade", "downgrades", "downgraded", "underperform", "sell", "probe", "penalty", "fine", "fined",
    "fraud", "resigns", "resignation", "default", "cut", "cuts", "weak", "low", "raid", "raids", "ban", "banned", "pledge",
    "pledged", "lawsuit", "warning", "concern", "concerns", "slowdown", "delay", "delays", "strike", "recall", "downside",
}
_WORD = re.compile(r"[a-z]+")
_SUFFIXES = re.compile(r"\b(limited|ltd\.?|ltd|corporation|corp\.?|company|co\.?|india|industries|enterprises|\(india\))\s*$", re.I)


def short_name(company: str) -> str:
    """'Titan Company Limited' -> 'Titan'; 'Tata Consultancy Services Ltd.' -> 'Tata Consultancy Services'."""
    name = company.strip()
    for _ in range(3):
        new = _SUFFIXES.sub("", name).strip(" .,")
        if new == name:
            break
        name = new
    return name or company.strip()


def match_symbols(text: str, names: dict[str, str]) -> list[str]:
    """Stocks a headline is about: company short name (case-insensitive, whole words) or the NSE
    symbol as an upper-case word (symbols of 3+ letters only, to avoid false hits)."""
    out = []
    low = text.lower()
    for sym, name in names.items():
        n = short_name(name).lower() if name else ""
        if n and len(n) >= 3 and re.search(rf"(?<![a-z]){re.escape(n)}(?![a-z])", low):
            out.append(sym)
        elif len(sym) >= 3 and re.search(rf"(?<![A-Za-z]){re.escape(sym)}(?![A-Za-z])", text):
            out.append(sym)
    return out


def lexicon_sentiment(text: str) -> float:
    """-1 (negative) to +1 (positive), from finance word counts. 0 when no signal words."""
    words = _WORD.findall(text.lower())
    p = sum(w in POSITIVE for w in words)
    n = sum(w in NEGATIVE for w in words)
    return 0.0 if p + n == 0 else (p - n) / (p + n)


def label(score: float) -> str:
    return "positive" if score >= 0.25 else "negative" if score <= -0.25 else "neutral"


class FinbertScorer:
    """Optional: ProsusAI/finbert on your PC (pip install transformers torch). Downloads once."""

    def __init__(self) -> None:
        from transformers import pipeline  # noqa: PLC0415 - optional dependency
        self.pipe = pipeline("text-classification", model="ProsusAI/finbert", top_k=None)

    def __call__(self, text: str) -> float:
        res = {d["label"]: d["score"] for d in self.pipe(text[:512])[0]}
        return float(res.get("positive", 0) - res.get("negative", 0))


def tokens(title: str) -> set[str]:
    return {w for w in _WORD.findall(title.lower()) if len(w) > 3}


def thread_ids(items: list[dict], window_days: int = 7, min_overlap: float = 0.3) -> list[str]:
    """Group headlines about the same stock and event: same symbol, within window_days, word overlap
    (Jaccard) at least min_overlap. Items must be sorted oldest first; returns a thread id each."""
    import pandas as pd
    ids: list[str] = []
    for i, it in enumerate(items):
        t, ti = tokens(it["title"]), pd.Timestamp(it["published"]) if it.get("published") else None
        tid = it["id"]
        for j in range(i - 1, -1, -1):
            o = items[j]
            if o["symbol"] != it["symbol"]:
                continue
            tj = pd.Timestamp(o["published"]) if o.get("published") else None
            if ti is not None and tj is not None and (ti - tj).days > window_days:
                break
            to = tokens(o["title"])
            if t and to and len(t & to) / len(t | to) >= min_overlap:
                tid = ids[j]
                break
        ids.append(tid)
    return ids
