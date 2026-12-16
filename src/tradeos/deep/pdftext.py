"""Text out of a company PDF, what kind of document it is, and which pages are worth reading.

An annual report is 250-400 pages, most of it financial statements and boilerplate that Trade OS
already has as numbers. Only a few sections say something numbers cannot: the management
discussion (MD&A), the chairman's or MD's letter, related party transactions, contingent
liabilities, the auditor's report and segment results. pick_pages() finds those by their headings
and keeps about 30-50 pages. Transcripts, presentations and rating reports are short and kept whole.
"""
from __future__ import annotations

import io
import re
from dataclasses import dataclass, field

KINDS = {
    "annual_report": "Annual report",
    "transcript": "Earnings call transcript",
    "presentation": "Investor presentation",
    "rating": "Credit rating report",
    "other": "Other document",
}

# Section key -> (label, headings that start it, most pages to keep from a start, keep pages that only mention it)
SECTIONS: dict[str, tuple[str, tuple[str, ...], int, bool]] = {
    "letter": ("Chairman's / MD's letter", (
        "chairman's message", "chairman's letter", "chairman's speech", "chairperson's message", "letter to shareholders",
        "letter to the shareholders", "message from the chairman", "message from the managing director", "md's message",
        "md & ceo's message", "managing director's message", "ceo's message", "dear shareholders", "dear stakeholders",
        "dear fellow shareholders", "dear members"), 5, False),
    "mdna": ("Management discussion and analysis (MD&A)", (
        "management discussion and analysis", "management discussion & analysis", "management's discussion and analysis",
        "management discussion and analysis report", "management discussion analysis"), 18, False),
    "auditor": ("Auditor's report", (
        "independent auditor's report", "independent auditors' report", "independent auditors report",
        "report on the audit of the standalone", "report on the audit of the consolidated"), 5, False),
    "rpt": ("Related party transactions", (
        "related party transactions", "related party disclosures", "form no. aoc-2", "form aoc-2",
        "transactions with related parties"), 3, True),
    "contingent": ("Contingent liabilities", ("contingent liabilities", "contingent liability"), 2, True),
    "segment": ("Segment results", (
        "segment information", "segment reporting", "operating segments", "segment-wise revenue", "segment wise revenue",
        "segment revenue"), 3, True),
}
# Words in an auditor's report that matter wherever they appear.
AUDIT_FLAGS = ("qualified opinion", "adverse opinion", "disclaimer of opinion", "emphasis of matter",
               "material uncertainty related to going concern", "resignation of auditor", "resigned as statutory auditor")
# Headings that end a section run (the next big part of the report has begun).
STOPS = ("board's report", "boards' report", "directors' report", "directors report", "report on corporate governance",
         "corporate governance report", "business responsibility and sustainability", "balance sheet as at",
         "statement of profit and loss", "notice of annual general meeting", "notice is hereby given",
         "cash flow statement", "statement of cash flows")
CAPS = {"letter": 8, "mdna": 24, "auditor": 10, "rpt": 8, "contingent": 4, "segment": 6}
MAX_PAGES = {"annual_report": 60, "transcript": 45, "presentation": 60, "rating": 15, "other": 40}
SCANNED_CHARS = 120          # average characters per page below this: images of text, not text


class PdfError(ValueError):
    pass


@dataclass
class Picked:
    pages: list[int]                                   # 1-based page numbers kept, in order
    sections: list[dict] = field(default_factory=list)  # {key, label, pages}
    flags: list[dict] = field(default_factory=list)     # {text, page} audit words found
    note: str = ""


def norm(s: str) -> str:
    s = s.replace("’", "'").replace("‘", "'").replace("`", "'").replace(" ", " ")
    return re.sub(r"\s+", " ", s).strip().lower()


def extract_pages(data: bytes) -> list[str]:
    """One string per page. Pages that fail to extract come back empty rather than stopping the file."""
    try:
        from pypdf import PdfReader
    except ImportError as e:      # pragma: no cover - pypdf is a core dependency
        raise PdfError("pypdf is not installed: run pip install -e .") from e
    try:
        reader = PdfReader(io.BytesIO(data))
        if reader.is_encrypted:
            try:
                reader.decrypt("")
            except Exception as e:  # noqa: BLE001 - pypdf raises several types
                raise PdfError("this PDF is password protected") from e
        out = []
        for p in reader.pages:
            try:
                out.append(p.extract_text() or "")
            except Exception:  # noqa: BLE001 - a broken page should not lose the rest
                out.append("")
        return out
    except PdfError:
        raise
    except Exception as e:  # noqa: BLE001
        raise PdfError(f"could not read this PDF: {e}") from e


def is_scanned(pages: list[str]) -> bool:
    if not pages:
        return True
    return sum(len(p.strip()) for p in pages) / len(pages) < SCANNED_CHARS


def guess_kind(pages: list[str], filename: str = "") -> str:
    head = norm(" ".join(pages[:4]))[:12000]
    name = norm(filename)
    n = len(pages)
    if any(w in name for w in ("transcript", "concall", "con-call", "earnings call")) or \
            ("moderator" in head and any(w in head for w in ("conference call", "earnings call", "ladies and gentlemen"))):
        return "transcript"
    if any(w in head for w in ("rating rationale", "rating action", "press release", "ratings reaffirmed", "rating reaffirmed")) and \
            any(w in head for w in ("crisil", "icra", "care ratings", "careedge", "india ratings", "brickwork", "acuite", "infomerics")):
        return "rating"
    if "rating" in name and any(w in name for w in ("crisil", "icra", "care", "ind-ra", "rationale")):
        return "rating"
    if any(w in name for w in ("presentation", "investor-deck", "investor deck", "ppt")) or \
            any(w in head for w in ("investor presentation", "earnings presentation", "investor deck", "results presentation")):
        return "presentation"
    if "annual report" in head or "annual-report" in name or "annual report" in name or n >= 120:
        return "annual_report"
    if n <= 60 and n and sum(len(p) for p in pages) / n < 900:
        return "presentation"
    return "other"


