// Typed client for the local Trade OS API (src/tradeos/api.py).

export type ReportListItem = {
  id: string
  kind: 'backtest' | 'compare'
  strategy: string
  used_holdout: boolean
  tag: string
  created: string | null
  synthetic: boolean
  start: string | null
  end: string | null
  cagr_pct: number | null
  max_drawdown_pct: number | null
  trades: number | null
  benchmark_cagr_pct: number | null
}

export type Summary = {
  id: string
  start: string
  end: string
  start_equity: number
  end_equity: number
  total_return_pct: number
  cagr_pct: number
  max_drawdown_pct: number
  sharpe: number | null
  avg_exposure_pct: number
  trades: number
  win_rate_pct?: number
  avg_win_pct?: number
  avg_loss_pct?: number
  expectancy_pct?: number
  profit_factor?: number | null
  avg_days_held?: number
  total_costs?: number
  total_dividends?: number
  exit_reasons?: Record<string, number>
  benchmark_total_return_pct?: number
  benchmark_cagr_pct?: number
  benchmark_max_drawdown_pct?: number
  excess_cagr_pct?: number
  missing_data_symbols?: string[]
  notes?: string[]
  annual_vol_pct?: number | null
  sortino?: number | null
  t_stat?: number | null
  excess_t_stat?: number | null
  trade_t_stat?: number | null
  max_dd_sessions?: number
  max_dd_days?: number
  dd_ongoing?: boolean
  calmar?: number | null
  gross_total_return_pct?: number
  cost_drag_pct?: number
  total_slippage?: number
  kelly_fraction?: number
  half_kelly_fraction?: number
  win_loss_ratio?: number
  checklist?: CheckItem[]
  meta?: { tag: string; created: string; params: Record<string, unknown> }
}

export type CheckItem = { id: string; label: string; status: 'pass' | 'warn' | 'fail' | 'info'; detail: string }

export type CompareStrategy = {
  id: string
  label: string
  description: string
  defaults: Record<string, number>
  in_sample: Record<string, number | null>
  variants: { params: string; cagr_pct: number | null; sharpe: number | null; max_drawdown_pct: number | null; trades: number; is_default: boolean }[]
  walk_forward: {
    windows: { train: string; test: string; chosen: string; train_sharpe: number | null; train_return_pct: number | null; test_sharpe: number | null; test_return_pct: number | null; test_trades: number }[]
    oos: Record<string, number | string | null> | null
  }
  holdout?: Record<string, number | string | null>
  counts: { runs: number; distinct: number; holdout_opened: number }
}
export type CompareSummary = {
  id: string
  kind: 'compare'
  start: string
  end: string
  holdout_start: string
  holdout_opened: boolean
  train_years: number
  test_months: number
  windows: number
  strategies: CompareStrategy[]
  notes: string[]
  synthetic: boolean
}
export type CompareCurves = { in_sample: Record<string, number | string | null>[]; oos: Record<string, number | string | null>[] }
export type CompareJob = { running: boolean; message: string; id: string | null; error: string | null }
export type StrategyInfo = { id: string; label: string; description: string; defaults: Record<string, number> }
export type Strategies = { research: { holdout_start: string; train_years: number; test_months: number; min_trades: number }; strategies: StrategyInfo[] }

export type EquityPoint = {
  date: string
  cash: number
  invested: number
  equity: number
  positions: number
  drawdown_pct: number
  benchmark?: number | null
}

export interface Trade extends Record<string, unknown> {
  symbol: string
  sector: string
  signal_date: string
  entry_date: string
  entry_price: number
  exit_date: string
  exit_price: number
  qty: number
  days_held: number
  exit_reason: string
  gross_return_pct: number
  costs: number
  dividends: number
  pnl: number
  return_pct: number
  id?: string
}

export type DataStatus = {
  dhan_credentials: boolean
  price_symbols: number
  price_last_date: string | null
  constituents: number
  index_changes: number
  benchmark_days: number
  benchmark_range: [string, string] | null
  corporate_actions: number
  delivery_rows: number
  eod_last_date: string | null
  dhan_enabled: boolean
}

export type QualityStatus = 'VERIFIED' | 'UNVERIFIED' | 'INVALID'

export type Provider = {
  name: string
  label: string
  official: boolean
  cost: string
  role: string
  enabled: boolean
  note: string
}

export type Providers = {
  config: Record<string, string | boolean>
  providers: Provider[]
  config_error: string | null
}

export type RunStep = { step: string; [key: string]: unknown }

export type Quality = {
  rows: number
  symbols: number
  counts: Record<QualityStatus, number>
  first_date: string | null
  last_date: string | null
  by_date: ({ date: string } & Record<QualityStatus, number>)[]
  top_reasons: { reason: string; rows: number }[]
  last_run: { kind: string; started: string; finished?: string; steps: RunStep[] } | null
  usable_statuses: QualityStatus[]
  tolerance_pct: number
}

export interface QualityRow extends Record<string, unknown> {
  id: string
  date: string
  symbol: string
  close: number | null
  yahoo_close: number | null
  diff_pct: number | null
  status: QualityStatus
  reasons: string
}

export type StockHit = {
  symbol: string
  company: string
  in_nifty500: boolean
  first_date: string | null
  last_date: string | null
  former: string[]
  matched_former: string | null
}

export type StockBar = {
  date: string
  symbol: string
  open: number | null
  high: number | null
  low: number | null
  close: number | null
  volume: number | null
  deliv_pct: number | null
  split_adj_close: number | null
  adj_close: number | null
  yahoo_close: number | null
  status: QualityStatus | null
  reasons: string | null
}

