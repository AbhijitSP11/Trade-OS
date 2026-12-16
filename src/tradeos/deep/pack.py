"""A research pack: one Markdown file with the analyst brief, Trade OS's tables and numbers, guidance
from the last report, and the kept pages of every document. Attach it in Claude (on your own plan,
no API cost) for the deepest write-up. Scanned documents are listed, to be attached separately.
"""
from __future__ import annotations

from datetime import date

from ..config import Settings
from . import analyze, numbers, store
from .sections import SECTIONS

BRIEF = """# Research pack: {symbol} ({company})

Prepared by Trade OS on {today}. Attach this file in Claude and send the request below as it is.

## Request

You are a senior sell-side equity research analyst covering Indian listed companies. Write a full initiating-coverage
style research report on {symbol} for a professional investor with a 3 to 12 month horizon, using ONLY the material in
this file (no outside knowledge of the company; say plainly where the material is thin).

Structure:
1. Front page: verdict (buy, hold or avoid) with confidence, a one-line view, and a 250-word executive summary.
Then one section for each of the following, each at least the length shown, numbers-first and technical:
{sections}
{n1}. Bull, base and bear cases: what must happen in each, and the signposts to watch.
{n2}. Valuation and timing: the valuation table against the industry, and the technical picture in NUMBERS for timing.
{n3}. What to check at the next results or call, and which documents would change the view.

Rules:
- Every paragraph names figures from TABLES or the documents and compares them year on year and with the industry.
- Cite every point as [D2 p.41] (document label and the [p.N] page marker below), [TABLES], [NUMBERS] or [EARLIER].
- Quote management verbatim (with the page) where tone or a promise matters, at least 3 quotes per section.
- Put tables in the report where they help: guidance versus delivery, red flags with severity, segment mix.
- In the track record section, judge each promise from older documents and EARLIER against later documents and
  TABLES as kept, partly kept, missed, too early or unclear, and give the share kept.

## TABLES (computed by Trade OS from Upstox data; trust these over any number you would compute)

{tables}

## NUMBERS (price, rule score, indicators, recent headlines)

```json
{num}
```

## EARLIER (guidance recorded in Trade OS's previous report on this stock)

{earlier}

## DOCUMENTS
{doc_list}
"""


def build(st: Settings, symbol: str) -> tuple[str, str]:
    """(file name, Markdown text)."""
    symbol = store.check_symbol(symbol)
    pl = analyze.plan(st, symbol)
    if not pl["docs"] and not pl["skipped"]:
        raise store.DeepError("no documents yet: add at least one PDF first")
    ctx = analyze.context(st, symbol)
    tabs = numbers.tables(st, symbol)
    earlier = analyze.earlier_guidance(st, symbol)
    secs = "\n".join(f"{i}. {s['title']} (at least {s['min_words']} words): {s['brief']}" for i, s in enumerate(SECTIONS, 2))
    n = len(SECTIONS) + 2
    listing, bodies = [], []
    for d in pl["docs"]:
        title = analyze.doc_title(d)
        if d["inline"]:
            listing.append(f"- **{d['label']}**: {title}, {d['name']}: scanned PDF, attach the file itself alongside this pack")
            continue
        trimmed = " (trimmed to fit)" if d["trimmed"] else ""
        listing.append(f"- **{d['label']}**: {title}, {d['name']}: pages {_ranges(d['pages'])} of {d['of_pages']}{trimmed}")
        body = "\n\n".join(f"[p.{p}]\n{pl['texts'][d['id']][p - 1].strip()}" for p in d["pages"])
        bodies.append(f"\n### {d['label']} · {title} · {d['name']}\n\n{body}")
    for s in pl["skipped"]:
        listing.append(f"- {s['name']}: not included ({s['why']})")
    text = BRIEF.format(
        symbol=symbol, company=ctx.get("company") or "company name not stored", today=date.today().isoformat(), sections=secs,
        n1=n, n2=n + 1, n3=n + 2,
        tables="\n\n".join(numbers.as_text(t) for t in tabs.values()) or "(no Upstox data stored for this stock)",
        num=analyze._compact({k: v for k, v in ctx.items() if k != "upstox_statements"}),
        earlier="\n".join(f"- {g['metric']}: {g['target']} ({g['period']}), said in {g['said_in']}, noted {g['noted_on']}"
                          for g in earlier) or "(none)",
        doc_list="\n".join(listing)) + "\n".join(bodies) + "\n"
    return f"{symbol}-research-pack-{date.today().isoformat()}.md", text


def _ranges(pages: list[int]) -> str:
    out, start, prev = [], None, None
    for p in pages:
        if start is None:
            start = prev = p
        elif p == prev + 1:
            prev = p
        else:
            out.append(f"{start}-{prev}" if prev != start else str(start)); start = prev = p
    if start is not None:
        out.append(f"{start}-{prev}" if prev != start else str(start))
    return ", ".join(out)
