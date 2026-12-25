// Typed client for the paper desk, alerts, market breadth, explorer, practice and Monte Carlo
// endpoints (src/tradeos/api_extra.py). The paper desk is a simulation: nothing reaches a broker.

import type { ScreenCondition, ScreenPreset } from './api'
export type ScreenField = { id: string; kind: 'num' | 'bool'; label: string; crossable: boolean; group?: string }

async function get<T>(path: string): Promise<T> {
  const r = await fetch(path)
  const data = await r.json()
  if (!r.ok) throw new Error(typeof data.detail === 'string' ? data.detail : JSON.stringify(data.detail))
  return data as T
}
async function post<T>(path: string, body: unknown): Promise<T> {
  const r = await fetch(path, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) })
  const data = await r.json()
  if (!r.ok) throw new Error(typeof data.detail === 'string' ? data.detail : JSON.stringify(data.detail))
  return data as T
}

// ---- paper desk ------------------------------------------------------------------------------
export type DeskCheck = { check: string; ok: boolean; detail: string }
export type BuyPreview = {
  symbol: string; date: string; checks: DeskCheck[]; ok: boolean; sector?: string; last_close?: number; est_price?: number
  est_qty?: number; est_value?: number; est_stop?: number; est_target?: number; time_exit_sessions?: number; equity?: number
  size_mode?: 'equal' | 'risk'; risk_per_trade_pct?: number; est_loss_at_stop?: number
}

export type TmVerdict = { label: string; tone: 'good' | 'bad' | 'neutral'; edge_points: number | null }
export type TimeMachineReq = { symbol: string; entry?: number; stop_pct?: number; target_pct?: number; horizon?: number; as_of?: string }
export type TimeMachine = {
  symbol: string; as_of: string; last_close: number; entry: number; stop: number; target: number
  stop_pct: number; target_pct: number; horizon: number; reward_risk: number; runs: number; seed: number
  pool: { sessions: number; from: string; to: string; block: number }
  odds: { target_first_pct: number; stop_first_pct: number; neither_pct: number; green_pct: number; win_of_decided_pct: number | null; gap_fills_pct: number }
  breakeven_win_pct: number; verdict: TmVerdict
  returns: { avg_pct: number; avg_r: number; avg_days: number; p5_pct: number; p25_pct: number; p50_pct: number; p75_pct: number; p95_pct: number }
  r_histogram: { from_r: number; to_r: number; count: number }[]
  recent: { date: string; open: number; high: number; low: number; close: number; volume: number | null }[]
  fan: { day: number; date: string; p5: number; p25: number; p50: number; p75: number; p95: number }[]
  history: { tries: number; independent_about?: number; target_pct?: number; stop_pct?: number; time_pct?: number; win_of_decided_pct?: number | null; avg_return_pct?: number; green_pct?: number; from?: string; to?: string | null }
  history_verdict: TmVerdict | null
  notes: string[]
}
export type MoodTestRow = { gate: string; blocked_evenings: number; report: string; cagr_pct: number | null; sharpe: number | null
  max_drawdown_pct: number | null; trades: number | null; win_rate_pct: number | null; total_return_pct: number | null }
export type Mood = {
  date: string | null; mood: 'good' | 'caution' | 'weak' | 'unknown'; gate: 'off' | 'weak' | 'caution'; blocked: boolean
  index_label: string | null; index_close: number | null; index_sma: number | null; index_up: boolean | null; index_sma_days: number
  above_200d_pct: number | null; breadth_min: number; breadth_ok: boolean | null; stocks: number
  days_by_mood: Record<string, number>; series: { date: string; mood: string; above_200d_pct: number | null }[]
  last_test: { tested_at: string; start: string; end: string; strategy: string; synthetic: boolean; rows: MoodTestRow[] } | null
}
export type StockLevel = { price: number; touches: number; last_touch: string; kind: 'support' | 'resistance'; distance_pct: number; strength: number }
export type Levels = { symbol: string; date: string | null; close: number | null; levels: StockLevel[]; support: StockLevel | null
  resistance: StockLevel | null; stop: number | null }
