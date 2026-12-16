"""The analyst template: one Gemini call per section, then a synthesis call for the verdict.

Each section says which document parts it reads (annual report sections by key, whole documents by
kind), which Trade OS tables it gets, how long its analysis must be, and any lists it fills on top
of the common ones (analysis, key points, verbatim quotes).
"""
from __future__ import annotations

PROMISE_STATUS = ("kept", "partly", "missed", "too_early", "unclear")
SEVERITY = ("high", "medium", "low")
FLAG_AREAS = ("related_party", "auditor", "contingent", "debt", "governance", "accounting", "pledge", "other")
TONES = ("confident", "cautious", "defensive", "evasive", "mixed")
MATCH = ("yes", "partly", "no")
VERDICTS = ("buy", "hold", "avoid")
CONFIDENCE = ("low", "medium", "high")

# extra: list key -> {field: allowed values or None for free text}
SECTIONS: list[dict] = [
    {"key": "business", "title": "Business, segments and competitive position", "min_words": 350,
     "annual": ("letter", "mdna", "segment"), "kinds": ("presentation", "transcript", "other"), "tables": ("peers",),
     "brief": "What the company sells, to whom, through which segments, and why it wins or loses. Revenue and profit mix by "
              "segment with the trend, capacity and utilisation, pricing power, market share claims, and how it compares "
              "with its industry on the peers table.",
     "extra": {"segments": {"name": None, "revenue_share": None, "profit_share": None, "trend": None, "note": None}}},
    {"key": "financials", "title": "Financial performance", "min_words": 400,
     "annual": ("mdna", "segment"), "kinds": ("transcript", "presentation"), "tables": ("annual", "quarterly", "valuation", "peers"),
     "brief": "Read the tables line by line: revenue growth, operating and net margin direction and the reasons management "
              "gives, quarterly momentum versus the annual trend, cash flow cover of profit, returns (ROE/ROCE) against the "
              "industry median. Name the numbers (e.g. 'operating margin fell from 18.2% in FY24 to 16.1% in FY26'). Check "
              "every claim management makes about results against the tables.",
     "extra": {"numbers_vs_words": {"claim": None, "numbers_say": None, "match": MATCH}}},
    {"key": "guidance", "title": "Guidance and management track record", "min_words": 350,
     "annual": ("letter", "mdna"), "kinds": ("transcript", "presentation"), "tables": ("annual", "quarterly"), "earlier": True,
     "brief": "List every forward-looking target (revenue or volume growth, margin, capex, capacity, order book, debt, launches) "
              "with its period. Then judge each promise from older documents and EARLIER against later documents and the "
              "tables: kept, partly, missed, too early, or unclear, with the evidence. Conclude how credible this management's "
              "guidance is and how it has changed between documents.",
     "extra": {"guidance": {"metric": None, "target": None, "period": None, "said_in": None},
               "promises": {"promise": None, "made_in": None, "due": None, "status": PROMISE_STATUS, "evidence": None}}},
    {"key": "governance", "title": "Governance, related parties and audit", "min_words": 300,
     "annual": ("rpt", "auditor", "contingent", "letter"), "kinds": ("rating",), "tables": ("shareholding",),
     "brief": "Related party transactions: with whom, how large (₹ crore and as a share of revenue or profit where the tables "
              "allow), and whether they grew. The auditor's opinion, key audit matters, any qualification, emphasis of matter "
              "or auditor change. Contingent liabilities against net worth or profit. Promoter holding and pledges from the "
              "shareholding table. Leave red_flags empty when there are none; never invent one.",
     "extra": {"red_flags": {"area": FLAG_AREAS, "severity": SEVERITY, "detail": None}}},
    {"key": "balance", "title": "Balance sheet, debt and cash flow", "min_words": 300,
     "annual": ("mdna", "contingent"), "kinds": ("rating", "transcript", "presentation"), "tables": ("annual", "valuation"),
     "brief": "Debt level and trend, interest cover and liquidity, working capital (receivable, inventory and payable days "
              "where given), capex plans and how they are funded, operating cash flow against profit from the table, and the "
              "rating agency's view and rating action with its reasons.",
     "extra": {}},
    {"key": "outlook", "title": "Industry, outlook, catalysts and risks", "min_words": 350,
     "annual": ("mdna", "letter"), "kinds": ("transcript", "presentation", "rating"), "tables": (),
     "brief": "Industry demand and the company's outlook on demand, margins, capex, order book and debt in management's words, "
              "then your judgement of how realistic it is. Dated catalysts in the next 3-12 months, the main risks with what "
              "would trigger them, and management's tone (mostly from the Q&A in call transcripts).",
     "extra": {"outlook": "object:demand,margins,capex,order_book,debt",
               "catalysts": {"event": None, "when": None}, "risks": {"risk": None, "trigger": None},
               "tone": "object:label,evidence"}},
]

