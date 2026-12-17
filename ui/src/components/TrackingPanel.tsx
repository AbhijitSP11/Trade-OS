import { useState } from 'react'
import { Button } from '@astryxdesign/core/Button'
import { Banner } from '@astryxdesign/core/Banner'
import { Token } from '@astryxdesign/core/Token'
import { api, type TrackRow, type Tracking } from '../api'
import { Panel } from './Panel'
import { Spark, InfoTip } from './ui'
import { fmtDate, pct, signClass } from '../format'

const price = (v: number | null | undefined) => (v == null ? '–' : v.toLocaleString('en-IN', { minimumFractionDigits: 2, maximumFractionDigits: 2 }))
const signed = (v: number | null | undefined) => <span className={`measured ${signClass(v)}`}>{pct(v, 1, true)}</span>

const RUN_TONE: Record<string, 'success' | 'warning' | 'error' | 'info'> = { ok: 'success', partial: 'warning', error: 'error', no_session: 'info', skipped: 'info', idle: 'info' }

function avgs(r: TrackRow) {
  const bits: string[] = []
  if (r.above_50dma != null) bits.push(r.above_50dma ? 'above 50d' : 'below 50d')
  if (r.above_200dma != null) bits.push(r.above_200dma ? 'above 200d' : 'below 200d')
  return bits.join(' · ') || '–'
}