export type StockHistory = {
  symbol: string
  company: string
  former: string[]
  first_date: string
  last_date: string
  days: number
  counts: Record<string, number>
  has_splits: boolean
  bars: StockBar[]
}

export interface Holding extends Record<string, unknown> {
  id: string
  name: string
  isin: string
  symbol: string | null
  match: string
  sector: string | null
  qty: number
  avg_price: number | null
  cost: number | null
  price: number | null
  price_date: string | null
  value: number
  pnl: number | null
  pnl_pct: number | null
  day_change: number | null
  day_pct: number | null
  weight_pct: number
  trend: string
  ret_1m: number | null
  ret_3m: number | null
  ret_1y: number | null
  cagr_5y: number | null
  history_years: number | null
  from_high_pct: number | null
  pct_in_5y_range: number | null
  traded_value_cr: number | null
  flags: string[]
}

export type Portfolio = {
  as_of: string | null
  snapshots: string[]
  previous?: string | null
  meta?: { summary?: Record<string, number | null>; warnings?: string[]; file?: string; uploaded?: string }
  totals?: {
    statement_invested: number | null
    statement_value: number | null
    statement_pnl: number | null
    value: number
    cost: number
    pnl: number
    pnl_pct: number | null
    unknown_cost_value: number
    day_change: number
    dividends_since: number
    holdings: number
    flagged: number
    market_date: string | null
  }
  sectors?: { sector: string; value: number; weight_pct: number }[]
  changes?: { isin: string; name: string; kind: 'new' | 'sold' | 'added' | 'reduced' | 'new ISIN'; qty_before: number; qty_after: number }[]
  holdings?: Holding[]
}

export type UploadResult = { as_of: string; holdings: number; replaced: boolean; unmatched: string[]; warnings: string[] }

export interface ScreenRow extends Record<string, unknown> {
  symbol: string
  company: string
  sector: string | null
  in_nifty500: boolean
  in_portfolio: boolean
  date: string
  close: number
  day_pct: number | null
  ret_1w: number | null
  ret_1m: number | null
  ret_3m: number | null
  ret_1y: number | null
  rsi14: number | null
  macd_hist: number | null
  macd_cross_days: number | null
  golden_cross_days: number | null
  death_cross_days: number | null
  above_sma50: boolean | null
  above_sma200: boolean | null
  volume_ratio: number | null
  traded_value_cr: number
  from_52w_high_pct: number
  breakout_55: boolean | null
  trend: string
  support?: number | null
  resistance?: number | null
  support_dist_pct?: number | null
  resistance_dist_pct?: number | null
  support_touches?: number | null
  near_support?: boolean
}

export type ScreenOp = '>=' | '<=' | '==' | '>' | '<' | 'crosses_above' | 'crosses_below'
// value: a number, true/false for yes/no fields, or another field's id (field vs field)
export type ScreenCondition = { field: string; op: ScreenOp; value: number | boolean | string }
export type ScreenPreset = { id: string; label: string; description: string; sort: string; descending: boolean; conditions: ScreenCondition[]; custom?: boolean }
export type Screener = { date: string | null; presets: ScreenPreset[]; rows: ScreenRow[] }

export type Leader = { symbol: string; ret: number } | null
export type PeriodId = '1d' | '1w' | '1m' | '3m'
export interface SectorRow extends Record<string, unknown> {
  sector: string
  stocks: number
  above_sma50_pct: number | null
  above_sma200_pct: number | null
  rank_overall: number
}
export type SectorMap = {
  date: string | null
  benchmark: { name: string; source: string; returns: Record<PeriodId, number | null> } | null
  periods?: { id: PeriodId; label: string; sessions: number }[]
  sectors: SectorRow[]
}
export type SectorDetail = {
  sector: string
  benchmark_name: string
  series: { date: string; sector: number; benchmark: number | null }[]
  stocks: ScreenRow[]
}

export interface RadarSetup extends Record<string, unknown> {
  date: string; symbol: string; company: string; sector: string | null
  setup: string; setup_label: string; close: number; trigger: number; stop: number; target: number
  to_trigger_pct: number; risk_pct: number; reward_risk: number; rsi14: number | null; trend: string | null
  traded_value_cr: number; in_portfolio: boolean
}
export interface RadarFollowUp extends Record<string, unknown> {
  date: string; symbol: string; company: string; setup: string; setup_label: string
  trigger: number; stop: number; target: number; status: string; sessions: number; result_pct: number | null
}
export type RadarSummary = { setup: string; label: string; total: number; triggered: number; target_hit: number; stopped: number; expired: number; avg_closed_pct: number | null }
export type Radar = {
  date: string | null
  setup_types: { id: string; label: string; description: string; trigger_rule: string }[]
  setups: RadarSetup[]
  history: RadarFollowUp[]
  history_summary: RadarSummary[]
}

