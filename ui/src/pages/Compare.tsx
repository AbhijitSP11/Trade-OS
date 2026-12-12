import { useEffect, useMemo, useState } from 'react'
import { CartesianGrid, Legend, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { Banner } from '@astryxdesign/core/Banner'
import { Skeleton } from '@astryxdesign/core/Skeleton'
import { SegmentedControl, SegmentedControlItem } from '@astryxdesign/core/SegmentedControl'
import { Table, pixel, proportional } from '@astryxdesign/core/Table'
import type { TableColumn } from '@astryxdesign/core/Table'
import { Token } from '@astryxdesign/core/Token'
import { api, type CompareCurves, type CompareStrategy, type CompareSummary } from '../api'
import { Panel } from '../components/Panel'
import { num, pct, signClass } from '../format'

const COLORS = ['var(--color-series-1)', 'var(--color-series-2)', 'var(--color-series-3)', 'var(--color-series-4)']
const n = (v: unknown) => (typeof v === 'number' ? v : null)
const signed = (v: unknown, d = 1) => <span className={`measured ${signClass(n(v))}`}>{pct(n(v), d, true)}</span>
const plain = (v: unknown, d = 2) => <span className="measured">{num(n(v), d)}</span>
const axis = { stroke: 'var(--color-muted)', tick: { fill: 'var(--color-muted)', fontSize: 12 }, tickLine: false, axisLine: false }
const tip = { contentStyle: { background: 'var(--color-paper-3)', border: '1px solid var(--color-rule)', borderRadius: 6, fontSize: 13 } }

type Row = CompareStrategy & { key: string }

export function Compare({ id }: { id: string }) {
  const [s, setS] = useState<CompareSummary | null>(null)
  const [curves, setCurves] = useState<CompareCurves | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [pick, setPick] = useState<string>('')

  useEffect(() => {
    setS(null); setCurves(null); setError(null)
    Promise.all([api.compareReport(id), api.curves(id)])
      .then(([a, b]) => { setS(a); setCurves(b); setPick(a.strategies[0]?.id ?? '') })
      .catch((e) => setError(String(e)))
  }, [id])

  const rows: Row[] = useMemo(() => (s?.strategies ?? []).map((x) => ({ ...x, key: x.id })), [s])
  const color = (sid: string) => COLORS[Math.max(0, rows.findIndex((r) => r.id === sid)) % COLORS.length]

  const cols = useMemo<TableColumn<Row>[]>(() => {
    const c: TableColumn<Row>[] = [
      { key: 'label', header: 'Strategy', width: proportional(2, { minWidth: 220 }), renderCell: (r) => (
        <div className="min-w-0">
          <span className="legend-swatch" style={{ borderColor: color(r.id) }} /><span className="font-medium">{r.label}</span>
          <div className="text-xs is-muted truncate">{r.description}</div>
        </div>) },
      { key: 'is_cagr', header: 'CAGR', width: pixel(80), align: 'end', renderCell: (r) => signed(r.in_sample.cagr_pct) },
      { key: 'is_sharpe', header: 'Sharpe', width: pixel(72), align: 'end', renderCell: (r) => plain(r.in_sample.sharpe) },
      { key: 'is_dd', header: 'Worst fall', width: pixel(92), align: 'end', renderCell: (r) => <span className="measured is-bad">{pct(n(r.in_sample.max_drawdown_pct))}</span> },
      { key: 'is_t', header: 't-stat', width: pixel(70), align: 'end', renderCell: (r) => <span className={`measured ${(n(r.in_sample.t_stat) ?? 0) < 2 ? 'is-bad' : ''}`}>{num(n(r.in_sample.t_stat))}</span> },
      { key: 'is_trades', header: 'Trades', width: pixel(70), align: 'end', renderCell: (r) => plain(r.in_sample.trades, 0) },
      { key: 'oos_cagr', header: 'Walk-fwd CAGR', width: pixel(116), align: 'end', renderCell: (r) => signed(r.walk_forward.oos?.cagr_pct) },
      { key: 'oos_sharpe', header: 'Walk-fwd Sharpe', width: pixel(124), align: 'end', renderCell: (r) => plain(r.walk_forward.oos?.sharpe) },
      { key: 'eff', header: 'Kept', width: pixel(70), align: 'end', renderCell: (r) => {
        const e = n(r.walk_forward.oos?.efficiency)
        return <span className={`measured ${e != null && e < 0.5 ? 'is-bad' : ''}`}>{e == null ? '–' : `${Math.round(e * 100)}%`}</span>
      } },
    ]
    if (s?.holdout_opened) {
      c.push({ key: 'ho', header: 'Held-back return', width: pixel(132), align: 'end', renderCell: (r) => signed(r.holdout?.total_return_pct) })
    }
    return c
  }, [s, rows]) // eslint-disable-line react-hooks/exhaustive-deps

  if (error) return <Banner status="error" title="This comparison could not be read" description={error} collapsible={false} />
  if (!s || !curves) return <Skeleton height={520} />

  const chosen = rows.find((r) => r.id === pick) ?? rows[0]
  const hasBench = curves.in_sample.some((d) => d.benchmark != null)

  return (
    <div className="space-y-4">
      {s.synthetic && <Banner status="warning" title="Synthetic demo data" description="Random walks, not real stocks. This only shows the method works." collapsible={false} />}
      {s.notes.filter((x) => !x.startsWith('SYNTHETIC')).map((x) => (
        <Banner key={x} status={x.startsWith('WARNING') ? 'warning' : 'info'} title={x.replace(/^WARNING: /, '')} collapsible={false} />
      ))}

      <Panel title="Strategies side by side"
             note={`Same stocks, costs, sizing and exits; only the entry differs. ${s.start} to ${s.end}, default settings.`} bodyClassName="p-2">
        <Table data={rows} columns={cols} idKey="key" density="compact" verticalAlign="middle" />
        <p className="px-2 pt-3 text-sm is-muted max-w-[90ch]">
          Walk-forward: every {s.test_months} months, the setting with the best Sharpe over the previous {s.train_years} years is
          chosen, then tested on the next {s.test_months} months it has not seen ({s.windows} windows). “Kept” is how much of the
          in-sample Sharpe survived out of sample; well under 50% suggests the in-sample result was mostly fitting noise.
        </p>
      </Panel>

      <div className="grid gap-4 xl:grid-cols-2">
        <Panel title="In-sample equity" note="Default settings, rebased to 100, log scale">
          <Curves data={curves.in_sample} rows={rows} color={color} bench={hasBench} />
        </Panel>
        <Panel title="Walk-forward (out of sample)" note="Only the unseen test windows, stitched together">
          {curves.oos.length ? <Curves data={curves.oos} rows={rows} color={color} bench={false} /> : <p className="text-sm is-muted">Not enough history for a walk-forward window.</p>}
        </Panel>
      </div>

      {chosen && (
        <Panel title={chosen.label}
               note={<SegmentedControl label="Strategy" size="sm" value={chosen.id} onChange={setPick}>
                 {rows.map((r) => <SegmentedControlItem key={r.id} value={r.id} label={r.label.replace(' (your rules)', '')} />)}
               </SegmentedControl>}
               bodyClassName="p-2">
          <Detail r={chosen} holdoutStart={s.holdout_start} />
        </Panel>
      )}
    </div>
  )
}

function Curves({ data, rows, color, bench }: { data: CompareCurves['in_sample']; rows: Row[]; color: (s: string) => string; bench: boolean }) {
  return (
    <div className="h-72" role="img" aria-label="Equity curves of each strategy">
      <ResponsiveContainer width="100%" height="100%">
        <LineChart data={data} margin={{ top: 8, right: 12, bottom: 0, left: 0 }}>
          <CartesianGrid stroke="var(--color-rule)" vertical={false} />
          <XAxis dataKey="date" {...axis} tickFormatter={(d: string) => d.slice(0, 4)} minTickGap={48} />
          <YAxis {...axis} scale="log" domain={['auto', 'auto']} width={52} tickFormatter={(v: number) => v.toFixed(0)} />
          <Tooltip {...tip} formatter={(v) => Number(v).toFixed(1)} />
          <Legend wrapperStyle={{ fontSize: 12 }} />
          {bench && <Line dataKey="benchmark" name="Nifty 50 TRI" stroke="var(--color-muted)" strokeDasharray="4 3" dot={false} strokeWidth={1.25} isAnimationActive={false} />}
          {rows.map((r) => (
            <Line key={r.id} dataKey={r.id} name={r.label} stroke={color(r.id)} dot={false} strokeWidth={1.75} isAnimationActive={false} connectNulls />
          ))}
        </LineChart>
      </ResponsiveContainer>
    </div>
  )
}

function Detail({ r, holdoutStart }: { r: CompareStrategy; holdoutStart: string }) {
  const variants = r.variants.map((v) => ({ ...v, key: v.params }))
  const wins = r.walk_forward.windows.map((w) => ({ ...w, key: w.test }))
  type V = (typeof variants)[number]
  type W = (typeof wins)[number]
  const vcols: TableColumn<V>[] = [
    { key: 'params', header: 'Settings', width: proportional(2, { minWidth: 220 }), renderCell: (v) => (
      <span className="measured">{v.params}{v.is_default && <span className="ml-2"><Token label="Default" size="sm" color="gray" /></span>}</span>) },
    { key: 'cagr_pct', header: 'CAGR', width: pixel(80), align: 'end', renderCell: (v) => signed(v.cagr_pct) },
    { key: 'sharpe', header: 'Sharpe', width: pixel(72), align: 'end', renderCell: (v) => plain(v.sharpe) },
    { key: 'max_drawdown_pct', header: 'Worst fall', width: pixel(92), align: 'end', renderCell: (v) => <span className="measured is-bad">{pct(v.max_drawdown_pct)}</span> },
    { key: 'trades', header: 'Trades', width: pixel(70), align: 'end', renderCell: (v) => plain(v.trades, 0) },
  ]
  const wcols: TableColumn<W>[] = [
    { key: 'train', header: 'Chosen on', width: pixel(232), renderCell: (w) => <span className="measured is-muted">{w.train}</span> },
    { key: 'chosen', header: 'Setting chosen', width: proportional(2, { minWidth: 220 }), renderCell: (w) => <span className="measured">{w.chosen}</span> },
    { key: 'train_sharpe', header: 'Train Sharpe', width: pixel(104), align: 'end', renderCell: (w) => plain(w.train_sharpe) },
    { key: 'test', header: 'Tested on', width: pixel(232), renderCell: (w) => <span className="measured">{w.test}</span> },
    { key: 'test_return_pct', header: 'Test return', width: pixel(100), align: 'end', renderCell: (w) => signed(w.test_return_pct) },
    { key: 'test_sharpe', header: 'Test Sharpe', width: pixel(100), align: 'end', renderCell: (w) => plain(w.test_sharpe) },
    { key: 'test_trades', header: 'Trades', width: pixel(70), align: 'end', renderCell: (w) => plain(w.test_trades, 0) },
  ]
  return (
    <div className="space-y-4">
      {r.holdout && (
        <p className="px-2 text-sm">
          <span className="font-medium">Held-back test ({holdoutStart} onward): </span>
          <span className="measured">{String(r.holdout.params)}</span> returned {signed(r.holdout.total_return_pct)} with Sharpe {plain(r.holdout.sharpe)} over {plain(r.holdout.trades, 0)} trades
          {r.holdout.benchmark_total_return_pct != null && <> (Nifty 50 TRI {signed(r.holdout.benchmark_total_return_pct)})</>}.
          <span className="is-muted"> Opened {r.counts.holdout_opened} time(s) for this strategy.</span>
        </p>
      )}
      <div>
        <div className="label px-2 pb-1">Every setting tried ({r.counts.distinct} different settings in {r.counts.runs} logged runs)</div>
        <Table data={variants} columns={vcols} idKey="key" density="compact" verticalAlign="middle" />
      </div>
      <div>
        <div className="label px-2 pb-1">Walk-forward windows</div>
        <Table data={wins} columns={wcols} idKey="key" density="compact" verticalAlign="middle" />
      </div>
    </div>
  )
}
