"""Fetch headlines from the free sources. Each fetcher returns plain dicts:
{title, url, source, published (UTC ISO), provider}. Network errors are reported, not raised,
so one source being down never stops the others."""
from __future__ import annotations

import logging
import time
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from urllib.parse import urlparse
from zoneinfo import ZoneInfo

import requests

log = logging.getLogger(__name__)
UA = {"User-Agent": "TradeOS/0.1 (personal research tool)"}
GDELT_URL = "https://api.gdeltproject.org/api/v2/doc/doc"
GDELT_PAUSE_S = 5.0          # GDELT asks automated clients to keep to about one request every 5 seconds
BS_FEEDS = {
    "markets": "https://www.business-standard.com/rss/markets/news-10601.rss",
    "stock-market": "https://www.business-standard.com/rss/markets/stock-market-news-10618.rss",
    "companies": "https://www.business-standard.com/rss/companies/news-10101.rss",
    "results": "https://www.business-standard.com/rss/companies/quarterly-results-10103.rss",
}


def _gdelt_time(s: str) -> str | None:
    try:
        return datetime.strptime(s, "%Y%m%dT%H%M%SZ").replace(tzinfo=timezone.utc).isoformat(timespec="minutes")
    except (TypeError, ValueError):
        return None


def parse_gdelt(payload: dict) -> list[dict]:
    out = []
    for a in payload.get("articles", []) or []:
        if not a.get("url") or not a.get("title"):
            continue
        out.append({"title": a["title"].strip(), "url": a["url"], "source": a.get("domain", ""),
                    "published": _gdelt_time(a.get("seendate", "")), "provider": "gdelt"})
    return out


def gdelt(names: list[str], timespan: str = "1d", batch: int = 8, session=None) -> tuple[list[dict], list[str]]:
    """Search Indian English-language news for these company names, a few names per request."""
    http = session or requests
    items, errors = [], []
    for i in range(0, len(names), batch):
        group = [n for n in names[i:i + batch] if n]
        if not group:
            continue
        q = "(" + " OR ".join(f'"{n}"' for n in group) + ") sourcecountry:india sourcelang:english"
        try:
            r = http.get(GDELT_URL, params={"query": q, "mode": "ArtList", "format": "json", "maxrecords": 250,
                                            "timespan": timespan, "sort": "DateDesc"}, headers=UA, timeout=30)
            r.raise_for_status()
            items += parse_gdelt(r.json() if r.text.strip() else {})
        except (requests.RequestException, ValueError) as e:
            errors.append(f"GDELT: {e}")
        if i + batch < len(names):
            time.sleep(GDELT_PAUSE_S)
    return items, errors