export type Verdict = 'Buy candidate' | 'Watch' | 'Not worth it'
export type RuleInfo = { id: string; label: string; field: string; op: string; value: unknown; points: number; group: string; rule: string }
export type Rulebook = {
  version: number | null; label: string; hash: string; source: string; meta: Record<string, string>
  verdict: { buy_min: number; watch_min: number; missing_data: 'include' | 'exclude'; archive_after_failing_days: number; max_active: number }
  total_points: number; filters: RuleInfo[]; scores: RuleInfo[]; disqualifiers: RuleInfo[]; warnings: string[]
}
export type RulesResponse = {
  rulebook: Rulebook | null; error: string | null; text: string
  versions: { version: number; hash: string; name: string; created: string }[]
  fundamentals_fields: Record<string, string>
}
export interface WatchRow extends Record<string, unknown> {
  entry_id: string; symbol: string; source: 'rules' | 'manual'; added_date: string; added_price: number | null
  added_rulebook: string; status: 'active' | 'archived'; fail_days: number | null; archived_date: string | null
  archived_reason: string | null; note: string | null; date: string | null; close: number | null; score: number | null
  score_if_complete: number | null; verdict: Verdict | null; reason: string | null; incomplete: boolean | null
  rulebook: string | null; score_change_5d: number | null; days_on_list: number; since_added_pct: number | null
  bench_since_added_pct: number | null; vs_bench_pct: number | null; company?: string | null; sector?: string | null
  claude?: ClaudeSignal | null
}
/** Claude's newest locked signal for a stock, with its grade so far. Shown beside the rule verdict; never changes the score. */
export type ClaudeSignal = {
  signal_id: string; date: string; call: 'Buy' | 'Hold' | 'Avoid' | 'Sell'; price: number
  entry: number | null; stop: number | null; target: number | null
  rule_verdict_then: Verdict | null; rule_score_then: number | null
  status: 'open' | 'graded' | null; horizon: string | null; return_pct: number | null; excess_pct: number | null
  first_hit: 'target' | 'stop' | null
}
export type WatchlistData = { date: string | null; rulebook: Rulebook; benchmark: string | null; active: WatchRow[]; archived: WatchRow[] }
export type CheckRow = { id: string; label: string; rule: string; value: unknown; status: 'pass' | 'fail' | 'missing' | 'hit' | 'clear'; group?: string; points?: number; earned?: number }
export type StockScore = {
  symbol: string; date: string; close: number; company: string; sector: string | null; score: number; score_if_complete: number
  verdict: Verdict; reason: string; passes_filters: boolean; incomplete: boolean; disqualified: boolean; rulebook: string
  breakdown: { filters: CheckRow[]; scores: CheckRow[]; disqualifiers: CheckRow[]; missing: string[] }
  history: { date: string; entry_id: string; score: number; verdict: Verdict; rulebook: string }[]
  claude?: ClaudeSignal | null
}

export type Forecast = { return_range: [number, number] | null; benchmark_range: [number, number] | null; beat_benchmark: boolean | null; confidence: number | null }
export type Signal = {
  signal_id: string; created_at: string; date: string; source: string; source_ref: string; author: string; symbol: string
  call: 'Buy' | 'Hold' | 'Avoid' | 'Sell'; entry: number | null; stop: number | null; target: number | null; price: number
  horizons: string[]; forecasts: Record<string, Forecast>; reasons: string[]; invalidation: string
  rule_score: number | null; rule_verdict: string | null; rulebook: string | null
}
export interface Grade extends Record<string, unknown> {
  signal_id: string; horizon: string; status: 'open' | 'graded'; sessions: number; sessions_needed: number
  return_pct?: number | null; benchmark_pct?: number | null; excess_pct?: number | null; in_range?: boolean | null
  call_correct?: boolean | null; beat_correct?: boolean | null; brier?: number | null; first_hit?: string | null; hit_date?: string | null
}
export type ScoreRow = { source?: string; author?: string; horizon: string; graded: number; call_correct_pct: number | null; in_range_pct: number | null
  beat_correct_pct: number | null; avg_return_pct: number | null; avg_excess_pct: number | null; brier: number | null; target_first: number; stop_first: number }
export type Change = { field: string; before: unknown; after: unknown; change: string; change_pct?: number | null; delta?: number; rebuilt?: boolean }
export type ReviewEvent = { signal_id: string; symbol: string; signal_date: string; event: string; event_date: string; changes: Change[]; note: string }
export type PatternProof = { verdict: 'proven' | 'weak' | 'unstable' | 'no edge' | 'too few' | 'untestable' | 'no data'; reason: string
  matches: number; stocks_matched?: number; start?: string; end?: string; tested_at: string; used_holdout?: boolean; untestable_fields?: string[]
  horizons?: Record<string, { n: number; avg_excess: number | null; beat_pct: number | null; base_avg_excess: number | null; base_beat_pct: number | null; t_stat: number | null }> }
export type PatternCard = { id: string; name: string; description: string; window_sessions: number; conditions: { field: string; change: string; value: unknown }[]; from_signal: string; proven: boolean; proof?: PatternProof }
export type ProveJob = { running: boolean; message: string; card: string | null; result: (PatternProof & { card: string }) | null; error: string | null }
type Outcome = { graded: number; avg_return_pct: number | null; avg_excess_pct: number | null; beat_pct: number | null; too_few: boolean }
export type JournalInsights = {
  calibration: { graded: number; stated_pct: number | null; actual_pct: number | null; gap: number | null; verdict: string
    buckets: { bucket: string; graded: number; stated_pct: number; actual_pct: number; gap: number; too_few: boolean }[] }
  score_bands: { bands: (Outcome & { horizon: string; band: string })[]; verdicts: (Outcome & { horizon: string; verdict: string })[] }
  agreement: { groups: (Outcome & { horizon: string; claude: string; rules: string; agree: boolean })[]
    disagreements: { horizon: string; graded: number; claude_right_pct: number | null; rules_right_pct: number | null; too_few: boolean }[] }
}
export type PatternMatch = { symbol: string; pattern: string; name: string; date: string; since: string; proven: boolean; watched?: boolean }
export type JournalData = { signals: Signal[]; grades: Grade[]; scorecard: ScoreRow[]; by_author: ScoreRow[]; tampered: string[]
  events: ReviewEvent[]; patterns: PatternCard[]; matches: PatternMatch[] }