_Q = re.compile(r"\bq([1-4])\s*[-' ]?\s*fy\s*'?\s*(20)?(\d{2})\b")
_QW = re.compile(r"\b(first|second|third|fourth)\s+quarter\b.{0,40}?\bfy\s*'?\s*(20)?(\d{2})\b")
_FY = re.compile(r"\b(?:fy|financial year|f\.y\.)\s*'?\s*(20\d{2})\s*[-–/]\s*(\d{2,4})\b")
_FYS = re.compile(r"\bfy\s*'?\s*(20)?(\d{2})\b")
_YR = re.compile(r"\b(20\d{2})\s*[-–]\s*(\d{2})\b")
_WORDQ = {"first": 1, "second": 2, "third": 3, "fourth": 4}


def guess_period(pages: list[str], filename: str = "") -> str:
    """Best guess at 'Q2 FY27' or 'FY26' from the filename and first pages; '' if nothing looks right."""
    for text in (norm(filename).replace("_", " "), norm(" ".join(pages[:3]))[:8000]):
        m = _Q.search(text)
        if m:
            return f"Q{m.group(1)} FY{m.group(3)}"
        m = _QW.search(text)
        if m:
            return f"Q{_WORDQ[m.group(1)]} FY{m.group(3)}"
        m = _FY.search(text)
        if m:
            return f"FY{m.group(2)[-2:]}"
        m = _YR.search(text)
        if m and int(m.group(2)) == (int(m.group(1)) + 1) % 100:
            return f"FY{m.group(2)}"
        m = _FYS.search(text)
        if m:
            return f"FY{m.group(2)}"
    return ""


def period_key(period: str) -> tuple[int, int]:
    """Sort key: (fiscal year, quarter), a full year after its Q4; unknown periods first."""
    m = re.search(r"fy\s*'?(\d{2,4})", period or "", re.I)
    if not m:
        return (0, 0)
    fy = int(m.group(1)[-2:])
    q = re.search(r"q([1-4])", period, re.I)
    return (fy, int(q.group(1)) if q else 5)


def _heading_hit(page: str, words: tuple[str, ...], top: int = 400) -> bool:
    head = page[:top]
    return any(w in head for w in words)


def pick_pages(pages: list[str], kind: str) -> Picked:
    n = len(pages)
    if kind != "annual_report":
        cap = MAX_PAGES.get(kind, 40)
        keep = [i + 1 for i, p in enumerate(pages) if p.strip()][:cap]
        note = f"kept the first {cap} of {n} pages" if n > cap else ""
        return Picked(pages=keep, note=note)

    low = [norm(p) for p in pages]
    # A contents page lists many section headings near its top: never a section start.
    toc = {i for i, p in enumerate(low)
           if sum(_heading_hit(p, s[1], 1500) for s in SECTIONS.values()) >= 3 or
           (("contents" in p[:300] or "index" in p[:120]) and sum(any(w in p for w in s[1]) for s in SECTIONS.values()) >= 2)}
    stops = [i for i, p in enumerate(low) if i not in toc and _heading_hit(p, STOPS, 250)]

    sections = []
    starts_all = {k: [i for i, p in enumerate(low) if i not in toc and _heading_hit(p, s[1])] for k, s in SECTIONS.items()}
    other_starts = {i for v in starts_all.values() for i in v}
    for key, (label, words, run, mentions) in SECTIONS.items():
        got: list[int] = []
        for s in starts_all[key]:
            for j in range(s, min(n, s + run)):
                if j > s and (j in stops or (j in other_starts and j not in starts_all[key])):
                    break
                if j not in got:
                    got.append(j)
            if len(got) >= CAPS[key]:
                break
        if mentions and len(got) < CAPS[key]:
            for i, p in enumerate(low):
                if i not in toc and i not in got and any(w in p for w in words):
                    got.append(i)
                if len(got) >= CAPS[key]:
                    break
        got = sorted(got[:CAPS[key]])
        if got:
            sections.append({"key": key, "label": label, "pages": [g + 1 for g in got]})

    flags = []
    for i, p in enumerate(low):
        for w in AUDIT_FLAGS:
            if w in p and i not in toc:
                flags.append({"text": w, "page": i + 1})
    note = ""
    first: list[int] = []
    if not any(s["key"] == "mdna" for s in sections):
        first = [i for i in range(min(n, 25)) if low[i].strip()]
        note = "No MD&A heading found, so the first 25 pages were kept as well. Check the pages list."
    # Over the page budget: fill by what matters most, then put back in page order.
    order = ["mdna", "letter", "auditor", "rpt", "contingent", "segment"]
    by_key = {s["key"]: [p - 1 for p in s["pages"]] for s in sections}
    ranked = [i for k in order for i in by_key.get(k, [])] + [f["page"] - 1 for f in flags] + first
    chosen: list[int] = []
    for i in ranked:
        if i not in chosen and len(chosen) < MAX_PAGES["annual_report"]:
            chosen.append(i)
    if len(set(ranked)) > len(chosen):
        note = (note + " " if note else "") + f"Kept the {len(chosen)} most useful pages (budget)."
    for s in sections:
        s["pages"] = [p for p in s["pages"] if p - 1 in chosen]
    return Picked(pages=[i + 1 for i in sorted(chosen)], sections=[s for s in sections if s["pages"]],
                  flags=flags[:20], note=note)
