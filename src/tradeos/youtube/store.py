"""Channels, videos and extracted calls, and the run that ties them to the journal.

Tables (data/store):
  yt_channels   handle, channel_id, title, uploads playlist, added, active
  yt_videos     one row per video: where it came from, status (new, done, skipped, failed), counts
  yt_calls      one row per call Gemini found: what was said, the NSE symbol it matched, and the
                journal signal id once logged (or why it was not)
  youtube/<video_id>.json   Gemini's cleaned answer (summary, calls, news, strategies)
Aliases you set for names Gemini could not match: data/manual/youtube_aliases.csv (name,symbol).
"""
from __future__ import annotations

import json
import os
import threading
from datetime import datetime, timezone

import pandas as pd

from ..config import Settings
from ..data.store import Store
from . import sources
from .extract import PROMPT, clean
from ..files import guarded, locked, write_csv, write_text

DEFAULTS = {"enable": True, "gemini_model": "gemini-3.8-flash", "max_videos_per_run": 5,
            "max_minutes_per_video": 90, "max_minutes_per_day": 300, "lookback_videos": 10,
            "skip_shorts_under_minutes": 2}
CH, VID, CALLS = "yt_channels", "yt_videos", "yt_calls"
VIDEO_COLS = ["video_id", "url", "channel_id", "channel_title", "title", "published", "minutes", "found_at", "via",
              "status", "error", "error_detail", "processed_at", "model", "calls_found", "calls_logged",
              "news_found", "strategies_found", "summary"]

# What each status means, in the words the YouTube tab and the CLI use.
STATUS_TEXT = {
    "new": "Waiting: queued, read on the next run (button or tradeos yt-run / tradeos daily)",
    "done": "Read: Gemini watched it; the last column shows what it found",
    "failed": "Failed: Gemini could not read it (reason shown); fix the cause, then Retry",
    "skipped": "Skipped: not sent to Gemini (reason shown)",
}
# Live steps of one video during a run (job state only; never stored).
STAGES = ["waiting", "watching", "reading", "logging", "done", "failed", "skipped", "stopped", "removed", "requeued"]
# What a stop or remove does to a video, by request (RunControl.request).
STOPPED_TEXT = "stopped by you before Gemini finished; Retry puts it back in the queue"


