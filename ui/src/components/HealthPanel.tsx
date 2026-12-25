import { Banner } from '@astryxdesign/core/Banner'
import { Skeleton } from '@astryxdesign/core/Skeleton'
import type { HealthState, SystemStatus } from '../api2'
import { fmtDate, num } from '../format'
import { Panel } from './Panel'

const TONE: Record<HealthState, string> = { ok: 'is-ok', warn: 'is-warn', bad: 'is-bad', unknown: '' }
const WORD: Record<HealthState, string> = { ok: 'Working', warn: 'Needs attention', bad: 'Broken', unknown: 'Not known' }

/** Every health check with what was measured and how to fix it. The word says the state, not only the colour. */
export function HealthPanel({ system, error }: { system: SystemStatus | null; error: string | null }) {
  if (error) return <Banner status="error" title="Could not check the system" description={error} collapsible={false} />
  if (!system) return <Skeleton height={220} />
  const note = system.bad || system.warn ? `${system.bad} broken · ${system.warn} to look at` : 'everything checked is working'
  return (
    <Panel title="Is it working?" note={note} bodyClassName="p-0">
      <ul className="divide-y" style={{ borderColor: 'var(--color-rule)' }}>
        {system.checks.map((c) => (
          <li key={c.key} className="grid gap-x-4 gap-y-1 px-4 py-2.5 text-sm sm:grid-cols-[180px_130px_1fr]">
            <span className="font-medium">{c.label}</span>
            <span><span className={`status-dot ${TONE[c.state]}`} aria-hidden />{WORD[c.state]}</span>
            <span>{c.detail}{c.fix && <span className="is-muted"> To fix: {c.fix}</span>}</span>
          </li>
        ))}
      </ul>
    </Panel>
  )
}

const KIND: Record<string, string> = {
  finalised: 'Evening price replaced by the official one', revised: 'Source changed a final price',
  readjusted: 'Whole history re-adjusted (split, bonus or rights)', source: 'Now from another source',
}

export function PriceChanges({ system }: { system: SystemStatus }) {
  const rows = system.price_changes
  return (
    <Panel title="Stored prices that changed" note={rows.length ? `latest ${rows.length}` : 'none yet'} bodyClassName="p-0">
      {rows.length === 0 ? <p className="p-4 text-sm is-muted">When a source changes a price that is already stored, the old and new values are listed here.</p> : (
        <div className="max-h-80 overflow-auto">
          <table className="data-table w-full text-sm">
            <thead><tr><th>Day</th><th>Stock</th><th>What happened</th><th className="text-right">Was</th><th className="text-right">Now</th></tr></thead>
            <tbody>
              {rows.map((r, i) => (
                <tr key={i}>
                  <td className="measured">{fmtDate(r.date)}</td><td className="font-medium">{r.symbol}</td>
                  <td>{KIND[r.kind] ?? r.kind}{r.kind === 'readjusted' ? `, ${r.days} days` : `, ${r.field}`}</td>
                  <td className="measured text-right">{r.kind === 'readjusted' ? '×1' : num(r.old)}</td>
                  <td className="measured text-right">{r.kind === 'readjusted' ? `×${r.new.toFixed(4)}` : num(r.new)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </Panel>
  )
}
