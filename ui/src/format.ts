const inr = new Intl.NumberFormat('en-IN', { maximumFractionDigits: 0 })

export const rupees = (v: number | null | undefined) => (v == null ? '–' : `₹${inr.format(v)}`)

export const lakhs = (v: number | null | undefined) => {
  if (v == null) return '–'
  if (Math.abs(v) >= 1e7) return `₹${(v / 1e7).toFixed(2)} Cr`
  return `₹${(v / 1e5).toFixed(2)} L`
}

export const pct = (v: number | null | undefined, digits = 1, sign = false) =>
  v == null ? '–' : `${sign && v > 0 ? '+' : ''}${v.toFixed(digits)}%`

export const num = (v: number | null | undefined, digits = 2) => (v == null ? '–' : v.toFixed(digits))

export const signClass = (v: number | null | undefined) => (v == null || v === 0 ? '' : v > 0 ? 'is-ok' : 'is-bad')

export const EXIT_LABELS: Record<string, string> = {
  target: 'Target hit',
  target_gap: 'Gapped above target',
  stop: 'Stop hit',
  stop_gap: 'Gapped below stop',
  time: '40-day time exit',
  data_end: 'Data ended',
  end_of_test: 'Still open at end',
}

export const EXIT_TONE: Record<string, 'ok' | 'bad' | 'cool' | 'muted'> = {
  target: 'ok', target_gap: 'ok', stop: 'bad', stop_gap: 'bad', time: 'cool', data_end: 'muted', end_of_test: 'muted',
}

const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec']

/** 2026-12-15 -> 15 Dec 2026 (or 15 Dec when short). Anything else is returned as given. */
export const fmtDate = (v: string | null | undefined, short = false) => {
  if (!v) return '–'
  const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(v)
  if (!m) return v
  return `${Number(m[3])} ${MONTHS[Number(m[2]) - 1]}${short ? '' : ` ${m[1]}`}`
}

/** Weekdays between a stored close date and today: 0-1 is current, more means the data is behind. */
export const sessionsBehind = (v: string | null | undefined, now = new Date()) => {
  if (!v) return null
  const d = new Date(`${v.slice(0, 10)}T00:00:00`)
  let n = 0
  for (const t = new Date(d); t < now; t.setDate(t.getDate() + 1)) { const w = t.getDay(); if (w !== 0 && w !== 6) n++ }
  return Math.max(0, n - 1)
}

/** Compact Indian number: 1,23,456 · 12.3 L · 4.56 Cr */
export const compactIN = (v: number | null | undefined) => {
  if (v == null) return '–'
  const a = Math.abs(v)
  if (a >= 1e7) return `${(v / 1e7).toFixed(2)} Cr`
  if (a >= 1e5) return `${(v / 1e5).toFixed(2)} L`
  return inr.format(v)
}

/** Chart axis date: 2026-03-04 -> "4 Mar" when the chart spans under a year, else "Mar '26". */
export const axisDate = (span: 'short' | 'long' = 'long') => (v: string) => {
  const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(String(v))
  if (!m) return String(v)
  return span === 'short' ? `${Number(m[3])} ${MONTHS[Number(m[2]) - 1]}` : `${MONTHS[Number(m[2]) - 1]} '${m[1].slice(2)}`
}
