"""What Gemini is asked to pull out of a video, and how its answer is checked."""
from __future__ import annotations

from typing import Any

PROMPT = """You are watching an Indian stock-market video (NSE/BSE, often in Hindi or English).
Extract only what the speaker actually says. Do not add your own views, and do not guess numbers
the speaker did not give. Answer with ONE JSON object, no other text, in exactly this shape:

{
  "channel": "the channel or speaker name if shown or said, else ''",
  "language": "hi | en | mixed | other",
  "summary": "2-3 sentences in English on what the video is about",
  "market_view": "bullish | bearish | neutral | none",
  "calls": [
    {
      "company": "company name as said",
      "nse_symbol": "NSE ticker if you are sure, else empty string",
      "action": "buy | sell | hold | avoid | watch",
      "entry": number or null,
      "target": number or null,
      "stop": number or null,
      "timeline": "the timeline exactly as said, e.g. '3 to 6 months', 'long term', '' if none",
      "timeline_days": number of calendar days the timeline means, or null,
      "conviction": "high | medium | low",
      "timestamp": "mm:ss or hh:mm:ss where the call is made",
      "reason": "the speaker's reason in one sentence, in English"
    }
  ],
  "news": [
    {"headline": "news item mentioned, in English", "companies": ["names"], "sector": "sector or ''"}
  ],
  "strategies": [
    {"name": "short name", "rules": "the method in plain words: what to buy, when, exit rules", "timeframe": "intraday | swing | positional | long term"}
  ],
  "disclaimer_said": true or false
}

Only include a call when the speaker names a specific stock and says what to do with it. Index or
sector calls (Nifty, Bank Nifty, 'IT sector') go in news, not calls. Use empty lists when there is nothing."""

ACTIONS = {"buy": "Buy", "accumulate": "Buy", "add": "Buy", "sell": "Sell", "exit": "Sell", "book profit": "Sell",
           "hold": "Hold", "avoid": "Avoid", "watch": None}


def _num(x: Any) -> float | None:
    if x is None or x == "":
        return None
    try:
        v = float(str(x).replace(",", "").replace("₹", "").replace("Rs", "").strip())
        return v if v > 0 else None
    except ValueError:
        return None


def horizon_of(days: Any) -> str:
    """Map a spoken timeline to the journal's grading horizons: up to ~4 months is 3m, up to ~8 is 6m."""
    d = _num(days)
    if d is None:
        return "3m"
    if d <= 120:
        return "3m"
    if d <= 240:
        return "6m"
    return "1y"


def clean(raw: Any) -> dict:
    """Keep only well-formed parts of Gemini's answer; never fails on a sloppy one."""
    if not isinstance(raw, dict):
        raw = {}
    calls = []
    for c in raw.get("calls") or []:
        if not isinstance(c, dict):
            continue
        action = str(c.get("action", "")).strip().lower()
        company = str(c.get("company", "")).strip()
        sym = str(c.get("nse_symbol", "")).strip().upper().replace("NSE:", "")
        if not (company or sym):
            continue
        calls.append({"company": company, "nse_symbol": sym, "action": action,
                      "call": ACTIONS.get(action), "entry": _num(c.get("entry")), "target": _num(c.get("target")),
                      "stop": _num(c.get("stop")), "timeline": str(c.get("timeline") or ""),
                      "timeline_days": _num(c.get("timeline_days")), "horizon": horizon_of(c.get("timeline_days")),
                      "conviction": str(c.get("conviction") or ""), "timestamp": str(c.get("timestamp") or ""),
                      "reason": str(c.get("reason") or "")})
    news = [{"headline": str(n.get("headline", "")), "companies": [str(x) for x in (n.get("companies") or [])],
             "sector": str(n.get("sector") or "")} for n in raw.get("news") or [] if isinstance(n, dict) and n.get("headline")]
    strategies = [{"name": str(s.get("name", "")), "rules": str(s.get("rules", "")), "timeframe": str(s.get("timeframe") or "")}
                  for s in raw.get("strategies") or [] if isinstance(s, dict) and (s.get("name") or s.get("rules"))]
    return {"channel": str(raw.get("channel") or ""), "language": str(raw.get("language") or ""), "summary": str(raw.get("summary") or ""),
            "market_view": str(raw.get("market_view") or ""), "calls": calls, "news": news, "strategies": strategies,
            "disclaimer_said": bool(raw.get("disclaimer_said"))}