class RunControl:
    """Lets the YouTube tab stop one video, remove one from the queue, or stop the whole run while
    process() is going. Safe to call from another thread; process() checks it between steps and
    every half second while Gemini is watching."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._asks: dict[str, str] = {}
        self._stop_all = False

    def request(self, video_id: str, what: str) -> None:
        """what = 'stop' (mark skipped, can be retried) or 'remove' (take it off the list)."""
        with self._lock:
            self._asks[video_id] = what

    def stop_run(self) -> None:
        with self._lock:
            self._stop_all = True

    def asked(self, video_id: str) -> str | None:
        with self._lock:
            return self._asks.get(video_id)

    @property
    def stopping(self) -> bool:
        with self._lock:
            return self._stop_all

    def state(self) -> dict:
        with self._lock:
            return {"asks": dict(self._asks), "stopping": self._stop_all}


# Errors about the key or the account: every other video would fail the same way, so the run stops.
_ACCOUNT_CODES = ("Gemini API 401", "Gemini API 402", "Gemini API 403", "Gemini API 429")
# Gemini busy or unreachable: not the video's fault, so the video stays queued rather than failed.
_TRANSIENT = ("Gemini API 500", "Gemini API 502", "Gemini API 503", "Gemini API 504", "Gemini API not reachable after")
# After this many videos in a row hit that, the run stops: the rest would only wait out the same retries.
TRANSIENT_STOP_AFTER = 2


def explain_error(err: str) -> str:
    """Turn a Gemini or YouTube error into a plain sentence saying what to do."""
    e = str(err)
    if "402" in e or "prepayment" in e.lower() or "credits are depleted" in e:
        return ("Gemini key has no credits: its Google project uses prepaid billing and the credit is used up. Create a key "
                "in a new AI Studio project without billing (free tier), put it in .env as GEMINI_API_KEY, restart, then Retry.")
    if any(f"Gemini API {c}" in e for c in (500, 502, 503, 504)) or "high demand" in e or "overloaded" in e:
        return "Gemini was busy (high demand), even after 3 tries. Nothing wrong on your side: it tries again on the next run."
    if "not reachable after" in e or "connection dropped" in e:
        return "The connection to Gemini kept dropping, even after 3 tries. It tries again on the next run."
    if "429" in e:
        return "Gemini free-tier limit reached for today; it resets daily. Retry tomorrow."
    if "401" in e or "403" in e or "API key not valid" in e or "PERMISSION_DENIED" in e:
        return "Gemini refused the key: check GEMINI_API_KEY in .env (no quotes or spaces), restart, then Retry."
    if "not reachable" in e:
        return "Could not reach Gemini (internet or firewall). Retry when online."
    if "not valid JSON" in e or "no text" in e:
        return "Gemini answered but not in the expected format. Retry; if it repeats, the video may be too long or unclear."
    if "404" in e and "models/" in e:
        return "This Gemini model name is not available to your key: change gemini_model under [youtube] in config/settings.toml."
    if "400" in e:
        return "Gemini could not open this video (private, age-restricted or region-locked videos cannot be read)."
    return e


def settings(st: Settings) -> dict:
    return {**DEFAULTS, **st.section("youtube")}


def keys() -> tuple[str | None, str | None]:
    return os.environ.get("YOUTUBE_API_KEY") or None, os.environ.get("GEMINI_API_KEY") or None


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _table(store: Store, name: str, cols: list[str]) -> pd.DataFrame:
    df = store.read_table(name)
    if df is None:
        return pd.DataFrame(columns=cols)
    for c in cols:
        if c not in df:
            df[c] = None
    return df


def channels(st: Settings) -> pd.DataFrame:
    return _table(Store(st.data_dir), CH, ["handle", "channel_id", "title", "uploads", "added", "active"])


def videos(st: Settings) -> pd.DataFrame:
    return _table(Store(st.data_dir), VID, VIDEO_COLS)


def calls(st: Settings) -> pd.DataFrame:
    return _table(Store(st.data_dir), CALLS, ["video_id", "n", "channel_title", "published", "company", "nse_symbol",
                                              "symbol", "matched_by", "action", "call", "entry", "target", "stop",
                                              "timeline", "horizon", "timestamp", "reason", "status", "signal_id", "message"])


def _norm_handle(h: str) -> str:
    import re
    h = h.strip()
    m = re.search(r"youtube\.com/(?:channel/(UC[\w-]{22})|@([\w.-]+))", h)
    if m:
        return m.group(1) or "@" + m.group(2)
    if re.fullmatch(r"UC[\w-]{22}", h):
        return h
    return h if h.startswith("@") else "@" + h


def add_channel(st: Settings, handle: str, http=None) -> dict:
    """Follow a channel by @handle, link or UC... id. Without a YouTube key it is saved as waiting and
    filled in on the first run that has a key."""
    h = _norm_handle(handle)
    if len(h) < 2:
        raise sources.SourceError("give a channel @handle, a channel link or its UC... id")
    yk, _ = keys()
    if yk:
        info = sources.resolve_channel(h, yk, http=http or sources.requests)
    else:
        info = {"channel_id": f"pending:{h.lower()}", "title": h, "handle": h, "uploads": None}
    row = {**info, "added": _now(), "active": True}
    with locked(st.data_dir, "youtube"):
        df = channels(st)
        same = (df["channel_id"] == info["channel_id"]) | (df["handle"].astype(str).str.lower() == h.lower()) | \
               (df["handle"].astype(str).str.lower() == str(info["handle"]).lower())
        Store(st.data_dir).write_table(CH, pd.concat([df[~same], pd.DataFrame([row])], ignore_index=True))
    return {**row, "pending": info["uploads"] is None}


def _find(df: pd.DataFrame, key: str) -> pd.Series:
    k = key.lower()
    return (df["channel_id"].astype(str).str.lower() == k) | (df["handle"].astype(str).str.lower() == k) | \
           (df["handle"].astype(str).str.lower() == _norm_handle(key).lower()) | (df["title"].astype(str).str.lower() == k)


@guarded('youtube')
def set_channel_active(st: Settings, key: str, active: bool) -> bool:
    """Pause (stop reading new videos) or resume a channel. Its past calls stay in the journal."""
    df = channels(st)
    hit = _find(df, key)
    if not hit.any():
        return False
    df.loc[hit, "active"] = active
    Store(st.data_dir).write_table(CH, df)
    return True


def drop_channel(st: Settings, key: str) -> bool:
    return set_channel_active(st, key, False)


@guarded('youtube')
def remove_channel(st: Settings, key: str) -> bool:
    """Forget a channel. Videos already read and calls already logged are kept (the journal is locked)."""
    df = channels(st)
    hit = _find(df, key)
    if not hit.any():
        return False
    Store(st.data_dir).write_table(CH, df[~hit].reset_index(drop=True))
    return True


def _resolve_pending(st: Settings, yk: str, http, errors: list[str]) -> None:
    df = channels(st)
    pend = df["uploads"].isna() | (df["uploads"].astype(str) == "") | df["channel_id"].astype(str).str.startswith("pending:")
    if not pend.any():
        return
    found = {}
    for handle in df.loc[pend, "handle"].astype(str):
        try:
            found[handle] = sources.resolve_channel(handle, yk, http=http)
        except sources.SourceError as e:
            errors.append(f"{handle}: {e}")
    with locked(st.data_dir, "youtube"):
        df = channels(st)
        for i in df.index[df["handle"].astype(str).isin(found)]:
            for k, v in found[str(df.loc[i, "handle"])].items():
                if k in ("channel_id", "title", "handle", "uploads"):
                    df.loc[i, k] = v
        Store(st.data_dir).write_table(CH, df.drop_duplicates("channel_id", keep="last").reset_index(drop=True))


def _save_videos(st: Settings, df: pd.DataFrame) -> None:
    Store(st.data_dir).write_table(VID, df[VIDEO_COLS].reset_index(drop=True))


@guarded('youtube')
def _add_rows(st: Settings, rows: list[dict]) -> None:
    """Queue videos, leaving out any that another run queued meanwhile."""
    df = videos(st)
    new = pd.DataFrame(rows)
    _save_videos(st, pd.concat([df, new[~new["video_id"].isin(df["video_id"])]], ignore_index=True))


@guarded('youtube')
def _update_video(st: Settings, vid: str, **fields) -> bool:
    """Write one video's fields to the stored table at once, so the tab sees them and edits made
    while a run is going (videos queued or removed) are kept. False if the video is no longer there."""
    df = videos(st)
    hit = df["video_id"] == vid
    if not hit.any():
        return False
    for k, v in fields.items():
        df.loc[hit, k] = v
    _save_videos(st, df)
    return True


@guarded('youtube')
def _drop_video(st: Settings, vid: str) -> None:
    df = videos(st)
    _save_videos(st, df[df["video_id"] != vid])


def _still_queued(st: Settings, vid: str) -> bool:
    df = videos(st)
    return bool(((df["video_id"] == vid) & (df["status"] == "new")).any())


def _watch(control: "RunControl | None", vid: str, call):
    """Run Gemini's call; with a control, in a helper thread so a stop is acted on within half a second.
    Returns (result, None) or (None, the stop asked for). A stopped call's answer is thrown away."""
    if control is None:
        return call(), None
    box: dict = {}

    def go():
        try:
            box["r"] = call()
        except BaseException as e:  # noqa: BLE001 - handed back to the run
            box["e"] = e

    t = threading.Thread(target=go, daemon=True)
    t.start()
    while t.is_alive():
        t.join(0.5)
        why = control.asked(vid) or ("run" if control.stopping else None)
        if why and t.is_alive():
            return None, why
    if "e" in box:
        raise box["e"]
    return box["r"], None


