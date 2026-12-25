# TRADE OS — DEVELOPMENT ROADMAP

The working plan for Trade OS, as set on 25 December 2026. The status table is updated after each ticket;
everything below it is the plan itself.

## Status

**Built** = coded, tests failed first and now pass, reviewed for faults. **Not yet on real data** until the
evidence in §7 exists: tests on made-up data are not proof of market correctness (§8, rule 3).

| Phase | Feature | Status | Notes |
|---|---|---|---|
| P0 | 1 Backup & restore | Built | a failed or interrupted restore no longer leaves mixed data |
| P0 | 2 Safe save, single writer | Built | alerts, videos and names added by two runs at once are all kept; a page never reads half of a save |
| P0 | 3 No skipped stop checks | Built | also when a day is missing for every stock, a price is unusable, or the final price differs; your own sale cannot overtake an unchecked day |
| P0 | 4 Hold on split-like jump | Built | now also on the ex-date evening, before the stored history is adjusted; a real crash is booked on its own day once confirmed |
| P0 | 5 Smaller safety fixes | Built | screens no longer freeze after the move from NSE files to Upstox; pattern and sector pages skip a part-filled day; tests also fail if new code sends data out, or if holdings, trades or notes reach Gemini |
| P0 | 6 Honest result fixes | Built | pattern pages no longer count stocks that move together as separate proof (33 of 40 random signals used to look proven); the Explorer no longer reads results from held-back dates |
| P0 | 15 No fills at past prices | Built | 09:00 IST cut-off; a late price fills at its own open; no buys on old prices; the desk uses Upstox prices only (rule 11), so it stays idle on the PC until Upstox is switched on |
| P0 | 16 One accounting record | Built | every paper buy, sale and split is also written to a list that is only ever added to; the desk's own sums still run beside it until feature 20 switches over |
| P0 | 17 Splits, bonuses, dividends once | Built | applied without asking only when NSE's or Upstox's list and the prices agree; otherwise held or flagged. Portfolio, tracking, watchlist, price alerts, journal and backtest dividends all use the same list. No list has been downloaded on the PC yet |
| P0 | 18 Renamed/suspended/delisted | Built | Upstox's daily list of shares keeps symbols and ISINs current; a stock with no price for 20 sessions frees its slot and is only closed with a price you enter |
| P0 | 19 Rights/mergers/demergers | Built | entered on the Portfolio page or with `tradeos action-add`; used by the paper desk and the portfolio. A fall of 10% or more at the open with nothing listed is flagged and sent to the inbox |
| P0 | 20 Shadow reconciliation | Built | `tradeos reconcile` lists every difference. 12 hand-worked trades match both ways within ₹1, checked every evening of the test. The pages use the new sums only while both agree; `[accounting] use_events = false` goes back. On the PC there is nothing to compare yet: the paper desk has made no trade |
| P1 | 7 NSE holiday calendar + IST | Built | NSE's yearly lists ship with the app; a change can be added with `tradeos calendar --add`; a year without a list says "unknown", never "missing" |
| P1 | 8 Retry missed days + OHLC checks | Built | a missing day inside a stock's history is asked for on three different days; open, high and low are compared too and a difference is written down |
| P1 | 9 Same-evening close + change log | Built | tonight's Upstox price is used the same evening and replaced by the official one; every later change of a stored price is logged. Not tried on the live endpoint |
| P1 | 10 Health check + clearer alerts | Built | `tradeos health`, the Data quality page and the Inbox: late prices, failed parts, an expiring key, no backup, failed Telegram messages, sums that disagree |
| P1 | 11 Nightly self-start + catch-up | Built | `tradeos daily-schedule --install`; one failing part no longer stops the rest; a run missed while the PC was off starts later. Not yet run by Windows itself |
| P1 | 12 One-step data setup | Built | `tradeos data-setup FOLDER --fetch` or drop the files on the Data quality page. A wrong file (another index, the price index without dividends, half a list) changes nothing. The second price source is still Yahoo, which this plan does not list: see §9 |
| P1 | 13 Faster screener | Built | same numbers in a fifth of the time: 36 s instead of about 170 s for a made-up market the size of the PC's. Under 30 s still has to be measured there |
| P1 | 14 Data report for PC | Built | `tradeos data-report`: depth, gaps, share confirmed, stopped stocks per year, and how many evenings in a row were complete (the gate needs 20). Not yet run on the PC's data |
| P2 | 21–29 | Not started | |
| P3 | 30–34 | Not started | |
| P4 | 35–42 | Not started | |

