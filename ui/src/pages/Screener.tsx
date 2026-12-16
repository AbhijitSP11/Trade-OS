import { PageHeader } from '../components/ui'
import { fmtDate } from '../format'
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
import { MultiSelector } from '@astryxdesign/core/MultiSelector'
import { api, type ScreenCondition, type ScreenRow, type Screener as ScreenerData } from '../api'
import { Panel } from '../components/Panel'
import { api2, type ScreenField } from '../api2'
import { AddFilter, FilterRow, describe, downloadCsv, passes, ready, slug } from '../components/ScreenBuilder'
import { pct, signClass } from '../format'
import { useUrlState } from '../useUrlState'

const TREND_TOKEN: Record<string, 'green' | 'red' | 'gray'> = { Uptrend: 'green', Downtrend: 'red' }
const ALL = 'all'

const signed = (v: number | null | undefined, d = 1) => <span className={`measured ${signClass(v)}`}>{pct(v, d, true)}</span>
const num = (v: number | null | undefined, d = 1) => <span className="measured">{v == null ? '–' : v.toFixed(d)}</span>
const ago = (d: number | null) => (d == null ? '–' : d === 0 ? 'today' : `${d}d ago`)

const COLS_KEY = 'tradeos-screener-cols'
const BASE_COLS = ['close', 'day_pct', 'ret_1m', 'ret_3m', 'ret_1y', 'rsi14', 'macd_cross_days', 'volume_ratio', 'traded_value_cr',
  'support_dist_pct', 'resistance_dist_pct', 'from_52w_high_pct', 'trend']
const DEFAULT_EXTRA = ['rs_rating', 'supertrend_up', 'adx14']

function extraColumn(f: ScreenField): TableColumn<ScreenRow> {
  const pctField = /%/.test(f.label)
  return {
    key: f.id, header: shortName(f), width: pixel(Math.max(84, Math.min(140, shortName(f).length * 8 + 28))), align: f.kind === 'bool' ? 'center' : 'end',
    sortable: true,
    renderCell: (r) => {
      const v = r[f.id] as number | boolean | null | undefined
      if (f.kind === 'bool') return v == null ? <span className="is-muted">–</span> : v ? <Token label="Yes" size="sm" color="green" /> : <span className="is-muted">No</span>
      if (pctField && /return|change|minus|vs|distance|gap/.test(f.label)) return signed(v as number | null)
      const whole = /0-99|0-100|sessions|in a row|swing lows/.test(f.label) || Math.abs((v as number) ?? 0) >= 100
      return num(v as number | null, whole ? 0 : 1)
    },
  }
}

const SHORT: Record<string, string> = {
  rs_rating: 'RS rating', supertrend_up: 'Supertrend up', adx14: 'ADX', atr_pct: 'ATR %', stoch_k: 'Stoch %K', stoch_d: 'Stoch %D',
  cci20: 'CCI', williams_r: 'Williams %R', mfi14: 'MFI', bb_pctb: 'Bollinger %B', bb_width_pct: 'BB width %', bb_squeeze: 'BB squeeze',
  ret_6m: '6M', ret_ytd: 'YTD', ret_3y: '3Y', ret_5y: '5Y', from_ath_pct: 'From ATH', rs_3m: 'RS 3M', rs_6m: 'RS 6M', rs_1y: 'RS 1Y',
  gap_pct: 'Gap', nr7: 'NR7', nr4: 'NR4', inside_bar: 'Inside bar', up_streak: 'Up days', down_streak: 'Down days',
  obv_rising: 'OBV rising', w_rsi14: 'Weekly RSI', w_above_sma30: 'Above 30W', w_sma30_rising: '30W rising',
  w_macd_above_signal: 'Weekly MACD', w_breakout_52: '52W breakout (wk)', w_ret_4w: '4W', deliv_pct: 'Delivery %',
  deliv_pct_avg20: 'Deliv 20d', deliv_ratio: 'Deliv × avg', roe: 'ROE', roce: 'ROCE', pe: 'P/E', pb: 'P/B', debt_equity: 'D/E',
  peg: 'PEG', ev_ebitda: 'EV/EBITDA', cdl_bullish_any: 'Bullish candle', cdl_bearish_any: 'Bearish candle', supertrend_flip_days: 'ST flip', plus_di: '+DI', minus_di: '−DI', ret_1w: '1W',
}
function shortName(f: ScreenField): string {
  if (SHORT[f.id]) return SHORT[f.id]
  if (f.id.startsWith('cdl_')) return f.label.replace(/^candle today: /, '').replace(/ \((bullish|bearish|neutral)\)$/, '').replace(/^./, (c) => c.toUpperCase())
  const m = /^(sma|ema)(\d+)$/.exec(f.id)
  if (m) return `${m[1].toUpperCase()} ${m[2]}`
  return f.id.replace(/_/g, ' ').replace(/^./, (c) => c.toUpperCase())
}