def add_video(st: Settings, url: str, channel: str | None = None, http=None) -> dict:
    """Queue one video by link (no YouTube key needed; details filled in if a key is set).
    `channel` names who made the call, for the scorecard; otherwise the key or Gemini fills it in."""
    vid = sources.video_id(url)
    df = videos(st)
    if (df["video_id"] == vid).any():
        return {**df[df["video_id"] == vid].iloc[0].to_dict(), "already": True}
    row = {c: None for c in VIDEO_COLS} | {"video_id": vid, "url": sources.watch_url(vid), "found_at": _now(),
                                            "via": "manual", "status": "new", "calls_found": 0, "calls_logged": 0}
    yk, _ = keys()
    if yk:
        d = sources.video_details([vid], yk, http=http or sources.requests).get(vid)
        if d:
            row.update({k: d[k] for k in ("title", "channel_id", "channel_title", "published", "minutes")})
            if not d["public"]:
                row.update(status="skipped", error="not public: Gemini can only read public videos")
    if channel and channel.strip():
        row["channel_title"] = channel.strip()
    _add_rows(st, [row])
    return {**row, "already": False}


def add_videos(st: Settings, text: str, channel: str | None = None, http=None) -> dict:
    """Queue every YouTube link found in `text` (one per line, or separated by spaces or commas)."""
    import re
    parts = [p for p in re.split(r"[\s,]+", text or "") if p]
    out = {"added": [], "already": [], "errors": []}
    for p in parts:
        try:
            v = add_video(st, p, channel, http)
        except sources.SourceError as e:
            out["errors"].append(str(e))
            continue
        (out["already"] if v["already"] else out["added"]).append(v["video_id"])
    if not parts:
        out["errors"].append("no links given")
    return out