export type PaperOrder = {
  id: string; side: 'buy' | 'sell'; symbol: string; placed: string; placed_at: string; source: string; note: string
  status: 'pending' | 'filled' | 'rejected' | 'cancelled'; reason: string; fill_date?: string; fill_price?: number; qty?: number
  position_id?: string; est_qty?: number; fills_on?: string; waiting_for?: string
}
export type PaperHold = { date: string; price_date: string; recorded_close: number; stored_close: number; factor: number; unadjusted_pct: number; kind?: 'jump' }
export type ActionListed = { symbol: string; ex_date: string; kind: string; value: number | null; source: string; problem: string }
export type ActionEntry = { id: string; symbol: string; kind: string; ex_date: string; books: string[]; source: string; ratio?: number; amount?: number; cost_pct?: number; new_symbol?: string }
export type ActionsData = { listed: ActionListed[]; entered: ActionEntry[] }
export type DividendDue = { event: string; symbol: string; ex_date: string; per_share: number; amount: number; source: string }
export type Accounting = { source: 'events' | 'desk'; clean: boolean | null; text: string; dividends: number | null; receivable: number | null; due: DividendDue[] }
export type PaperPosition = {
  id: string; symbol: string; company: string; sector: string; source: string; note: string; qty: number
  entry_date: string; entry_price: number; buy_cost: number; stop: number; target: number; days_held: number; last_close: number
  status: 'open' | 'closed'; value?: number; hold?: PaperHold; waiting_for?: string; waiting_note?: string; stopped_since?: string; renamed_to?: string; if_half?: number; if_nothing?: number; recorded_late?: boolean; unrealised?: number; unrealised_pct?: number; to_stop_pct?: number; to_target_pct?: number
  sessions_left?: number; weight_pct?: number | null; exit_date?: string; exit_price?: number; exit_reason?: string; pnl?: number; pnl_pct?: number
}
export type DeskStats = {
  trades: number; win_rate_pct?: number; avg_win_pct?: number | null; avg_loss_pct?: number | null; expectancy_pct?: number
  profit_factor?: number | null; realised_pnl?: number; avg_days_held?: number; exit_reasons?: Record<string, number>
}
export type Desk = {
  as_of: string; started: string; capital: number; cash: number; equity: number; invested: number; total_return_pct: number
  benchmark_return_pct: number | null; max_drawdown_pct: number
  rules: { max_positions: number; stop_pct: number; target_pct: number; max_sector_weight: number; time_exit_days: number; slippage_bps: number }
  accounting?: Accounting; positions: PaperPosition[]; pending: PaperOrder[]; orders: PaperOrder[]; closed: PaperPosition[]; stats: DeskStats
  sectors: { sector: string; value: number; weight_pct: number }[]
  equity_curve: { date: string; equity: number; cash: number; invested: number; benchmark?: number | null; drawdown_pct: number }[]
  events: { id: string; date: string; kind: string; symbol: string; text: string }[]
}

// ---- alerts --------------------------------------------------------------------------------
export type AlertRule = {
  id: string; kind: string; symbol?: string; level?: number; pct?: number; ratio?: number; screen?: string; note: string
  active: boolean; created: string; text: string
}
export type AlertsData = {
  rules: AlertRule[]; settings: Record<string, boolean>
  kinds: { id: string; label: string }[]; screens: { id: string; label: string }[]
}
export type InboxItem = {
  id: string; date: string; kind: string; symbol: string | null; title: string; detail: string; source: string; read: boolean; created: string
}

// ---- market --------------------------------------------------------------------------------
export type BreadthPoint = {
  date: string; advancers: number; decliners: number; unchanged: number; above_50d_pct: number | null; above_200d_pct: number | null
  new_highs: number; new_lows: number; has_52w: number; ad_net: number; ad_line: number; ad_ratio: number | null; up_pct: number | null
}
export type Mover = { symbol: string; company: string; sector: string | null; close: number; day_pct: number | null; volume_ratio: number | null; ret_1m: number | null }
export type Breadth = {
  date: string | null; universe?: number; series: BreadthPoint[]
  today: (BreadthPoint & { above_50d_week_ago: number | null; above_200d_week_ago: number | null; reading: string }) | null
  movers?: { gainers?: Mover[]; losers?: Mover[]; volume?: Mover[] }
}
export type HeatStock = { symbol: string; company: string; value: number; ret: number | null; close: number }
export type Heatmap = { date: string | null; period?: string; label?: string; sectors: { sector: string; value: number; ret: number | null; stocks: HeatStock[] }[] }

