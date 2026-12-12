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

export const tone = (v: number | null | undefined) =>
  v == null ? 'text-muted' : v > 0 ? 'text-up' : v < 0 ? 'text-down' : 'text-ink'

export const EXIT_LABELS: Record<string, string> = {
  target: 'Target hit',
  target_gap: 'Gapped above target',
  stop: 'Stop hit',
  stop_gap: 'Gapped below stop',
  time: '40-day time exit',
  data_end: 'Data ended',
  end_of_test: 'Open at end',
}
