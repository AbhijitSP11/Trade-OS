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


# Common names headlines use that the official company name does not contain (symbol -> aliases).
# Only used when the symbol is in the match universe. Add your own in data/manual/news_aliases.csv (alias,symbol).
BUILTIN_ALIASES = {
    "RELIANCE": ["RIL"], "LT": ["L&T", "Larsen & Toubro", "Larsen"], "SBIN": ["SBI", "State Bank of India"],
    "HINDUNILVR": ["HUL"], "BHARTIARTL": ["Airtel", "Bharti Airtel"], "M&M": ["M&M", "Mahindra & Mahindra"],
    "SUNPHARMA": ["Sun Pharma"], "ULTRACEMCO": ["UltraTech"], "POWERGRID": ["Power Grid"],
    "KOTAKBANK": ["Kotak Bank", "Kotak Mahindra Bank"], "BAJAJ-AUTO": ["Bajaj Auto"], "MARUTI": ["Maruti"],
    "HCLTECH": ["HCLTech", "HCL Tech"], "TECHM": ["Tech Mahindra"], "DRREDDY": ["Dr Reddy's", "Dr Reddys"], "EICHERMOT": ["Eicher"],
    "HEROMOTOCO": ["Hero MotoCorp"], "ADANIPORTS": ["Adani Ports"], "INDIGO": ["IndiGo"], "ETERNAL": ["Zomato", "Eternal"],
    "NAUKRI": ["Info Edge"], "LICI": ["LIC"], "TATAMOTORS": ["Tata Motors"], "BAJFINANCE": ["Bajaj Finance"],
    "HDFCLIFE": ["HDFC Life"], "SBILIFE": ["SBI Life"], "ICICIGI": ["ICICI Lombard"], "PAYTM": ["Paytm"],
}
# Short names that are also everyday market words: they count only when the next word is like "shares" or "Ltd".
NEEDS_CONTEXT = {"bse", "idea", "star", "gold", "bank", "india"}
CONTEXT_WORDS = {"share", "shares", "stock", "stocks", "ltd", "limited", "q1", "q2", "q3", "q4", "results", "profit",
                 "board", "dividend"}
# Upper-case words in headlines that are never meant as a stock symbol.
SYMBOL_STOP = {"BSE", "NSE", "IPO", "GDP", "RBI", "CEO", "CFO", "USA", "FII", "FIIS", "DII", "GST", "SEBI", "SIP", "NAV",
               "ETF", "PSU", "AGM", "EGM", "FPO", "QIP", "OFS", "NCD", "SME", "EPS", "YOY", "QOQ", "IMF", "MSCI", "FTSE",
               "CPI", "WPI", "PMI", "AI", "EV", "EVS", "USD", "INR", "MPC", "FED", "NIFTY", "SENSEX", "LTD", "THE"}
_VARIANTS = [("pharmaceuticals", "pharma"), ("pharmaceutical", "pharma"), ("technologies", "tech"),
             ("laboratories", "labs"), ("industries", ""), ("and company", ""), ("services", "")]
_APOS = re.compile(r"['\u2019`]")
_POSS = re.compile(r"['\u2019`]s\b")
_NONWORD = re.compile(r"[^a-z0-9]+")


def norm(text: str) -> str:
    """Lower case, '&' -> 'and', apostrophes dropped, every other mark a space: 'Dr. Reddy's & Co' -> 'dr reddys and co'."""
    t = _APOS.sub("", _POSS.sub("", text.lower().replace("&", " and ")))
    return " ".join(_NONWORD.sub(" ", t).split())