ROLE = """You are a senior sell-side equity research analyst covering Indian listed companies, writing for professional
investors with a 3 to 12 month horizon. Be technical, specific and numbers-first: every paragraph names figures from the
TABLES or the documents, compares them year on year and with the industry, and explains causes. No generic statements
("the company is well positioned") unless backed by a figure or a quote. Use ONLY the material given here, never outside
knowledge of the company. Where the material is thin, say exactly what is missing instead of padding."""

CITES = """Material labels: D1..Dn are company documents (oldest first); each page starts with [p.N], its page number in that
PDF. TABLES and NUM are numbers Trade OS computed from Upstox data and stored prices. EARLIER is guidance recorded in this
stock's previous reports. Cite every point and quote as "D2 p.41", "TABLES", "NUM" or "EARLIER" (several: "D1 p.12; D3 p.4")."""

SECTION_PROMPT = """{role}

{cites}

Write the "{title}" section of a research report on {symbol} ({company}).
Scope: {brief}

Requirements:
- "analysis": at least {min_words} words of analyst prose in short paragraphs. You may use "### " sub-headings and "- " bullets.
  Use **bold** for the key numbers. Put the cite in square brackets after the sentence it supports, e.g. [D2 p.41].
- "key_points": 4 to 8 one-line conclusions, each with a cite.
- "quotes": 3 to 6 VERBATIM quotes copied exactly from the document pages (10 to 50 words each, no changes, no ellipses
  in the middle), each with its document and page. They are checked against the PDF text.
{extra_rules}
Answer in JSON only:
{shape}

{material}
"""

SYNTHESIS_PROMPT = """{role}

{cites}

Below are the sections of a research report on {symbol} ({company}), each written from the company's documents, plus
Trade OS's numbers. Write the front page: the investment view for the next 3 to 12 months.

Requirements:
- "executive_summary": 200 to 300 words: the business in one line, what the numbers show, the management track record,
  red flags, and why the verdict follows. Name the key figures.
- "verdict": buy, hold or avoid. "confidence": low, medium or high (low when the material is thin, old, or contradictory).
- "thesis": bull, base and bear cases, each with what must happen and the signposts to watch.
- "for" and "against": 3 to 6 points each with cites.
- "horizon": what you expect over 3, 6 and 12 months and why, in one or two sentences each.
- Weigh the technical picture and rule score in NUM (trend, RSI, distance from highs) only for timing, not quality.

Answer in JSON only:
{{
 "verdict": "buy|hold|avoid", "confidence": "low|medium|high", "one_line": "the view in one sentence",
 "executive_summary": "",
 "thesis": {{"bull": {{"case": "", "must_happen": "", "signposts": ""}}, "base": {{"case": "", "must_happen": "", "signposts": ""}},
            "bear": {{"case": "", "must_happen": "", "signposts": ""}}}},
 "for": [{{"point": "", "cite": ""}}], "against": [{{"point": "", "cite": ""}}],
 "horizon": {{"3m": "", "6m": "", "12m": ""}},
 "watch_next": ["what to check in the next results or call"],
 "missing": ["documents or data that would have changed the view"]
}}

=== NUM ===
{num}

=== TABLES ===
{tables}

=== SECTIONS ===
{sections}
"""


def shape(sec: dict) -> str:
    """The JSON shape a section answers in."""
    import json
    obj: dict = {"analysis": "", "key_points": [{"point": "", "cite": ""}], "quotes": [{"quote": "", "cite": "D1 p.1"}]}
    for k, spec in sec["extra"].items():
        if isinstance(spec, str) and spec.startswith("object:"):
            obj[k] = {f: "" for f in spec[7:].split(",")}
            if k == "tone":
                obj[k]["label"] = "|".join(TONES)
        else:
            obj[k] = [{f: ("|".join(v) if v else "") for f, v in spec.items()} | {"cite": ""}]
    return json.dumps(obj, ensure_ascii=False, indent=1)


def extra_rules(sec: dict) -> str:
    lines = []
    for k, spec in sec["extra"].items():
        if isinstance(spec, dict):
            lines.append(f'- "{k}": fill it from the material, each item with a cite; an empty list when there is nothing.')
        else:
            lines.append(f'- "{k}": fill every field; "not covered" where the material says nothing.')
    return "\n".join(lines)