@guarded('youtube')
def remove_video(st: Settings, video_id: str) -> bool:
    """Take a video off the queue. A video already read stays, because its calls are locked in the journal."""
    vid = sources.video_id(video_id)
    df = videos(st)
    hit = (df["video_id"] == vid) & (df["status"] != "done")
    if not hit.any():
        return False
    _save_videos(st, df[~hit])
    return True


@guarded('youtube')
def retry_video(st: Settings, video_id: str) -> bool:
    """Put a failed or skipped video back in the queue."""
    vid = sources.video_id(video_id)
    df = videos(st)
    hit = (df["video_id"] == vid) & df["status"].isin(["failed", "skipped"])
    if not hit.any():
        return False
    df.loc[hit, ["status", "error", "error_detail"]] = ["new", None, None]
    if "minutes" in df:
        df.loc[hit & (pd.to_numeric(df["minutes"], errors="coerce") > float(settings(st)["max_minutes_per_video"])), "minutes"] = None
    _save_videos(st, df)
    return True


@guarded('youtube')
def retry_failed(st: Settings) -> int:
    """Put every failed video back in the queue (after fixing a key, for example). Skipped ones stay skipped."""
    df = videos(st)
    hit = df["status"] == "failed"
    if hit.any():
        df.loc[hit, ["status", "error", "error_detail"]] = ["new", None, None]
        _save_videos(st, df)
    return int(hit.sum())


def discover(st: Settings, http=None) -> dict:
    """List recent uploads of every active channel and queue the ones not seen before."""
    cfg = settings(st)
    yk, _ = keys()
    if not yk:
        return {"new": 0, "errors": ["YOUTUBE_API_KEY not set: channel discovery skipped"]}
    http = http or sources.requests
    new, errors = [], []
    _resolve_pending(st, yk, http, errors)
    seen = set(videos(st)["video_id"])
    for ch in channels(st).to_dict(orient="records"):
        if not ch.get("active") or not ch.get("uploads") or str(ch["channel_id"]).startswith("pending:"):
            continue
        try:
            ups = sources.recent_uploads(ch["uploads"], yk, int(cfg["lookback_videos"]), http=http)
        except sources.SourceError as e:
            errors.append(f"{ch['title']}: {e}")
            continue
        for u in ups:
            if u["video_id"] in seen:
                continue
            seen.add(u["video_id"])
            new.append({c: None for c in VIDEO_COLS} | {
                "video_id": u["video_id"], "url": sources.watch_url(u["video_id"]), "channel_id": ch["channel_id"],
                "channel_title": ch["title"], "title": u["title"], "published": u["published"], "found_at": _now(),
                "via": "channel", "status": "new", "calls_found": 0, "calls_logged": 0})
    if new:
        try:
            det = sources.video_details([n["video_id"] for n in new], yk, http=http)
        except sources.SourceError as e:
            det, _ = {}, errors.append(f"video details: {e}")
        for n in new:
            d = det.get(n["video_id"])
            if d:
                n["minutes"] = d["minutes"]
                if not d["public"] or d["live"]:
                    n["status"], n["error"] = "skipped", "not public" if not d["public"] else "live or upcoming"
                elif d["minutes"] is not None and d["minutes"] < float(cfg["skip_shorts_under_minutes"]):
                    n["status"], n["error"] = "skipped", "short (no room for a real call)"
        _add_rows(st, new)
    return {"new": sum(n["status"] == "new" for n in new), "errors": errors}