function columns(onOpenStock: (s: string) => void, extra: ScreenField[]): TableColumn<ScreenRow>[] {
  return [
    { key: 'symbol', header: 'Stock', width: proportional(1.5, { minWidth: 180 }), sortable: true, renderCell: (r) => (
      <div className="min-w-0">
        <button type="button" className="link-sym" onClick={() => onOpenStock(r.symbol)}>{r.symbol}</button>
        {r.in_portfolio && <span className="ml-2"><Token label="Held" size="sm" color="blue" /></span>}
        <div className="text-xs is-muted truncate">{r.company || r.sector || ''}</div>
      </div>) },
    { key: 'close', header: 'Close', width: pixel(96), align: 'end', sortable: true, renderCell: (r) => num(r.close, 2) },
    { key: 'day_pct', header: 'Day', width: pixel(76), align: 'end', sortable: true, renderCell: (r) => signed(r.day_pct) },
    // Picked columns and fields your filters use come right after the price, so they are on screen.
    ...extra.map(extraColumn),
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

function loadCols(): string[] {
  try {
    const v = JSON.parse(localStorage.getItem(COLS_KEY) ?? 'null')
    return Array.isArray(v) ? v.filter((x) => typeof x === 'string') : DEFAULT_EXTRA
  } catch { return DEFAULT_EXTRA }
}

export function Screener({ onOpenStock }: { onOpenStock: (s: string) => void }) {
  const [data, setData] = useState<ScreenerData | null>(null)
  const [fields, setFields] = useState<ScreenField[]>([])
  const [error, setError] = useState<string | null>(null)
  const [presetId, setPresetId] = useUrlState('screen', 'breakout')
  const [universe, setUniverse] = useState('nifty500')
  const [trend, setTrend] = useState(ALL)
  const [sector, setSector] = useState(ALL)
  const [minTv, setMinTv] = useState('preset')
  const [q, setQ] = useState('')
  const [limit, setLimit] = useState(100)
  const [filters, setFilters] = useState<ScreenCondition[]>([])
  const [extraCols, setExtraCols] = useState<string[]>(loadCols)
  const [saveName, setSaveName] = useState('')
  const [saveMsg, setSaveMsg] = useState<{ ok: boolean; text: string } | null>(null)
  const [alertMsg, setAlertMsg] = useState<string | null>(null)

  const load = () => api.screener().then(setData).catch((e) => setError(String(e)))
  useEffect(() => { load(); api2.screenFields().then(setFields).catch(() => setFields([])) }, [])
  useEffect(() => { localStorage.setItem(COLS_KEY, JSON.stringify(extraCols)) }, [extraCols])

  const fieldById = useMemo(() => Object.fromEntries(fields.map((f) => [f.id, f])), [fields])
  const preset = data?.presets.find((p) => p.id === presetId) ?? null
  const hasNifty = !!data?.rows.some((r) => r.in_nifty500)
  const hasHeld = !!data?.rows.some((r) => r.in_portfolio)
  const uni = universe === 'nifty500' && !hasNifty ? ALL : universe
  const sectors = useMemo(() => [...new Set((data?.rows ?? []).map((r) => r.sector).filter((x): x is string => !!x))].sort(), [data])
  const active = filters.filter(ready)

  // The screen's own conditions, with the liquidity override, plus the filters added here.
  const conditions = useMemo(() => {
    let conds = preset ? [...preset.conditions] : []
    if (minTv !== 'preset') conds = [...conds.filter((c) => c.field !== 'traded_value_cr'), { field: 'traded_value_cr', op: '>=', value: Number(minTv) }]
    return [...conds, ...active]
  }, [preset, minTv, active])

  const rows = useMemo(() => {
    if (!data) return []
    return data.rows.filter((r) =>
      (uni === ALL || (uni === 'nifty500' && r.in_nifty500) || (uni === 'portfolio' && r.in_portfolio)) &&
      (trend === ALL || r.trend === trend) &&
      (sector === ALL || r.sector === sector) &&
      (!q || `${r.symbol} ${r.company}`.toLowerCase().includes(q.toLowerCase())) &&
      conditions.every((c) => passes(r, c)))
  }, [data, uni, trend, sector, q, conditions])

  // Columns: the usual ones, the ones picked, and any field a filter uses.
  const shownExtra = useMemo(() => {
    const ids = [...extraCols, ...active.flatMap((c) => [c.field, ...(typeof c.value === 'string' ? [c.value] : [])])]
    return [...new Set(ids)].filter((id) => !BASE_COLS.includes(id) && fieldById[id]).map((id) => fieldById[id])
  }, [extraCols, active, fieldById])

  async function save() {
    const label = saveName.trim()
    if (!label) { setSaveMsg({ ok: false, text: 'Give the screen a name first.' }); return }
    const id = slug(label)
    try {
      await api2.saveScreen({
        id, label, description: conditions.map((c) => describe(c, fieldById)).join('; ').slice(0, 300),
        conditions, sort: preset?.sort ?? active[0]?.field ?? 'traded_value_cr', descending: preset?.descending ?? true,
      })
      setSaveMsg({ ok: true, text: `Saved as "${label}". It is now in the list of screens above.` })
      setFilters([]); setSaveName('')
      await load()
      setPresetId(id)
    } catch (e) {
      setSaveMsg({ ok: false, text: String(e).replace(/^Error: /, '') })
    }
  }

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
  const colOptions = fields.filter((f) => !BASE_COLS.includes(f.id) && !['in_nifty500', 'in_portfolio'].includes(f.id))
    .map((f) => ({ value: f.id, label: f.label }))
  const csvCols = ['symbol', 'company', 'sector', ...BASE_COLS, ...shownExtra.map((f) => f.id)]
  return (
    <div className="space-y-4">
      <PageHeader eyebrow="Research" title="Screener"
                  description="Filter the Nifty 500 by price, trend, momentum, volume and company numbers. Start from a preset, add your own filters, save the screen."
                  meta={[`${data.rows.length.toLocaleString('en-IN')} stocks with data`, `close of ${fmtDate(data.date)}`]} />

      <div className="flex flex-wrap gap-2" role="group" aria-label="Screens">
        {presetOptions.map((p) => (
          <Button key={p.value} label={p.label} size="sm" variant={presetId === p.value ? 'primary' : 'secondary'}
                  onClick={() => { setPresetId(p.value); setLimit(100); setSaveMsg(null); setAlertMsg(null) }} />
        ))}
      </div>

      <Panel
        title={preset ? preset.label : 'All stocks'}
        note={preset ? preset.description : 'Every stock that traded on the latest day. Sort any column.'}
        bodyClassName="p-2"
      >
        {preset?.custom && (
          <p className="px-2 pb-2 text-sm is-muted">Your saved screen: {preset.conditions.map((c) => describe(c, fieldById)).join(', ')}.{' '}
            <button type="button" className="underline" onClick={async () => { await api2.dropScreen(preset.id); setPresetId('breakout'); await load() }}>Remove it</button>.</p>
        )}
        <div className="flex flex-wrap items-center gap-3 px-2 pb-3 pt-1">
          <TextInput label="Search" isLabelHidden value={q} onChange={(v) => setQ(v)} placeholder="Symbol or name" width={200} size="sm" />
          <Selector label="Universe" isLabelHidden size="sm" width={170} value={uni} onChange={(v) => setUniverse(v ?? ALL)}
                    options={[{ value: 'nifty500', label: 'Nifty 500', disabled: !hasNifty }, { value: ALL, label: 'All NSE stocks' },
                              { value: 'portfolio', label: 'My portfolio', disabled: !hasHeld }]} />
          <Selector label="Sector" isLabelHidden size="sm" width={200} hasSearch value={sector} onChange={(v) => setSector(v ?? ALL)}
                    options={[{ value: ALL, label: 'Any sector' }, ...sectors.map((x) => ({ value: x, label: x }))]} />
          <Selector label="Trend" isLabelHidden size="sm" width={150} value={trend} onChange={(v) => setTrend(v ?? ALL)}
                    options={[{ value: ALL, label: 'Any trend' }, { value: 'Uptrend', label: 'Uptrend' }, { value: 'Mixed', label: 'Mixed' }, { value: 'Downtrend', label: 'Downtrend' }]} />
          <Selector label="Liquidity" isLabelHidden size="sm" width={190} value={minTv} onChange={(v) => setMinTv(v ?? 'preset')}
                    options={[{ value: 'preset', label: preset ? 'Liquidity: screen default' : 'Liquidity: any' }, { value: '0', label: 'Any liquidity' },
                              { value: '1', label: '₹1 cr+/day' }, { value: '10', label: '₹10 cr+/day' }, { value: '50', label: '₹50 cr+/day' },
                              { value: '200', label: '₹200 cr+/day (large)' }]} />
        </div>

        <div className="screen-builder mx-2 mb-3">
          <div className="flex flex-wrap items-center gap-2">
            <span className="label">Your filters</span>
            <span className="text-sm is-muted">{filters.length ? 'added on top of the screen above' : 'none yet. Add one to narrow the list, e.g. RSI at least 50, or close crosses above EMA 20.'}</span>
          </div>
          {filters.map((c, i) => (
            <FilterRow key={i} cond={c} fields={fields}
                       onChange={(nc) => { setFilters(filters.map((x, j) => (j === i ? nc : x))); setSaveMsg(null) }}
                       onRemove={() => setFilters(filters.filter((_, j) => j !== i))} />
          ))}
          <div className="flex flex-wrap items-center gap-2">
            <AddFilter fields={fields} onAdd={(c) => { setFilters([...filters, c]); setSaveMsg(null) }} />
            {filters.length > 0 && <Button label="Clear filters" size="sm" variant="ghost" onClick={() => setFilters([])} />}
            <span className="flex-1" />
            <TextInput label="Screen name" isLabelHidden size="sm" width={200} placeholder="Name to save as" value={saveName} onChange={setSaveName} />
            <Button label="Save as my screen" size="sm" variant="secondary" isDisabled={!conditions.length} onClick={save} />
          </div>
          {saveMsg && <p className={`text-sm ${saveMsg.ok ? 'is-ok' : 'is-bad'}`}>{saveMsg.text}</p>}
        </div>

        <div className="flex flex-wrap items-center gap-3 px-2 pb-3">
          <MultiSelector label="Columns" isLabelHidden size="sm" width={220} hasSearch triggerDisplay="count" placeholder="More columns"
                         formatValue={(items) => `${items.length} more columns`} value={extraCols} onChange={setExtraCols} options={colOptions} />
          <Button label="Download CSV" size="sm" variant="ghost" isDisabled={!rows.length}
                  onClick={() => downloadCsv(rows, csvCols, `screen-${presetId}-${data.date}`)} />
          {preset && (
            <Button label="Alert me on new stocks" size="sm" variant="ghost" isDisabled={!!alertMsg}
                    onClick={async () => {
                      try {
                        await api2.addAlert({ kind: 'screen_enter', screen: preset.id, note: `New stock in ${preset.label}` })
                        setAlertMsg(`Alert set. After each daily run, the Inbox lists stocks that newly join "${preset.label}".`)
                      } catch (e) { setAlertMsg(String(e).replace(/^Error: /, '')) }
                    }} />
          )}
          <span className="label ml-auto measured">{rows.length} matches</span>
        </div>
        {alertMsg && <p className="px-2 pb-3 text-sm is-muted">{alertMsg}</p>}
        {rows.length === 0 ? (
          <p className="px-2 pb-3 text-sm is-muted">No stock passes this screen today. Try another screen, remove a filter, or widen the universe or liquidity.</p>
        ) : (
          // Keyed by screen so each screen opens sorted by its own column.
          <Results key={presetId} rows={rows} sortKey={preset?.sort ?? 'traded_value_cr'} descending={preset?.descending ?? true}
                   limit={limit} onMore={() => setLimit(limit + 200)} onOpenStock={onOpenStock} extra={shownExtra} />
        )}
      </Panel>
      <p className="footnote">
        Indicators use NSE closing prices, adjusted for splits, with invalid rows left out. RSI is 14-day (Wilder), MACD is 12/26/9,
        Supertrend is 10/3, relative strength compares returns with the Nifty 50. "Crosses" means it happened at today's close.
        Weekly fields group days into weeks ending Friday. Delivery % needs NSE's full bhavcopy rows, and company numbers come from
        Upstox or your fundamentals CSV; stocks without them are left out of a filter on them.
        Size uses traded value per day, since market cap is not in the free data yet.
        A screen is a starting point for research, not a buy or sell signal. Click a symbol to open its chart.
      </p>
    </div>
  )
}

function Results({ rows, sortKey, descending, limit, onMore, onOpenStock, extra }: {
  rows: ScreenRow[]; sortKey: string; descending: boolean; limit: number; onMore: () => void; onOpenStock: (s: string) => void; extra: ScreenField[]
}) {
  const { sortedData, sortConfig } = useTableSortableState<ScreenRow>({
    data: rows, defaultSort: [{ sortKey, direction: descending ? 'descending' : 'ascending' }],
  })
  const sortable = useTableSortable<ScreenRow>(sortConfig)
  const cols = useMemo(() => columns(onOpenStock, extra), [onOpenStock, extra])
  return (
    <div className="overflow-x-auto">
      <Table data={sortedData.slice(0, limit)} columns={cols} idKey="symbol" density="compact" verticalAlign="middle" hasHover plugins={{ sortable }} />
      {sortedData.length > limit && (
        <div className="flex justify-center p-3">
          <Button label={`Show ${Math.min(200, sortedData.length - limit)} more`} size="sm" variant="secondary" onClick={onMore} />
        </div>
      )}
    </div>
  )
}
