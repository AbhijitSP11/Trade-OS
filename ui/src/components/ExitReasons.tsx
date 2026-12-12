import { EXIT_LABELS, EXIT_TONE } from '../format'

const FILL = { ok: 'var(--color-ok)', bad: 'var(--color-bad)', cool: 'var(--color-cool)', muted: 'var(--color-rule-2)' }

export function ExitReasons({ reasons }: { reasons: Record<string, number> }) {
  const total = Object.values(reasons).reduce((a, b) => a + b, 0)
  const rows = Object.entries(reasons).sort((a, b) => b[1] - a[1])
  return (
    <ul className="space-y-3">
      {rows.map(([k, n]) => (
        <li key={k}>
          <div className="mb-1 flex justify-between gap-3 text-sm">
            <span>{EXIT_LABELS[k] ?? k}</span>
            <span className="measured is-muted">{n} of {total}</span>
          </div>
          <div className="bar-track">
            <div className="bar-fill" style={{ width: `${(n / total) * 100}%`, background: FILL[EXIT_TONE[k] ?? 'muted'] }} />
          </div>
        </li>
      ))}
    </ul>
  )
}