export type NewsItem = { id: string; symbol: string; title: string; url: string; source: string; provider: string; published: string
  sentiment: number; sentiment_label: 'positive' | 'neutral' | 'negative'; thread_id: string; thread_size: number; sector: string | null; tracked?: boolean }
export type NewsData = { sector?: string | null; items: NewsItem[]; total?: number; tracked?: string[]; filters?: { sectors: string[]; symbols: string[] }
  stocks: { symbol: string; headlines: number; avg_sentiment: number; positive: number; negative: number; latest: string; tracked?: boolean; sector?: string | null }[]
  sectors: { sector: string; headlines: number; stocks: number; avg_sentiment: number }[]; related: { symbol: string; headlines: number; avg_sentiment: number; latest_title: string }[] }
export type NewsQuery = { scope?: 'all' | 'tracked'; sector?: string; sentiment?: string; limit?: number }
export type NewsPoll = { market_open: boolean; reason: string; every_minutes: number; in_app: boolean; hours: string; running: boolean
  last: { at?: string; fetched?: number; new?: number; alerts?: number; errors?: string[] } }
export type NewsLite = { title: string; url: string; source: string; published: string; sentiment_label: 'positive' | 'neutral' | 'negative' }
export type SignalNews = { signal_id: string; symbol: string; at: string; frozen: boolean; before: NewsLite[]; after: NewsLite[] }

export type GroupStat = { band?: string; verdict?: string; observations: number
  avg_excess_3m: number | null; avg_excess_6m: number | null; avg_excess_1y: number | null
  avg_ret_3m: number | null; avg_ret_6m: number | null; avg_ret_1y: number | null; beat_pct_1y: number | null }
export type RuleStat = { id: string; kind: string; label: string; points: number; measure: string; n_true: number; n_false: number
  missing_pct: number; avg_when_true: number | null; avg_when_false: number | null; difference: number | null; t_stat: number | null }
export type IcStat = { mean: number; months: number; positive_pct: number } | null
export type RulebookPortfolio = { months: number; top_n: number; cagr_pct: number | null; benchmark_cagr_pct: number | null
  max_drawdown_pct: number | null; monthly_hit_pct: number | null; sharpe: number | null; empty_months: number }
export type RulebookRunItem = { id: string; rulebook: string; start: string; end: string; created: string; synthetic: boolean
  cagr_pct: number | null; compare_to: string | null }
export type RulebookRun = { id: string; rulebook: string; rulebook_hash: string; start: string; end: string; month_ends: number
  stocks: number; observations: number; bands: GroupStat[]; verdicts: GroupStat[]; rules: RuleStat[]
  ic: Record<string, IcStat>; portfolio: RulebookPortfolio; notes: string[]
  curve: { date: string; picks: string; held: number; return_pct: number; equity: number; benchmark_equity: number | null }[]
  compare?: { rulebook: string; bands: GroupStat[]; verdicts: GroupStat[]; rules: RuleStat[]; ic: Record<string, IcStat>; portfolio: RulebookPortfolio } }

export type SetupCondition = { field: string; change: string; value: number | null }
export type Setup = { id?: string; name: string; description?: string; window_sessions: number; conditions: SetupCondition[]; proven?: boolean }
export type SetupHistory = { n: number; holds_up: boolean | null; direction?: 'up' | 'down' | null; cutoff?: string; split?: string; from?: string; to?: string
  recent?: { symbol: string; date: string; ret_10: number }[] } & Record<string, number | string | boolean | null | undefined | unknown[]>
export type SetupMatch = { symbol: string; sector: string; date: string; close: number; now: Record<string, unknown>; before: Record<string, unknown> }
export type SetupClosest = { symbol: string; sector: string; distance: number; changes: Record<string, number> }
export type SetupResult = { setup: Setup; date: string; stocks: number; synthetic: boolean; matches: SetupMatch[]; closest: SetupClosest[]
  history: SetupHistory; fields: Record<string, string>; notes: string[]
  source?: { symbol: string; start: string; end: string; window: number; changes: Change[] }; card?: PatternCard }
export type PatternShape = { pattern: string; label: string; direction: string; date: string
  points: { date: string; price: number }[]; neckline: { date: string; price: number }[] }
export type PatternTrack = { pattern: string; label: string; direction: string; description: string; kind: 'candle' | 'chart'; recent: boolean
  n: number; avg_10: number | null; up_pct: number | null; base_up_pct: number | null; edge_10: number | null
  all_n: number | null; all_edge_10: number | null; all_up_pct: number | null; holds_up: boolean | null }
export type StockPatterns = { symbol: string; sector: string; cutoff: string; synthetic: boolean
  marks: { date: string; pattern: string; label: string; direction: string; kind: 'candle' | 'chart' }[]; shapes: PatternShape[]; track: PatternTrack[] }
export type PatternStat = { id: string; label: string; direction: 'bullish' | 'bearish' | 'neutral'; description: string; horizon: number
  all_n: number; all_avg: number | null; all_edge: number | null; all_up_pct: number | null; all_base_up_pct: number | null; all_t: number | null
  find_n: number; find_edge: number | null; find_t: number | null; verify_n: number; verify_edge: number | null; verify_t: number | null
  edge_5: number | null; edge_10: number | null; edge_20: number | null; holds_up: boolean | null; period: { from: string; split: string; to: string } }
export type PatternHit = { symbol: string; sector: string; date: string; pattern: string; label: string; direction: string; close: number
  edge_10: number | null; up_pct: number | null; n: number | null; holds_up: boolean | null }
