import { useEffect, useMemo, useState } from 'react'
import { Bar, BarChart, CartesianGrid, Cell, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { PriceChart, type Level } from './PriceChart'
import { Button } from '@astryxdesign/core/Button'
import { TextInput } from '@astryxdesign/core/TextInput'
import { Skeleton } from '@astryxdesign/core/Skeleton'
import { api2, type Levels, type TimeMachine, type TmVerdict } from '../api2'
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
  const [lv, setLv] = useState<Levels | null>(null)
  useEffect(() => { if (symbol) api2.levels(symbol).then(setLv).catch(() => setLv(null)) }, [symbol])
  const supportStop = lv?.stop && lv.close ? (1 - lv.stop / Number(entry || lv.close)) * 100 : null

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
        {supportStop != null && supportStop > 0 && supportStop < 50 && (
          <Button label={`Stop under support (${supportStop.toFixed(1)}%)`} size="sm" variant="secondary"
                  onClick={() => setStop(supportStop.toFixed(1))} />
        )}
        <Button label={busy ? 'Replaying…' : 'Replay 10,000 times'} size="sm" variant="primary" isDisabled={busy || !symbol} onClick={run} />
      </div>
      {err && <p className="callout is-bad">{err}</p>}
      {busy && !res && <ResultSkeleton symbol={symbol} />}
      {res && <div className={busy ? 'is-refreshing' : ''}><Result r={res} levels={lv} /></div>}
    </div>
  )
}

function Result({ r, levels: lv }: { r: TimeMachine; levels: Levels | null }) {
  const o = r.odds, rt = r.returns, h = r.history
  const levels = useMemo<Level[]>(() => [
    { price: r.target, kind: 'target', title: `Target +${(r.target_pct * 100).toFixed(0)}%` },
    { price: r.entry, kind: 'entry', title: 'Entry' },
    { price: r.stop, kind: 'stop', title: `Stop −${(r.stop_pct * 100).toFixed(0)}%` },
    ...(lv && !r.as_of.localeCompare(lv.date ?? '') ? [lv.support, lv.resistance].filter((x): x is NonNullable<typeof x> => !!x)
      .map((x) => ({ price: x.price, kind: x.kind, title: `${x.kind === 'support' ? 'S' : 'R'} ×${x.touches}` })) : []),
  ], [r, lv])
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

      <figure className="space-y-2">
        <figcaption className="flex flex-wrap items-baseline justify-between gap-2">
          <span className="text-sm font-medium">Last {r.recent.length} sessions, then where 10,000 replays went</span>
          <span className="chart-legend">
            <i className="lg-line" /> median <i className="lg-line lg-thin" /> middle half <i className="lg-line lg-dash" /> 90% of replays
            <i className="lg-line lg-ok" /> target <i className="lg-line lg-bad" /> stop
            <i className="lg-line lg-sup" /> support <i className="lg-line lg-res" /> resistance
          </span>
        </figcaption>
        <PriceChart candles={r.recent} levels={levels} projection={r.fan} height={380}
                    label={`${r.symbol} candles for the last ${r.recent.length} sessions and the replay fan for the next ${r.horizon}`} />
      </figure>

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

      <div className="grid gap-4 lg:grid-cols-[minmax(0,3fr)_minmax(0,2fr)] items-start">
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
      {h.tries > 0 && (
        <div className="callout lg:mt-6">
          <b>History check.</b> The same stop, target and time exit tried from every close of {r.symbol} from {h.from} to {h.to}:{' '}
          target first {pct(h.target_pct, 0)}, stop first {pct(h.stop_pct, 0)}, time exit {pct(h.time_pct, 0)}, average {pct(h.avg_return_pct, 1, true)}.
          Wins among decided <b className="measured">{pct(h.win_of_decided_pct ?? null, 1)}</b>:{' '}
          <b className={toneClass(r.history_verdict)}>{r.history_verdict?.label}</b>.
          {' '}{h.tries} tries overlap, so it is closer to {h.independent_about} independent trades.
        </div>
      )}
      </div>
      <ul className="text-xs is-muted space-y-1">{r.notes.map((n) => <li key={n}>{n}</li>)}
        <li>Measured on past prices, not a forecast. Simulation only.</li></ul>
    </div>
  )
}

function ResultSkeleton({ symbol }: { symbol: string }) {
  return (
    <div className="space-y-4" aria-busy="true" aria-label={`Replaying ${symbol}`}>
      <div className="flex items-center gap-3"><Skeleton width={140} height={28} radius="rounded" /><Skeleton width="50%" height={16} index={1} /></div>
      <Skeleton height={380} index={2} />
      <Skeleton height={28} index={3} />
      <div className="grid gap-2 grid-cols-2 md:grid-cols-4">{Array.from({ length: 8 }, (_, i) => <Skeleton key={i} height={80} index={i + 4} />)}</div>
      <p className="text-sm is-muted">Replaying {symbol} 10,000 times…</p>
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