def _aliases(st: Settings) -> dict[str, str]:
    p = Store(st.data_dir).manual / "youtube_aliases.csv"
    if not p.exists():
        return {}
    a = pd.read_csv(p)
    return {str(n).strip().upper(): str(s).strip().upper() for n, s in zip(a["name"], a["symbol"])}


@guarded('youtube')
def set_alias(st: Settings, name: str, symbol: str) -> None:
    p = Store(st.data_dir).manual / "youtube_aliases.csv"
    a = pd.read_csv(p) if p.exists() else pd.DataFrame(columns=["name", "symbol"])
    a = a[a["name"].astype(str).str.upper() != name.upper()]
    write_csv(p, pd.concat([a, pd.DataFrame([{"name": name, "symbol": symbol.upper()}])]))


def match_symbol(st: Settings, company: str, nse_symbol: str, idx: pd.DataFrame | None = None) -> tuple[str | None, str]:
    """NSE symbol for what was said: your alias first, then Gemini's ticker if it exists, then the name."""
    from ..lookup import build_index, search
    al = _aliases(st)
    for k in (company.upper(), nse_symbol.upper()):
        if k and k in al:
            return al[k], "your alias"
    idx = build_index(st) if idx is None else idx
    known = set(idx["symbol"]) if not idx.empty else set()
    if nse_symbol and nse_symbol in known:
        return nse_symbol, "ticker"
    if company and not idx.empty:
        hits = search(idx, company, limit=2)
        words = company.upper().replace("LTD", "").replace("LIMITED", "").split()
        if hits and words and hits[0]["company"].upper().startswith(words[0]) and \
                (len(hits) == 1 or not hits[1]["company"].upper().startswith(" ".join(words[:2]))):
            return hits[0]["symbol"], "company name"
    return None, ""


def _minutes_today(df: pd.DataFrame) -> float:
    today = datetime.now(timezone.utc).date().isoformat()
    done = df[df["processed_at"].fillna("").astype(str).str.startswith(today)]
    return float(pd.to_numeric(done["minutes"], errors="coerce").fillna(0).sum())