// ---- explorer ------------------------------------------------------------------------------
export type Cond = { field: string; op: '>=' | '<=' | '=='; value: number | boolean }
export type ExploreFields = { fields: { id: string; label: string }[]; examples: { label: string; conditions: Cond[] }[]; sectors: string[] }
export type ExploreSummary = {
  horizon: number; event_n: number; event_mean: number | null; event_median: number | null; event_up_pct: number | null
  event_p10: number | null; event_p90: number | null; base_n: number; base_mean: number | null; base_up_pct: number | null; edge: number | null
}
export type ExploreResult = {
  conditions: (Cond & { label: string })[]; start: string; end: string; stocks: number; matches_before_cooldown: number
  events: number; cooldown: number; summary: ExploreSummary[]
  first_hit: { stop_pct: number; target_pct: number; window: number; target: number; stop: number; neither: number; open: number; target_first_pct: number | null }
  by_year: { year: number; events: number; mean_20: number | null; up_pct_20: number | null }[]
  histogram: { from: number; to: number; count: number }[]
  recent: Record<string, string | number | null>[]
  notes: string[]; small_sample: boolean
}
export type Season = {
  label: string; first: string; last: string; note: string
  years: (Record<string, number | null | string[]> & { year: number; year_ret: number; partial: string[] })[]
  months: { month: string; years: number; avg: number | null; median: number | null; up_pct: number | null; best: number | null; worst: number | null }[]
}
export type CompareRow = {
  symbol: string; company: string; sector: string; close: number; total_return_pct: number; cagr_pct: number | null
  volatility_pct: number | null; max_drawdown_pct: number; current_drawdown_pct: number; best_day_pct: number | null; worst_day_pct: number | null
  avg_delivery_20d: number | null; rsi14: number | null; trend: string | null; from_52w_high_pct: number | null
  ret_1m: number | null; ret_3m: number | null; ret_1y: number | null; score?: number | null; verdict?: string | null
}
export type StockCompare = {
  symbols: string[]; period: string; start: string; end: string; benchmark: string | null; rows: CompareRow[]
  series: Record<string, number | string | null>[]; correlation: Record<string, number | string>[] | null
}

// ---- replay --------------------------------------------------------------------------------
export type ReplayBar = {
  n: number; date: string | null; open: number; high: number; low: number; close: number; volume: number
  sma50: number | null; sma200: number | null; rsi14: number | null; future: boolean
}
export type Hand = {
  id: string; status: 'open' | 'revealed'; blind: boolean; steps: number; can_step: boolean; bars: ReplayBar[]
  call: { action: 'buy' | 'avoid'; stop_pct: number; target_pct: number; note: string; date: string } | null
  result: { outcome: string; entry?: number; exit?: number; sessions?: number; return_pct?: number; correct: boolean | null; buy_return_pct: number | null } | null
  rules: { stop_pct: number; target_pct: number; time_exit: number }
  symbol?: string; company?: string; sector?: string; cursor?: string; start_date?: string
}
export type ReplayScore = {
  hands: number; buys?: number; avoids?: number; buy_win_pct?: number | null; avoid_correct_pct?: number | null
  your_avg_buy_pct?: number | null; baseline_avg_pct?: number | null; skill_pct?: number | null; note?: string
  recent: { id: string; symbol: string; date: string; action: string; outcome: string; return_pct: number; correct: boolean | null }[]
}

// ---- Monte Carlo ---------------------------------------------------------------------------
type Pcts = { p5: number; p25: number; p50: number; p75: number; p95: number }
export type MonteCarlo = {
  trades: number; note?: string; runs?: number; seed?: number; position_weight?: number
  actual?: { return_pct: number; max_drawdown_pct: number }; reshuffle_drawdown?: Pcts; deeper_drawdown_pct?: number
  bootstrap_return?: Pcts; bootstrap_drawdown?: Pcts; loss_chance_pct?: number
  histogram?: { from: number; to: number; count: number }[]; notes?: string[]
}

// ---- is it working ----------------------------------------------------------------------------
export type HealthState = 'ok' | 'warn' | 'bad' | 'unknown'
export type HealthCheck = { key: string; label: string; state: HealthState; detail: string; fix: string }
export type PriceChange = { changed_at: string; symbol: string; date: string; kind: string; field: string; old: number; new: number; days: number }
export type SystemStatus = { checked_at: string; state: HealthState; bad: number; warn: number; checks: HealthCheck[]; price_changes: PriceChange[] }