function History({ symbol }: { symbol: string }) {
  const [rows, setRows] = useState<TrackRow[] | null>(null)
  const [err, setErr] = useState<string | null>(null)
  if (!rows && !err) api.trackHistory(symbol).then((r) => setRows(r.rows.slice().reverse())).catch((e) => setErr(String(e)))
  if (err) return <p className="text-sm is-bad">{err}</p>
  if (!rows) return <p className="text-sm is-muted">Loading…</p>
  if (!rows.length) return <p className="text-sm is-muted">No closes recorded yet. The first one is saved after today's close.</p>
  return (
    <div className="overflow-x-auto">
      <table className="data-table w-full text-sm">
        <thead><tr><th className="text-left">Date</th><th className="text-right">Close</th><th className="text-right">Day</th>
          <th className="text-right">Since tracking</th><th className="text-right">Your P&L</th><th className="text-right">Volume vs 20d</th><th className="text-left">Notes</th></tr></thead>
        <tbody>
          {rows.map((r) => (
            <tr key={r.date}>
              <td>{fmtDate(r.date)}</td><td className="text-right measured">{price(r.close)}</td>
              <td className="text-right">{signed(r.day_pct)}</td><td className="text-right">{signed(r.since_tracking_pct)}</td>
              <td className="text-right">{signed(r.pnl_pct)}</td>
              <td className="text-right measured">{r.volume_x20d == null ? '–' : `${r.volume_x20d.toFixed(1)}x`}</td>
              <td>{r.notes || <span className="is-muted">–</span>}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

export function TrackingPanel({ data, onChange, onOpenStock }: { data: Tracking; onChange: (t: Tracking) => void; onOpenStock: (s: string) => void }) {
  const [busy, setBusy] = useState(false)
  const [open, setOpen] = useState<string | null>(null)
  const [msg, setMsg] = useState<{ tone: 'success' | 'warning' | 'error' | 'info'; text: string } | null>(null)
  const lr = data.last_run

  const runNow = async () => {
    setBusy(true); setMsg(null)
    try {
      const t = await api.runTracking()
      onChange(t)
      if (t.run) setMsg({ tone: RUN_TONE[t.run.status ?? 'info'] ?? 'info', text: t.run.message ?? '' })
    } catch (e) { setMsg({ tone: 'error', text: String(e).replace(/^Error: /, '') }) } finally { setBusy(false) }
  }
  const stop = async (sym: string) => {
    try { onChange(await api.setTracking(sym, false)) } catch (e) { setMsg({ tone: 'error', text: String(e) }) }
  }

  const next = data.state === 'already ran today' ? 'done for today'
    : data.state === 'weekend' ? 'next run Monday after ' + data.run_after
    : data.state.startsWith('waiting') ? `today after ${data.run_after} IST` : data.state === 'due' ? 'due now' : data.state

  return (
    <Panel title="Daily close tracking"
           note={<span className="inline-flex flex-wrap items-center gap-3">
             <span>Upstox close, recorded weekdays after {data.run_after} IST</span>
             <Button label={busy ? 'Recording…' : 'Record now'} size="sm" variant="secondary" isDisabled={busy || !data.stocks.length} onClick={runNow} />
           </span>}>
      <div className="space-y-3">
        {!data.token && (
          <Banner status="warning" title="No Upstox token" collapsible={false}
                  description="Tracking needs UPSTOX_ACCESS_TOKEN in .env (the Analytics token from Upstox Developer Apps)." />
        )}
        {msg && <Banner status={msg.tone} title={msg.text} onDismiss={() => setMsg(null)} />}
        <p className="text-sm is-muted">
          {data.stocks.length} tracked · {next}
          {lr?.ran_at && <> · last run {lr.ran_at.slice(0, 16).replace('T', ' ')}: {lr.message}</>}
          {' '}<InfoTip text="While Trade OS is open it records each tracked stock's close once per weekday after the market shuts. If the app is closed then, run `tradeos track-schedule --install` once to let Windows run `tradeos track-run` at the same time. Holidays record nothing." />
        </p>
        {lr?.errors && Object.keys(lr.errors).length > 0 && (
          <ul className="text-sm is-bad space-y-0.5">{Object.entries(lr.errors).map(([s, e]) => <li key={s}>{s}: {e}</li>)}</ul>
        )}
        {data.stocks.length === 0 ? (
          <p className="text-sm">Press <strong>Track daily</strong> on any holding below to start recording its close every trading day.</p>
        ) : (
          <div className="overflow-x-auto">
            <table className="data-table w-full text-sm">
              <thead><tr>
                <th className="text-left">Stock</th><th className="text-left">Tracking since</th><th className="text-right">Last close</th>
                <th className="text-right">Day</th><th className="text-right">Since tracking</th><th className="text-right">Your P&L</th>
                <th className="text-left">Averages</th><th className="text-left">Trend</th><th className="text-left">Today's notes</th><th />
              </tr></thead>
              <tbody>
                {data.stocks.map((s) => {
                  const r = s.latest
                  return [
                    <tr key={s.symbol}>
                      <td><button type="button" className="link-sym" onClick={() => onOpenStock(s.symbol)}>{s.symbol}</button></td>
                      <td className="whitespace-nowrap">{fmtDate(s.since)} <span className="is-muted">· {s.days} day{s.days === 1 ? '' : 's'}</span></td>
                      <td className="text-right measured whitespace-nowrap">{r ? <>{price(r.close)} <span className="is-muted">{fmtDate(r.date)}</span></> : <span className="is-muted">waiting for first close</span>}</td>
                      <td className="text-right">{r ? signed(r.day_pct) : '–'}</td>
                      <td className="text-right">{r ? signed(r.since_tracking_pct) : '–'}</td>
                      <td className="text-right">{r ? signed(r.pnl_pct) : '–'}</td>
                      <td className="whitespace-nowrap">{r ? avgs(r) : '–'}</td>
                      <td><Spark values={s.closes.map((c) => c.close)} /></td>
                      <td>{r?.notes ? r.notes.split('; ').map((n) => <Token key={n} label={n} size="sm" color={/Down|below|low/.test(n) ? 'red' : /Up|above|high/.test(n) ? 'green' : 'gray'} />) : <span className="is-muted">–</span>}</td>
                      <td className="text-right whitespace-nowrap">
                        <Button label={open === s.symbol ? 'Hide' : 'History'} size="sm" variant="ghost" onClick={() => setOpen(open === s.symbol ? null : s.symbol)} />
                        <Button label="Stop" size="sm" variant="ghost" onClick={() => stop(s.symbol)} />
                      </td>
                    </tr>,
                    open === s.symbol && <tr key={`${s.symbol}-h`}><td colSpan={10} className="p-2"><History symbol={s.symbol} /></td></tr>,
                  ]
                })}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </Panel>
  )
}
