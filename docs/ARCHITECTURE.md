# Trade OS architecture

Trade OS is a personal research and paper-trading system for NSE stocks. It runs on your own
Windows PC: a Python engine (`src/tradeos`), a local Parquet data store (`data/`, private, never
committed), a FastAPI server and a React dashboard (`ui/`), plus Claude Code commands that use your
existing Claude plan. **It never places a real order.**

The plan this document implements: [Trade OS: rule-based scoring and prediction loop](https://claude.ai/artifact/V7je63EvBWJBQZtVBkNBS7).

## The loop

```
             ┌──────────────────────────── your rulebook (config/rules.toml, versioned) ─────────────────────────┐
             ▼                                                                                                     │
  data in ──► screen + fundamentals ──► score + verdict ──► watchlist ──► daily snapshots ──► grading ──► reviews ─┘
  (EOD prices,  (indicators per stock)   (0-100, Buy /        (auto-add,      (every number,     (3m / 6m / 1y,   (/review, /patterns:
   news, video                            Watch / Not          track,          every day)          target/stop      what worked, what
   calls)                                 worth it)            archive)                            first)           changed, new rules)
                                              ▲
                     signals journal ─────────┘  Claude's forecasts, YouTube calls, pattern hits: logged and
                     (locked, graded)             graded beside the rule verdict, never mixed into the score
```

Two kinds of output are kept strictly apart:

| | Rule verdict | Signals journal |
|---|---|---|
| Who makes it | Arithmetic on your rulebook | Claude, Gemini-read YouTube calls, pattern detectors |
| Changes the score | Yes, it is the score | No |
| Editable later | Rules can change (new version) | Never: entries are locked when written |
| Graded | Yes, by score band | Yes, per source |

Keeping them apart is what lets the reviews say honestly whether your rules, Claude or a YouTube
channel was right.

## Layers and modules

| Layer | Module | Status | What it does |
|---|---|---|---|
| Data | `data/` (pipeline, providers, upstox_eod, store, universe, nse_masters) | Built | EOD prices: Upstox daily candles (NSE bhavcopy as fallback), Yahoo cross-check, validation statuses, point-in-time Nifty 500 |
| Data | `rules/fundamentals.py` | Built | Company numbers from Upstox and `data/manual/fundamentals.csv` (your export), merged field by field |
| Data | `data/upstox.py`, `rules/upstox_fundamentals.py` | Built | Upstox Fundamentals API client; dated raw snapshots, facts with LODR public dates, point-in-time rule rows |
| Data | `news/` | Built | GDELT + Business Standard RSS headlines per watched stock (headline, source, time, link only), sentiment, story threads, sector mood |
| Data | `youtube/` | Built | YouTube Data API lists new uploads of followed channels (skips live, private, shorts); Gemini API watches each public video from its link and returns calls, news and strategies as JSON; calls matched to NSE symbols (alias, ticker, then company name) are logged to the journal as source `youtube`, author = channel |
| Indicators | `screener/` | Built | RSI, MACD, averages, breakouts, 52-week position, returns; cached per data change |
| Indicators | `patterns/` | Built | 15 candle patterns plus 7 chart patterns (`patterns/chart.py`: head and shoulders and inverse, double top/bottom, ascending/descending triangle, bull flag; swings known only 5 bars later, fire on the neckline break, so no look-ahead) on daily bars with track records (edge vs any day, found on the first 70% of pre-holdout dates, checked on the rest); look-alike search over every past 20-bar window of every stock, or your own candles from a CSV |
| Indicators | `patterns/spec.py`, `patterns/library.py` | Built | Your own patterns written as numbers (JSON, from `/chart`): per-candle color, body/wick %, size vs the 20-bar average range, change, gap, volume, engulf/inside, plus trend and average context; vectorized match on every stock, track record with the same 70/30 split and holdout |
| Indicators | `screener/sectors.py`, `links/` | Built | Sector map; rolling correlations of market-neutral sector and stock moves (`links/correlation.py`); lead-lag after unusual moves (proven only if t >= 3 before the split and same sign after), lag profiles, leader board and first movers inside a sector (`links/leadlag.py`); backtest-gated ripple alerts with a live record (`links/ripple.py`, log in store/links/ripple_log.json); closest stock peers |
| Decision | `rules/rulebook.py` | Built | Load, check and version the rulebook |
| Decision | `rules/scoring.py` | Built | Score 0-100 and verdict per stock, every point shown |
| Decision | `risk/rules.py` | Built | Position and sector limits for backtests and the paper desk |
| Decision | `paper/desk.py` | Built | Paper desk: orders fill at the next open plus slippage through `risk/rules.py`; costs, stop/target/time exits, equity vs Nifty 50 ETF; ledger `store/paper/desk.json` |
| Tracking | `alerts/inbox.py` | Built | Your alerts (`data/manual/alerts.json`: price cross, move, volume, screen enter/exit) plus paper, watchlist, radar and journal events into one inbox (`store/alerts/inbox.json`); optional Telegram |
| Tracking | `rules/watchlist.py` | Built | Auto-add passes, manual add/drop, daily score rows, archive, parameter snapshots |
| Tracking | `journal/store.py`, `journal/grading.py` | Built | Locked signals (SHA-256 per entry, `tradeos journal --verify`); grading at 3m/6m/1y, target/stop first, Brier, scorecards per source and channel |
| Learning | `journal/changes.py` | Built | What changed before hits and misses (stored snapshots, plus price/volume numbers rebuilt from bars by `patterns/params.py` for any date); pattern cards; daily matches across every snapshotted stock (watchlist + Nifty 500) |
| Learning | `patterns/setups.py` | Built | Same setup now: a draft setup from what changed (biggest price/volume changes at half size), scanned on every stock today (all conditions, plus nearest by change), with its track record (first day of each run, edge vs any day at 10/20 sessions, 70/30 find/verify, holdout respected) |
| Learning | `journal/prove.py` | Built | Tests a pattern card on past prices (`tradeos patterns --prove ID`): matches vs an average day after 20 and 63 sessions, source stock left out, month-clustered t-stat, both halves must hold; result saved on the card |
| Learning | `journal/insights.py` | Built | `tradeos patterns`: Claude's calibration (stated confidence vs hit rate), live score bands, Claude vs rule verdict and who was right; Claude's latest signal on each Watchlist row |
| Learning | `backtest/`, `research.py` | Built | Swing backtester, walk-forward compare, checklist, held-back period |
| Learning | `backtest/rulebook_test.py` | Built | Replay the rulebook at past month-ends (point-in-time prices, members, dated fundamentals); score band and verdict vs 3m/6m/1y excess returns, per-rule pass/fail gap, rank correlation, top-N monthly portfolio after costs; draft-vs-saved compare. Reports in `reports/rulebook/`, logged to `reports/variants.csv` |
| Indicators | `market/breadth.py` | Built | Breadth (advancers, % above 50/200-day, new highs/lows, A/D line) and a sector heatmap |
| Learning | `explore/` | Built | What happened next after matching days (vs any day, by year, stop/target first; logged to `reports/variants.csv`), seasonality, compare up to 5 stocks |
| Learning | `practice/replay.py`, `backtest/montecarlo.py`, `explore/timemachine.py` | Built | Bar replay practice hands (never in the held-back period); Monte Carlo reshuffle/bootstrap of backtest trades; Time Machine: one trade replayed 10,000 times from the stock's own daily moves plus a history re-run |
| Interface | `cli.py`, `api.py`, `ui/` | Built, growing | `tradeos <command>`, local API on 127.0.0.1, dashboard tabs |
| Interface | `.claude/commands/` | Built, growing | `/backtest`, `/compare`, `/critique`, `/predict`, `/review`, `/patterns`, `/chart`, `/screen` |

## Data store

Everything lives under `data/` on your PC. Tables are Parquet; year-partitioned tables are folders.

| Table | Written by | Contents |
|---|---|---|
| `store/eod/`, `store/eod_validated/` | `tradeos eod` | Daily bars and their quality status |
| `store/screener.parquet` | screener | Latest indicators per stock (cache) |
| `store/rulebooks.parquet` | rulebook | Every rulebook version: number, hash, date, full text |
| `store/watchlist.parquet` | watchlist | One row per entry (`SYMBOL-date`): source, added date and price, rulebook, status |
| `store/watchlist_daily/` | watchlist | Per day and entry: close, score, verdict, flags, rulebook, breakdown |
| `store/snapshots/` | watchlist | Per day and watched stock: every screener and fundamental number (JSON) |
| `store/journal.parquet` | journal | Locked signals: source, stock, call, entry/stop/target, forecasts per horizon, reasons, rule verdict that day, hash |
| `store/grades.parquet` | grading | Outcome per signal and horizon: return, vs Nifty, in range, call right, Brier, target or stop first (recomputed daily) |
| `store/patterns.parquet` | pattern cards | Named sets of changes, where they came from, proven or not |
| `store/news.parquet` | news | Headline, source, time, link, sentiment, story thread, sector |
| `store/research_cache/` | patterns, links | Pattern track records, today's hits and sector links, rebuilt when stored prices change |
| `manual/chart_patterns/*.json` | you or `/chart` | Your chart patterns as numbers |
| `manual/fundamentals.csv` | you | Company numbers (template in `config/fundamentals.template.csv`) |
| `raw/upstox/SYMBOL/DATE/*.json` | `tradeos upstox-fund` | Every Upstox answer as fetched; `store/upstox_facts`, `store/fundamentals_upstox` are rebuilt from them |

Snapshots start accumulating from the first `tradeos daily` with this version, so the what-changed
analysis has history by the time the first forecasts come due.

## Rulebook format

`config/rules.toml` (created from `config/rules.example.toml` by `tradeos init`, editable on the
Watchlist tab). Sections: `[meta]`, `[verdict]`, then any number of `[[filter]]`, `[[score]]`,
`[[disqualifier]]`. Each rule has `id`, `label`, `field`, `op` (`>= <= > < == != between`) and
`value`; score rules add `points` and an optional `group`. `tradeos rules --fields` lists the fields.

A rule whose field has no value is "missing": it neither passes nor fails. Missing filter data
either lets a stock join flagged incomplete (`missing_data = "include"`, the default) or keeps it off
(`"exclude"`). Incomplete stocks can never be Buy candidates.

Versioning follows the rules only: thresholds, points, operators and verdict settings. Editing a
label or comment keeps the version; changing a number starts a new one.

## Using the journal

1. `tradeos daily` in the evening.
2. In Claude Code: `/predict SYMBOL` for stocks you care about. Claude reads `tradeos predict-context`, writes a Buy/Hold/Avoid call with 3m/6m/1y ranges, and `tradeos signal` locks it.
3. Every evening the grades update. When a signal hits its target or stop, or ends outside its range, it shows under "What changed" on the Journal tab.
4. `/review` writes post-mortems; `/patterns` saves pattern cards and proposes rulebook changes for you to approve.

Market-hours polling (news every 15 minutes and price/volume jump alerts) is planned with Windows Task Scheduler; the evening run covers news for now.

## Daily flow (`tradeos daily`, after 18:30 IST)

1. `eod`: fetch the day's Upstox candles (or bhavcopy), cross-check, validate.
2. Screener cache refresh.
3. Setup radar.
4. **Watchlist**: score every stock with the current rulebook, add new passes (best first, up to
   `max_active`), track active entries, archive persistent failures, write daily rows and snapshots.
5. Portfolio research.
6. **Journal**: re-grade every signal, list pattern-card matches, pull news for watched stocks
   (`--no-news` skips it).
7. **Patterns and links**: refresh pattern track records and today's hits; print ripple alerts.
8. **YouTube**: list new uploads, have Gemini read up to `youtube.max_videos_per_run` of them within the daily minutes budget, log the calls.

Market-hours jobs (news polling every 15 minutes, price/volume alerts) run from Windows Task
Scheduler on your PC; nothing runs in the cloud.

## Where AI is used, and how it is paid for

| Job | Tool | Cost | Guard |
|---|---|---|---|
| Forecasts and signals (`/predict`) | Claude Code on your PC | Your Claude plan | Written to the locked journal; graded; never changes the score |
| Post-mortems and pattern reviews (`/review`, `/patterns`) | Claude Code | Your Claude plan | Proposes rulebook changes as a diff; you approve; backtested first |
| Reading YouTube videos | Gemini API, free tier | Rs 0 (YouTube links free while in preview, up to 8 hours a day) | Public videos only, through Google's official API; no downloads |
| Headline sentiment | Finance word list (default) or FinBERT on your PC (optional) | Rs 0 | Stored per headline; averaged per stock and sector |

API keys live in `.env` on your PC (`GEMINI_API_KEY`, `YOUTUBE_API_KEY`) and are never committed.

## Terms we follow

- NSE: no automated collection beyond the published bhavcopy files; announcements are opened by you.
- YouTube: no scraping or downloading; only the YouTube Data API and Gemini's YouTube-link input.
- News: GDELT (free, cite it), Business Standard RSS (headline and link only). Economic Times and
  Moneycontrol stay off until their terms are checked. Google News and TradingView are not used.

## Build order

1. **Rules, score, verdict, watchlist** (built).
2. **Signals journal** (built): `/predict`, locked store, grading, Forecasts tab; what-changed reviews and
   pattern matches; news with sentiment and story threads.
3. **Rulebook backtest** (built): `tradeos rulebook-test [--rules FILE] [--compare FILE] [--demo]`, panel
   "How these rules did in the past" on the Watchlist tab, with "Test draft against saved rules" in the editor.
   Fundamental rules can only be tested as far back as dated fundamentals go: Upstox gives about 3 years of
   annual growth at the first fetch and builds from there; dated rows in `data/manual/fundamentals.csv` go further.
4. **Patterns and links** (built): `tradeos candles`, `tradeos lookalike`, `tradeos links`, Patterns tab.
   Chart images are not matched as pictures: `/chart` turns a screenshot into a pattern written as numbers
   (`tradeos chart-pattern`, "My chart patterns" section), or give candles as a CSV to `lookalike`. Sector links
   use market-neutral moves: with few sectors the market average itself carries a follower's move, so a
   strong real link can show a weak mirror image in other sectors.
5. **YouTube channel calls** (built): `tradeos yt-channel add @handle`, `yt-add URL`, `yt-run`, `yt-calls`, `yt-alias`,
   YouTube tab. Keys `YOUTUBE_API_KEY` and `GEMINI_API_KEY` in `.env`, both free. Calls are graded from the close on
   the day they were logged, not the video's date. Channel scorecards come from the journal grades by author.
