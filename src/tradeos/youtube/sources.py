"""HTTP calls to the YouTube Data API and the Gemini API. Every function takes `http` (requests or a
test double) so nothing here needs the network in tests."""
from __future__ import annotations

import json
import re
from typing import Any

import requests

YT = "https://www.googleapis.com/youtube/v3"
GEMINI = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
TIMEOUT = 30


class SourceError(RuntimeError):
    """A call failed in a way the user can act on (bad key, quota, private video)."""


_VID = re.compile(r"(?:v=|youtu\.be/|/shorts/|/live/|/embed/)([A-Za-z0-9_-]{11})")


def video_id(url_or_id: str) -> str:
    s = url_or_id.strip()
    if re.fullmatch(r"[A-Za-z0-9_-]{11}", s):
        return s
    m = _VID.search(s)
    if not m:
        raise SourceError(f"not a YouTube video link: {url_or_id}")
    return m.group(1)


def watch_url(vid: str) -> str:
    return f"https://www.youtube.com/watch?v={vid}"


def _get(http, path: str, params: dict, key: str) -> dict:
    try:
        r = http.get(f"{YT}/{path}", params={**params, "key": key}, timeout=TIMEOUT)
    except requests.RequestException as e:
        raise SourceError(f"YouTube Data API not reachable: {e}") from e
    if r.status_code != 200:
        try:
            msg = r.json()["error"]["message"]
        except (ValueError, KeyError, TypeError):
            msg = r.text[:200]
        raise SourceError(f"YouTube Data API {r.status_code}: {msg}")
    return r.json()


def resolve_channel(handle_or_id: str, key: str, http=requests) -> dict:
    """@handle, a channel URL or a UC... id -> channel id, title and uploads playlist (2 quota units)."""
    s = handle_or_id.strip()
    m = re.search(r"youtube\.com/(?:channel/(UC[\w-]{22})|@([\w.-]+))", s)
    if m:
        s = m.group(1) or "@" + m.group(2)
    params = {"part": "snippet,contentDetails"}
    if re.fullmatch(r"UC[\w-]{22}", s):
        params["id"] = s
    else:
        params["forHandle"] = s if s.startswith("@") else "@" + s
    items = _get(http, "channels", params, key).get("items") or []
    if not items:
        raise SourceError(f"no YouTube channel found for {handle_or_id}")
    it = items[0]
    return {"channel_id": it["id"], "title": it["snippet"]["title"],
            "handle": it["snippet"].get("customUrl", s),
            "uploads": it["contentDetails"]["relatedPlaylists"]["uploads"]}


def recent_uploads(uploads: str, key: str, max_results: int = 10, http=requests) -> list[dict]:
    data = _get(http, "playlistItems", {"part": "snippet,contentDetails", "playlistId": uploads,
                                        "maxResults": min(max_results, 50)}, key)
    out = []
    for it in data.get("items") or []:
        sn, cd = it.get("snippet", {}), it.get("contentDetails", {})
        vid = cd.get("videoId") or sn.get("resourceId", {}).get("videoId")
        if vid:
            out.append({"video_id": vid, "title": sn.get("title", ""),
                        "published": cd.get("videoPublishedAt") or sn.get("publishedAt", ""),
                        "channel_title": sn.get("channelTitle", "")})
    return out


def _minutes(iso: str) -> float | None:
    m = re.fullmatch(r"P(?:(\d+)D)?T?(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?", iso or "")
    if not m:
        return None
    d, h, mi, s = (int(x or 0) for x in m.groups())
    return d * 1440 + h * 60 + mi + s / 60


def video_details(ids: list[str], key: str, http=requests) -> dict[str, dict]:
    """Title, channel, publish time, length and whether it is public (1 quota unit per 50 videos)."""
    out = {}
    for i in range(0, len(ids), 50):
        data = _get(http, "videos", {"part": "snippet,contentDetails,status", "id": ",".join(ids[i:i + 50])}, key)
        for it in data.get("items") or []:
            sn = it.get("snippet", {})
            out[it["id"]] = {"title": sn.get("title", ""), "channel_id": sn.get("channelId", ""),
                             "channel_title": sn.get("channelTitle", ""), "published": sn.get("publishedAt", ""),
                             "minutes": _minutes(it.get("contentDetails", {}).get("duration", "")),
                             "public": it.get("status", {}).get("privacyStatus") == "public",
                             "live": sn.get("liveBroadcastContent", "none") != "none"}
    return out