def process(st: Settings, limit: int | None = None, http=None, log=None, progress=None,
            control: RunControl | None = None) -> dict:
    """Have Gemini read queued videos (oldest first, within the free daily budget) and log the calls.

    progress(video_id, stage, detail) is called as each video moves through STAGES, for live status.
    control (RunControl) lets the caller stop one video, remove one, or stop the run while it goes.
    Each video's result is saved as soon as it is known, merged into the stored table."""
    step = progress or (lambda *a: None)
    from ..journal.store import SignalError, log_signal
    from ..lookup import build_index
    cfg = settings(st)
    _, gk = keys()
    if not gk:
        return {"processed": 0, "logged": 0, "errors": ["GEMINI_API_KEY not set: no videos read"]}
    http = http or sources.requests
    store = Store(st.data_dir)
    df = videos(st)
    queue = df[df["status"] == "new"].sort_values("published", na_position="last")
    n_max = int(limit or cfg["max_videos_per_run"])
    budget = float(cfg["max_minutes_per_day"]) - _minutes_today(df)
    idx = build_index(st)
    out = {"processed": 0, "logged": 0, "unmatched": 0, "errors": [], "stopped": None,
           "cancelled": None, "stopped_videos": 0, "removed_videos": 0, "failed": 0, "requeued": 0}
    transient_in_row = 0
    for vid in queue["video_id"].head(n_max):
        step(vid, "waiting", "")

    def honour(vid: str, why: str | None) -> bool:
        """Act on a stop or remove asked for this video (or the whole run). True if it was."""
        if why is None:
            return False
        if why == "remove":
            _drop_video(st, vid)
            out["removed_videos"] += 1
            step(vid, "removed", "taken off the queue")
        elif why == "stop":
            _update_video(st, vid, status="skipped", error=STOPPED_TEXT, error_detail=None, processed_at=_now())
            out["stopped_videos"] += 1
            step(vid, "stopped", "not read; Retry puts it back")
        else:  # the whole run: this video simply stays waiting
            step(vid, "requeued", "run stopped; still waiting for the next run")
        return True

    for _, v in queue.iterrows():
        vid = v["video_id"]
        if out["processed"] >= n_max:
            break
        if control is not None and control.stopping:
            break
        if not _still_queued(st, vid):           # removed or changed since the run started
            step(vid, "removed", "no longer in the queue")
            continue
        if control is not None and honour(vid, control.asked(vid)):
            continue
        mins = v.get("minutes")
        if mins is not None and pd.notna(mins):
            if mins > float(cfg["max_minutes_per_video"]):
                err = f"{mins:.0f} min is over max_minutes_per_video"
                _update_video(st, vid, status="skipped", error=err)
                step(vid, "skipped", err)
                continue
            if mins > budget:
                out["errors"].append("daily video budget used up; the rest waits for tomorrow")
                break
        if log:
            log(f"Gemini is watching {v['title'] or vid}")
        step(vid, "watching", f"{mins:.0f} min video" if mins is not None and pd.notna(mins) else "")
        try:
            def retrying(n, wait, why, vid=vid):
                step(vid, "watching", f"{why}: trying again in {wait}s (try {n + 1} of {len(sources.RETRY_WAITS) + 1})")
            got, why = _watch(control, vid, lambda: sources.gemini_watch(v["url"], PROMPT, gk, cfg["gemini_model"],
                                                                         http=http, on_retry=retrying))
        except sources.SourceError as e:
            plain = explain_error(str(e))
            if str(e).startswith(_TRANSIENT):
                _update_video(st, vid, error=plain, error_detail=str(e))     # stays "new": read on the next run
                out["requeued"] += 1
                step(vid, "requeued", "Gemini busy; kept in the queue for the next run")
                transient_in_row += 1
                if transient_in_row >= TRANSIENT_STOP_AFTER:
                    out["stopped"] = ("Gemini is too busy or unreachable right now, so the run stopped early. "
                                      "Nothing is wrong on your side: the videos stay queued. Run again in a while.")
                    break
                continue
            _update_video(st, vid, status="failed", error=plain, error_detail=str(e), processed_at=_now())
            out["failed"] += 1
            out["errors"].append(f"{v['title'] or vid}: {plain}")
            step(vid, "failed", plain)
            if str(e).startswith(_ACCOUNT_CODES):
                out["stopped"] = plain + " The other queued videos were not sent and stay waiting."
                break
            continue
        transient_in_row = 0
        # Last chance to stop: once calls are logged they are locked in the journal.
        if why is None and control is not None:
            why = control.asked(vid) or ("run" if control.stopping else None)
        if why is None and not _still_queued(st, vid):
            why = "removed elsewhere"
        if why == "removed elsewhere":
            step(vid, "removed", "taken off the queue while Gemini was watching; answer not used")
            continue
        if honour(vid, why):
            if why == "run":
                break
            continue
        raw, usage = got
        step(vid, "reading", "matching the stocks named to NSE symbols")
        if log:
            log("reading Gemini's answer and matching stocks")
        ex = clean(raw)
        have = v["channel_title"] if isinstance(v["channel_title"], str) and v["channel_title"] else None
        channel_title = have or ex["channel"] or None
        ydir = store.store / "youtube"
        ydir.mkdir(exist_ok=True)
        write_text((ydir / f"{vid}.json"), json.dumps({**ex, "video_id": vid, "url": v["url"],
                                                      "title": v["title"], "channel_title": channel_title,
                                                      "published": v["published"], "model": cfg["gemini_model"],
                                                      "usage": usage}, indent=1))
        budget -= float(mins or 0)
        rows, logged = [], 0
        for n, c in enumerate(ex["calls"]):
            sym, how = match_symbol(st, c["company"], c["nse_symbol"], idx)
            row = {"video_id": vid, "n": n, "channel_title": channel_title or "", "published": v["published"],
                   **{k: c[k] for k in ("company", "nse_symbol", "action", "call", "entry", "target", "stop",
                                        "timeline", "horizon", "timestamp", "reason")},
                   "symbol": sym, "matched_by": how, "status": "", "signal_id": None, "message": ""}
            if c["call"] is None:
                row.update(status="not a call", message=f"'{c['action']}' is a mention, not a call")
            elif sym is None:
                row.update(status="unmatched", message="no NSE symbol found; set one with tradeos yt-alias NAME SYMBOL")
                out["unmatched"] += 1
            else:
                try:
                    e = log_signal(st, {
                        "source": "youtube", "source_ref": f"{v['url']}&t={c['timestamp']}" if c["timestamp"] else v["url"],
                        "author": channel_title or "unknown channel", "symbol": sym, "call": c["call"],
                        "entry": c["entry"], "stop": c["stop"], "target": c["target"], "horizon": c["horizon"],
                        "reasons": [c["reason"]] if c["reason"] else [],
                        "note": f"Said in '{v['title']}' (published {str(v['published'])[:10]}), timeline: "
                                f"{c['timeline'] or 'none given'}; conviction {c['conviction'] or 'not said'}. "
                                f"Extracted by {cfg['gemini_model']}; graded from the close it was logged on."})
                    row.update(status="logged", signal_id=e["signal_id"])
                    logged += 1
                except SignalError as err:
                    row.update(status="not logged", message=str(err))
            rows.append(row)
        step(vid, "logging", f"{len(ex['calls'])} calls found")
        if rows:
            with locked(st.data_dir, "youtube"):
                all_calls = calls(st)
                store.write_table(CALLS, pd.concat([all_calls[all_calls["video_id"] != vid], pd.DataFrame(rows)],
                                                   ignore_index=True).reset_index(drop=True))
        _update_video(st, vid, status="done", error=None, error_detail=None, processed_at=_now(),
                      model=cfg["gemini_model"], calls_found=len(ex["calls"]), calls_logged=logged,
                      news_found=len(ex["news"]), strategies_found=len(ex["strategies"]),
                      summary=ex["summary"][:400], channel_title=channel_title)
        step(vid, "done", f"{len(ex['calls'])} calls, {logged} logged")
        out["processed"] += 1
        out["logged"] += logged
    if control is not None and control.stopping:
        out["cancelled"] = "You stopped the run. Videos not read yet stay waiting for the next run."
    return out


