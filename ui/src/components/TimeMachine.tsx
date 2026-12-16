import { useEffect, useState } from 'react'
import { Area, Bar, BarChart, CartesianGrid, Cell, ComposedChart, Line, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { Button } from '@astryxdesign/core/Button'
import { TextInput } from '@astryxdesign/core/TextInput'
import { api2, type TimeMachine, type TmVerdict } from '../api2'
import { axis, tooltip } from './Bits'
import { pct } from '../format'

export type TmLevels = { entry?: number; stopPct?: number; targetPct?: number; horizon?: number }

const num = (v: string) => (v.trim() === '' ? undefined : Number(v))
const toneClass = (v: TmVerdict | null | undefined) => (v?.tone === 'good' ? 'is-ok' : v?.tone === 'bad' ? 'is-bad' : 'is-warn')

/** Replay one trade 10,000 times with the stock's own past daily moves, plus the same rule on every past close. */
export function TimeMachinePanel({ symbol, levels, autoRun = true }: { symbol: string; levels?: TmLevels; autoRun?: boolean }) {
  const [entry, setEntry] = useState(levels?.entry != null ? levels.entry.toFixed(2) : '')
  const [stop, setStop] = useState(levels?.stopPct != null ? (levels.stopPct * 100).toFixed(1) : '')
  const [target, setTarget] = useState(levels?.targetPct != null ? (levels.targetPct * 100).toFixed(1) : '')
  const [days, setDays] = useState(levels?.horizon != null ? String(levels.horizon) : '')
  const [asOf, setAsOf] = useState('')
  const [res, setRes] = useState<TimeMachine | null>(null)
  const [err, setErr] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  const run = async () => {
    setBusy(true); setErr(null)
    const s = num(stop), t = num(target)
    try {
      setRes(await api2.timeMachine({
        symbol, entry: num(entry), stop_pct: s != null ? s / 100 : undefined, target_pct: t != null ? t / 100 : undefined,
        horizon: num(days), as_of: asOf.trim() || undefined,
      }))
    } catch (e) { setErr(String(e).replace(/^Error:\s*/, '')); setRes(null) } finally { setBusy(false) }
  }
  // eslint-disable-next-line react-hooks/exhaustive-deps
  useEffect(() => { if (autoRun && symbol) run() }, [symbol])

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-end gap-3">
        <TextInput label="Entry" value={entry} onChange={setEntry} placeholder={res ? res.last_close.toFixed(2) : 'last close'} width={110} size="sm" />
        <TextInput label="Stop % below" value={stop} onChange={setStop} placeholder={res ? (res.stop_pct * 100).toFixed(0) : 'rules'} width={110} size="sm" />
        <TextInput label="Target % above" value={target} onChange={setTarget} placeholder={res ? (res.target_pct * 100).toFixed(0) : 'rules'} width={120} size="sm" />
        <TextInput label="Time exit (sessions)" value={days} onChange={setDays} placeholder={res ? String(res.horizon) : 'rules'} width={140} size="sm" />
        <TextInput label="As if on (optional)" value={asOf} onChange={setAsOf} placeholder="YYYY-MM-DD" width={140} size="sm" />
        <Button label={busy ? 'Replaying…' : 'Replay 10,000 times'} size="sm" variant="primary" isDisabled={busy || !symbol} onClick={run} />
      </div>
      {err && <p className="callout is-bad">{err}</p>}
      {busy && !res && <p className="text-sm is-muted"><span className="spinner" aria-hidden /> Replaying {symbol}…</p>}
      {res && <Result r={res} />}
    </div>
  )
}

