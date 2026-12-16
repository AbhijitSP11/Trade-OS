"""Pull headlines for watched stocks, store them, and build the news view.

Sources: Upstox company news (tagged by stock, needs UPSTOX_ACCESS_TOKEN, `[upstox] news`),
Business Standard RSS and GDELT (matched to stocks by name). Headline, source, time and link only."""
from __future__ import annotations

import hashlib
from datetime import datetime, timedelta, timezone

import pandas as pd

from ..config import Settings
from ..data.store import Store
from . import sources
from .analysis import FinbertScorer, label, lexicon_sentiment, match_symbols, short_name, thread_ids

TABLE = "news"
DEFAULTS = {"enable_gdelt": True, "enable_business_standard": True, "gdelt_timespan": "1d",
            "sentiment_model": "lexicon", "keep_days": 400}
COLUMNS = ["id", "symbol", "title", "url", "source", "provider", "published", "fetched", "sentiment",
           "sentiment_label", "thread_id", "sector"]


def news_settings(st: Settings) -> dict:
    return {**DEFAULTS, **st.section("news")}


def _names(st: Settings, symbols: list[str]) -> tuple[dict[str, str], dict[str, str]]:
    """Company names and sectors for these symbols, from the screener cache."""
    from ..screener.engine import cached_screen
    scr = cached_screen(st)
    if scr.empty:
        return {s: "" for s in symbols}, {}
    scr = scr[scr["symbol"].isin(symbols)]
    names = {s: "" for s in symbols}
    names.update({r.symbol: r.company or "" for r in scr.itertuples()})
    sectors = {r.symbol: r.sector for r in scr.itertuples() if r.sector}
    return names, sectors


def watched_symbols(st: Settings) -> list[str]:
    wl = Store(st.data_dir).read_table("watchlist")
    return [] if wl is None else sorted(set(wl.loc[wl["status"] == "active", "symbol"]))


def _scorer(cfg: dict):
    if cfg["sentiment_model"] == "finbert":
        try:
            return FinbertScorer()
        except Exception as e:  # noqa: BLE001 - fall back rather than stop the daily run
            print(f"news: FinBERT unavailable ({e}); using the word list")
    return lexicon_sentiment


def ingest(st: Settings, raw: list[dict], names: dict[str, str], sectors: dict[str, str], scorer=lexicon_sentiment) -> int:
    """Attach headlines to stocks, score, thread and store them. Returns new rows written."""
    store = Store(st.data_dir)
    old = store.read_table(TABLE)
    seen = set() if old is None else set(old["id"])
    now = datetime.now(timezone.utc).isoformat(timespec="minutes")
    rows = []
    for it in raw:
        tagged = [x for x in it.get("symbols") or [] if x in names]  # a source that names the stock (Upstox)
        for sym in tagged or match_symbols(f"{it['title']} {it.get('summary', '')}", names):
            rid = hashlib.sha1(f"{sym}|{it['url']}".encode()).hexdigest()[:16]
            if rid in seen:
                continue
            seen.add(rid)
            s = float(scorer(it["title"]))
            rows.append({"id": rid, "symbol": sym, "title": it["title"], "url": it["url"], "source": it.get("source", ""),
                         "provider": it.get("provider", ""), "published": it.get("published") or now, "fetched": now,
                         "sentiment": round(s, 3), "sentiment_label": label(s), "thread_id": rid,
                         "sector": sectors.get(sym)})
    if not rows:
        return 0
    df = pd.DataFrame(rows) if old is None else pd.concat([old, pd.DataFrame(rows)], ignore_index=True)
    df = df.sort_values("published").reset_index(drop=True)
    keep = news_settings(st)["keep_days"]
    cutoff = (datetime.now(timezone.utc) - timedelta(days=keep)).isoformat()
    df = df[df["published"] >= cutoff].reset_index(drop=True)
    df["thread_id"] = thread_ids(df.to_dict(orient="records"))
    store.write_table(TABLE, df[COLUMNS])
    return len(rows)


def fetch_news(st: Settings, symbols: list[str] | None = None) -> dict:
    """Pull headlines from every enabled source for these stocks (default: the active watchlist)."""
    cfg = news_settings(st)
    symbols = symbols or watched_symbols(st)
    if not symbols:
        return {"symbols": 0, "fetched": 0, "new": 0, "errors": ["watchlist is empty; nothing to search for"]}
    names, sectors = _names(st, symbols)
    raw, errors = [], []
    if cfg["enable_business_standard"]:
        items, err = sources.business_standard()
        raw += items; errors += err
    up = {"news": True, **st.section("upstox")}
    from ..data import upstox
    if up["news"] and upstox.token():
        items, err = upstox_news(st, symbols)
        raw += items; errors += err
    if cfg["enable_gdelt"]:
        query_names = sorted({short_name(n) for n in names.values() if n})
        items, err = sources.gdelt(query_names, timespan=cfg["gdelt_timespan"])
        raw += items; errors += err
    new = ingest(st, raw, names, sectors, _scorer(cfg))
    return {"symbols": len(symbols), "fetched": len(raw), "new": new, "errors": errors}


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


def news_view(st: Settings, symbol: str | None = None, days: int = 14) -> dict:
    """Recent headlines grouped into threads, a per-stock summary, and the sector picture."""
    df = Store(st.data_dir).read_table(TABLE)
    if df is None or df.empty:
        return {"items": [], "stocks": [], "sectors": [], "related": []}
    cutoff = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
    df = df[df["published"] >= cutoff]
    sector_of = None
    if symbol:
        mine = df[df["symbol"] == symbol.upper()]
        sector_of = None if mine.empty else mine["sector"].dropna().iloc[0] if mine["sector"].notna().any() else None
        if sector_of is None:
            _, secs = _names(st, [symbol.upper()])
            sector_of = secs.get(symbol.upper())
        related = df[(df["sector"] == sector_of) & (df["symbol"] != symbol.upper())] if sector_of else df.iloc[0:0]
        df = mine
    else:
        related = df.iloc[0:0]
    items = df.sort_values("published", ascending=False)
    threads = items.groupby("thread_id").size().to_dict()
    out_items = [{**r, "thread_size": int(threads.get(r["thread_id"], 1))} for r in items.head(200).to_dict(orient="records")]
    stocks = [{"symbol": s, "headlines": int(len(g)), "avg_sentiment": float(g["sentiment"].mean()),
               "positive": int((g["sentiment_label"] == "positive").sum()), "negative": int((g["sentiment_label"] == "negative").sum()),
               "latest": g["published"].max()} for s, g in df.groupby("symbol")]
    full = Store(st.data_dir).read_table(TABLE)
    full = full[full["published"] >= cutoff]
    sectors = [{"sector": s, "headlines": int(len(g)), "stocks": int(g["symbol"].nunique()),
                "avg_sentiment": float(g["sentiment"].mean())} for s, g in full.dropna(subset=["sector"]).groupby("sector")]
    rel = [{"symbol": s, "headlines": int(len(g)), "avg_sentiment": float(g["sentiment"].mean()),
            "latest_title": g.sort_values("published")["title"].iloc[-1]} for s, g in related.groupby("symbol")]
    return {"sector": sector_of, "items": out_items, "stocks": sorted(stocks, key=lambda x: -x["headlines"]),
            "sectors": sorted(sectors, key=lambda x: x["avg_sentiment"]), "related": rel}