def extraction(st: Settings, video_id: str) -> dict | None:
    p = Store(st.data_dir).store / "youtube" / f"{sources.video_id(video_id)}.json"
    return json.loads(p.read_text()) if p.exists() else None


def overview(st: Settings) -> dict:
    """Everything the YouTube page shows: channels with their scorecards, videos, calls, strategies."""
    from ..journal.grading import grade_all, scorecard
    ch, vd, cl = channels(st), videos(st), calls(st)
    g = grade_all(st)
    yt = g[g["source"] == "youtube"] if not g.empty else g
    cards = scorecard(yt, "author") if not yt.empty else []
    yk, gk = keys()
    strategies, news = [], []
    for v in vd[vd["status"] == "done"].sort_values("published", ascending=False).head(60).to_dict(orient="records"):
        ex = extraction(st, v["video_id"]) or {}
        for s in ex.get("strategies", []):
            strategies.append({**s, "channel_title": v["channel_title"], "video_id": v["video_id"], "title": v["title"],
                               "published": v["published"]})
        for n in ex.get("news", []):
            news.append({**n, "channel_title": v["channel_title"], "video_id": v["video_id"], "published": v["published"]})
    per = []
    for c in json.loads(ch.to_json(orient="records")):
        mine = vd[vd["channel_id"] == c["channel_id"]]
        cc = cl[cl["channel_title"] == c["title"]]
        mine = mine if len(mine) else vd[vd["channel_title"] == c["title"]]
        per.append({**c, "pending": str(c["channel_id"]).startswith("pending:"), "videos": int(len(mine)), "read": int((mine["status"] == "done").sum()),
                    "calls": int(len(cc)), "logged": int((cc["status"] == "logged").sum()),
                    "unmatched": int((cc["status"] == "unmatched").sum())})
    clean_ = lambda df: json.loads(df.to_json(orient="records"))  # noqa: E731  (NaN -> null)
    return {"keys": {"youtube": bool(yk), "gemini": bool(gk)}, "settings": settings(st), "channels": per,
            "status_text": STATUS_TEXT,
            "videos": clean_(vd.sort_values("found_at", ascending=False).head(100)),
            "calls": clean_(cl.sort_values("published", ascending=False).head(300)),
            "scorecard": cards, "strategies": strategies[:60], "news": news[:60]}
