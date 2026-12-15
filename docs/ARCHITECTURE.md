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
| Data | `data/` (pipeline, providers, store, universe, nse_masters) | Built | Free EOD prices: NSE bhavcopy, Yahoo cross-check, validation statuses, point-in-time Nifty 500 |
| Data | `rules/fundamentals.py` | Built | Company numbers from `data/manual/fundamentals.csv` (your export); Upstox API later, same columns |
| Data | `news/` | Planned (part 2) | GDELT + Business Standard RSS headlines per stock: headline, source, time, link only |
| Data | `youtube/` | Planned (part 5) | YouTube Data API lists new videos; Gemini API reads each and returns calls in a fixed form |
| Indicators | `screener/` | Built | RSI, MACD, averages, breakouts, 52-week position, returns; cached per data change |
| Indicators | `patterns/` | Planned (part 4) | Candle and chart patterns, look-alike search over past Nifty 500 candles, hit rates |
| Indicators | `screener/sectors.py`, `links/` | Sectors built; links planned (part 4) | Sector map; rolling correlation, lead-lag, ripple alerts |
| Decision | `rules/rulebook.py` | Built | Load, check and version the rulebook |
| Decision | `rules/scoring.py` | Built | Score 0-100 and verdict per stock, every point shown |
| Decision | `risk/rules.py` | Built | Position and sector limits for backtests and the paper loop |
| Tracking | `rules/watchlist.py` | Built | Auto-add passes, manual add/drop, daily score rows, archive, parameter snapshots |
| Tracking | `journal/` | Planned (part 2) | Locked signals: Claude forecasts, YouTube calls, pattern hits; grading at each deadline |
| Learning | `review/` | Planned (part 2) | What changed before hits and misses; pattern cards; matches across the list |
| Learning | `backtest/`, `research.py` | Built | Swing backtester, walk-forward compare, checklist, held-back period |
| Learning | `backtest/rulebook.py` | Planned (part 3) | Replay the rulebook at past month-ends; score band vs 3m/6m/1y returns |
| Interface | `cli.py`, `api.py`, `ui/` | Built, growing | `tradeos <command>`, local API on 127.0.0.1, dashboard tabs |
| Interface | `.claude/commands/` | Built, growing | `/backtest`, `/compare`, `/critique`; later `/predict`, `/review`, `/patterns` |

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
| `store/journal/` | journal (planned) | Locked signals: source, stock, call, entry/stop/target, horizon, reasons, hash |
| `store/grades/` | journal (planned) | Outcome per signal and horizon: return, vs Nifty, target or stop first |
| `store/news/` | news (planned) | Headline, source, time, link, sentiment, story thread, sector |
| `store/patterns/` | patterns (planned) | Detected patterns per day and their historical hit rates |
| `manual/fundamentals.csv` | you | Company numbers (template in `config/fundamentals.template.csv`) |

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

## Daily flow (`tradeos daily`, after 18:30 IST)

1. `eod`: fetch the day's bhavcopy, cross-check, validate.
2. Screener cache refresh.
3. Setup radar.
4. **Watchlist**: score every stock with the current rulebook, add new passes (best first, up to
   `max_active`), track active entries, archive persistent failures, write daily rows and snapshots.
5. Portfolio research.
6. Planned: grade due signals (part 2), news pull and sentiment (part 2), pattern scan and ripple
   alerts (part 4), YouTube call extraction (part 5).

Market-hours jobs (news polling every 15 minutes, price/volume alerts) run from Windows Task
Scheduler on your PC; nothing runs in the cloud.

## Where AI is used, and how it is paid for

| Job | Tool | Cost | Guard |
|---|---|---|---|
| Forecasts and signals (`/predict`) | Claude Code on your PC | Your Claude plan | Written to the locked journal; graded; never changes the score |
| Post-mortems and pattern reviews (`/review`, `/patterns`) | Claude Code | Your Claude plan | Proposes rulebook changes as a diff; you approve; backtested first |
| Reading YouTube videos | Gemini API, free tier | Rs 0 (YouTube links free while in preview, up to 8 hours a day) | Public videos only, through Google's official API; no downloads |
| Headline sentiment | Small finance model on your PC | Rs 0 | Stored beside GDELT's own tone score |

API keys live in `.env` on your PC (`GEMINI_API_KEY`, `YOUTUBE_API_KEY`) and are never committed.

## Terms we follow

- NSE: no automated collection beyond the published bhavcopy files; announcements are opened by you.
- YouTube: no scraping or downloading; only the YouTube Data API and Gemini's YouTube-link input.
- News: GDELT (free, cite it), Business Standard RSS (headline and link only). Economic Times and
  Moneycontrol stay off until their terms are checked. Google News and TradingView are not used.

## Build order

1. **Rules, score, verdict, watchlist** (this change).
2. Signals journal: `/predict`, locked store, grading, Forecasts tab; what-changed reviews and
   pattern matches; news with sentiment and story threads.
3. Rulebook backtest: score-band replay, rule-by-rule report, top-5 paper portfolio, before/after
   test for rule changes.
4. Candle and chart patterns, look-alike search; stock and sector links with ripple alerts.
5. YouTube channel calls via Gemini, channel scorecards.
