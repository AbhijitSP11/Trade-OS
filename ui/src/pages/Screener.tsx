import { useEffect, useMemo, useState } from 'react'
import { Table, pixel, proportional, useTableSortable, useTableSortableState } from '@astryxdesign/core/Table'
import type { TableColumn } from '@astryxdesign/core/Table'
import { Selector } from '@astryxdesign/core/Selector'
import { TextInput } from '@astryxdesign/core/TextInput'
import { Token } from '@astryxdesign/core/Token'
import { Skeleton } from '@astryxdesign/core/Skeleton'
import { Banner } from '@astryxdesign/core/Banner'
import { EmptyState } from '@astryxdesign/core/EmptyState'
import { Button } from '@astryxdesign/core/Button'
import { api, type ScreenCondition, type ScreenRow, type Screener as ScreenerData } from '../api'
import { Panel } from '../components/Panel'
import { api2 } from '../api2'
import { pct, signClass } from '../format'
import { useUrlState } from '../useUrlState'

const TREND_TOKEN: Record<string, 'green' | 'red' | 'gray'> = { Uptrend: 'green', Downtrend: 'red' }
const ALL = 'all'

function passes(r: ScreenRow, c: ScreenCondition): boolean {
  const v = r[c.field]
  if (v === null || v === undefined) return false
  if (c.op === '==') return v === c.value
  if (c.op === '>=') return (v as number) >= (c.value as number)
  return (v as number) <= (c.value as number)
}

const signed = (v: number | null | undefined, d = 1) => <span className={`measured ${signClass(v)}`}>{pct(v, d, true)}</span>
const num = (v: number | null | undefined, d = 1) => <span className="measured">{v == null ? '–' : v.toFixed(d)}</span>
const ago = (d: number | null) => (d == null ? '–' : d === 0 ? 'today' : `${d}d ago`)

function columns(onOpenStock: (s: string) => void): TableColumn<ScreenRow>[] {
  return [
    { key: 'symbol', header: 'Stock', width: proportional(1.5, { minWidth: 180 }), sortable: true, renderCell: (r) => (
      <div className="min-w-0">
        <button type="button" className="font-medium hover:underline" onClick={() => onOpenStock(r.symbol)}>{r.symbol}</button>
        {r.in_portfolio && <span className="ml-2"><Token label="Held" size="sm" color="blue" /></span>}
        <div className="text-xs is-muted truncate">{r.company || r.sector || ''}</div>
      </div>) },
    { key: 'close', header: 'Close', width: pixel(96), align: 'end', sortable: true, renderCell: (r) => num(r.close, 2) },
    { key: 'day_pct', header: 'Day', width: pixel(76), align: 'end', sortable: true, renderCell: (r) => signed(r.day_pct) },
    { key: 'ret_1m', header: '1M', width: pixel(76), align: 'end', sortable: true, renderCell: (r) => signed(r.ret_1m) },
    { key: 'ret_3m', header: '3M', width: pixel(80), align: 'end', sortable: true, renderCell: (r) => signed(r.ret_3m) },
    { key: 'ret_1y', header: '1Y', width: pixel(84), align: 'end', sortable: true, renderCell: (r) => signed(r.ret_1y) },
    { key: 'rsi14', header: 'RSI', width: pixel(64), align: 'end', sortable: true, renderCell: (r) => num(r.rsi14, 0) },
    { key: 'macd_cross_days', header: 'MACD cross', width: pixel(96), align: 'end', sortable: true,
      renderCell: (r) => <span className="measured is-muted">{ago(r.macd_cross_days)}</span> },
    { key: 'volume_ratio', header: 'Vol × avg', width: pixel(88), align: 'end', sortable: true, renderCell: (r) => num(r.volume_ratio, 1) },
    { key: 'traded_value_cr', header: '₹ cr/day', width: pixel(88), align: 'end', sortable: true, renderCell: (r) => num(r.traded_value_cr, 1) },
    { key: 'support_dist_pct', header: 'Above support', width: pixel(110), align: 'end', sortable: true,
      renderCell: (r) => <span className="measured" title={r.support != null ? `support ${r.support}, ${r.support_touches} touches` : 'no support level found'}>{r.support_dist_pct == null ? '–' : `${(r.support_dist_pct as number).toFixed(1)}%`}</span> },
    { key: 'resistance_dist_pct', header: 'To resistance', width: pixel(110), align: 'end', sortable: true,
      renderCell: (r) => <span className="measured" title={r.resistance != null ? `resistance ${r.resistance}` : 'no resistance above'}>{r.resistance_dist_pct == null ? '–' : `${(r.resistance_dist_pct as number).toFixed(1)}%`}</span> },
    { key: 'from_52w_high_pct', header: 'From 52w high', width: pixel(110), align: 'end', sortable: true, renderCell: (r) => signed(r.from_52w_high_pct) },
    { key: 'trend', header: 'Trend', width: pixel(116), sortable: true,
      renderCell: (r) => <Token label={r.trend} size="sm" color={TREND_TOKEN[r.trend] ?? 'gray'} /> },
  ]
}