IST = ZoneInfo("Asia/Kolkata")
# Zerodha Pulse: one RSS feed that aggregates Indian business news sites (headline + link to the publisher).
PULSE_FEED = "https://pulse.zerodha.com/feed.php"
# NSE corporate filings RSS (listed on nseindia.com/rss-feed). Each item's title is the company name and the
# description ends with "|SUBJECT: ..."; links are often empty. Times are IST without a zone.
NSE_FEEDS = {
    "announcements": "https://nsearchives.nseindia.com/content/RSS/Online_announcements.xml",
    "results": "https://nsearchives.nseindia.com/content/RSS/Financial_Results.xml",
    "corporate_actions": "https://nsearchives.nseindia.com/content/RSS/Corporate_action.xml",
    "board_meetings": "https://nsearchives.nseindia.com/content/RSS/Board_Meetings.xml",
    "insider_trading": "https://nsearchives.nseindia.com/content/RSS/Insider_Trading.xml",
}
NSE_ANNOUNCEMENTS_PAGE = "https://www.nseindia.com/companies-listing/corporate-filings-announcements"
NSE_UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) TradeOS/0.1", "Accept": "application/rss+xml, application/xml, */*"}


def parse_time(s: str | None) -> str | None:
    """RFC 822 dates (most feeds) or NSE's '17-Dec-2026 09:46:00' (IST) -> UTC ISO minutes."""
    s = (s or "").strip()
    if not s:
        return None
    try:
        d = parsedate_to_datetime(s)
        if d.tzinfo is None:
            d = d.replace(tzinfo=IST)
        return d.astimezone(timezone.utc).isoformat(timespec="minutes")
    except (TypeError, ValueError, IndexError):
        pass
    for fmt in ("%d-%b-%Y %H:%M:%S", "%d-%b-%Y %H:%M", "%d-%b-%Y"):
        try:
            return datetime.strptime(s, fmt).replace(tzinfo=IST).astimezone(timezone.utc).isoformat(timespec="minutes")
        except ValueError:
            continue
    return None


def _domain(url: str) -> str:
    return urlparse(url).netloc.removeprefix("www.")


def parse_rss(xml_text: str, provider: str, source: str | None = None) -> list[dict]:
    """Generic RSS 2.0 items with a title and link. `source` defaults to the link's domain."""
    out = []
    root = ET.fromstring(xml_text)
    for it in root.iter("item"):
        title, link = (it.findtext("title") or "").strip(), (it.findtext("link") or "").strip()
        if not title or not link:
            continue
        link = link.split("#publisher=")[0]
        out.append({"title": title, "url": link, "source": source or _domain(link), "published": parse_time(it.findtext("pubDate")),
                    "provider": provider, "summary": (it.findtext("description") or "").strip()[:500]})
    return out


def parse_nse_rss(xml_text: str, feed: str) -> list[dict]:
    """NSE filings: headline becomes 'Company: subject'; the company name is kept for exact matching."""
    import hashlib
    out = []
    root = ET.fromstring(xml_text)
    for it in root.iter("item"):
        company = (it.findtext("title") or "").strip()
        desc = (it.findtext("description") or "").strip()
        if not company:
            continue
        subject = desc.split("|SUBJECT:")[-1].strip() if "|SUBJECT:" in desc else ""
        body = desc.split("|SUBJECT:")[0].strip()
        what = subject or body[:140] or feed.replace("_", " ")
        pub = parse_time(it.findtext("pubDate"))
        link = (it.findtext("link") or "").strip()
        if not link:  # NSE often leaves it empty: point at the filings page with a key that keeps items distinct
            key = hashlib.sha1(f"{company}|{desc}|{pub}".encode()).hexdigest()[:10]
            link = f"{NSE_ANNOUNCEMENTS_PAGE}#{key}"
        out.append({"title": f"{company}: {what}", "url": link, "source": "nseindia.com", "published": pub,
                    "provider": "nse", "summary": body[:500], "company": company, "category": feed})
    return out


def _fetch_feeds(feeds: dict[str, str], parse, label: str, session=None, headers=None) -> tuple[list[dict], list[str]]:
    http = session or requests
    items, errors = [], []
    for name, url in feeds.items():
        try:
            r = http.get(url, headers=headers or UA, timeout=30)
            r.raise_for_status()
            items += parse(r.text, name)
        except (requests.RequestException, ET.ParseError) as e:
            errors.append(f"{label} {name}: {e}")
    return items, errors


def zerodha_pulse(url: str = PULSE_FEED, session=None) -> tuple[list[dict], list[str]]:
    return _fetch_feeds({"pulse": url}, lambda t, _n: parse_rss(t, "pulse"), "Zerodha Pulse", session)


def nse_filings(feeds: list[str] | None = None, session=None) -> tuple[list[dict], list[str]]:
    chosen = {k: v for k, v in NSE_FEEDS.items() if feeds is None or k in feeds}
    return _fetch_feeds(chosen, parse_nse_rss, "NSE", session, NSE_UA)


def business_standard(session=None) -> tuple[list[dict], list[str]]:
    return _fetch_feeds(BS_FEEDS, lambda t, _n: parse_rss(t, "business_standard", "business-standard.com"),
                        "Business Standard", session)
