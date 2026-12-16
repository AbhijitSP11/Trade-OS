// Typed client for deep research (src/tradeos/api_deep.py): company PDFs per stock, the pages kept,
// and the verdicts Gemini wrote from them.

async function call<T>(path: string, init?: RequestInit): Promise<T> {
  const r = await fetch(path, init)
  const data = await r.json().catch(() => ({ detail: `${r.status} ${r.statusText}` }))
  if (!r.ok) throw new Error(typeof data.detail === 'string' ? data.detail : JSON.stringify(data.detail))
  return data as T
}

export type DeepKind = 'annual_report' | 'transcript' | 'presentation' | 'rating' | 'other'
export type DeepDoc = {
  id: string; name: string; kind: DeepKind; period: string; pages: number; bytes: number; scanned: boolean; added: string
  kept_pages: number[]; kept_chars: number; sections: { key: string; label: string; pages: number[] }[]
  audit_flags: { text: string; page: number }[]; pick_note: string
}
export type Cite = { label: string; doc_id?: string | null; page?: number | null; ok: boolean }
type Cited = { cite: string; cites: Cite[] }
export type DTable = { title: string; columns: string[]; rows: (string | number | null)[][]; note: string; peers?: { columns: string[]; rows: (string | number | null)[][] } }
export type Quote = { quote: string; cite: string; cites: Cite[]; status: 'page' | 'nearby' | 'not_found' | 'unchecked'; page: number | null }
export type DeepSection = {
  key: string; title: string; analysis: string; words: number; min_words: number
  key_points: ({ point: string } & Cited)[]; quotes: Quote[]
  [extra: string]: unknown
}
export type Scenario = { case: string; must_happen: string; signposts: string }
export type DeepJob = { running: boolean; step: number; total: number; text: string; started: string; finished?: string; error: string | null; report_id: string | null }
export type DeepReport = {
  id: string; symbol: string; created: string; model: string
  version?: number; executive_summary?: string; thesis?: Record<'bull' | 'base' | 'bear', Scenario>
  horizon?: Record<'3m' | '6m' | '12m', string>; sections?: DeepSection[]; tables?: Record<string, DTable>
  quotes_checked?: { total: number; verified: number; not_found: number }; models_used?: string[]; model_notes?: string[]; calls?: number
  verdict: 'buy' | 'hold' | 'avoid'; confidence: 'low' | 'medium' | 'high'; one_line: string; summary: string
  for: ({ point: string } & Cited)[]; against: ({ point: string } & Cited)[]
  guidance: ({ metric: string; target: string; period: string; said_in: string } & Cited)[]
  promises: ({ promise: string; made_in: string; due: string; status: 'kept' | 'partly' | 'missed' | 'too_early' | 'unclear'; evidence: string } & Cited)[]
  red_flags: ({ area: string; severity: 'high' | 'medium' | 'low'; detail: string } & Cited)[]
  numbers_vs_words: ({ claim: string; numbers_say: string; match: 'yes' | 'partly' | 'no' } & Cited)[]
  segments: ({ name: string; note: string } & Cited)[]
  outlook: Record<'demand' | 'margins' | 'capex' | 'order_book' | 'debt', string>
  tone: { label: string; evidence: string } & Cited
  catalysts: ({ event: string; when: string } & Cited)[]
  risks: ({ risk: string } & Cited)[]
  watch_next: string[]; missing: string[]
  promise_score: { kept: number; partly: number; missed: number; too_early: number; unclear: number; judged: number; kept_pct: number | null }
  unchecked_cites: number
  docs: { label: string; id: string; kind: DeepKind; period: string; name: string; pages: number[]; of_pages: number; inline: boolean; trimmed: boolean }[]
  skipped: { id: string; name: string; why: string }[]
  earlier_used: number; tokens: { in?: number; out?: number }; had_numbers: boolean
  context: { date?: string; close?: number; rule_score?: number; rule_verdict?: string; company?: string; sector?: string }
}
export type DeepReportRow = { id: string; created: string; verdict: DeepReport['verdict']; confidence: string; one_line: string; docs: number; model: string }
export type DeepHome = {
  stocks: { symbol: string; docs: number; reports: number; verdict: DeepReport['verdict'] | null; created: string | null; one_line: string }[]
  kinds: { id: DeepKind; label: string }[]
  guide: { kind: DeepKind; label: string; need: 'must' | 'should' | 'nice'; why: string; where: string }[]
  gemini_key: boolean; model: string; running: string[]; prefer_pro: boolean; fallback_model: string
}
export type DeepStock = {
  symbol: string; docs: DeepDoc[]; reports: DeepReportRow[]; latest: DeepReport | null; running: boolean; job: DeepJob | null
  plan: { docs: { label: string; id: string; pages: number[]; chars: number; inline: boolean; trimmed: boolean }[]; skipped: { id: string; name: string; why: string }[]; chars: number }
}

const json = (body: unknown): RequestInit => ({ method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) })

export const deepApi = {
  home: () => call<DeepHome>('/api/deep'),
  stock: (s: string) => call<DeepStock>(`/api/deep/${encodeURIComponent(s)}`),
  add: (s: string, file: File, kind = '', period = '') => {
    const f = new FormData()
    f.append('file', file); f.append('kind', kind); f.append('period', period)
    return call<DeepDoc>(`/api/deep/${encodeURIComponent(s)}/docs`, { method: 'POST', body: f })
  },
  update: (s: string, id: string, patch: { kind?: string; period?: string }) => call<DeepDoc>(`/api/deep/${encodeURIComponent(s)}/docs/${id}`, json(patch)),
  remove: (s: string, id: string) => call<{ removed: string }>(`/api/deep/${encodeURIComponent(s)}/docs/${id}`, { method: 'DELETE' }),
  run: (s: string) => call<DeepJob>(`/api/deep/${encodeURIComponent(s)}/run`, { method: 'POST' }),
  packUrl: (s: string) => `/api/deep/${encodeURIComponent(s)}/pack`,
  report: (s: string, id: string) => call<DeepReport>(`/api/deep/${encodeURIComponent(s)}/reports/${id}`),
  fileUrl: (s: string, id: string, page?: number | null) => `/api/deep/${encodeURIComponent(s)}/docs/${id}/file${page ? `#page=${page}` : ''}`,
}