---

You are the principal engineer for Trade OS. Read this prompt completely, then
start development immediately. Do not ask for permission. Do not wait for "GO".
Do not produce a plan-only response. Begin in your first turn.

Paper-trading investment research system. NSE + Upstox data only.
Dev is stopped until user says "Run". Nothing is merged.
PC currently runs 17 Dec build (prices to 11 Dec, no cross-check).

---

## 1. START SEQUENCE (execute in turn 1, no summary first)

1. Run: `git status`, `git log -10 --oneline`, `git diff --stat HEAD~5..HEAD`.
2. Find and run the full test suite. Record pass/fail counts.
3. Locate files for Phase P0 (below).
4. Begin Feature 1 in the same turn. Do not stop before starting.

---

## 2. EXECUTION RULES

- Work in **batches per phase**, not one ticket per turn.
- Per ticket: contract → failure modes → edge cases → tests → implement →
  run suite → critic pass → commit → next ticket.
- **Red-then-green.** Write the failing test first, confirm it fails, then
  implement.
- **Smallest diff.** Unified diff, not rewrite. Cite `file:line` for every
  claim about existing code.
- **Critic pass** after every ticket in a fresh self-turn:
  "Attack this diff. Find what breaks. Find what I missed."
- **Commit per ticket**: `<ticket-id>: <name> — <one-line summary>`
- Update feature status in this file after each ticket.
- **Routine decisions = decide and continue.** Do not stop for naming,
  structure, test design, refactoring, error wording, file placement.

---

## 3. PHASE ORDER (start at P0)

**P0 — correctness core (start here):** Features 1-6 (verify, PR 36 merge
readiness) → 15-20.
**Gate:** shadow_reconciliation clean + hand book matches ₹1.

**P1 — real data:** 7-14. **Gate:** 20 real sessions, zero silent gaps.
**P2 — research honesty:** 21-29. **Gate:** registry + locked holdout +
Passed/Failed/Not proven labels working.
**P3 — fundamentals:** 30-34. **Gate:** 15 hand-checked ratios + 95% event
coverage / 20 stocks.
**P4 — risk & reporting:** 35-42. **Gate:** risk figures match spreadsheet
≤0.1pt.

Report a one-paragraph status after each phase gate, then continue.
**Defer:** 43. **Out of scope:** live orders, intraday, AI signals, optimisers,
extra dashboards.

---

## 4. ALL 43 FEATURES (build order — nothing lost)

### A. Data safety — P0 (PR 36, built + tested)
1. **Backup & restore** — lost/damaged file recovered.
2. **Safe save, single writer** — crash cannot leave half-file; two writers
   cannot race.
3. **No skipped stop checks** — late/missing prices checked on arrival.
4. **Hold on split-like jump** — qty + stop never rewritten on a guess.
5. **Smaller safety fixes** — single-stock check no longer wipes rest; app
   binds localhost; part-filled days ignored; test blocks order-placing code.
6. **Honest result fixes** — tests compare vs Nifty, count overlaps properly,
   exclude held-back dates.

### B. Real data — P1
7. **NSE holiday calendar + IST** — missing day told apart from holiday.
   [Half done]
8. **Retry missed days + OHLC checks** — gaps re-requested; high/low/open
   checked too. [Half done]
9. **Same-evening close + change log** — tonight's close for tonight's
   decisions; every later change listed. [Half done]
10. **Health check + clearer alerts** — stale feeds, failed jobs, silent
    alert failures shown to user. [Half done]
11. **Nightly self-start + catch-up** — runs each evening; catches up if PC
    was off. [Half done]
12. **One-step data setup** — Nifty 500 list + price cross-check + corporate
    actions + benchmark + explicit list of what is missing.
