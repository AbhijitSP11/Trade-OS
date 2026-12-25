"""Pull headlines, match them to stocks, store them, and build the news views.

Sources:
  Zerodha Pulse RSS     aggregated Indian business news; matched to stocks by name    (quick + full)
  NSE filings RSS       announcements, results, board meetings...; exact company name (quick + full)
  Business Standard RSS markets / companies / results feeds; matched by name          (quick + full)
  Upstox company news   already tagged by stock, needs UPSTOX_ACCESS_TOKEN             (full only)
  GDELT                 searched by the names of your tracked stocks                   (full only)
"quick" is what the 15-minute market-hours poll runs (news/poll.py); "full" is `tradeos daily` and
`tradeos news --fetch`. RSS headlines are matched against the Nifty 500 plus your watchlist and
portfolio, so every Nifty 500 stock page has news; GDELT and Upstox search only tracked stocks.
Headline, source, time, link and sentiment only: never the article."""
from __future__ import annotations

import hashlib
from datetime import datetime, timedelta, timezone

import pandas as pd

from ..config import Settings
from ..data.store import Store
from . import sources
from .analysis import FinbertScorer, NameMatcher, label, lexicon_sentiment, short_name, thread_ids
from ..files import guarded, write_csv, write_text

TABLE = "news"
DEFAULTS = {"enable_gdelt": True, "enable_business_standard": True, "enable_pulse": True, "enable_nse": True,
            "pulse_url": sources.PULSE_FEED, "nse_feeds": list(sources.NSE_FEEDS), "gdelt_timespan": "1d",
            "sentiment_model": "lexicon", "keep_days": 400, "fuzzy_match": 0.9,
            "alert_negative": True, "alert_volume_ratio": 3.0, "alert_volume_min": 3}
SNAPSHOTS = "journal_news.json"
COLUMNS = ["id", "symbol", "title", "url", "source", "provider", "published", "fetched", "sentiment",
           "sentiment_label", "thread_id", "sector"]


def news_settings(st: Settings) -> dict:
    return {**DEFAULTS, **st.section("news")}


def _screen_rows(st: Settings) -> pd.DataFrame:
    from ..screener.engine import cached_screen
    try:
        return cached_screen(st)
    except Exception:  # noqa: BLE001 - no stored data yet
        return pd.DataFrame()


def _names(st: Settings, symbols: list[str]) -> tuple[dict[str, str], dict[str, str]]:
    """Company names and sectors for these symbols, from the screener cache."""
    scr = _screen_rows(st)
    names = {s: "" for s in symbols}
    if scr.empty:
        return names, {}
    scr = scr[scr["symbol"].isin(symbols)]
    names.update({r.symbol: r.company or "" for r in scr.itertuples()})
    sectors = {r.symbol: r.sector for r in scr.itertuples() if r.sector}
    return names, sectors


def universe_names(st: Settings, extra: list[str] | None = None) -> tuple[dict[str, str], dict[str, str]]:
    """Names and sectors of every stock a headline may be matched to: the Nifty 500 plus tracked stocks."""
    from ..runs import CONSTITUENTS_FILE
    keep = set(extra or []) | set(tracked_symbols(st))
    names: dict[str, str] = {}
    sectors: dict[str, str] = {}
    store = Store(st.data_dir)
    cpath = store.manual / CONSTITUENTS_FILE
    if cpath.exists():
        from ..data.universe import parse_constituents
        cons = parse_constituents(cpath.read_text())
        names.update({r.symbol: r.company for r in cons.itertuples() if r.company})
        sectors.update({r.symbol: r.industry for r in cons.itertuples() if r.industry and r.industry != "UNKNOWN"})
    scr = _screen_rows(st)
    if not scr.empty:
        pick = scr["symbol"].isin(keep | set(names))
        if "in_nifty500" in scr:
            pick |= scr["in_nifty500"].fillna(False).astype(bool)
        for r in scr[pick].itertuples():
            if r.company:
                names[r.symbol] = r.company
            if getattr(r, "sector", None):
                sectors[r.symbol] = r.sector
    for sym in keep:
        names.setdefault(sym, "")
    return names, sectors


def _all_nse_names(st: Settings) -> dict[str, str]:
    """Every NSE equity's name (EQUITY_L from `tradeos nse-masters`), used only to block wrong matches."""
    eq = Store(st.data_dir).read_table("equity_list")
    if eq is None or "company" not in eq:
        return {}
    return dict(zip(eq["symbol"], eq["company"].fillna("")))


