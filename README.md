# Trade OS

Personal research, backtesting and (later) paper-trading system for NSE cash equities.

**Phase 1 places no real orders.** There is no order-placement code in this repository. The Dhan
client calls only read-only data endpoints. The risk rules are plain deterministic Python
(`src/tradeos/risk/rules.py`) and the watchlist score is plain arithmetic on your rulebook. AI-made
signals (Claude forecasts, YouTube calls) are being added as a separate, locked and graded journal:
they never change the score, the verdict or the risk rules. See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

## What is in this first chunk

| Area | Status |
|---|---|
| Config (`config/settings.example.toml`) | All rules in one file: 5 positions, +20% target, 7% stop, 40-trading-day exit, 30% sector cap, Rs 10 cr liquidity floor, Dhan delivery costs |
| Dhan daily OHLCV | `tradeos dhan-master` + `tradeos dhan-fetch`, incremental, throttled to 4 req/s and 90k/day (official limit 5/s, 100k/day) |
| NSE delivery % | `tradeos nse-delivery` downloads `sec_bhavdata_full` files, 1 request every 1.5 s |
| NSE corporate actions | `tradeos import-corp-actions` parses NSE's CSV (dividends, splits, bonuses) |
| Point-in-time Nifty 500 | Built from today's list plus a hand-kept change log (`data/manual/nifty500_changes.csv`) |
| Nifty 50 TRI benchmark | `tradeos import-tri` imports the niftyindices CSV |
| Backtester | `tradeos backtest`: next-day-open entries, gap-through-stop fills, stop-first on ambiguous bars, time exit, sizing, sector cap, costs, slippage, dividends as cash |
| Dashboard | `tradeos serve` opens a local web UI: KPIs vs Nifty 50 TRI, equity and drawdown charts, exit breakdown, trades table, run backtests, data-setup checklist |
| EOD pipeline | `tradeos eod`: Upstox daily candles (primary, `PRIMARY_EOD_PROVIDER=UPSTOX`, needs `UPSTOX_ACCESS_TOKEN`) -> Yahoo cross-check (secondary) -> validate (VERIFIED / UNVERIFIED / INVALID) -> store. One request per stock (Nifty 500 ever, portfolio, watchlist, NIFTYBEES; `[upstox] eod_scope = "all"` for every NSE equity); a stock's first fetch brings its full history (`HISTORICAL_DATA_RANGE`, Upstox has daily data from 2000). Upstox prices are split/bonus adjusted and Upstox re-adjusts the past after each one, so when a re-fetched overlap no longer matches, that stock's whole history is fetched again. No delivery % in Upstox candles. `PRIMARY_EOD_PROVIDER=NSE` (or no token) uses the NSE bhavcopy instead. Raw answers kept. Dhan and Moneycontrol off. |
| Stock lookup | Search by symbol, company name or former symbol; price and volume chart, daily rows with quality status. `tradeos nse-masters` loads company names and symbol changes. |
| Portfolio | Upload your holdings statement (.xlsx/.csv, Groww format) in the dashboard or with `tradeos portfolio-import`; matched to NSE by ISIN; daily research per holding (returns, trend vs 50/200-day averages, 52-week and 5-year view, liquidity, flags); snapshots track changes between statements. `tradeos daily` = `eod` + portfolio research report. Private: stays under data/ and reports/, never committed. |
| Screener | `tradeos screen` and a Screener tab: RSI(14), MACD(12/26/9), 20/50/200-day averages, golden/death crosses, 20/55-day breakouts, volume vs 20-day average, 52-week position, 1W-1Y returns for every NSE stock. Presets: breakout, near 52-week high, golden cross, MACD cross, pullback in uptrend, oversold, volume surge, momentum, death cross. Filter by Nifty 500 / all / your portfolio, sector and liquidity. Also EMA/SMA 5-200, Supertrend(10,3), ADX/DI, Stochastic, CCI, Williams %R, MFI, OBV, Bollinger (%B, width, squeeze), ATR, Donchian, 6M/YTD/3Y/5Y returns, all-time high, gaps, NR4/NR7/inside bars, streaks, and relative strength vs the Nifty 50 with a 0-99 RS rating; weekly fields (weekly RSI, 10/30-week averages, stage 2, weekly MACD, 52-week breakout), today's candle patterns, delivery % vs its 20-day average, and company numbers (ROE, P/E, debt, growth, holdings from Upstox or your CSV). The tab has a filter builder (field vs a number or another field, `>=` `<=` `>` `<`, crosses above/below), a column picker, CSV download, "Save as my screen" and "Alert me on new stocks". Refreshed by `tradeos daily`. |
| Sector map | `tradeos sectors [--period 1d|1w|1m|3m]` and a Sectors tab: ranks the Nifty 500 industry groups by their median stock's return against the Nifty 50 over 1 day, 1 week, 1 month and 3 months, with breadth (stocks up, above the 50-day) and a drill-down per sector (equal-weight sector index vs Nifty, member stocks). Benchmark: your imported Nifty 50 TRI if it is current, else the NIFTYBEES ETF close from the bhavcopy. |
| Setup radar | `tradeos radar` and a Radar tab: each evening, Nifty 500 stocks (₹10 cr+/day) where a setup is forming (breakout watch, tight base near high, pullback to the 50-day, oversold turn in uptrend), each with a trigger, a stop (the setup's low, capped at `exits.stop_pct`) and a target (`exits.target_pct`). Every evening's list is saved under data/store/radar and followed up on later bars (waiting, triggered, target hit, stopped, expired). Run by `tradeos daily`, report in reports/radar/. Levels to watch, not orders. |
| Research checks | Every backtest gets a checklist (next-bar fills, costs and slippage, gross vs net, point-in-time universe, benchmark, sample size, t-stat, variants tried, held-back period) and fuller risk numbers (Sortino, t-stat, volatility, longest drawdown, Calmar, Kelly fraction as information). Every run is logged to reports/variants.csv (`tradeos variants`). |
| Strategy comparison | `tradeos compare [--demo] [--holdout]` or Run > Compare all strategies: your swing breakout, time-series momentum, cross-sectional momentum and low volatility, four settings each, same exits/costs/sizing, then walk-forward (best setting on 2 years, tested on the next unseen 6 months, rolling). `research.holdout_start` (default 2025-07-01) is held back from every run unless opened with `--holdout`, which is logged. |
| Claude commands | `.claude/commands/`: `/backtest`, `/compare`, `/critique` point Claude Code at this engine and its reports. They never open the held-back period or change rules on their own. |
| Data quality page | Status counts, last 30 days, reasons, rows to review, data sources, last run log |
| Rulebook and watchlist | Your rules in `config/rules.toml` (filters, weighted scoring rules, disqualifiers; default rules until you set yours), versioned on every change. `tradeos rules`, `tradeos score SYMBOL`, `tradeos watchlist`, `tradeos watch-add/watch-drop`, and a Watchlist tab: each evening stocks that pass the filters join (best scores first), get a 0-100 score and a verdict (Buy candidate / Watch / Not worth it), are tracked against the Nifty 50, and are archived after 10 sessions failing a filter. Every point is shown. Fundamental rules read Upstox fundamentals (below) and `data/manual/fundamentals.csv` (template in `config/fundamentals.template.csv`). Daily parameter snapshots are kept for later reviews. Run by `tradeos daily`. |
| Rulebook backtest | `tradeos rulebook-test [--start --to] [--rules FILE] [--compare FILE] [--top 5] [--demo]` or Watchlist > How these rules did in the past: scores every stock at each past month-end using only what was known then (prices to that day, that day's Nifty 500 members, fundamentals rows already dated), then measures the next 3, 6 and 12 months against the benchmark. Shows results by score band and verdict, each rule's pass-minus-fail gap with a t value, score-vs-return rank correlation, and a monthly top-5 portfolio after costs. `--compare` (or the editor's "Test draft" button) runs a proposed rulebook side by side. Stops before the held-back period, outcomes included. |
| Patterns and links | `tradeos candles [--stats]`, `tradeos lookalike SYMBOL [--date] [--csv FILE]`, `tradeos setup SYMBOL START END` or `--card ID`, `tradeos links [--peers SYMBOL]` and a Patterns tab. 15 candle patterns (hammer, engulfing, stars, soldiers/crows, doji, inside bar, NR7, gaps, 20-day breakout/breakdown) and 7 chart patterns (head and shoulders and inverse, double top/bottom, ascending/descending triangle, bull flag, marked on the day the neckline breaks) on the latest bars, each with its past track record: move after it minus the move after any day, found on the first 70% of the dates before the held-back period and checked on the rest. Same setup now: what changed in a stock between two dates (or a saved pattern card) becomes a setup, scanned on every stored stock today, with the setup's own track record; buttons on the stock page and on Journal hits and misses. The stock page draws chart patterns and shows each pattern's record in that stock and across all stocks. Snapshots of every number are saved each evening for the whole Nifty 500. Look-alike search: past charts of any stock with the same shape as this one (or your own candles from a CSV) and what followed, against the base rate. Sector links (Sectors tab, `tradeos links [--sector NAME]`): market-neutral correlation heatmap over 60/120/250 sessions with change vs the window before, one pair's rolling correlation and lag profile, who leads whom, how tightly each sector's stocks move, stock heatmap and first movers inside a sector, and the stocks that move most like a given one. Ripple alerts are backtested first: a pattern alerts only if it was proven in both halves, has 20+ events, played out 55%+ of the time, averages 0.3%+ and is not an echo of a stronger leader (rules under [links]); alerts go to the Inbox, are graded after 5 sessions, and a pattern whose live record fails is paused. Run by `tradeos daily`. `--demo` on each uses synthetic data. |
| Your chart patterns | Attach a chart screenshot in Claude Code and run `/chart`: Claude turns the pattern into numbers (candle color, body and wick shares of the range, size against recent candles, gaps, volume, trend before) as JSON in `data/manual/chart_patterns/`. `tradeos chart-pattern add FILE|-`, `list`, `match NAME [--demo]`, `drop NAME`, and "My chart patterns" on the Patterns tab (paste JSON there too). The match lists every past appearance in stored daily candles, what followed after 5/10/20 sessions against any day, whether that held up (found on the first 70% of pre-holdout dates, checked on the rest), and stocks showing it in the last 5 sessions. No image matching: proportions only. |
| YouTube channel calls | `tradeos yt-channel add|pause|resume|remove|list @handle` (a channel added before `YOUTUBE_API_KEY` is set waits and is filled in on the first run with the key), `tradeos yt-add URL [URL...] [--file links.txt] [--channel NAME]`, `tradeos yt-video remove|retry ID` (`retry failed` requeues every failed one), `tradeos yt-run`, `tradeos yt-calls`, `tradeos yt-alias NAME SYMBOL`, and a YouTube tab. New uploads are listed with the YouTube Data API; Gemini watches each public video from its link (never downloaded) and pulls out stock calls (entry, target, stop, timeline, reason, timestamp), news and strategies. Calls it can match to an NSE symbol are locked into the journal as source `youtube` with the channel as author, graded at 3/6/12 months, and summed into a scorecard per channel. Needs `YOUTUBE_API_KEY` and `GEMINI_API_KEY` in `.env` (both free; see `.env.example`). Run by `tradeos daily`. The Videos view shows each video's status (Waiting, Read, Failed or Skipped with the reason in plain words) and, during a run, the live step (Gemini watching, reading the answer, locking calls) with elapsed time. A key or credit error (for example Gemini 402, no prepaid credit) stops the run so the other videos stay queued. |
| Deep research | `tradeos deep-add SYMBOL file.pdf [...] [--kind] [--period]`, `tradeos deep-run SYMBOL`, `tradeos deep-pack SYMBOL`, `tradeos deep [SYMBOL] [--full]`, `tradeos deep-drop SYMBOL ID`, and a Deep research page (also a button on Stock lookup). You download the annual report, the last 2-3 earnings call transcripts, the investor presentation and a credit rating report yourself (automated downloads from NSE are banned). Trade OS extracts the text locally (pypdf) and keeps the useful pages of an annual report (MD&A, chairman's or MD's letter, related party transactions, contingent liabilities, auditor's report, segment results, any page with qualified opinion / emphasis of matter). **Numbers are computed in Python** (deep/numbers.py): annual and quarterly results with margins and YoY growth, cash flow cover, shareholding, valuation, and the stock against its industry median and peers, from stored Upstox data. **One Gemini call per section** of an analyst template (deep/sections.py: business and segments, financials, guidance and track record, governance, balance sheet and debt, outlook and risks), each fed only the pages and tables it needs, with a minimum length and verbatim quotes; then a synthesis call writes the verdict, executive summary and bull/base/bear cases. Every quote is searched for in the PDF text (found on the cited page, on another page, or not found) and citations to pages not sent are flagged. Guidance from the last report is passed to the next one (EARLIER) so promises are tracked over time. Model: the newest Pro model your key lists, falling back to the YouTube Flash model when Pro is not on the plan (set `[deep_research] gemini_model` to force one, `prefer_pro = false` to skip Pro). Runs in the background (a few minutes). **Export research pack** (`tradeos deep-pack`): one Markdown file with the analyst brief, the tables and the kept pages, to attach in Claude on your own plan. PDFs stay under data/manual/deep_research (never committed). `/predict` sees the latest verdict. |
| Upstox fundamentals | `tradeos upstox-fund [SYMBOL ...] [--limit N] [--check] [--rebuild]` and `tradeos fund SYMBOL`. Reads income statement (yearly and quarterly), balance sheet, cash flow, shareholding, key ratios, corporate actions and profile from the Upstox Fundamentals API (read-only, needs `UPSTOX_ACCESS_TOKEN` in `.env`: an Analytics token from account.upstox.com/developer/apps, valid one year). Fills rule fields such as ROE, P/E, P/B, ROCE, EV/EBITDA, 3-year sales and profit growth, operating margin, cash flow vs profit, promoter/FII/MF holding and their quarterly change, PEG. Upstox returns about 4 years and 4 quarters, so each fetch is saved by date (`data/raw/upstox/`, private) and history builds up from there. Point in time: a result counts from the earlier of the day it was first fetched and its SEBI LODR deadline (quarterly results 45 days after quarter end, annual 60, shareholding 21); ratios count from the day fetched and expire after 45 days. Your CSV and Upstox merge field by field, newer wins, the CSV on ties. `tradeos daily` refreshes the 80 stalest stocks (watchlist and portfolio first, then the Nifty 500; weekly per stock). Debt/equity, pledge and 5-year average P/E are not in the API: keep them in the CSV. |
| Signals journal | `/predict SYMBOL` in Claude Code writes a Buy/Hold/Avoid call with 3m/6m/1y forecasts; `tradeos signal` locks it (hashed; `tradeos journal --verify`). Graded daily against the Nifty 50 (return, in range, call right, Brier, target or stop first), scorecards per source and channel, Journal tab. `tradeos review` / `/review` show what changed before each hit or miss; `/patterns` saves pattern cards and `tradeos pattern` lists matches on the watchlist. |
| News | `tradeos news [--fetch] [SYMBOL]`: Upstox company news (last 7 days, tagged by stock, needs `UPSTOX_ACCESS_TOKEN`), GDELT and Business Standard headlines for watched stocks (headline and link only), sentiment, story threads, same-sector news, sector mood. In `tradeos daily`. |
| Not yet | Rulebook backtest, candle and chart patterns, sector links, YouTube calls, market-hours alerts (see docs/ARCHITECTURE.md); paper-trading loop, Telegram, Groww holdings |

## Setup

```bash
git clone https://github.com/AbhijitSP11/Trade-OS.git && cd Trade-OS
python3 -m venv .venv && source .venv/bin/activate     # Python 3.11+
pip install -e ".[dev,ui,yahoo]"
pytest -q
tradeos init                                            # creates config/settings.toml, .env, data/manual/
```

On Windows (PowerShell), with Python 3.11+ from python.org or `winget install Python.Python.3.12`:

```powershell
py -3.12 -m venv .venv
.venv\Scripts\Activate.ps1      # if blocked: Set-ExecutionPolicy -Scope CurrentUser RemoteSigned
pip install -e ".[dev,ui,yahoo]"
tradeos init
tradeos serve
```

## Try it with no data (synthetic)

```bash
tradeos demo
```

Runs the full engine on random-walk prices. The numbers mean nothing; it only proves the plumbing.
Reports go to `reports/<timestamp>-demo/` (`summary.md`, `trades.csv`, `equity.csv`, `skipped.csv`).

## Dashboard

```bash
tradeos serve        # then open http://127.0.0.1:8000
```

While changing code, use development mode instead:

```bash
tradeos dev          # then open http://localhost:5173
```

The UI hot-reloads in the browser as you edit files under `ui/src`, and the API restarts by itself when
Python code under `src/tradeos` or `config/*.toml` changes. It needs Node.js 20.19 or newer. Without Node,
`tradeos serve --reload` restarts the API on changes and serves the last built UI.

It only listens on your own machine (127.0.0.1). From the page you can run the synthetic demo or a real
backtest, browse past reports, and see which data inputs are still missing. UI source is in `ui/`.

## Free end-of-day data (default path, no paid service)

Settings live in `[data]` of `config/settings.toml`; any key can be overridden by an environment variable
of the same name (for example in `.env`). Defaults: `DATA_MODE=EOD`, `PRIMARY_EOD_PROVIDER=NSE`,
`SECONDARY_EOD_PROVIDER=YAHOO`, `ENABLE_DHAN=false`, `ENABLE_MONEYCONTROL=false`, `REALTIME_DATA_ENABLED=false`,
`MARKET_TIMEZONE=Asia/Kolkata`, `HISTORICAL_DATA_RANGE=5y`, `DATA_REFRESH_SCHEDULE=18:30`. Check them with
`tradeos providers`.

1. Import the Nifty 500 list (step 2 below). Yahoo is only asked about those symbols.
2. `tradeos eod --backfill` fetches 5 years of NSE bhavcopies (about 1,250 files, 1.5 s apart, roughly
   30 minutes; stop and re-run any time, downloaded days are kept in `data/raw/nse/bhavcopy/`), then the
   Yahoo history, then validates.
3. Every evening after about 18:00 IST: `tradeos eod` (fetches only new days). Schedule it with Windows
   Task Scheduler if you like.
4. After importing corporate actions, `tradeos validate` recomputes statuses and adjusted prices.
5. Open the **Data quality** tab.
6. `tradeos nse-masters` downloads NSE's company list and symbol-change file, so **Stock lookup** can find a
   stock by company name or by a symbol it used before (its history under the old symbol is joined on).
   If NSE blocks the download, save the files in a browser and pass `--equity-file` / `--changes-file`.

What the statuses mean: **VERIFIED** = passes sanity checks and Yahoo's close agrees within 0.5%;
**UNVERIFIED** = looks sane but nothing confirms it (no Yahoo row, a mismatch, an unexplained >20% move, or a
split inferred from NSE's previous close); **INVALID** = broken (missing/zero prices, high below low, open or
close outside the range). Backtests read only VERIFIED rows (`usable_statuses` in `[validation]`).
INVALID rows are never fixed or used. Stored per row: actual OHLC, `split_factor`, and `adj_close`
(split and dividend adjusted, for analysis). The backtester uses split-adjusted prices and credits
dividends as cash.

Yahoo (yfinance) is unofficial and for personal research only, so it is used only as a cross-check.
Intraday is not possible on free data: it needs the paid Dhan plan (`ENABLE_DHAN=true`), and the live feed
is not built yet.

## Portfolio and the daily update

1. Export the holdings statement from Groww as Excel (or save it as CSV) and upload it on the **Portfolio** tab,
   or run `tradeos portfolio-import holdings.xlsx`. Upload a newer statement whenever your holdings change; the
   same statement date replaces the earlier copy, and a new date shows what changed.
2. `tradeos nse-masters` once, so holdings match by ISIN (ETFs included). For anything still unmatched, add
   `isin,symbol` rows to `data/manual/portfolio_symbols.csv`.
3. Every evening after about 18:00 IST: `tradeos daily`. It fetches the new NSE day, validates it, and writes
   `reports/portfolio/<date>.md` and `.csv`. To automate it, add a Windows Task Scheduler task that runs
   `C:\path\to\Trade-OS\.venv\Scripts\tradeos.exe daily` at 18:30.
4. **Daily close tracking** (needs `UPSTOX_ACCESS_TOKEN`): press **Track daily** on a holding. Every weekday
   after 15:45 IST Trade OS records that stock's close from Upstox (today's candle from the Upstox intraday
   endpoint, since the normal history endpoint only has it the next morning), with the day's move, the move
   since tracking began, your P&L, 50/200-day averages and notes (big move, average crossed, 52-week high/low,
   volume spike). It runs while `tradeos dev`/`serve` is open; if the app is usually closed then, run
   `tradeos track-schedule --install` once to add a weekday Windows task running `tradeos track-run`.
   `tradeos track` lists tracked stocks; `tradeos track SYMBOL --off` stops one. Holidays record nothing.

The research is measurement, not advice: returns, trend, range position, liquidity and flags such as
"down 7% or more from your buy price" (the swing stop rule, for reference) or "more than 20% of the portfolio".
Your statement, snapshots and reports never leave your computer and are git-ignored.

## Paper desk, inbox and market tools

All on stored end-of-day data, paper only.

- **Paper desk** (`tradeos paper`, `paper-buy SYMBOL [--preview]`, `paper-sell`, `paper-cancel`, `paper-reset --yes`):
  an order fills at the open of the first session that starts after you place it (09:00 IST is the cut-off), plus
  slippage. If that day's price arrives late, it still fills at that open. It uses Upstox prices only, because NSE's
  terms do not allow its data for simulated trading, and takes no new buys on prices that are days old. Orders go through the same risk rules as the backtester (position size,
  max positions, 30% sector cap, 7% stop, 20% target, 40-session time exit). Buy from Stock lookup, Radar or the
  command bar. Each `tradeos daily` moves the desk forward.
- **Prices that change or go missing**: a held stock with no price for a session is not checked past that day until
  the price arrives, or you confirm it did not trade (`tradeos paper-no-trade`). If a past close changes, the
  position is held with its stop and target paused until you say why (`tradeos paper-resolve`, or the Paper desk page).
- **Inbox and alerts** (`tradeos inbox`, `alerts`, `alert-add`, `alert-drop`): your price, move, volume and
  screen alerts, plus automatic ones from the paper desk, watchlist, radar and journal. Telegram is optional.
- **Market** tab (`tradeos breadth`): advancers/decliners, share above the 50 and 200-day averages, new highs and
  lows, and a Nifty 500 heatmap by sector.
- **Explore** tab: "what happened next" after days that match your conditions (`tradeos next "ret_3d<=-10"`),
  seasonality (`tradeos seasonality`) and compare up to 5 stocks (`tradeos compare-stocks`).
- **Practice** tab: bar replay on a random past chart, optionally blind; scored against buying every hand.
- **Monte Carlo** on any backtest (Results tab, `tradeos montecarlo REPORT`), also in the checklist.
- **Time Machine** (Research > Time Machine, a button on Radar, Stock lookup, the paper desk and strategy-lab picks; `tradeos time-machine SYMBOL [--entry --stop --target --days --as-of]`): replays one trade 10,000 times with the stock's own past daily moves (blocks of 5 real sessions, same exit rules as the desk), shows target-first / stop-first / neither odds, a fan chart and results in R against the break-even win rate, then tries the same rule from every past close.
- **Support and resistance** (`tradeos levels SYMBOL`, lines on Stock lookup and Time Machine charts): swing highs/lows of the last year (5 sessions each side, merged within 1.5%), with touches. Screener fields `support_dist_pct`, `near_support`, `level_stop_pct` etc. and a "Pullback to support" preset; the Time Machine can put the stop just under support. Today-only: not available in the YouTube strategy lab.
- **Market mood** (Market tab, `tradeos regime`): Nifty 50 vs its 200-day average plus breadth (share of members above their 200-day). `[regime] gate = "weak" | "caution"` stops new buys in backtests and on the paper desk; `tradeos regime --test` backtests off/weak/caution side by side first (strategy comparison and walk-forward don't apply the gate).
- **Risk-based sizing**: set `[portfolio] position_size_mode = "risk"` and `risk_per_trade_pct = 0.01` so a stop-out loses about 1% of equity (still capped by `max_position_weight`). Applies to the paper desk and backtests; the buy preview shows the loss at the stop.
- **/screen** in Claude Code turns a plain-English screen into a saved screen (`screen-save`, `screen-drop`).
- **Command bar**: press `/` or Ctrl+K, type a symbol, then DES, CMP, SEAS, BUY, ALRT or REPLAY.

## Backup and restore

`tradeos backup` writes a checked zip of your data, settings, reports and run logs to `backups/` (or `--to <folder>`,
ideally another drive). It never includes `.env` or the raw price downloads, and it does hold your holdings and trades.
`tradeos restore <zip> --into <empty folder>` unpacks it for checking; `--replace` overwrites current data after backing
that up first. A restore that fails is undone. If the computer stops half way through one, every command says so and
gives the line that finishes it.
`tradeos serve` accepts requests only for this computer and refuses changes sent by other websites.

## First real backtest

Steps 1 and 4 are the paid Dhan route (`ENABLE_DHAN=true`). On the free route, replace them with
`tradeos eod --backfill` above.

1. **Dhan credentials.** Put `DHAN_CLIENT_ID` and `DHAN_ACCESS_TOKEN` in `.env` (Data API plan needed for
   historical candles). The token expires; regenerate it on web.dhan.co when calls start failing with 401.
Steps 2, 3, 5 and 6 in one go: put the downloaded CSVs in a folder and run `tradeos data-setup FOLDER --fetch`,
or drop them on the Data quality page. It checks each file, then lists what is here and what is missing.
`tradeos data-report` says how deep, complete and confirmed the stored prices are.

2. **Current Nifty 500 list.** Download `ind_nifty500list.csv` from niftyindices.com
   (Indices > Broad Based > Nifty 500 > Index constituents) and run
   `tradeos import-constituents ~/Downloads/ind_nifty500list.csv`.
3. **Index change history.** Fill `data/manual/nifty500_changes.csv` from NSE Indices press releases
   (semi-annual reconstitutions in March and September, plus ad-hoc replacements). Each row is one stock:
   `effective_date,action,symbol,industry,old_symbol,source`. Start with the last 3 to 5 years.
   Check with `tradeos universe 2021-06-30`.
   If you skip this, run backtests with `--universe current` and treat results as optimistic.
4. **Prices.** `tradeos dhan-master` then `tradeos dhan-fetch --start 2015-01-01`.
   About 600 symbols x 12 yearly chunks = ~7,000 requests, roughly 30 minutes the first time. Later runs only fetch new days.
5. **Corporate actions** (for dividends and a split-adjustment check). On nseindia.com >
   Companies > Corporate Filings > Corporate Actions, choose Equity and a date range, download CSV, then
   `tradeos import-corp-actions FILE` and `tradeos check-data`.
6. **Benchmark.** On niftyindices.com > Reports > Historical Data, choose Total Returns Index, NIFTY 50,
   download CSV(s), then `tradeos import-tri FILE...`.
7. **Run.** `tradeos backtest --start 2018-01-01 --to 2026-11-30`

Delivery data (`tradeos nse-delivery --start 2026-01-01 --to 2026-12-11`) is stored but not yet used by
the screen. It is there for the next iteration of research.

## Known gaps (be careful reading results)

- **Delisted stocks.** Dhan's scrip master only lists securities trading today, so stocks that left the
  market have no Dhan history. `dhan-fetch` lists them; the backtest notes how many members lack prices.
  A later fix is to rebuild their history from NSE bhavcopy archives.
- **Dividends** are credited as cash from NSE corporate actions, because Dhan does not document dividend
  adjustment of prices. Splits and bonuses are trusted to Dhan's adjustment; `check-data` flags exceptions.
- **Daily bars only.** When one day's range covers both stop and target the engine assumes the stop.
- **Taxes** (STCG) are not deducted. Costs are Dhan delivery rates from dhan.co/pricing, checked 2026-12-12.
- **Screen** is a simple 55-day breakout with trend and volume filters, a starting point to iterate on, not advice.

## Layout

```
config/            settings.example.toml, nifty500_changes.template.csv
src/tradeos/
  config.py        settings and .env loader
  data/            dhan.py, nse.py, universe.py, benchmark.py, store.py (Parquet), ratelimit.py
  data/providers/  MarketDataProvider + NSE bhavcopy, Yahoo, Dhan (off), Moneycontrol (disabled stub)
  data/validate.py quality statuses and adjusted prices
  data/pipeline.py fetch -> validate -> store, run logs in data/logs/
  risk/rules.py    deterministic sizing, sector cap, exit rules (shared with paper trading later)
  backtest/        strategy.py (screen), engine.py, costs.py, metrics.py
  synthetic.py     demo data
  runs.py          backtest/report service shared by CLI and API
  api.py           local FastAPI for the dashboard (no order endpoints)
  cli.py           `tradeos` command
ui/                React dashboard (built files in ui/dist)
tests/
```

## Sources checked (2026-12-12)

- Dhan API v2 docs (docs.dhanhq.co): `POST /v2/charts/historical`, `access-token`/`client-id` headers,
  `toDate` non-inclusive, Data API limit 5 req/s and 100,000/day.
- DhanHQ-py official SDK: base URL and scrip master CSV URL.
- dhan.co/pricing: equity delivery charges.
- NSE archives: `sec_bhavdata_full_DDMMYYYY.csv` delivery files.
