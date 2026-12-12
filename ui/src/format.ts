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