def aliases(st: Settings) -> dict[str, str]:
    """Your names for stocks: data/manual/news_aliases.csv (alias,symbol) plus the YouTube aliases."""
    out: dict[str, str] = {}
    man = Store(st.data_dir).manual
    for f in ("youtube_aliases.csv", "news_aliases.csv"):
        p = man / f
        if p.exists():
            try:
                df = pd.read_csv(p, dtype=str).fillna("")
            except (pd.errors.ParserError, pd.errors.EmptyDataError):
                continue
            cols = [c.lower().strip() for c in df.columns]
            df.columns = cols
            name_col = "alias" if "alias" in cols else "name" if "name" in cols else None
            if name_col and "symbol" in cols:
                out.update({r[name_col]: r["symbol"].upper() for _, r in df.iterrows() if r[name_col] and r["symbol"]})
    return out


@guarded('news')
def add_alias(st: Settings, alias: str, symbol: str) -> None:
    p = Store(st.data_dir).manual / "news_aliases.csv"
    df = pd.read_csv(p, dtype=str) if p.exists() else pd.DataFrame(columns=["alias", "symbol"])
    df = df[df["alias"].str.lower() != alias.lower()]
    df = pd.concat([df, pd.DataFrame([{"alias": alias, "symbol": symbol.upper()}])], ignore_index=True)
    write_csv(p, df)


def watched_symbols(st: Settings) -> list[str]:
    wl = Store(st.data_dir).read_table("watchlist")
    return [] if wl is None else sorted(set(wl.loc[wl["status"] == "active", "symbol"]))


def portfolio_symbols(st: Settings) -> list[str]:
    try:
        from ..portfolio.tracking import _holdings
        return sorted(_holdings(st))
    except Exception:  # noqa: BLE001 - no statement imported
        return []


def tracked_symbols(st: Settings) -> list[str]:
    """Watchlist (active) plus the latest portfolio statement."""
    return sorted(set(watched_symbols(st)) | set(portfolio_symbols(st)))


def _scorer(cfg: dict):
    if cfg["sentiment_model"] == "finbert":
        try:
            return FinbertScorer()
        except Exception as e:  # noqa: BLE001 - fall back rather than stop the daily run
            print(f"news: FinBERT unavailable ({e}); using the word list")
    return lexicon_sentiment


def _iso(t: str | None) -> str | None:
    """Any ISO time -> UTC 'YYYY-MM-DDTHH:MM+00:00' so stored times sort and compare as text."""
    if not t:
        return None
    try:
        ts = pd.Timestamp(t)
        ts = ts.tz_localize("UTC") if ts.tzinfo is None else ts.tz_convert("UTC")
        return ts.isoformat(timespec="minutes")
    except (ValueError, TypeError):
        return None


def ingest(st: Settings, raw: list[dict], names: dict[str, str], sectors: dict[str, str], scorer=lexicon_sentiment,
           matcher: NameMatcher | None = None) -> int:
    """Attach headlines to stocks, score, thread and store them. Returns new rows written."""
    return len(ingest_rows(st, raw, names, sectors, scorer, matcher))


def ingest_rows(st: Settings, raw: list[dict], names: dict[str, str], sectors: dict[str, str], scorer=lexicon_sentiment,
                matcher: NameMatcher | None = None) -> list[dict]:
    store = Store(st.data_dir)
    old = store.read_table(TABLE)
    seen = set() if old is None else set(old["id"])
    now = datetime.now(timezone.utc).isoformat(timespec="minutes")
    matcher = matcher or NameMatcher(names, aliases(st), float(news_settings(st)["fuzzy_match"]), others=_all_nse_names(st))
    rows = []
    for it in raw:
        tagged = [x for x in it.get("symbols") or [] if x in names]  # a source that names the stock (Upstox)
        if not tagged and it.get("company"):                        # NSE filings carry the exact company name
            sym = matcher.company(it["company"])
            tagged = [sym] if sym else []
        for sym in tagged or matcher.match(f"{it['title']} {it.get('summary', '')}"):
            rid = hashlib.sha1(f"{sym}|{it['url']}".encode()).hexdigest()[:16]
            if rid in seen:
                continue
            seen.add(rid)
            s = float(scorer(it["title"]))
            rows.append({"id": rid, "symbol": sym, "title": it["title"], "url": it["url"], "source": it.get("source", ""),
                         "provider": it.get("provider", ""), "published": _iso(it.get("published")) or now, "fetched": now,
                         "sentiment": round(s, 3), "sentiment_label": label(s), "thread_id": rid,
                         "sector": sectors.get(sym)})
    if not rows:
        return []
    df = pd.DataFrame(rows) if old is None else pd.concat([old, pd.DataFrame(rows)], ignore_index=True)
    df = df.sort_values("published").reset_index(drop=True)
    keep = news_settings(st)["keep_days"]
    cutoff = (datetime.now(timezone.utc) - timedelta(days=keep)).isoformat()
    df = df[df["published"] >= cutoff].reset_index(drop=True)
    df["thread_id"] = thread_ids(df.to_dict(orient="records"))
    store.write_table(TABLE, df[COLUMNS])
    return rows


