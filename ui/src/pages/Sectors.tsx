import { axis } from '../components/Bits'
import { axisDate } from '../format'
import { PageHeader } from '../components/ui'
import { PageTabs } from '../components/PageTabs'
import { Token } from '@astryxdesign/core/Token'
import { Button } from '@astryxdesign/core/Button'
import { LinksSection, RippleSection, useLinks } from './SectorLinks'
import { fmtDate } from '../format'
import { useEffect, useMemo, useState } from 'react'
import { Bar, BarChart, CartesianGrid, Cell, Legend, Line, LineChart, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { SegmentedControl, SegmentedControlItem } from '@astryxdesign/core/SegmentedControl'
import { Table, pixel, proportional, useTableSortable, useTableSortableState } from '@astryxdesign/core/Table'
import type { TableColumn } from '@astryxdesign/core/Table'
import { Skeleton } from '@astryxdesign/core/Skeleton'
import { Banner } from '@astryxdesign/core/Banner'
import { EmptyState } from '@astryxdesign/core/EmptyState'
import { api, type Leader, type PeriodId, type ScreenRow, type SectorDetail, type SectorMap, type SectorRow } from '../api'
import { Panel } from '../components/Panel'
import { pct, signClass } from '../format'
import { useUrlState } from '../useUrlState'

const PERIODS: { id: PeriodId; label: string; long: string; col: keyof ScreenRow }[] = [
  { id: '1d', label: '1D', long: '1 day', col: 'day_pct' },
  { id: '1w', label: '1W', long: '1 week', col: 'ret_1w' },
  { id: '1m', label: '1M', long: '1 month', col: 'ret_1m' },
  { id: '3m', label: '3M', long: '3 months', col: 'ret_3m' },
]
const TREND_TOKEN: Record<string, 'green' | 'red' | 'gray'> = { Uptrend: 'green', Downtrend: 'red' }

const signed = (v: unknown, d = 1) => {
  const n = typeof v === 'number' ? v : null
  return <span className={`measured ${signClass(n)}`}>{pct(n, d, true)}</span>
}
const share = (v: number | null) => <span className="measured">{v == null ? '–' : `${Math.round(v)}%`}</span>
const num = (v: unknown) => <span className="measured">{typeof v === 'number' ? v : '–'}</span>

export function Sectors({ onOpenStock }: { onOpenStock: (s: string) => void }) {
  const [section, setSection] = useUrlState('ssec', 'map')
  const [demoParam, setDemoParam] = useUrlState('demo', '0')
  const demo = demoParam === '1'
  const links = useLinks(demo)
  const alerts = links.data?.today?.alerts.length ?? null
  return (
    <div className="space-y-4">
      <PageHeader eyebrow="Research" title="Sectors"
                  description="Which sectors lead and lag the Nifty 50, how sectors and their stocks move together, who moves first, and ripple alerts that passed a backtest."
                  meta={[links.data?.date ? `links to close of ${fmtDate(links.data.date)}` : null]}
                  actions={demo ? <Token label="Synthetic data" size="sm" color="yellow" description="Made-up prices: the numbers mean nothing" /> : undefined} />
      <PageTabs label="Sector sections" value={section as 'map' | 'links' | 'ripples'} onChange={setSection} tabs={[
        { id: 'map', label: 'Sector map' }, { id: 'links', label: 'Links and lead-lag' },
        { id: 'ripples', label: 'Ripple alerts', count: alerts || null },
      ]} />
      {section === 'map' && <SectorMap onOpenStock={onOpenStock} />}
      {section === 'links' && <LinksSection demo={demo} onDemo={() => setDemoParam('1')} onOpenStock={onOpenStock} links={links} />}
      {section === 'ripples' && <RippleSection onDemo={() => setDemoParam('1')} onOpenStock={onOpenStock} links={links} />}
      {demo && <Button label="Back to my data" size="sm" variant="secondary" onClick={() => setDemoParam('0')} />}
    </div>
  )
}

function SectorMap({ onOpenStock }: { onOpenStock: (s: string) => void }) {
  const [data, setData] = useState<SectorMap | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [period, setPeriod] = useUrlState('period', '1m')
  const [picked, setPicked] = useUrlState('sector', '')

  useEffect(() => { api.sectors().then(setData).catch((e) => setError(String(e))) }, [])

  const p = PERIODS.find((x) => x.id === period) ?? PERIODS[2]
  const hasRel = !!data?.sectors.some((s) => s[`rel_${p.id}`] != null)
  const metric = hasRel ? `rel_${p.id}` : `ret_${p.id}`

  const chart = useMemo(() => (data?.sectors ?? [])
    .map((s) => ({ sector: s.sector, value: s[metric] as number | null }))
    .filter((r) => r.value != null)
    .sort((a, b) => (b.value as number) - (a.value as number)), [data, metric])

  if (error) return <Banner status="error" title="Could not load the sector map" description={error} collapsible={false} />
  if (!data) return <Skeleton height={420} />
  if (!data.date) {
    return <div className="panel py-10"><EmptyState title="No market data yet" description="The sector map runs on the NSE data you have fetched. Run tradeos eod --backfill." /></div>
  }
  if (data.sectors.length === 0) {
    return <div className="panel py-10"><EmptyState title="No sector labels yet" description="Sectors come from the Nifty 500 constituents file. Add it on the Setup tab, then reload." /></div>
  }

  const b = data.benchmark
  const sector = picked && data.sectors.some((s) => s.sector === picked) ? picked : data.sectors[0].sector

  return (
    <div className="space-y-4">
      <p className="text-sm is-muted">{data.sectors.length} Nifty 500 sectors · close of {fmtDate(data.date)}</p>

      <div className="flex flex-wrap items-center gap-x-6 gap-y-2">
        <SegmentedControl label="Period" size="sm" value={p.id} onChange={setPeriod}>
          {PERIODS.map((x) => <SegmentedControlItem key={x.id} value={x.id} label={x.label} />)}
        </SegmentedControl>
        {b && (
          <span className="text-sm">
            <span className="is-muted">{b.name}: </span>
            {PERIODS.map((x, i) => (
              <span key={x.id}>{i > 0 && <span className="is-muted"> · </span>}<span className="is-muted">{x.label} </span>{signed(b.returns[x.id], 2)}</span>
            ))}
          </span>
        )}
      </div>

      <Panel title={hasRel ? `Return vs ${b?.name ?? 'benchmark'}, ${p.long}` : `Median return, ${p.long}`}
             note="Median stock in each sector, minus the benchmark. Click a bar to open the sector.">
        <div style={{ height: Math.max(240, chart.length * 26 + 40) }} role="img" aria-label={`Sector returns over ${p.long}`}>
          <ResponsiveContainer width="100%" height="100%">
            <BarChart data={chart} layout="vertical" margin={{ left: 8, right: 24, top: 4, bottom: 4 }}>
              <CartesianGrid horizontal={false} stroke="var(--color-rule)" />
              <XAxis type="number" tickFormatter={(v: number) => `${v > 0 ? '+' : ''}${v.toFixed(0)}%`} stroke="var(--color-muted)" fontSize={12} />
              <YAxis type="category" dataKey="sector" width={230} stroke="var(--color-muted)" fontSize={12} interval={0} />
              <ReferenceLine x={0} stroke="var(--color-rule-2)" />
              <Tooltip formatter={(v) => [pct(Number(v), 2, true), hasRel ? 'vs benchmark' : 'median']} cursor={{ fill: 'var(--color-paper-3)' }}
                       contentStyle={{ background: 'var(--color-paper-2)', border: '1px solid var(--color-rule)' }} />
              <Bar dataKey="value" isAnimationActive={false} onClick={(d) => setPicked((d as unknown as { sector: string }).sector)} cursor="pointer">
                {chart.map((r) => (
                  <Cell key={r.sector} fill={(r.value as number) >= 0 ? 'var(--color-ok)' : 'var(--color-bad)'}
                        fillOpacity={r.sector === sector ? 1 : 0.7} />
                ))}
              </Bar>
            </BarChart>
          </ResponsiveContainer>
        </div>
      </Panel>

      <Panel title="All sectors" note={`Sorted by overall rank (average of the four period ranks). Click a row to open it.`} bodyClassName="p-2">
        <SectorTable rows={data.sectors} period={p.id} hasRel={hasRel} selected={sector} onPick={setPicked} />
      </Panel>

      <SectorDrill key={sector} sector={sector} period={p} onOpenStock={onOpenStock} />

      <p className="footnote">
        Sectors are the industry labels in the Nifty 500 list, and use today's members. Returns are NSE closing prices adjusted
        for splits, with invalid rows left out. {b?.source}. A strong sector is a place to look, not a buy signal.
      </p>
    </div>
  )
}

function SectorTable({ rows, period, hasRel, selected, onPick }: {
  rows: SectorRow[]; period: PeriodId; hasRel: boolean; selected: string; onPick: (s: string) => void
}) {
  const { sortedData, sortConfig } = useTableSortableState<SectorRow>({ data: rows, defaultSort: [{ sortKey: 'rank_overall', direction: 'ascending' }] })
  const sortable = useTableSortable<SectorRow>(sortConfig)
  const cols = useMemo<TableColumn<SectorRow>[]>(() => {
    const leader = (l: Leader) => (l ? <span className="text-sm"><span className="font-medium">{l.symbol}</span> {signed(l.ret)}</span> : '–')
    const rel = hasRel ? 'rel' : 'ret'
    return [
      { key: 'rank_overall', header: '#', width: pixel(48), align: 'end', sortable: true, renderCell: (r) => num(r.rank_overall) },
      { key: 'sector', header: 'Sector', width: proportional(2, { minWidth: 220 }), sortable: true, renderCell: (r) => (
        <button type="button" className={`text-left hover:underline ${r.sector === selected ? 'font-semibold' : ''}`} onClick={() => onPick(r.sector)}>{r.sector}</button>) },
      { key: 'stocks', header: 'Stocks', width: pixel(80), align: 'end', sortable: true, renderCell: (r) => num(r.stocks) },
      ...PERIODS.map((x) => ({
        key: `${rel}_${x.id}`, header: hasRel ? `${x.label} vs Nifty` : `${x.label} median`, width: pixel(104), align: 'end' as const, sortable: true,
        renderCell: (r: SectorRow) => <span className={x.id === period ? 'font-semibold' : ''}>{signed(r[`${rel}_${x.id}`])}</span>,
      })),
      { key: `up_${period}`, header: 'Stocks up', width: pixel(92), align: 'end', sortable: true, renderCell: (r) => share(r[`up_${period}`] as number | null) },
      { key: 'above_sma50_pct', header: 'Above 50d', width: pixel(92), align: 'end', sortable: true, renderCell: (r) => share(r.above_sma50_pct) },
      { key: `best_${period}`, header: 'Best', width: proportional(1, { minWidth: 140 }), renderCell: (r) => leader(r[`best_${period}`] as Leader) },
      { key: `worst_${period}`, header: 'Worst', width: proportional(1, { minWidth: 140 }), renderCell: (r) => leader(r[`worst_${period}`] as Leader) },
    ]
  }, [period, hasRel, selected, onPick])
  return <Table data={sortedData} columns={cols} idKey="sector" density="compact" verticalAlign="middle" hasHover plugins={{ sortable }} />
}

function SectorDrill({ sector, period, onOpenStock }: { sector: string; period: (typeof PERIODS)[number]; onOpenStock: (s: string) => void }) {
  const [d, setD] = useState<SectorDetail | null>(null)
  const [error, setError] = useState<string | null>(null)
  useEffect(() => { api.sector(sector).then(setD).catch((e) => setError(String(e))) }, [sector])

  const { sortedData, sortConfig } = useTableSortableState<ScreenRow>({ data: d?.stocks ?? [], defaultSort: [{ sortKey: String(period.col), direction: 'descending' }] })
  const sortable = useTableSortable<ScreenRow>(sortConfig)
  const cols = useMemo<TableColumn<ScreenRow>[]>(() => [
    { key: 'symbol', header: 'Stock', width: proportional(1.5, { minWidth: 180 }), sortable: true, renderCell: (r) => (
      <div className="min-w-0">
        <button type="button" className="link-sym" onClick={() => onOpenStock(r.symbol)}>{r.symbol}</button>
        {r.in_portfolio && <span className="ml-2"><Token label="Held" size="sm" color="blue" /></span>}
        <div className="text-xs is-muted truncate">{r.company}</div>
      </div>) },
    { key: 'close', header: 'Close', width: pixel(96), align: 'end', sortable: true, renderCell: (r) => <span className="measured">{r.close.toFixed(2)}</span> },
    ...PERIODS.map((x) => ({ key: String(x.col), header: x.label, width: pixel(80), align: 'end' as const, sortable: true, renderCell: (r: ScreenRow) => signed(r[x.col]) })),
    { key: 'rsi14', header: 'RSI', width: pixel(64), align: 'end', sortable: true, renderCell: (r) => <span className="measured">{r.rsi14 == null ? '–' : r.rsi14.toFixed(0)}</span> },
    { key: 'from_52w_high_pct', header: 'From 52w high', width: pixel(110), align: 'end', sortable: true, renderCell: (r) => signed(r.from_52w_high_pct) },
    { key: 'trend', header: 'Trend', width: pixel(116), sortable: true, renderCell: (r) => <Token label={r.trend} size="sm" color={TREND_TOKEN[r.trend] ?? 'gray'} /> },
  ], [onOpenStock])

  if (error) return <Banner status="error" title={`Could not load ${sector}`} description={error} collapsible={false} />
  if (!d) return <Skeleton height={320} />
  return (
    <Panel title={sector} note={`${d.stocks.length} stocks · equal-weight sector index vs ${d.benchmark_name}, last 3 months`} bodyClassName="p-2">
      <div className="h-60 px-2" role="img" aria-label={`${sector} index against ${d.benchmark_name}`}>
        <ResponsiveContainer width="100%" height="100%">
          <LineChart data={d.series} margin={{ left: 0, right: 16, top: 8, bottom: 0 }}>
            <CartesianGrid vertical={false} stroke="var(--color-rule)" />
            <XAxis dataKey="date" {...axis} minTickGap={48} tickFormatter={axisDate('short')} />
            <YAxis domain={['auto', 'auto']} stroke="var(--color-muted)" fontSize={12} width={44} />
            <ReferenceLine y={100} stroke="var(--color-rule-2)" />
            <Tooltip formatter={(v) => Number(v).toFixed(1)} contentStyle={{ background: 'var(--color-paper-2)', border: '1px solid var(--color-rule)' }} />
            <Legend wrapperStyle={{ fontSize: 12 }} />
            <Line type="linear" dataKey="sector" name={sector} stroke="var(--color-cool)" dot={false} strokeWidth={1.75} isAnimationActive={false} />
            <Line type="linear" dataKey="benchmark" name={d.benchmark_name} stroke="var(--color-muted)" strokeDasharray="4 3" dot={false} strokeWidth={1.25} isAnimationActive={false} />
          </LineChart>
        </ResponsiveContainer>
      </div>
      <Table data={sortedData} columns={cols} idKey="symbol" density="compact" verticalAlign="middle" hasHover plugins={{ sortable }} />
    </Panel>
  )
}