class NameMatcher:
    """Finds which stocks a headline is about.

    For each stock it tries, in order: the company's short name and common variants (Pharmaceuticals ->
    Pharma), built-in and your aliases, all as whole words after normalising punctuation; the NSE symbol
    as an upper-case word (3+ letters); then a fuzzy pass (difflib ratio >= `fuzzy`) over word windows for
    names of 8+ letters, so 'Bajaj Finserve' or 'Larsen and Toubro' still match. When one match sits inside a
    longer one ('Reliance' inside 'Reliance Power'), only the longer one counts. `others` (every NSE company,
    from EQUITY_L) only blocks: 'Reliance Power' is never read as Reliance Industries even when Reliance
    Power is outside the match universe."""

    def __init__(self, names: dict[str, str], aliases: dict[str, str] | None = None, fuzzy: float = 0.9,
                 others: dict[str, str] | None = None) -> None:
        self.fuzzy = fuzzy
        self.symbols = set(names)
        pats: dict[str, set[str]] = {s: set() for s in names}
        self.full: dict[str, str] = {}
        for sym, name in names.items():
            if name:
                self.full[norm(name)] = sym
                base = norm(short_name(name))
                if len(base) >= 3:
                    pats[sym].add(base)
                for a, b in _VARIANTS:
                    if f" {a}" in f" {base} " or base.endswith(a):
                        v = " ".join(base.replace(a, b).split())
                        if len(v) >= 3:
                            pats[sym].add(v)
            for al in BUILTIN_ALIASES.get(sym, []):
                pats[sym].add(norm(al))
        for al, sym in (aliases or {}).items():
            if sym in pats:
                pats[sym].add(norm(al))
                self.full.setdefault(norm(al), sym)
        self.pats = [(sym, p, len(p.split())) for sym, ps in pats.items() for p in ps if p]
        mine = {p for _, p, _ in self.pats}
        self.blockers = [(f"~{sym}", p, len(p.split())) for sym, name in (others or {}).items()
                         if sym not in self.symbols and name
                         for p in [norm(short_name(name))] if len(p.split()) >= 2 and p not in mine]

    def company(self, company: str) -> str | None:
        """Exact company name (as NSE filings give it) -> symbol."""
        n = norm(company)
        return self.full.get(n) or self.full.get(norm(short_name(company)))

    def match(self, text: str) -> list[str]:
        from difflib import SequenceMatcher
        t = norm(text)
        toks = t.split()
        padded = f" {t} "
        hits: list[tuple[str, int, int]] = []          # (symbol, first token, last token + 1)
        found: set[str] = set()
        for sym, p, n in self.pats + self.blockers:
            i = padded.find(f" {p} ")
            if i < 0:
                continue
            start = padded[:i + 1].count(" ") - 1
            if p in NEEDS_CONTEXT and not set(toks[start + n:start + n + 1]) & CONTEXT_WORDS:
                continue
            hits.append((sym, start, start + n)); found.add(sym)
        for m in re.finditer(r"(?<![A-Za-z0-9&-])([A-Z][A-Z0-9&-]{2,})(?![A-Za-z0-9&-])", text):
            sym = m.group(1)
            if sym in self.symbols and sym not in found and sym not in SYMBOL_STOP:
                pos = len(norm(text[:m.start()]).split())
                hits.append((sym, pos, pos + 1)); found.add(sym)
        if self.fuzzy < 1:
            for sym, p, n in self.pats:
                if sym in found or len(p.replace(" ", "")) < 8 or p[:4] not in t:
                    continue
                for k in range(0, max(0, len(toks) - n) + 1):
                    w = " ".join(toks[k:k + n])
                    if w[:2] == p[:2] and SequenceMatcher(None, w, p).ratio() >= self.fuzzy:
                        hits.append((sym, k, k + n)); found.add(sym)
                        break
        keep = [h for h in hits if not any(o is not h and o[1] <= h[1] and h[2] <= o[2] and (o[2] - o[1]) > (h[2] - h[1])
                                           and o[0] != h[0] for o in hits)]
        out: list[str] = []
        for sym, _, _ in sorted(keep, key=lambda h: h[1]):
            if sym not in out and not sym.startswith("~"):
                out.append(sym)
        return out


def match_symbols(text: str, names: dict[str, str]) -> list[str]:
    """Stocks a headline is about (see NameMatcher)."""
    return NameMatcher(names).match(text)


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
