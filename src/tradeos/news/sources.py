"""Fetch headlines from the free sources. Each fetcher returns plain dicts:
{title, url, source, published (UTC ISO), provider}. Network errors are reported, not raised,
so one source being down never stops the others."""
from __future__ import annotations

import logging
import time
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime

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


def parse_rss(xml_text: str, provider: str) -> list[dict]:
    out = []
    root = ET.fromstring(xml_text)
    for it in root.iter("item"):
        title, link = (it.findtext("title") or "").strip(), (it.findtext("link") or "").strip()
        if not title or not link:
            continue
        pub = None
        if it.findtext("pubDate"):
            try:
                pub = parsedate_to_datetime(it.findtext("pubDate")).astimezone(timezone.utc).isoformat(timespec="minutes")
            except (TypeError, ValueError):
                pub = None
        out.append({"title": title, "url": link, "source": "business-standard.com", "published": pub,
                    "provider": provider, "summary": (it.findtext("description") or "").strip()[:500]})
    return out


def business_standard(session=None) -> tuple[list[dict], list[str]]:
    http = session or requests
    items, errors = [], []
    for name, url in BS_FEEDS.items():
        try:
            r = http.get(url, headers=UA, timeout=30)
            r.raise_for_status()
            items += parse_rss(r.text, "business_standard")
        except (requests.RequestException, ET.ParseError) as e:
            errors.append(f"Business Standard {name}: {e}")
    return items, errors