export type Patterns = { date: string; synthetic: boolean; cutoff: string; horizon: number; stocks: number; stats: PatternStat[]; hits: PatternHit[]; notes: string[] }
export type LookalikeStat = { avg: number | null; median: number | null; up_pct: number | null; base_avg: number | null; base_up_pct: number | null; p10: number | null; p90: number | null }
export type Lookalike = { bars: number; cutoff: string; windows_searched: number; synthetic: boolean; notes: string[]
  query: { symbol: string; end_date: string | null }; query_path: number[]; avg_path: number[]; summary: Record<string, LookalikeStat>
  matches: { symbol: string; end_date: string; distance: number; ret_5: number; ret_10: number; ret_20: number; path: number[] }[] }
export type SectorLink = { leader: string; follower: string; kind: 'follows' | 'reverses'; proven: boolean; all_n: number; all_avg: number | null
  all_hit_pct: number | null; find_n: number; find_t: number | null; verify_n: number; verify_t: number | null; verify_avg: number | null }
export type Ripple = { sector: string; excess_pct: number; z: number; direction: 'up' | 'down'
  followers: { sector: string; proven: boolean; kind: string; expected_5d_pct: number | null; hit_pct: number | null; events: number }[] }
export type RippleStats = { n: number; avg: number | null; median: number | null; hit_pct: number | null; t: number | null; worst: number | null }
export type RippleStock = { symbol: string; events: number; hit_pct: number; avg_pct: number; find_t: number; verify_avg: number }
export type RipplePattern = { id: string; leader: string; follower: string; kind: 'follows' | 'reverses'; status: 'active' | 'not active' | 'paused'
  reasons: string[]; events: number; hit_pct: number | null; avg_pct: number | null; median_pct: number | null; worst_pct: number | null; t: number | null
  find: RippleStats; verify: RippleStats; after_first_day_avg: number | null; on_up_moves: RippleStats; on_down_moves: RippleStats; path: number[]
  period: { from: string; to: string; split: string }; unseen: RippleStats; stocks: RippleStock[]
  live?: { fired: number; graded: number; hits: number; hit_pct: number | null } }
export type RippleAlert = { id: string; pattern: string; date: string; leader: string; direction: 'up' | 'down'; excess_pct: number; z: number
  follower: string; kind: string; expect: 'up' | 'down'; expected_pct: number; hit_pct: number; events: number; stocks: RippleStock[] }
export type RippleMover = { sector: string; direction: 'up' | 'down'; excess_pct: number; z: number; active: string[]; not_active: { follower: string; why: string }[] }
export type RippleLog = { id: string; pattern: string; date: string; leader: string; direction: string; follower: string; kind: string
  expect: 'up' | 'down'; expected_pct: number; outcome_pct: number | null; hit: boolean | null }
export type CorrWindow = { sessions: number; from: string; to: string; matrix: (number | null)[][]; prior: (number | null)[][] | null
  prior_from: string | null; prior_to: string | null; biggest_changes: { a: string; b: string; now: number; before: number; change: number }[] }
export type Cohesion = { sector: string; stocks: number; avg_corr_60: number | null; avg_corr_250: number | null; avg_corr_year_ago: number | null; change: number | null }
export type LeaderRow = { sector: string; leads: string[]; follows: string[]; role: 'leader' | 'follower' | 'both' | 'independent'
  next_day_links: number; avg_next_day_corr: number | null }
export type Links = { date: string | null; synthetic?: boolean; cutoff?: string; notes: string[]; proven?: number; pairs_tested?: number
  correlation?: { sectors: string[]; sessions: number; matrix: (number | null)[][] }; links?: SectorLink[]; ripples?: { date: string | null; movers: Ripple[] }
  rolling?: { sectors: string[]; windows: CorrWindow[] }; cohesion?: Cohesion[]; leaders?: LeaderRow[]; patterns?: RipplePattern[]
  today?: { date: string | null; movers: RippleMover[]; alerts: RippleAlert[] }; active?: number; log?: RippleLog[]; rules?: Record<string, number> }
export type FirstMover = { symbol: string; role: 'moves first' | 'follows' | 'no clear order'; find_lead: number | null; find_lag: number | null
  find_gap: number | null; verify_gap: number | null; find_n: number; verify_n: number }
export type SectorLinks = { sector: string; cutoff: string; synthetic: boolean; stocks_total: number
  matrix: { stocks: string[]; sessions: number; matrix: (number | null)[][]; avg_corr: number | null }
  matrix_60: { stocks: string[]; sessions: number; matrix: (number | null)[][]; avg_corr: number | null }; first_movers: FirstMover[] }
export type PairLinks = { a: string; b: string; window: number; cutoff: string; series: { date: string; corr: number | null }[]
  a_leads_b: { leader: string; follower: string; sessions?: number; band?: number | null; lags: { lag: number; corr: number | null; significant: boolean }[] } }
export type Peers = { symbol: string; sector?: string; sessions?: number; peers: { symbol: string; sector: string; same_sector: boolean; correlation: number; last_day_excess_pct: number | null }[] }

export type YtChannel = { handle: string; channel_id: string; title: string; uploads: string | null; added: string; active: boolean; pending: boolean
  videos: number; read: number; calls: number; logged: number; unmatched: number }
export type YtVideo = { video_id: string; url: string; channel_title: string | null; title: string | null; published: string | null
  minutes: number | null; via: string; status: string; error: string | null; error_detail: string | null; calls_found: number | null
  calls_logged: number | null; news_found: number | null; strategies_found: number | null; summary: string | null; processed_at: string | null }
