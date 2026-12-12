import type { DataStatus } from '../api'

type Item = { ok: boolean; label: string; detail: string; fix: string }

export function SetupStatus({ s }: { s: DataStatus }) {
  const items: Item[] = [
    { ok: s.dhan_credentials, label: 'Dhan credentials', detail: s.dhan_credentials ? 'Found in .env' : 'Not set',
      fix: 'Copy .env.example to .env and add DHAN_CLIENT_ID and DHAN_ACCESS_TOKEN' },
    { ok: s.constituents > 0, label: 'Nifty 500 list', detail: s.constituents ? `${s.constituents} stocks` : 'Not imported',
      fix: 'tradeos import-constituents ind_nifty500list.csv' },
    { ok: s.index_changes > 0, label: 'Index change history', detail: s.index_changes > 0 ? `${s.index_changes} changes` : 'Empty',
      fix: 'Fill data/manual/nifty500_changes.csv from NSE Indices press releases' },
    { ok: s.price_symbols > 0, label: 'Daily prices', detail: s.price_symbols ? `${s.price_symbols} stocks, to ${s.price_last_date}` : 'None',
      fix: 'tradeos dhan-master, then tradeos dhan-fetch' },
    { ok: s.benchmark_days > 0, label: 'Nifty 50 TRI', detail: s.benchmark_range ? `${s.benchmark_range[0]} to ${s.benchmark_range[1]}` : 'Not imported',
      fix: 'tradeos import-tri FILE.csv' },
    { ok: s.corporate_actions > 0, label: 'Corporate actions', detail: s.corporate_actions ? `${s.corporate_actions} events` : 'Not imported',
      fix: 'tradeos import-corp-actions FILE.csv' },
  ]
  const done = items.filter((i) => i.ok).length
  return (
    <div>
      <div className="mb-3 flex items-center justify-between text-xs text-muted">
        <span>{done} of {items.length} ready</span>
        <div className="h-1.5 w-32 rounded-full bg-panel-2">
          <div className="h-1.5 rounded-full bg-up" style={{ width: `${(done / items.length) * 100}%` }} />
        </div>
      </div>
      <ul className="space-y-2">
        {items.map((i) => (
          <li key={i.label} className="flex gap-3 text-sm">
            <span aria-hidden className={`mt-1.5 h-2 w-2 shrink-0 rounded-full ${i.ok ? 'bg-up' : 'bg-warn'}`} />
            <div className="min-w-0">
              <div className="flex flex-wrap gap-x-2">
                <span className="text-ink">{i.label}</span>
                <span className="text-muted">{i.detail}</span>
              </div>
              {!i.ok && <code className="mt-0.5 block break-words font-mono text-xs text-muted">{i.fix}</code>}
            </div>
          </li>
        ))}
      </ul>
    </div>
  )
}