function Result({ r }: { r: TimeMachine }) {
  const o = r.odds, rt = r.returns, h = r.history
  const fan = r.fan.map((f) => ({ ...f, band90: [f.p5, f.p95], band50: [f.p25, f.p75] }))
  const hist = r.r_histogram.map((b) => ({ ...b, mid: (b.from_r + b.to_r) / 2 }))
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1">
        <span className={`stat-chip ${r.verdict.tone === 'good' ? 'is-ok' : r.verdict.tone === 'bad' ? 'is-bad' : 'is-warn'}`}>
          <b>{cap(r.verdict.label)}</b>
        </span>
        <span className="text-sm">
          Wins among trades that hit a level: <b className="measured">{pct(o.win_of_decided_pct, 1)}</b>; this trade breaks even at{' '}
          <b className="measured">{pct(r.breakeven_win_pct, 1)}</b>
          {r.verdict.edge_points != null && <> ({r.verdict.edge_points > 0 ? '+' : ''}{r.verdict.edge_points.toFixed(1)} points)</>}.
        </span>
      </div>
      <p className="text-sm is-muted">
        {r.symbol} as of {r.as_of}: entry {r.entry.toFixed(2)}, stop {r.stop.toFixed(2)} (−{(r.stop_pct * 100).toFixed(1)}%),
        target {r.target.toFixed(2)} (+{(r.target_pct * 100).toFixed(1)}%), sold at the close after {r.horizon} sessions if neither is hit.
        Risking 1 to make {r.reward_risk.toFixed(1)}. {r.runs.toLocaleString('en-IN')} replays built from {r.pool.sessions} real sessions
        ({r.pool.from} to {r.pool.to}) in blocks of {r.pool.block}.
      </p>

      <OddsBar target={o.target_first_pct} stop={o.stop_first_pct} neither={o.neither_pct} />

      <div className="grid gap-2 grid-cols-2 md:grid-cols-4">
        <Metric label="Target first" value={pct(o.target_first_pct, 1)} cls="is-ok" />
        <Metric label="Stop first" value={pct(o.stop_first_pct, 1)} cls="is-bad" sub={o.gap_fills_pct ? `${pct(o.gap_fills_pct, 1)} filled at a gap` : undefined} />
        <Metric label="Neither (time exit)" value={pct(o.neither_pct, 1)} />
        <Metric label="Ended in profit" value={pct(o.green_pct, 1)} />
        <Metric label="Average result" value={pct(rt.avg_pct, 2, true)} cls={rt.avg_pct >= 0 ? 'is-ok' : 'is-bad'} sub={`${rt.avg_r >= 0 ? '+' : ''}${rt.avg_r.toFixed(2)}R per trade`} />
        <Metric label="Middle half of results" value={`${pct(rt.p25_pct, 1, true)} to ${pct(rt.p75_pct, 1, true)}`} />
        <Metric label="Worst / best 5%" value={`${pct(rt.p5_pct, 1, true)} / ${pct(rt.p95_pct, 1, true)}`} />
        <Metric label="Average hold" value={`${rt.avg_days.toFixed(0)} sessions`} />
      </div>

      <div className="grid gap-4 lg:grid-cols-2">
        <figure className="space-y-1">
          <figcaption className="text-sm font-medium">Where the price could go (closes, ignoring exits)</figcaption>
          <div className="h-56" role="img" aria-label="Fan chart of simulated closing prices">
            <ResponsiveContainer width="100%" height="100%">
              <ComposedChart data={fan} margin={{ top: 8, right: 12, bottom: 0, left: 0 }}>
                <CartesianGrid stroke="var(--color-rule)" vertical={false} />
                <XAxis dataKey="day" {...axis} tickFormatter={(v: number) => `${v}`} minTickGap={24} />
                <YAxis {...axis} width={56} domain={['auto', 'auto']} tickFormatter={(v: number) => v.toFixed(0)} />
                <Tooltip {...tooltip} labelFormatter={(v) => `Session ${v}`}
                         formatter={(v: unknown, name: unknown) => [Array.isArray(v) ? `${Number(v[0]).toFixed(2)} to ${Number(v[1]).toFixed(2)}` : Number(v).toFixed(2), String(name)]} />
                <Area dataKey="band90" name="90% of replays" stroke="none" fill="var(--color-series-1)" fillOpacity={0.15} isAnimationActive={false} />
                <Area dataKey="band50" name="Middle half" stroke="none" fill="var(--color-series-1)" fillOpacity={0.3} isAnimationActive={false} />
                <Line dataKey="p50" name="Median" stroke="var(--color-series-1)" dot={false} strokeWidth={2} isAnimationActive={false} />
                <ReferenceLine y={r.target} stroke="var(--color-ok)" strokeDasharray="4 3" label={{ value: 'target', fill: 'var(--color-ok)', fontSize: 11, position: 'insideTopRight' }} />
                <ReferenceLine y={r.entry} stroke="var(--color-muted)" strokeDasharray="2 3" />
                <ReferenceLine y={r.stop} stroke="var(--color-bad)" strokeDasharray="4 3" label={{ value: 'stop', fill: 'var(--color-bad)', fontSize: 11, position: 'insideBottomRight' }} />
              </ComposedChart>
            </ResponsiveContainer>
          </div>
        </figure>
        <figure className="space-y-1">
          <figcaption className="text-sm font-medium">Results in R (1R = the loss if the stop is hit)</figcaption>
          <div className="h-56" role="img" aria-label="Histogram of replay results in R">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={hist} margin={{ top: 8, right: 12, bottom: 0, left: 0 }}>
                <CartesianGrid stroke="var(--color-rule)" vertical={false} />
                <XAxis dataKey="mid" {...axis} tickFormatter={(v: number) => `${v.toFixed(1)}R`} minTickGap={16} />
                <YAxis {...axis} width={44} />
                <Tooltip {...tooltip} labelFormatter={(v) => `around ${Number(v).toFixed(2)}R`} formatter={(v: unknown) => [Number(v).toLocaleString('en-IN'), 'replays']} />
                <Bar dataKey="count" isAnimationActive={false}>
                  {hist.map((b) => <Cell key={b.from_r} fill={b.mid >= 0 ? 'var(--color-ok)' : 'var(--color-bad)'} fillOpacity={0.8} />)}
                </Bar>
              </BarChart>
            </ResponsiveContainer>
          </div>
        </figure>
      </div>

      {h.tries > 0 && (
        <div className="callout">
          <b>History check.</b> The same stop, target and time exit tried from every close of {r.symbol} from {h.from} to {h.to}:{' '}
          target first {pct(h.target_pct, 0)}, stop first {pct(h.stop_pct, 0)}, time exit {pct(h.time_pct, 0)}, average {pct(h.avg_return_pct, 1, true)}.
          Wins among decided <b className="measured">{pct(h.win_of_decided_pct ?? null, 1)}</b>:{' '}
          <b className={toneClass(r.history_verdict)}>{r.history_verdict?.label}</b>.
          {' '}{h.tries} tries overlap, so it is closer to {h.independent_about} independent trades.
        </div>
      )}
      <ul className="text-xs is-muted space-y-1">{r.notes.map((n) => <li key={n}>{n}</li>)}
        <li>Measured on past prices, not a forecast. Simulation only.</li></ul>
    </div>
  )
}