def _text_of(resp: dict) -> str:
    try:
        parts = resp["candidates"][0]["content"]["parts"]
    except (KeyError, IndexError, TypeError):
        reason = (resp.get("promptFeedback") or {}).get("blockReason") or \
                 ((resp.get("candidates") or [{}])[0].get("finishReason"))
        raise SourceError(f"Gemini returned no text ({reason or 'empty answer'})")
    return "".join(p.get("text", "") for p in parts)


def parse_json(text: str) -> Any:
    t = text.strip()
    m = re.search(r"```(?:json)?\s*(.*?)```", t, re.S)
    if m:
        t = m.group(1).strip()
    if not t.startswith(("{", "[")):
        i = t.find("{")
        t = t[i:] if i >= 0 else t
    try:
        return json.loads(t)
    except ValueError as e:
        raise SourceError(f"Gemini's answer was not valid JSON: {e}") from e


# Gemini busy (5xx) or the connection dropped: usually gone in a minute, so wait and ask again.
RETRY_STATUS = (500, 502, 503, 504)
RETRY_WAITS = (20, 60)          # seconds before the 2nd and 3rd try


def gemini_watch(url: str, prompt: str, key: str, model: str, http=requests, on_retry=None) -> tuple[dict, dict]:
    """Ask Gemini to watch a public YouTube video and answer in JSON. Returns (parsed, usage).
    A busy model (5xx) or a dropped connection is retried after RETRY_WAITS; on_retry(n, wait, why) is told."""
    return gemini_json([{"text": prompt}, {"file_data": {"file_uri": url}}], key, model, http=http, on_retry=on_retry)


def gemini_text(prompt: str, key: str, model: str, http=requests, on_retry=None) -> tuple[dict, dict]:
    """A text-only question to Gemini, answered in JSON (no video). Same retries as gemini_watch."""
    return gemini_json([{"text": prompt}], key, model, http=http, on_retry=on_retry)


def gemini_json(parts: list[dict], key: str, model: str, http=requests, on_retry=None) -> tuple[dict, dict]:
    import time
    body = {"contents": [{"parts": parts}],
            "generationConfig": {"temperature": 0, "responseMimeType": "application/json"}}
    endpoint = GEMINI.format(model=model)
    waits = list(RETRY_WAITS)
    tries = 0
    while True:
        tries += 1
        try:
            r = http.post(endpoint, headers={"x-goog-api-key": key, "Content-Type": "application/json"},
                          json=body, timeout=600)
        except requests.Timeout as e:
            raise SourceError(f"Gemini API not reachable: no answer in 10 minutes ({e})") from e
        except requests.RequestException as e:
            if waits:
                why = "connection dropped"
            else:
                raise SourceError(f"Gemini API not reachable after {tries} tries: {e}") from e
        else:
            if r.status_code == 400 and "responseMimeType" in r.text and "responseMimeType" in body["generationConfig"]:
                body["generationConfig"].pop("responseMimeType")       # older/newer API shape: ask in words only
                continue
            if r.status_code in RETRY_STATUS and waits:
                why = f"Gemini busy ({r.status_code})"
            else:
                break
        wait = waits.pop(0)
        if on_retry:
            on_retry(tries, wait, why)
        time.sleep(wait)
    if r.status_code != 200:
        try:
            msg = r.json()["error"]["message"]
        except (ValueError, KeyError, TypeError):
            msg = r.text[:300]
        hint = " (free-tier limit reached; it resets daily)" if r.status_code == 429 else ""
        after = f" (after {tries} tries)" if r.status_code in RETRY_STATUS and tries > 1 else ""
        raise SourceError(f"Gemini API {r.status_code}: {msg}{hint}{after}")
    resp = r.json()
    return parse_json(_text_of(resp)), resp.get("usageMetadata") or {}