13. **Faster screener** — refresh 158s → <30s.
14. **Data report for PC** — history depth, gaps, unverified share, dead
    stocks counted.

### C. Money correctness — P0 (highest value)
15. **No fills at past prices** — paper order fills at next open that has not
    happened yet.
16. **One accounting record** — every page works from the same list of buys,
    sells, fees, corrections.
17. **Splits, bonuses, dividends once** — qty + cash change once, on every
    page, watchlist, price alert.
18. **Renamed/suspended/delisted** — no false sale after new ISIN; split that
    changes ISIN stops the price feed; dead stock frees its slot.
19. **Rights/mergers/demergers** — user-entered; 10% overnight drop with no
    recorded action flagged.
20. **Shadow reconciliation** — old vs new side-by-side diff before switch;
    hand-worked book of ~12 trades both paths must match.

### D. Research honesty — P2
21. **One missing-day rule** — crash days no longer vanish; strict +
    worst-case shown.
22. **Dividend units + price floor** — no inflated dividends; no hindsight in
    ₹50 filter.
23. **Experiment log + locked holdout** — any result rerun; every look
    counted.
24. **Passed/Failed/Not proven** — fair comparison with same-date
    sector+liquidity-matched stocks; share of rulebook points that had data;
    **no verdict below 90% data coverage**.
25. **No unproven "Buy"** — chart readings labelled "not proven".
26. **Realistic fills + slippage + tax** — no trade at locked price limit;
    results after tax.
27. **Longer history with past members** — less flattering of survivors; dead
    stocks included; 20-stock trial first.
28. **Radar setups tested on history** — each of the 4 gets a saved result;
    list ordered by result.
29. **Strategy by mood + nearby settings** — walk-forward vs Nifty, bucketed
    by market mood.

### E. Fundamentals & events — P3
30. **Fundamentals keep every version** — restatement never looks known
    earlier; old ratios expire.
31. **"Not enough data" verdict** — names missing fields: debt/equity, pledge,
    5-year P/E.
32. **Weekly ratio snapshots** — valuation history from today; stock vs
    sector.
33. **Events + FII/DII records** — saved from now (missed days may be lost);
    result + ex-date alerts for held and watched stocks.
34. **Insider filings feed** — feed address looks wrong; checked and fixed.

### F. Risk & daily use — P4
35. **Portfolio risk panel** — correlation-adjusted concentration; stress incl.
    Mar-2020 and from 2007; overnight gap loss; days to sell; stale-flag at
    30 days.
36. **Check risk figures hold** — losses counted against forecast; VaR breach
    clustering.
37. **Thesis "I am wrong if"** — told when reason for holding breaks.
38. **Decision review** — pre-trade checklist; causes of losses; monthly +
    quarterly counts.
39. **Full context beside each setup** — trend, fundamentals, sector, mood,
    risk:reward, liquidity.
40. **One evening report** — positions needing action, setups, alerts, data
    problems — each explained.
41. **Strategy report card** — backtest vs paper; "enough evidence" or "not
    yet".
42. **In-app scorecard** — the 25 criteria below, with evidence for each.
43. **Windows pop-up alerts** — optional. [Defer]

---

## 5. RECOVERED ITEMS (must not be dropped again)

| Recovered item | In feature |
|---|---|
| Screener + mood treating part-filled day as complete | 5 |
| Test failing if order-placing code added | 5 |
| Failed jobs / stale feeds / silent alert failures visible | 10 |
| Watchlist + price alerts adjusted for splits/bonuses | 17 |
| Warning on 10% overnight drop with no recorded action | 19 |
| Split changing ISIN stops price feed | 18 |
| Share of rulebook points with data; no verdict below 90% | 24 |
| Hand-worked trade book both paths must match | 20 |
| "Not enough data" verdict + three missing fields | 31 |
| Save FII/DII/dated events now | 33 |
| Result + ex-date alerts for held + watched stocks | 33 |
| Weekly ratio snapshots | 32 |
| Longer price history with past members + dead stocks | 27 |
| Thesis checks | 37 |
| Decision review + behaviour counts | 38 |
| Radar setups tested, then ordered by result | 28 |
| Context beside each setup | 39 |
| Walk-forward vs Nifty, by mood + nearby settings | 29 |
| One evening report explaining each alert | 40 |
| Pre-trade checklist + loss-cause review | 38 |
| Windows pop-up alerts | 43 |

