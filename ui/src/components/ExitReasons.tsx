import { EXIT_LABELS } from '../format'

const COLORS: Record<string, string> = {
  target: 'bg-up', target_gap: 'bg-up/60', stop: 'bg-down', stop_gap: 'bg-down/60',
  time: 'bg-accent', data_end: 'bg-warn', end_of_test: 'bg-muted',
}

export function ExitReasons({ reasons }: { reasons: Record<string, number> }) {
  const total = Object.values(reasons).reduce((a, b) => a + b, 0)
  const rows = Object.entries(reasons).sort((a, b) => b[1] - a[1])
  return (
    <ul className="space-y-2.5">
      {rows.map(([k, n]) => (
        <li key={k}>
          <div className="mb-1 flex justify-between text-xs">
            <span className="text-ink">{EXIT_LABELS[k] ?? k}</span>
            <span className="num text-muted">{n} · {((n / total) * 100).toFixed(0)}%</span>
          </div>
          <div className="h-1.5 rounded-full bg-panel-2">
            <div className={`h-1.5 rounded-full ${COLORS[k] ?? 'bg-muted'}`} style={{ width: `${(n / total) * 100}%` }} />
          </div>
        </li>
      ))}
    </ul>
  )
}