// ---- what data is here --------------------------------------------------------------------------
export type SetupItem = { key: string; label: string; state: 'have' | 'partial' | 'missing'; detail: string; without: string; how: string }
export type SetupFile = { file: string; kind: string | null; label: string; ok: boolean; text: string }

export const api2 = {
  setup: () => get<{ items: SetupItem[] }>('/api/setup'),
  setupFiles: async (files: File[]) => {
    const body = new FormData()
    files.forEach((f) => body.append('files', f))
    const r = await fetch('/api/setup/files', { method: 'POST', body })
    const data = await r.json()
    if (!r.ok) throw new Error(typeof data.detail === 'string' ? data.detail : JSON.stringify(data.detail))
    return data as { files: SetupFile[] }
  },
  system: () => get<SystemStatus>('/api/system'),
  desk: () => get<Desk>('/api/paper'),
  regime: () => get<Mood>('/api/regime'),
  levels: (symbol: string) => get<Levels>(`/api/levels/${encodeURIComponent(symbol)}`),
  timeMachine: (req: TimeMachineReq) => post<TimeMachine>('/api/time-machine', req),
  previewBuy: (symbol: string) => get<BuyPreview>(`/api/paper/preview/${encodeURIComponent(symbol)}`),
  paperBuy: (symbol: string, source = 'manual', note = '', ignore_stale = false) => post<PaperOrder & { preview: BuyPreview }>('/api/paper/buy', { symbol, source, note, ignore_stale }),
  paperResolve: (id: string, body: { action: 'split' | 'correction' | 'real'; shares_per_share?: number; ex_date?: string }) =>
    post<PaperPosition>(`/api/paper/positions/${encodeURIComponent(id)}/resolve`, body),
  actions: (symbols: string[]) => get<ActionsData>(`/api/actions?symbols=${encodeURIComponent(symbols.join(','))}`),
  addAction: (body: Record<string, unknown>) => post<ActionEntry>('/api/actions', body),
  dropAction: (id: string) => post<ActionEntry>(`/api/actions/${encodeURIComponent(id)}/drop`, {}),
  paperDividendPaid: (event: string, body: { amount: number; date: string }) => post<DividendDue>(`/api/paper/dividends/${encodeURIComponent(event)}/paid`, body),
  paperSettle: (id: string, body: { price: number; date: string; why: string }) =>
    post<PaperPosition>(`/api/paper/positions/${encodeURIComponent(id)}/settle`, body),
  paperNoTrade: (id: string) => post<PaperPosition>(`/api/paper/positions/${encodeURIComponent(id)}/no-trade`, {}),
  paperSell: (position: string, note = '') => post<PaperOrder>('/api/paper/sell', { position, note }),
  paperCancel: (id: string) => post<PaperOrder>(`/api/paper/orders/${encodeURIComponent(id)}/cancel`, {}),
  alerts: () => get<AlertsData>('/api/alerts'),
  addAlert: (body: Record<string, unknown>) => post<AlertRule>('/api/alerts', body),
  toggleAlert: (id: string, active: boolean) => post<{ ok: boolean }>(`/api/alerts/${encodeURIComponent(id)}/toggle`, { active }),
  dropAlert: (id: string) => post<{ ok: boolean }>(`/api/alerts/${encodeURIComponent(id)}/drop`, {}),
  inbox: () => get<{ unread: number; items: InboxItem[] }>('/api/inbox'),
  markRead: (ids: string[] | null) => post<{ marked: number }>('/api/inbox/read', { ids }),
  checkInbox: () => post<{ new: number; unread: number }>('/api/inbox/check', {}),
  breadth: () => get<Breadth>('/api/breadth'),
  heatmap: (period: string) => get<Heatmap>(`/api/heatmap?period=${period}`),
  exploreFields: () => get<ExploreFields>('/api/explore/fields'),
  explore: (body: Record<string, unknown>) => post<ExploreResult>('/api/explore', body),
  seasonality: (symbol: string, sector: string) =>
    get<Season>(`/api/seasonality?${symbol ? `symbol=${encodeURIComponent(symbol)}` : ''}${sector ? `&sector=${encodeURIComponent(sector)}` : ''}`),
  compareStocks: (symbols: string[], period: string) =>
    get<StockCompare>(`/api/compare-stocks?symbols=${encodeURIComponent(symbols.join(','))}&period=${period}`),
  replayHome: () => get<{ open_hand: string | null; scorecard: ReplayScore }>('/api/replay'),
  deal: (symbol: string | null, blind: boolean) => post<Hand>('/api/replay/deal', { symbol, blind }),
  hand: (id: string) => get<Hand>(`/api/replay/${encodeURIComponent(id)}`),
  step: (id: string, n: number) => post<Hand>(`/api/replay/${encodeURIComponent(id)}/step`, { n }),
  call: (id: string, body: { action: 'buy' | 'avoid'; stop_pct?: number; target_pct?: number; note?: string }) =>
    post<Hand>(`/api/replay/${encodeURIComponent(id)}/call`, body),
  monteCarlo: (reportId: string) => get<MonteCarlo>(`/api/reports/${encodeURIComponent(reportId)}/montecarlo`),
  screenFields: () => get<ScreenField[]>('/api/screens/fields'),
  saveScreen: (body: { id: string; label: string; description: string; conditions: ScreenCondition[]; sort: string; descending: boolean }) =>
    post<ScreenPreset>('/api/screens', body),
  dropScreen: (id: string) => post<{ ok: boolean }>(`/api/screens/${encodeURIComponent(id)}/drop`, {}),
}

