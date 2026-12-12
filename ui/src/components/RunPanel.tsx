import { useState } from 'react'
import { api } from '../api'
import { Button } from './ui'

export function RunPanel({ onDone, canRunReal }: { onDone: (id: string) => void; canRunReal: boolean }) {
  const [start, setStart] = useState('2018-01-01')
  const [end, setEnd] = useState(new Date().toISOString().slice(0, 10))
  const [universe, setUniverse] = useState<'pit' | 'current'>('pit')
  const [demo, setDemo] = useState(!canRunReal)
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState<string | null>(null)

  async function run() {
    setBusy(true); setErr(null)
    try {
      const { id } = await api.runBacktest({ start, end, universe, demo })
      onDone(id)
    } catch (e) {
      setErr(e instanceof Error ? e.message : String(e))
    } finally {
      setBusy(false)
    }
  }

  const field = 'w-full rounded-lg border border-line bg-panel-2 px-3 py-1.5 text-sm focus:outline-2 focus:outline-accent'
  return (
    <form className="space-y-3" onSubmit={(e) => { e.preventDefault(); run() }}>
      <div className="grid grid-cols-2 gap-3">
        <label className="text-xs text-muted">From
          <input type="date" className={`${field} mt-1`} value={start} onChange={(e) => setStart(e.target.value)} />
        </label>
        <label className="text-xs text-muted">To
          <input type="date" className={`${field} mt-1`} value={end} onChange={(e) => setEnd(e.target.value)} />
        </label>
      </div>
      <label className="block text-xs text-muted">Universe
        <select className={`${field} mt-1`} value={universe} onChange={(e) => setUniverse(e.target.value as 'pit' | 'current')} disabled={demo}>
          <option value="pit">Point-in-time Nifty 500 (no survivorship bias)</option>
          <option value="current">Today's list only (optimistic, biased)</option>
        </select>
      </label>
      <label className="flex items-center gap-2 text-sm">
        <input type="checkbox" checked={demo} onChange={(e) => setDemo(e.target.checked)} className="accent-accent" />
        Use synthetic demo data
      </label>
      {err && <p role="alert" className="rounded-lg border border-down/40 bg-down/10 px-3 py-2 text-xs text-down">{err}</p>}
      <Button type="submit" disabled={busy}>{busy ? 'Running…' : 'Run backtest'}</Button>
      {busy && <p className="text-xs text-muted">A full Nifty 500 run takes a minute or two.</p>}
    </form>
  )
}