export type YtStage = { stage: 'waiting' | 'watching' | 'reading' | 'logging' | 'done' | 'failed' | 'skipped' | 'stopped' | 'removed' | 'requeued'; detail: string; since: string }
export type YtCall = { video_id: string; n: number; channel_title: string; published: string | null; company: string; nse_symbol: string
  symbol: string | null; matched_by: string; action: string; call: string | null; entry: number | null; target: number | null; stop: number | null
  timeline: string; horizon: string; timestamp: string; reason: string; status: string; signal_id: string | null; message: string }
export type YouTube = { keys: { youtube: boolean; gemini: boolean }; settings: Record<string, string | number | boolean>
  channels: YtChannel[]; videos: YtVideo[]; calls: YtCall[]; scorecard: (ScoreRow & { author: string })[]
  strategies: { name: string; rules: string; timeframe: string; channel_title: string; video_id: string; title: string; published: string }[]
  news: { headline: string; companies: string[]; sector: string; channel_title: string; video_id: string; published: string }[]
  status_text: Record<string, string>
  job: { running: boolean; message: string; error: string | null; started_at: string | null; current: string | null; stages: Record<string, YtStage>
    asks: Record<string, 'stop' | 'remove'>; stopping: boolean
    result: { new: number; processed: number; logged: number; unmatched: number; errors: string[]; stopped: string | null
      cancelled?: string | null; stopped_videos?: number; removed_videos?: number; failed?: number; requeued?: number } | null } }

export type ChartSpec = { slug: string; name: string; direction: 'bullish' | 'bearish' | 'neutral'; description: string; source: string
  context: Record<string, unknown>; candles: Record<string, unknown>[]; saved_at?: string; error?: string }
export type ChartMatchStat = { n: number; avg: number | null; edge: number | null; up_pct: number | null; base_up_pct: number | null; p10: number | null; p90: number | null }
export type ChartMatch = { pattern: ChartSpec; matches_total: number; stocks_with_matches: number; stocks_searched: number; cutoff: string; latest: string | null
  synthetic: boolean; notes: string[]
  stats: { '5'?: ChartMatchStat; '10'?: ChartMatchStat; '20'?: ChartMatchStat; holds_up?: boolean | null
    halves?: { split: string | null; find?: { n: number; edge: number | null; t: number | null }; verify?: { n: number; edge: number | null; t: number | null } } }
  recent: { symbol: string; sector: string; date: string; close: number }[]
  history: { symbol: string; sector: string; date: string; close: number; ret_5: number | null; ret_10: number | null; ret_20: number | null }[] }

export type LabCond = { field: string; op: '>=' | '<=' | '>' | '<' | '=='; value?: number | boolean; value_field?: string }
export type LabExits = { stop_pct?: number; target_pct?: number; time_exit_trading_days?: number }
export type LabRules = { conditions: LabCond[]; sort: string; descending: boolean; exits: LabExits | null; assumptions: string[]
  cannot_test: string; checked: boolean; drafted_by?: string; updated?: string }
export type LabResult = { tested_at: string; rules_hash: string; rules_checked: boolean; synthetic: boolean; report: string
  start: string; end: string; holdout_start: string; exits: LabExits & { from_video: boolean }
  summary: { cagr_pct: number | null; total_return_pct: number | null; benchmark_cagr_pct: number | null; max_drawdown_pct: number | null
    sharpe: number | null; trades: number | null; win_rate_pct: number | null; expectancy_pct: number | null; avg_exposure_pct: number | null }
  walk_forward: { windows: { test: string; return_pct: number | null; trades: number }[]; oos: { cagr_pct: number | null; max_drawdown_pct: number | null; sharpe: number | null } | null }
  verdict: 'passed' | 'mixed' | 'failed' | 'too_few'; why: string[]; today: { date: string | null; symbols: string[]; count?: number } }
export type LabItem = { id: string; name: string; rules_text: string; timeframe: string; video_id: string; title: string | null
  channel_title: string | null; published: string | null; rules: LabRules | null; rules_words: string[]; result: LabResult | null; stale: boolean }
export type Lab = { items: LabItem[]; fields: { id: string; kind: 'num' | 'bool'; label: string }[]; ops: string[]
  verdict_text: Record<string, string>; exits: LabExits; min_trades: number; has_prices: boolean
  job: { running: boolean; id: string | null; message: string; error: string | null } }

export type Settings = Record<string, Record<string, string | number | boolean>>

export interface TrackRow {
  date: string; close: number; open: number; high: number; low: number; volume: number
  day_pct: number | null; since_tracking_pct: number | null; pnl_pct: number | null; value: number | null
  above_50dma: boolean | null; above_200dma: boolean | null; from_high_pct: number | null
  volume_x20d: number | null; notes: string
}
export interface TrackedStock {
  symbol: string; isin: string; name: string; since: string; days: number
  latest: TrackRow | null; closes: { date: string; close: number }[]
}
export interface TrackRun {
  ran_at?: string; market_date?: string; status?: 'ok' | 'partial' | 'error' | 'no_session' | 'skipped' | 'idle'
  message?: string; recorded?: string[]; errors?: Record<string, string>
}
export interface Tracking {
  stocks: TrackedStock[]; last_run: TrackRun; due: boolean; state: string; run_after: string; token: boolean
  run?: TrackRun
}

async function get<T>(path: string): Promise<T> {
  const r = await fetch(path)
  if (!r.ok) throw new Error(`${r.status} ${await r.text()}`)
  return r.json() as Promise<T>
}

async function post<T>(path: string, body: unknown): Promise<T> {
  const r = await fetch(path, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) })
  const data = await r.json()
  if (!r.ok) throw new Error(typeof data.detail === 'string' ? data.detail : JSON.stringify(data.detail))
  return data as T
}