// ---- buy verdict (Stock lookup) ---------------------------------------------------------------
export type VerdictKey = 'strong_buy' | 'buy' | 'wait' | 'sell' | 'strong_sell' | 'none'
export type VerdictCheck = { group: string; label: string; points: number; weight: number; signal: 'bullish' | 'bearish' | 'neutral'; reading: string }
export type VerdictStats = { n: number; avg: number | null; up_pct: number | null }
export type TradePlan = { entry: number; entry_note: string; stop: number; stop_note: string; stop_pct: number
  target_1: number | null; target_1_note: string | null; target_2: number; target_2_note: string; reward_risk: number | null; sell_when: string[] }
export type ChartVerdict = { symbol: string; date: string | null; close: number | null; trend: string | null; score: number | null
  verdict: VerdictKey; label: string; bullish: number; bearish: number; neutral: number
  groups: { group: string; points: number; weight: number; score: number | null }[]; checks: VerdictCheck[]
  plan: TradePlan | Record<string, never>
  history: { horizon: number; step: number; from: string; all: VerdictStats; buy: VerdictStats; wait: VerdictStats; sell: VerdictStats; note: string } | null }
export type BuyRule = { field: string; op: ScreenCondition['op']; value: number | boolean | string; weight: number; must: boolean; label?: string | null }
export type BuyRuleSet = { id: string; label: string; description: string; buy_at: number; starter: boolean; rules?: BuyRule[] }
export type RuleResult = BuyRule & { text: string; status: 'pass' | 'fail' | 'missing'; now: number | boolean | string | null
  target: number | null; gap: number | null; gap_pct: number | null; field_label: string }
export type RuleVerdict = { set: Omit<BuyRuleSet, 'rules'>; percent: number; buy_at: number; verdict: 'buy' | 'wait'; label: string; reason: string
  passed: number; total: number; missing: number; rules: RuleResult[]; next: string[] }
export type StockVerdict = { symbol: string; date: string | null; chart: ChartVerdict; rules: RuleVerdict | null; sets: BuyRuleSet[] }

export const verdictApi = {
  get: (symbol: string, rules?: string) =>
    get<StockVerdict>(`/api/verdict/${encodeURIComponent(symbol)}${rules ? `?rules=${encodeURIComponent(rules)}` : ''}`),
  check: (symbol: string, draft: { label: string; buy_at: number; rules: BuyRule[] }) => post<RuleVerdict>('/api/verdict/check', { symbol, draft }),
  sets: () => get<(BuyRuleSet & { rules: BuyRule[] })[]>('/api/buy-rules'),
  save: (body: { id: string; label: string; description: string; buy_at: number; rules: BuyRule[] }) => post<BuyRuleSet>('/api/buy-rules', body),
  drop: (id: string) => post<{ ok: boolean }>(`/api/buy-rules/${encodeURIComponent(id)}/drop`, {}),
}