function OddsBar({ target, stop, neither }: { target: number; stop: number; neither: number }) {
  const seg = (w: number, color: string, label: string) => w > 0 && (
    <div style={{ width: `${w}%`, background: color }} className="odds-seg" title={`${label}: ${w.toFixed(1)}%`}>
      {w >= 14 && <span>{label} {w.toFixed(0)}%</span>}
    </div>
  )
  return (
    <div className="odds-bar" role="img" aria-label={`Target first ${target}%, stop first ${stop}%, neither ${neither}%`}>
      {seg(target, 'var(--color-ok)', 'Target')}
      {seg(neither, 'var(--color-rule-2)', 'Neither')}
      {seg(stop, 'var(--color-bad)', 'Stop')}
    </div>
  )
}

function Metric({ label, value, sub, cls = '' }: { label: string; value: string; sub?: string; cls?: string }) {
  return (
    <div className="metric">
      <div className="metric-label">{label}</div>
      <div className={`metric-value ${cls}`}>{value}</div>
      {sub && <div className="metric-sub">{sub}</div>}
    </div>
  )
}

const cap = (s: string) => s.charAt(0).toUpperCase() + s.slice(1)

/** A small button that opens the Time Machine for one stock right where it is. */
export function TimeMachineButton({ symbol, levels }: { symbol: string; levels?: TmLevels }) {
  const [open, setOpen] = useState(false)
  return (
    <>
      <Button label={open ? 'Close Time Machine' : 'Time Machine…'} size="sm" variant="secondary" onClick={() => setOpen(!open)} />
      {open && (
        <div className="panel p-3 w-full">
          <TimeMachinePanel symbol={symbol} levels={levels} />
        </div>
      )}
    </>
  )
}