async function put<T>(path: string, body: unknown): Promise<T> {
  const r = await fetch(path, { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) })
  const data = await r.json()
  if (!r.ok) throw new Error(typeof data.detail === 'string' ? data.detail : JSON.stringify(data.detail))
  return data as T
}

async function del(path: string): Promise<{ ok: boolean; stopping?: boolean }> {
  const r = await fetch(path, { method: 'DELETE' })
  const data = await r.json()
  if (!r.ok) throw new Error(typeof data.detail === 'string' ? data.detail : JSON.stringify(data.detail))
  return data
}

export const api = {
  status: () => get<DataStatus>('/api/status'),
  settings: () => get<Settings>('/api/settings'),
  reports: () => get<ReportListItem[]>('/api/reports'),
  stocks: (q: string) => get<StockHit[]>(`/api/stocks?q=${encodeURIComponent(q)}`),
  stock: (symbol: string) => get<StockHistory>(`/api/stocks/${encodeURIComponent(symbol)}`),
  portfolio: (asOf = '') => get<Portfolio>(`/api/portfolio?as_of=${encodeURIComponent(asOf)}`),
  uploadPortfolio: async (file: File) => {
    const body = new FormData()
    body.append('file', file)
    const r = await fetch('/api/portfolio/upload', { method: 'POST', body })
    const data = await r.json()
    if (!r.ok) throw new Error(typeof data.detail === 'string' ? data.detail : JSON.stringify(data.detail))
    return data as UploadResult
  },
  tracking: () => get<Tracking>('/api/portfolio/tracking'),
  setTracking: (symbol: string, on: boolean, isin?: string, name?: string) =>
    post<Tracking>(`/api/portfolio/tracking/${encodeURIComponent(symbol)}`, { on, isin, name }),
  runTracking: () => post<Tracking>('/api/portfolio/tracking-run', {}),
  trackHistory: (symbol: string) => get<{ symbol: string; rows: TrackRow[] }>(`/api/portfolio/tracking/${encodeURIComponent(symbol)}`),
  screener: () => get<Screener>('/api/screener'),
  sectors: () => get<SectorMap>('/api/sectors'),
  sector: (name: string) => get<SectorDetail>(`/api/sectors/${encodeURIComponent(name)}`),
  radar: () => get<Radar>('/api/radar'),
  rules: () => get<RulesResponse>('/api/rules'),
  saveRules: (text: string) => post<Rulebook>('/api/rules', { text }),
  watchlist: () => get<WatchlistData>('/api/watchlist'),
  journal: () => get<JournalData>('/api/journal'),
  journalInsights: () => get<JournalInsights>('/api/journal/insights'),
  provePattern: (id: string) => post<ProveJob>(`/api/patterns/${encodeURIComponent(id)}/prove`, {}),
  proveStatus: () => get<ProveJob>('/api/patterns/prove/status'),
  news: (symbol = '', days = 7, q: NewsQuery = {}) => get<NewsData>(`/api/news?symbol=${encodeURIComponent(symbol)}&days=${days}`
    + `&scope=${q.scope ?? 'all'}&sector=${encodeURIComponent(q.sector ?? '')}&sentiment=${q.sentiment ?? ''}&limit=${q.limit ?? 200}`),
  newsPoll: () => get<NewsPoll>('/api/news/poll'),
  signalNews: (id: string) => get<SignalNews>(`/api/journal/${encodeURIComponent(id)}/news`),
  fetchNews: (mode: 'full' | 'quick' = 'full') => post<{ symbols: number; universe?: number; fetched: number; new: number; errors: string[] }>(`/api/news/fetch?mode=${mode}`, {}),
  watchStock: (symbol: string) => get<StockScore>(`/api/watchlist/${encodeURIComponent(symbol)}`),
  watchAdd: (symbol: string, note = '') => post<WatchRow>('/api/watchlist', { symbol, note }),
  watchDrop: (symbol: string) => post<{ ok: boolean }>(`/api/watchlist/${encodeURIComponent(symbol)}/drop`, {}),
  watchUpdate: () => post<{ date: string | null; added: string[]; archived: string[]; active: number; rulebook: string }>('/api/watchlist/update', {}),
  providers: () => get<Providers>('/api/providers'),
  quality: () => get<Quality>('/api/quality'),
  qualityRows: (status: string, symbol: string) =>
    get<QualityRow[]>(`/api/quality/rows?status=${encodeURIComponent(status)}&symbol=${encodeURIComponent(symbol)}`),
  report: (id: string) => get<Summary>(`/api/reports/${encodeURIComponent(id)}`),
  compareReport: (id: string) => get<CompareSummary>(`/api/reports/${encodeURIComponent(id)}`),
  curves: (id: string) => get<CompareCurves>(`/api/reports/${encodeURIComponent(id)}/curves`),
  strategies: () => get<Strategies>('/api/strategies'),
  compareStatus: () => get<CompareJob>('/api/compare/status'),
  patterns: (demo: boolean) => get<Patterns>(`/api/patterns?demo=${demo}`),
  stockPatterns: (symbol: string, demo = false, bars = 250) => get<StockPatterns>(`/api/patterns/stock/${encodeURIComponent(symbol)}?demo=${demo}&bars=${bars}`),
  setupFromEvent: (symbol: string, start: string, end: string, demo: boolean) =>
    get<SetupResult>(`/api/setups/event?symbol=${encodeURIComponent(symbol)}&start=${start}&end=${end}&demo=${demo}`),
  setupScan: (setup: Setup, demo: boolean) => post<SetupResult>('/api/setups/scan', { setup, demo }),
  setupSave: (setup: Setup, save_id: string) => post<PatternCard>('/api/setups/save', { setup, save_id, demo: false }),
  setupCards: () => get<PatternCard[]>('/api/setups/cards'),
  setupCard: (id: string, demo: boolean) => get<SetupResult>(`/api/setups/card/${encodeURIComponent(id)}?demo=${demo}`),
  lookalike: (symbol: string, bars: number, date: string, demo: boolean) =>
    get<Lookalike>(`/api/lookalike?symbol=${encodeURIComponent(symbol)}&bars=${bars}&demo=${demo}${date ? `&date=${date}` : ''}`),
  lookalikeCsv: (text: string, bars: number, demo: boolean) => post<Lookalike>('/api/lookalike', { text, bars, demo }),
  chartPatterns: () => get<ChartSpec[]>('/api/chart-patterns'),
  saveChartPattern: (text: string) => post<ChartSpec>('/api/chart-patterns', { text }),
  deleteChartPattern: (slug: string) => del(`/api/chart-patterns/${encodeURIComponent(slug)}`),
  chartPatternMatches: (slug: string, demo: boolean) => get<ChartMatch>(`/api/chart-patterns/${encodeURIComponent(slug)}/matches?demo=${demo}`),
  links: (demo: boolean) => get<Links>(`/api/links?demo=${demo}`),
  sectorLinks: (name: string, demo: boolean) => get<SectorLinks>(`/api/links/sector?name=${encodeURIComponent(name)}&demo=${demo}`),
  pairLinks: (a: string, b: string, window: number, demo: boolean) =>
    get<PairLinks>(`/api/links/pair?a=${encodeURIComponent(a)}&b=${encodeURIComponent(b)}&window=${window}&demo=${demo}`),
  peers: (symbol: string, demo: boolean) => get<Peers>(`/api/links/peers/${encodeURIComponent(symbol)}?demo=${demo}`),
  youtube: () => get<YouTube>('/api/youtube'),
  ytAddChannel: (handle: string) => post<YtChannel>('/api/youtube/channels', { handle }),
  ytPauseChannel: (id: string) => post<{ ok: boolean }>(`/api/youtube/channels/${encodeURIComponent(id)}/pause`, {}),
  ytResumeChannel: (id: string) => post<{ ok: boolean }>(`/api/youtube/channels/${encodeURIComponent(id)}/resume`, {}),
  ytRemoveChannel: (id: string) => del(`/api/youtube/channels/${encodeURIComponent(id)}`),
  ytAddVideos: (url: string, channel: string) => post<{ added: string[]; already: string[]; errors: string[] }>('/api/youtube/videos', { url, channel: channel || null }),
  ytRemoveVideo: (id: string) => del(`/api/youtube/videos/${encodeURIComponent(id)}`),
  ytRetryVideo: (id: string) => post<{ ok: boolean }>(`/api/youtube/videos/${encodeURIComponent(id)}/retry`, {}),
  ytAlias: (name: string, symbol: string) => post<{ ok: boolean }>('/api/youtube/aliases', { name, symbol }),
  ytRun: () => post<YouTube['job']>('/api/youtube/run', {}),
  ytStopRun: () => post<YouTube['job']>('/api/youtube/stop', {}),
  ytStopVideo: (id: string) => post<{ ok: boolean; stopping: boolean }>(`/api/youtube/videos/${encodeURIComponent(id)}/stop`, {}),
  ytLab: () => get<Lab>('/api/youtube/lab'),
  ytLabDraft: (id: string) => post<LabRules>(`/api/youtube/lab/${encodeURIComponent(id)}/draft`, {}),
  ytLabSave: (id: string, rules: Partial<LabRules>) => put<LabRules>(`/api/youtube/lab/${encodeURIComponent(id)}`, rules),
  ytLabTest: (id: string, demo: boolean) => post<Lab['job']>(`/api/youtube/lab/${encodeURIComponent(id)}/test`, { demo }),
  ytRetryFailed: () => post<{ requeued: number }>('/api/youtube/videos/retry-failed', {}),
  rulebookTests: () => get<RulebookRunItem[]>('/api/rulebook-tests'),
  rulebookTest: (id: string) => get<RulebookRun>(`/api/rulebook-tests/${encodeURIComponent(id)}`),
  rulebookTestStatus: () => get<CompareJob>('/api/rulebook-tests/status'),
  startRulebookTest: (body: { start: string; end: string; universe: 'pit' | 'current'; demo: boolean; use_holdout: boolean
    top_n: number; compare_text: string | null }) => post<CompareJob>('/api/rulebook-tests', body),
  startCompare: async (body: { start: string; end: string; universe: 'pit' | 'current'; demo: boolean; use_holdout: boolean }) => {
    const r = await fetch('/api/compare', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) })
    const data = await r.json()
    if (!r.ok) throw new Error(typeof data.detail === 'string' ? data.detail : JSON.stringify(data.detail))
    return data as CompareJob
  },
  equity: (id: string) => get<EquityPoint[]>(`/api/reports/${encodeURIComponent(id)}/equity`),
  trades: (id: string) => get<Trade[]>(`/api/reports/${encodeURIComponent(id)}/trades`),
  runBacktest: async (body: { start: string; end: string; universe: 'pit' | 'current'; demo: boolean; strategy: string; use_holdout: boolean }) => {
    const r = await fetch('/api/backtests', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    })
    const data = await r.json()
    if (!r.ok) throw new Error(typeof data.detail === 'string' ? data.detail : JSON.stringify(data.detail))
    return data as { id: string }
  },
}