export function Screener({ onOpenStock }: { onOpenStock: (s: string) => void }) {
  const [data, setData] = useState<ScreenerData | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [presetId, setPresetId] = useUrlState('screen', 'breakout')
  const [universe, setUniverse] = useState('nifty500')
  const [trend, setTrend] = useState(ALL)
  const [minTv, setMinTv] = useState('preset')
  const [q, setQ] = useState('')
  const [limit, setLimit] = useState(100)

  useEffect(() => { api.screener().then(setData).catch((e) => setError(String(e))) }, [])

  const preset = data?.presets.find((p) => p.id === presetId) ?? null
  const hasNifty = !!data?.rows.some((r) => r.in_nifty500)
  const hasHeld = !!data?.rows.some((r) => r.in_portfolio)
  const uni = universe === 'nifty500' && !hasNifty ? ALL : universe

  const rows = useMemo(() => {
    if (!data) return []
    let conds = preset ? preset.conditions : []
    if (minTv !== 'preset') conds = [...conds.filter((c) => c.field !== 'traded_value_cr'), { field: 'traded_value_cr', op: '>=', value: Number(minTv) }]
    return data.rows.filter((r) =>
      (uni === ALL || (uni === 'nifty500' && r.in_nifty500) || (uni === 'portfolio' && r.in_portfolio)) &&
      (trend === ALL || r.trend === trend) &&
      (!q || `${r.symbol} ${r.company}`.toLowerCase().includes(q.toLowerCase())) &&
      conds.every((c) => passes(r, c)))
  }, [data, preset, uni, trend, minTv, q])


  if (error) return <Banner status="error" title="Could not load the screener" description={error} collapsible={false} />
  if (!data) return <Skeleton height={420} />
  if (!data.date) {
    return (
      <div className="panel py-10">
        <EmptyState title="No market data yet" description="The screener runs on the NSE data you have fetched. Run tradeos eod --backfill (a year or more of history makes the 200-day average and 52-week numbers meaningful)." />
      </div>
    )
  }

  const presetOptions = [...data.presets.map((p) => ({ value: p.id, label: p.custom ? `${p.label} (yours)` : p.label })), { value: 'none', label: 'All stocks (no filter)' }]
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-baseline justify-between gap-3">
        <h1 className="text-[length:var(--text-xl)]">Screener</h1>
        <span className="measured is-muted">{data.rows.length.toLocaleString('en-IN')} stocks with data · close of {data.date}</span>
      </div>

      <div className="flex flex-wrap gap-2" role="group" aria-label="Screens">
        {presetOptions.map((p) => (
          <Button key={p.value} label={p.label} size="sm" variant={presetId === p.value ? 'primary' : 'secondary'}
                  onClick={() => { setPresetId(p.value); setLimit(100) }} />
        ))}
      </div>

      <Panel
        title={preset ? preset.label : 'All stocks'}
        note={preset ? preset.description : 'Every stock that traded on the latest day. Sort any column.'}
        bodyClassName="p-2"
      >
        {preset?.custom && (
          <p className="px-2 pb-2 text-sm is-muted">Your saved screen: {preset.conditions.map((c) => `${c.field} ${c.op} ${String(c.value)}`).join(', ')}.{' '}
            <button type="button" className="underline" onClick={async () => { await api2.dropScreen(preset.id); window.location.reload() }}>Remove it</button>.
            Make more with /screen in Claude Code.</p>
        )}
        <div className="flex flex-wrap items-center gap-3 px-2 pb-3 pt-1">
          <TextInput label="Search" isLabelHidden value={q} onChange={(v) => setQ(v)} placeholder="Symbol or name" width={200} size="sm" />
          <Selector label="Universe" isLabelHidden size="sm" width={170} value={uni} onChange={(v) => setUniverse(v ?? ALL)}
                    options={[{ value: 'nifty500', label: 'Nifty 500', isDisabled: !hasNifty }, { value: ALL, label: 'All NSE stocks' },
                              { value: 'portfolio', label: 'My portfolio', isDisabled: !hasHeld }]} />
          <Selector label="Trend" isLabelHidden size="sm" width={150} value={trend} onChange={(v) => setTrend(v ?? ALL)}
                    options={[{ value: ALL, label: 'Any trend' }, { value: 'Uptrend', label: 'Uptrend' }, { value: 'Mixed', label: 'Mixed' }, { value: 'Downtrend', label: 'Downtrend' }]} />
          <Selector label="Liquidity" isLabelHidden size="sm" width={190} value={minTv} onChange={(v) => setMinTv(v ?? 'preset')}
                    options={[{ value: 'preset', label: preset ? 'Liquidity: screen default' : 'Liquidity: any' }, { value: '0', label: 'Any liquidity' },
                              { value: '1', label: '₹1 cr+/day' }, { value: '10', label: '₹10 cr+/day' }, { value: '50', label: '₹50 cr+/day' }]} />
          <span className="label ml-auto measured">{rows.length} matches</span>
        </div>
        {rows.length === 0 ? (
          <p className="px-2 pb-3 text-sm is-muted">No stock passes this screen today. Try another screen, or widen the universe or liquidity.</p>
        ) : (
          // Keyed by screen so each screen opens sorted by its own column.
          <Results key={presetId} rows={rows} sortKey={preset?.sort ?? 'traded_value_cr'} descending={preset?.descending ?? true}
                   limit={limit} onMore={() => setLimit(limit + 200)} onOpenStock={onOpenStock} />
        )}
      </Panel>
      <p className="text-sm is-muted max-w-[80ch]">
        Indicators use NSE closing prices, adjusted for splits, with invalid rows left out. RSI is 14-day (Wilder), MACD is 12/26/9.
        A screen is a starting point for research, not a buy or sell signal. Click a symbol to open its chart.
      </p>
    </div>
  )
}

function Results({ rows, sortKey, descending, limit, onMore, onOpenStock }: {
  rows: ScreenRow[]; sortKey: string; descending: boolean; limit: number; onMore: () => void; onOpenStock: (s: string) => void
}) {
  const { sortedData, sortConfig } = useTableSortableState<ScreenRow>({
    data: rows, defaultSort: [{ sortKey, direction: descending ? 'descending' : 'ascending' }],
  })
  const sortable = useTableSortable<ScreenRow>(sortConfig)
  const cols = useMemo(() => columns(onOpenStock), [onOpenStock])
  return (
    <>
      <Table data={sortedData.slice(0, limit)} columns={cols} idKey="symbol" density="compact" verticalAlign="middle" hasHover plugins={{ sortable }} />
      {sortedData.length > limit && (
        <div className="flex justify-center p-3">
          <Button label={`Show ${Math.min(200, sortedData.length - limit)} more`} size="sm" variant="secondary" onClick={onMore} />
        </div>
      )}
    </>
  )
}
