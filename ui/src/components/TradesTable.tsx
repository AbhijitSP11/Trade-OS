import { useMemo, useState } from 'react'
import type { Trade } from '../api'
import { EXIT_LABELS, pct, rupees, tone } from '../format'

type Key = keyof Trade
const COLS: { key: Key; label: string; num?: boolean }[] = [
  { key: 'symbol', label: 'Symbol' },
  { key: 'sector', label: 'Sector' },
  { key: 'entry_date', label: 'Entry' },
  { key: 'exit_date', label: 'Exit' },
  { key: 'days_held', label: 'Days', num: true },
  { key: 'entry_price', label: 'Buy', num: true },
  { key: 'exit_price', label: 'Sell', num: true },
  { key: 'exit_reason', label: 'Reason' },
  { key: 'return_pct', label: 'Return', num: true },
  { key: 'pnl', label: 'P&L', num: true },
]

export function TradesTable({ trades }: { trades: Trade[] }) {
  const [sort, setSort] = useState<{ key: Key; dir: 1 | -1 }>({ key: 'exit_date', dir: -1 })
  const [reason, setReason] = useState('all')
  const [q, setQ] = useState('')
  const [limit, setLimit] = useState(50)

  const rows = useMemo(() => {
    const f = trades.filter((t) =>
      (reason === 'all' || t.exit_reason === reason) &&
      (!q || t.symbol.toLowerCase().includes(q.toLowerCase()) || t.sector.toLowerCase().includes(q.toLowerCase())))
    return [...f].sort((a, b) => (a[sort.key] > b[sort.key] ? 1 : a[sort.key] < b[sort.key] ? -1 : 0) * sort.dir)
  }, [trades, sort, reason, q])

  const reasons = useMemo(() => [...new Set(trades.map((t) => t.exit_reason))], [trades])

  return (
    <div>
      <div className="mb-3 flex flex-wrap items-center gap-2">
        <input
          value={q}
          onChange={(e) => setQ(e.target.value)}
          placeholder="Search symbol or sector"
          aria-label="Search trades"
          className="w-56 rounded-lg border border-line bg-panel-2 px-3 py-1.5 text-sm placeholder:text-muted focus:outline-2 focus:outline-accent"
        />
        <select
          value={reason}
          onChange={(e) => setReason(e.target.value)}
          aria-label="Filter by exit reason"
          className="rounded-lg border border-line bg-panel-2 px-3 py-1.5 text-sm"
        >
          <option value="all">All exits</option>
          {reasons.map((r) => <option key={r} value={r}>{EXIT_LABELS[r] ?? r}</option>)}
        </select>
        <span className="num ml-auto text-xs text-muted">{rows.length} trades</span>
      </div>
      <div className="overflow-x-auto">
        <table className="w-full text-sm">
          <thead>
            <tr className="border-b border-line text-left text-xs text-muted">
              {COLS.map((c) => (
                <th key={c.key} className={`px-2 py-2 font-medium ${c.num ? 'text-right' : ''}`}>
                  <button
                    className="hover:text-ink"
                    onClick={() => setSort((s) => ({ key: c.key, dir: s.key === c.key ? (s.dir === 1 ? -1 : 1) : -1 }))}
                  >
                    {c.label}{sort.key === c.key ? (sort.dir === 1 ? ' ↑' : ' ↓') : ''}
                  </button>
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {rows.slice(0, limit).map((t, i) => (
              <tr key={`${t.symbol}-${t.entry_date}-${i}`} className="border-b border-line/60 hover:bg-panel-2">
                <td className="px-2 py-1.5 font-medium">{t.symbol}</td>
                <td className="px-2 py-1.5 text-muted">{t.sector}</td>
                <td className="num px-2 py-1.5 text-muted">{t.entry_date}</td>
                <td className="num px-2 py-1.5 text-muted">{t.exit_date}</td>
                <td className="num px-2 py-1.5 text-right">{t.days_held}</td>
                <td className="num px-2 py-1.5 text-right">{t.entry_price.toFixed(2)}</td>
                <td className="num px-2 py-1.5 text-right">{t.exit_price.toFixed(2)}</td>
                <td className="px-2 py-1.5 text-muted">{EXIT_LABELS[t.exit_reason] ?? t.exit_reason}</td>
                <td className={`num px-2 py-1.5 text-right ${tone(t.return_pct)}`}>{pct(t.return_pct, 1, true)}</td>
                <td className={`num px-2 py-1.5 text-right ${tone(t.pnl)}`}>{rupees(t.pnl)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {rows.length > limit && (
        <button className="mt-3 text-sm text-accent hover:underline" onClick={() => setLimit((l) => l + 100)}>
          Show more ({rows.length - limit} left)
        </button>
      )}
    </div>
  )
}
