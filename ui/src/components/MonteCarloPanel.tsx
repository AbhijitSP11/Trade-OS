import { useEffect, useState } from 'react'
import { Bar, BarChart, Cell, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { api2, type MonteCarlo } from '../api2'
import { Panel } from './Panel'
import { axis, tooltip } from './Bits'
import { pct } from '../format'

/** Reshuffle and bootstrap a report's trades 1,000 times to show how much the order of trades mattered. */
export function MonteCarloPanel({ reportId }: { reportId: string }) {
  const [mc, setMc] = useState<MonteCarlo | null>(null)
  useEffect(() => { api2.monteCarlo(reportId).then(setMc).catch(() => setMc(null)) }, [reportId])
  if (!mc) return null
  if (!mc.bootstrap_return || !mc.actual || !mc.reshuffle_drawdown) {
    return <Panel title="Monte Carlo"><p className="text-sm is-muted">{mc.note}</p></Panel>
  }
  const b = mc.bootstrap_return, d = mc.reshuffle_drawdown
  const hist = (mc.histogram ?? []).map((h) => ({ ...h, mid: (h.from + h.to) / 2 }))
  return (
    <Panel title="Monte Carlo: was the order of trades lucky?" note={`${mc.trades} trades, ${mc.runs} runs, fixed seed`}>
      <div className="grid gap-4 lg:grid-cols-[minmax(0,2fr)_minmax(0,3fr)]">
        <div className="space-y-2 text-sm">
          <p>Backtest: <span className="measured">{pct(mc.actual.return_pct, 1, true)}</span>, worst fall <span className="measured is-bad">{pct(mc.actual.max_drawdown_pct, 1)}</span>.</p>
          <p>Trades drawn at random 1,000 times: total return from <span className="measured">{pct(b.p5, 0, true)}</span> (worst 5%) to{' '}
            <span className="measured">{pct(b.p95, 0, true)}</span> (best 5%), median <span className="measured">{pct(b.p50, 0, true)}</span>.
            Chance of losing money: <span className={`measured font-semibold ${(mc.loss_chance_pct ?? 0) > 10 ? 'is-bad' : 'is-ok'}`}>{pct(mc.loss_chance_pct, 0)}</span>.</p>
          <p>Same trades in a random order: median worst fall <span className="measured">{pct(d.p50, 1)}</span>, 1 in 20 orders fell{' '}
            <span className="measured is-bad">{pct(d.p5, 1)}</span> or more. Plan for that, not the backtest's number.</p>
          {(mc.notes ?? []).map((n) => <p key={n} className="is-muted">{n}</p>)}
        </div>
        <div className="h-48" role="img" aria-label="Distribution of resampled total returns">
          <ResponsiveContainer width="100%" height="100%">
            <BarChart data={hist} margin={{ top: 8, right: 12, bottom: 0, left: 0 }}>
              <XAxis dataKey="mid" {...axis} tickFormatter={(v: number) => `${v.toFixed(0)}%`} minTickGap={30} />
              <YAxis {...axis} width={36} />
              <ReferenceLine x={hist.reduce((a, h) => (Math.abs(h.mid - mc.actual!.return_pct) < Math.abs(a - mc.actual!.return_pct) ? h.mid : a), hist[0]?.mid ?? 0)}
                             stroke="var(--color-cool)" label={{ value: 'backtest', fill: 'var(--color-cool)', fontSize: 11, position: 'top' }} />
              <Tooltip {...tooltip} labelFormatter={(v) => `around ${Number(v).toFixed(0)}%`} />
              <Bar dataKey="count" isAnimationActive={false}>
                {hist.map((h) => <Cell key={h.from} fill={h.mid >= 0 ? 'var(--color-ok)' : 'var(--color-bad)'} fillOpacity={0.75} />)}
              </Bar>
            </BarChart>
          </ResponsiveContainer>
        </div>
      </div>
    </Panel>
  )
}