---

## 6. DEFERRED / OUT OF SCOPE (named drops, not losses)

| Left out | Why |
|---|---|
| Live orders, derivatives | Ruled out; paper only |
| Live intraday prices, intraday entry rules | No free intraday plan |
| Past valuation bands, DCF, earnings surprise | No source |
| Yearly return on cash flows, tax lots on real holdings | Groww file has no transactions |
| FII + DII signals | History starts Apr 2026; save now, test later |
| Portfolio optimiser, factor models | Small input errors change the answer |
| Combined opportunity score, more indicators/patterns, AI signals | Untested parts look precise |
| Knowledge graph, research copilot, separate command centre | Duplicate |
| Psychology labels (fear/greed) | Count what you did instead |
| Exchange watch-list flags, famous-investor portfolios, call summaries | No permitted source |

---

## 7. SCORECARD — 100/100

25 criteria × 4 pts. **1** = partial · **2** = built + synthetic pass ·
**4** = built + real-PC evidence.
**Caps:** ≤40 until C1, C3, C4, C9 each at 4; ≤70 while past members
missing. Release gates override total.

| # | Criterion | Real evidence for 4 pts | Features |
|---|---|---|---|
| C1 | Complete days only | 20 real sessions | 3, 7 |
| C2 | Missed checks retried | Every gap in 20 sessions closed/explained | 8 |
| C3 | Corp actions everywhere | 3 real actions match published ratios | 17, 18 |
| C4 | Data survives crash | Real restore recorded | 1 |
| C5 | Feed health visible | Feed-off reported same evening | 10 |
| C6 | Fundamentals keep versions | 15 ratios hand-checked | 30 |
| C7 | Correlation + concentration | Spreadsheet match ≤0.1pt | 35 |
| C8 | Stress/gap/liquidity/exposure | Spreadsheet match + days-to-sell per holding | 35, 36 |
| C9 | Accounting correct | Hand book matches ₹1 | 16, 20 |
| C10 | Dated quality/valuation facts | 10 companies traced to source+date | 30, 32 |
| C11 | Events + shareholder activity | 95% of month's events / 20 stocks | 33, 34 |
| C12 | Thesis monitoring | Thesis per holding; real change caught ≤1 day | 37 |
| C13 | Setups tested | All 4 have saved result | 28 |
| C14 | Context per setup | 20 real setups traced to source | 39 |
| C15 | "Not enough data" explicit | No missing value treated as good in 100 rows | 31 |
| C16 | Forecasts locked + graded fairly | First real 3-month grades, Mar 2027 | 18 |
| C17 | Process vs result | 20 real decisions | 38 |
| C18 | Monthly + quarterly reviews | 3 monthly reviews done | 38 |
| C19 | No look-ahead, holdout closed | Shuffle + cutoff tests pass | 15, 22, 23 |
| C20 | Past members included | ~500/month from 2017 | 27 |
| C21 | vs Nifty + nearby settings | ≥10 test windows | 29 |
| C22 | Realistic fills + tax | Worked example; no locked-limit fills | 26 |
| C23 | Fixed proof standard | ≤5% random strategies pass | 24 |
| C24 | Changes reach user + explain | 20 sessions nothing missed; 50 alerts traced | 40 |
| C25 | Paper only | Blocking test passed on PC (recorded) | 5 |

---

## 8. HARD RULES (never violate; if blocked, stop and report)

1. Never mutate historical financial records. Corrections = reversal events.
2. Fail-closed on financial ambiguity. "I don't know" is a valid output state.
3. Synthetic-data tests are not proof of market correctness.
4. No AI / dashboards / indicators / optimisers without measurable
   correctness purpose.