def fetch_news(st: Settings, symbols: list[str] | None = None, mode: str = "full", fetchers: dict | None = None) -> dict:
    """Pull headlines from every enabled source.

    mode "quick": RSS feeds only (Zerodha Pulse, NSE filings, Business Standard): the market-hours poll.
    mode "full": also Upstox company news and GDELT for `symbols` (default: watchlist + portfolio).
    `fetchers` replaces source functions by name (tests)."""
    cfg = news_settings(st)
    f = {"pulse": lambda: sources.zerodha_pulse(cfg["pulse_url"]), "nse": lambda: sources.nse_filings(cfg["nse_feeds"]),
         "business_standard": sources.business_standard, **(fetchers or {})}
    symbols = [s.upper() for s in symbols] if symbols else tracked_symbols(st)
    names, sectors = universe_names(st, symbols)
    if not names:
        return {"symbols": 0, "fetched": 0, "new": 0, "new_rows": [], "errors":
                ["no stocks to match: import the Nifty 500 list or add stocks to the watchlist"]}
    raw, errors = [], []
    for key, on in (("pulse", cfg["enable_pulse"]), ("nse", cfg["enable_nse"]), ("business_standard", cfg["enable_business_standard"])):
        if on:
            items, err = f[key]()
            raw += items; errors += err
    if mode == "full" and symbols:
        up = {"news": True, **st.section("upstox")}
        from ..data import upstox
        if up["news"] and upstox.token():
            items, err = f["upstox"](st, symbols) if "upstox" in f else upstox_news(st, symbols)
            raw += items; errors += err
        if cfg["enable_gdelt"]:
            query_names = sorted({short_name(names[s]) for s in symbols if names.get(s)})
            items, err = f["gdelt"](query_names) if "gdelt" in f else sources.gdelt(query_names, timespan=cfg["gdelt_timespan"])
            raw += items; errors += err
    rows = ingest_rows(st, raw, names, sectors, _scorer(cfg))
    return {"symbols": len(symbols), "universe": len(names), "fetched": len(raw), "new": len(rows), "new_rows": rows,
            "errors": errors, "mode": mode}


def upstox_news(st: Settings, symbols: list[str], client=None) -> tuple[list[dict], list[str]]:
    """Upstox company news (last 7 days), already tagged with the stock it is about."""
    from urllib.parse import urlparse

    from ..data import upstox
    from ..rules.upstox_fundamentals import isin_map
    imap = isin_map(st)
    by_isin = {imap[s]: s for s in symbols if s in imap}
    if not by_isin:
        return [], []
    try:
        if client is None:
            from ..data.ratelimit import MinInterval
            client = upstox.UpstoxClient(upstox.token() or "", limiter=MinInterval(1.0))
        arts, errors = upstox.news(client, sorted(by_isin))
    except upstox.UpstoxError as e:
        return [], [f"Upstox news: {e}"]
    out = []
    for a in arts:
        sym = by_isin.get(a["isin"])
        if not sym:
            continue
        pub = None
        try:
            pub = datetime.fromtimestamp(int(a["published_time"]) / 1000, tz=timezone.utc).isoformat(timespec="minutes")
        except (KeyError, TypeError, ValueError):
            pass
        out.append({"title": str(a["heading"]).strip(), "url": a["article_link"], "provider": "upstox",
                    "source": urlparse(a["article_link"]).netloc.removeprefix("www."), "published": pub,
                    "summary": str(a.get("summary") or "")[:500], "symbols": [sym]})
    return out, errors


def _load(st: Settings) -> pd.DataFrame | None:
    df = Store(st.data_dir).read_table(TABLE)
    return None if df is None or df.empty else df


def news_view(st: Settings, symbol: str | None = None, days: int = 14, scope: str = "all", sector: str | None = None,
              sentiment: str | None = None, limit: int = 200) -> dict:
    """Recent headlines grouped into threads, a per-stock summary, and the sector picture.

    scope "tracked" keeps only watchlist and portfolio stocks; sector and sentiment filter further.
    With `symbol`, `related` lists other stocks of the same sector in the news."""
    df = _load(st)
    tracked = set(tracked_symbols(st))
    empty = {"items": [], "stocks": [], "sectors": [], "related": [], "sector": None, "total": 0,
             "filters": {"sectors": [], "symbols": []}, "tracked": sorted(tracked)}
    if df is None:
        return empty
    cutoff = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
    df = df[df["published"] >= cutoff]
    full = df
    sector_of = None
    if symbol:
        sym = symbol.upper()
        mine = df[df["symbol"] == sym]
        if mine["sector"].notna().any():
            sector_of = mine["sector"].dropna().iloc[0]
        if sector_of is None:
            _, secs = _names(st, [sym])
            sector_of = secs.get(sym)
        related = df[(df["sector"] == sector_of) & (df["symbol"] != sym)] if sector_of else df.iloc[0:0]
        df = mine
    else:
        related = df.iloc[0:0]
        if scope == "tracked":
            df = df[df["symbol"].isin(tracked)]
    filters = {"sectors": sorted(df["sector"].dropna().unique().tolist()), "symbols": sorted(df["symbol"].unique().tolist())}
    if sector:
        df = df[df["sector"] == sector]
    if sentiment in ("positive", "negative", "neutral"):
        df = df[df["sentiment_label"] == sentiment]
    items = df.sort_values("published", ascending=False)
    threads = items.groupby("thread_id").size().to_dict()
    out_items = [{**r, "thread_size": int(threads.get(r["thread_id"], 1)), "tracked": r["symbol"] in tracked}
                 for r in items.head(limit).replace({float("nan"): None}).to_dict(orient="records")]
    stocks = [{"symbol": s, "headlines": int(len(g)), "avg_sentiment": float(g["sentiment"].mean()),
               "positive": int((g["sentiment_label"] == "positive").sum()), "negative": int((g["sentiment_label"] == "negative").sum()),
               "latest": g["published"].max(), "tracked": s in tracked,
               "sector": g["sector"].dropna().iloc[0] if g["sector"].notna().any() else None} for s, g in df.groupby("symbol")]
    sectors = [{"sector": s, "headlines": int(len(g)), "stocks": int(g["symbol"].nunique()),
                "avg_sentiment": float(g["sentiment"].mean())} for s, g in full.dropna(subset=["sector"]).groupby("sector")]
    rel = [{"symbol": s, "headlines": int(len(g)), "avg_sentiment": float(g["sentiment"].mean()),
            "latest_title": g.sort_values("published")["title"].iloc[-1]} for s, g in related.groupby("symbol")]
    return {"sector": sector_of, "items": out_items, "total": int(len(items)),
            "stocks": sorted(stocks, key=lambda x: (-x["headlines"], x["symbol"])),
            "sectors": sorted(sectors, key=lambda x: x["avg_sentiment"]), "related": rel, "filters": filters,
            "tracked": sorted(tracked)}


# ---- news at the time of a journal call ---------------------------------------------------------------

def news_at(st: Settings, symbol: str, at: str, days: int = 14, limit: int = 20) -> list[dict]:
    """Headlines about `symbol` published in the `days` before `at` (an ISO time or date), newest first."""
    df = _load(st)
    if df is None:
        return []
    end = pd.Timestamp(at)
    if end.tzinfo is None:
        end = end.tz_localize("Asia/Kolkata") + pd.Timedelta(hours=23, minutes=59) if len(at) <= 10 else end.tz_localize("UTC")
    end = end.tz_convert("UTC")
    start = end - pd.Timedelta(days=days)
    df = df[df["symbol"] == symbol.upper()]
    pub = pd.to_datetime(df["published"], utc=True, errors="coerce", format="ISO8601")
    df = df[(pub > start) & (pub <= end)].sort_values("published", ascending=False)
    cols = ["title", "url", "source", "provider", "published", "sentiment", "sentiment_label"]
    return df[cols].head(limit).to_dict(orient="records")