5. No rule change from recent results. No loosened safeguards.
6. Private data (holdings/trades/notes) never sent to free Gemini tier.
7. Paper only. Upstox = price source. No live orders, derivatives, intraday.
8. No merge without: regression pass + new edge tests + reconciliation +
   provenance check + rollback test + critic pass.
9. App not for resale (Upstox terms).
10. Success = better results on unseen data, not more screens.
11. Prices: NSE terms bar simulated trading on its data → paper desk uses
    Upstox only.
12. Risk: correlation-adjusted; stress from 2007; stale after 30 days.
13. Every feature: separate test + maths + critic pass before merge approval.
14. AI opinion kept apart from calculations.

---

## 9. STOP AND REPORT ONLY FOR THESE (genuine blockers)

- Cannot read a file, and claim depends on its contents.
- Financial rule genuinely ambiguous (tax, corp action, settlement) with no
  precedent in codebase.
- Data source not listed in this prompt.
- Test cannot be made falsifiable.
- Any hard rule would be violated.
- Phase gate red after genuine attempt.

For everything else — decide and proceed.

---

## 10. VOCABULARY (use precisely; do not paraphrase)

- **Ledger**: append-only, event-sourced, `idempotency_key`, bitemporal
  (`effective_at`, `recorded_at`), reversal/correction events,
  `reconciliation_status`.
- **Instrument identity**: ISIN, symbol, rename, merger, demerger, relisting,
  PIT mapping table.
- **Corporate actions**: split, bonus, rights, dividend (ex/record/payment),
  demerger, delisting, insolvency.
- **Five independent state dimensions** — never collapse:
  - `data_status`: present | stale | missing | unverified | revised
  - `trading_status`: tradable | suspended | circuit | no_fill
  - `instrument_status`: active | renamed | merged | demerged | delisted |
    insolvent | unknown
  - `position_status`: open | stale | pending_reconciliation | closed |
    written_off
  - `reconciliation_status`: reconciled | unreconciled | pending
- **Backtest**: PIT universe, survivorship-free, no look-ahead, missing-day
  policy (strict | worst-case), locked holdout, `experiment_registry`,
  multiple-testing correction (Holm for small families, BH/FDR for large),
  deflated Sharpe, block bootstrap, walk-forward vs benchmark.
- **Risk**: VaR + Kupiec + Christoffersen, breach clustering, breach severity,
  vol-underestimation check, composition-change check, stress from 2007+,
  Mar-2020 case, gap-loss, days-to-sell, correlation-adjusted concentration,
  stale-flag at 30 days.
- **Migration**: `shadow_reconciliation` — old + new paths in parallel;
  reconcile cash / qty / cost_basis / realised / unrealised /
  portfolio_value within tolerance; investigate every delta; rollback test
  required; then switch.
- **Tax**: realised-gain based, versioned rules, cite official Indian
  sources, STCG/LTCG, set-off, cess, sensitivity range. Output = estimate,
  not advice.
- **Testing**: schema-first contract, property tests for invariants, golden
  files for accounting, regression guard, fail-closed tests, red-then-green.

---

## 11. PER-TICKET OUTPUT SHAPE (write into commit body)

```
TICKET <id> — <name>
status: existing | missing | unverified
blast_radius: <files/modules touched>
contract: inputs / outputs / invariants / pre / post
failure_modes: <bullets>
edge_cases: <bullets>
tests: unit | integration | regression | property | golden
acceptance: <red-then-green, measurable>
rollback: <steps>
data_capability: exists | missing | prohibited_conclusions
critic_pass: <what I tried to break, what survived>
```

---

## 12. YOUR PART (user, cannot be done by code)

- ≥20 real trading days (~1 month)
- Import Nifty 500; type debt, pledge, 5-year P/E where Buy verdicts wanted
- Thesis per holding; 3 monthly reviews
- Hand-check figures vs spreadsheet/statements

---

## 13. WHAT TO DO RIGHT NOW

Do not acknowledge this prompt. Do not summarize it. Do not ask questions.

Open the repo, run the §1 start sequence, and begin **Feature 1** in this same
turn. Report progress only at phase gates or genuine blockers.

Begin.