def _snap_path(st: Settings):
    return Store(st.data_dir).store / SNAPSHOTS


@guarded('news')
def snapshot_signal(st: Settings, signal: dict) -> list[dict]:
    """Freeze the headlines that were out when a journal call was locked (kept apart from the locked entry)."""
    import json
    items = news_at(st, signal["symbol"], signal.get("created_at") or signal["date"])
    p = _snap_path(st)
    data = json.loads(p.read_text()) if p.exists() else {}
    data[signal["signal_id"]] = {"taken": datetime.now(timezone.utc).isoformat(timespec="seconds"), "items": items}
    write_text(p, json.dumps(data, indent=1, default=str))
    return items


def signal_news(st: Settings, signal: dict) -> dict:
    """News for reviewing a call: the snapshot taken when it was logged, else rebuilt from stored headlines,
    plus what came out after the call (so you can see what changed)."""
    import json
    p = _snap_path(st)
    snap = (json.loads(p.read_text()) if p.exists() else {}).get(signal["signal_id"])
    at = signal.get("created_at") or signal["date"]
    before = snap["items"] if snap else news_at(st, signal["symbol"], at)
    after = []
    df = _load(st)
    if df is not None:
        d = df[(df["symbol"] == signal["symbol"])]
        pub = pd.to_datetime(d["published"], utc=True, errors="coerce", format="ISO8601")
        t0 = pd.Timestamp(at)
        t0 = t0.tz_localize("UTC") if t0.tzinfo is None else t0.tz_convert("UTC")
        after = d[pub > t0].sort_values("published")[["title", "url", "source", "published", "sentiment_label"]].head(30).to_dict(orient="records")
    return {"signal_id": signal["signal_id"], "symbol": signal["symbol"], "at": at, "frozen": bool(snap),
            "before": before, "after": after}


# ---- alerts ------------------------------------------------------------------------------------------

def news_alerts(st: Settings, now: datetime | None = None) -> list[dict]:
    """Inbox items for tracked stocks: each negative headline (last 2 days), and unusual headline volume
    (today's count at least alert_volume_min and alert_volume_ratio x the stock's 30-day daily average)."""
    cfg = news_settings(st)
    df = _load(st)
    tracked = set(tracked_symbols(st))
    if df is None or not tracked:
        return []
    now = now or datetime.now(timezone.utc)
    df = df[df["symbol"].isin(tracked)].copy()
    df["ts"] = pd.to_datetime(df["published"], utc=True, errors="coerce", format="ISO8601")
    df["day"] = df["ts"].dt.tz_convert("Asia/Kolkata").dt.date.astype(str)
    out: list[dict] = []
    if cfg["alert_negative"]:
        recent = df[(df["ts"] >= pd.Timestamp(now) - pd.Timedelta(days=2)) & (df["sentiment_label"] == "negative")]
        for r in recent.sort_values("ts").itertuples():
            out.append({"id": f"news:negative:{r.id}", "date": r.day, "kind": "news_negative", "symbol": r.symbol,
                        "title": f"{r.symbol}: negative news - {r.title}", "detail": f"{r.source} · {r.url}", "source": "news"})
    today = pd.Timestamp(now).tz_convert("Asia/Kolkata").date()
    window = df[df["ts"] >= pd.Timestamp(now) - pd.Timedelta(days=31)]
    for sym, g in window.groupby("symbol"):
        n_today = int((g["day"] == str(today)).sum())
        if n_today < int(cfg["alert_volume_min"]):
            continue
        prior = g[g["day"] != str(today)]
        avg = len(prior) / 30.0
        if n_today >= float(cfg["alert_volume_ratio"]) * max(avg, 1 / 30):
            out.append({"id": f"news:volume:{sym}:{today}", "date": str(today), "kind": "news_volume", "symbol": sym,
                        "title": f"{sym}: {n_today} headlines today (usual about {avg:.1f} a day)",
                        "detail": "; ".join(g[g['day'] == str(today)].sort_values('ts')['title'].tail(3)), "source": "news"})
    return out
