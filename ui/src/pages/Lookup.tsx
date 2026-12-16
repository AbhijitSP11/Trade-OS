import { useEffect, useMemo, useState } from 'react'
import { Typeahead, TypeaheadItem } from '@astryxdesign/core/Typeahead'
import type { SearchableItem, SearchSource } from '@astryxdesign/core/Typeahead'
import { SegmentedControl, SegmentedControlItem } from '@astryxdesign/core/SegmentedControl'
import { Table, pixel, proportional } from '@astryxdesign/core/Table'
import type { TableColumn } from '@astryxdesign/core/Table'
import { Token } from '@astryxdesign/core/Token'
import { Skeleton } from '@astryxdesign/core/Skeleton'
import { Banner } from '@astryxdesign/core/Banner'
import { EmptyState } from '@astryxdesign/core/EmptyState'
import { Button } from '@astryxdesign/core/Button'
import { PaperBuyButton } from '../components/Bits'
import { TimeMachineButton } from '../components/TimeMachine'
import { api, type QualityStatus, type StockBar, type StockHistory, type StockHit } from '../api'
import { Panel } from '../components/Panel'
import { PriceChart, type Candle, type Level } from '../components/PriceChart'
import { api2, type Levels } from '../api2'
import { pct } from '../format'

type Item = SearchableItem<StockHit>

const toItem = (h: StockHit): Item => ({ id: h.symbol, label: h.symbol, auxiliaryData: h })

const source: SearchSource<Item> = {
  search: async (q) => (await api.stocks(q)).map(toItem),
  bootstrap: async () => (await api.stocks('')).map(toItem),
}

const STATUS_LABEL: Record<QualityStatus, string> = { VERIFIED: 'Verified', UNVERIFIED: 'Unverified', INVALID: 'Invalid' }
const STATUS_TOKEN: Record<QualityStatus, 'green' | 'gray' | 'red'> = { VERIFIED: 'green', UNVERIFIED: 'gray', INVALID: 'red' }

const RANGES = [
  { value: '3m', label: '3M', days: 92 },
  { value: '1y', label: '1Y', days: 366 },
  { value: '3y', label: '3Y', days: 1096 },
  { value: '5y', label: '5Y', days: 1827 },
  { value: 'all', label: 'All', days: 0 },
]

const price = (v: number | null | undefined) => (v == null ? '–' : v.toLocaleString('en-IN', { minimumFractionDigits: 2, maximumFractionDigits: 2 }))
const qty = (v: number | null | undefined) => (v == null ? '–' : Math.round(v).toLocaleString('en-IN'))
const compact = (v: number) => (v >= 1e7 ? `${(v / 1e7).toFixed(1)}Cr` : v >= 1e5 ? `${(v / 1e5).toFixed(1)}L` : v >= 1e3 ? `${(v / 1e3).toFixed(0)}K` : String(v))

interface Row extends StockBar, Record<string, unknown> { id: string }

const columns: TableColumn<Row>[] = [
  { key: 'date', header: 'Date', width: pixel(112), renderCell: (r) => <span className="measured">{r.date}</span> },
  { key: 'open', header: 'Open', width: pixel(96), align: 'end', renderCell: (r) => <span className="measured">{price(r.open)}</span> },
  { key: 'high', header: 'High', width: pixel(96), align: 'end', renderCell: (r) => <span className="measured">{price(r.high)}</span> },
  { key: 'low', header: 'Low', width: pixel(96), align: 'end', renderCell: (r) => <span className="measured">{price(r.low)}</span> },
  { key: 'close', header: 'Close', width: pixel(96), align: 'end', renderCell: (r) => <span className="measured">{price(r.close)}</span> },
  { key: 'volume', header: 'Volume', width: pixel(116), align: 'end', renderCell: (r) => <span className="measured">{qty(r.volume)}</span> },
  { key: 'deliv_pct', header: 'Deliv.', width: pixel(76), align: 'end', renderCell: (r) => <span className="measured">{r.deliv_pct == null ? '–' : pct(r.deliv_pct, 0)}</span> },
  { key: 'status', header: 'Status', width: pixel(116), renderCell: (r) => r.status
      ? <Token label={STATUS_LABEL[r.status]} color={STATUS_TOKEN[r.status]} size="sm" />
      : <span className="text-sm is-muted">Not checked</span> },
  { key: 'reasons', header: 'Notes', width: proportional(2, { minWidth: 200 }), renderCell: (r) => (
      <span className="text-sm is-muted">{[r.reasons, r.symbol !== r.id.split(':')[0] ? `traded as ${r.symbol}` : ''].filter(Boolean).join('; ')}</span>) },
]

function Reading({ label, value, sub, cls = '' }: { label: string; value: string; sub?: string; cls?: string }) {
  return (
    <div className="px-4 py-3">
      <div className="label">{label}</div>
      <div className={`reading-s mt-1 ${cls}`}>{value}</div>
      {sub && <div className="measured is-muted mt-0.5">{sub}</div>}
    </div>
  )
}

export function Lookup({ symbol, onSymbol, onDeepResearch }: { symbol: string; onSymbol: (s: string) => void; onDeepResearch?: (s: string) => void }) {
  const [picked, setPicked] = useState<Item | null>(null)
  const [data, setData] = useState<StockHistory | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [loading, setLoading] = useState(false)
  const [range, setRange] = useState('1y')
  const [mode, setMode] = useState('actual')
  const [chartStyle, setChartStyle] = useState('candles')
  const [showLevels, setShowLevels] = useState(true)
  const [lv, setLv] = useState<Levels | null>(null)
  useEffect(() => { setLv(null); if (symbol) api2.levels(symbol).then(setLv).catch(() => setLv(null)) }, [symbol])
  // Levels are on split-adjusted prices; draw them only on that basis (or when there were no splits).
  const levelLines = useMemo<Level[]>(() => (!lv || (mode !== 'adjusted' && data?.has_splits)) ? [] : lv.levels.filter((l) =>
    l.price === lv.support?.price || l.price === lv.resistance?.price || (l.touches >= 3 && Math.abs(l.distance_pct) <= 15)
  ).map((l) => ({
    price: l.price, kind: l.kind, title: `${l.kind === 'support' ? 'S' : 'R'} ×${l.touches}`,
  })), [lv, mode, data])
  const [shown, setShown] = useState(30)

  useEffect(() => {
    if (!symbol) { setData(null); return }
    let live = true
    setLoading(true); setError(null); setShown(30)
    api.stock(symbol)
      .then((d) => { if (live) { setData(d); setPicked({ id: d.symbol, label: d.symbol }) } })
      .catch((e) => { if (live) { setData(null); setError(String(e).replace(/^Error: \d+ /, '')) } })
      .finally(() => { if (live) setLoading(false) })
    return () => { live = false }
  }, [symbol])

  const view = useMemo(() => {
    if (!data) return []
    const days = RANGES.find((r) => r.value === range)?.days ?? 0
    const last = new Date(data.last_date)
    const from = days ? new Date(last.getTime() - days * 864e5).toISOString().slice(0, 10) : ''
    return data.bars.filter((b) => b.date >= from).map((b) => {
      const c = mode === 'adjusted' ? b.split_adj_close : b.close
      return { ...b, price: c, flagged: b.status && b.status !== 'VERIFIED' ? c : null }
    })
  }, [data, range, mode])

  // Candles in the chosen price basis: split-adjusted scales open/high/low by the same factor as the close.
  const candles = useMemo<Candle[]>(() => view.map((b) => {
    const f = mode === 'adjusted' && b.close && b.split_adj_close ? b.split_adj_close / b.close : 1
    const m = (v: number | null) => (v == null ? null : v * f)
    return { date: b.date, open: m(b.open), high: m(b.high), low: m(b.low), close: b.price, volume: b.volume, flagged: !!b.flagged }
  }), [view, mode])

  const stats = useMemo(() => {
    if (!data || data.bars.length === 0) return null
    const b = data.bars
    const last = b[b.length - 1]
    const prev = b.length > 1 ? b[b.length - 2] : null
    const yearFrom = new Date(new Date(last.date).getTime() - 365 * 864e5).toISOString().slice(0, 10)
    const year = b.filter((x) => x.date >= yearFrom && x.status !== 'INVALID')  // broken rows never set a high or low
    const hi = Math.max(...year.map((x) => (x.high ?? 0) * ((x.split_adj_close ?? x.close ?? 0) / (x.close || 1))))
    const lo = Math.min(...year.map((x) => (x.low ?? Infinity) * ((x.split_adj_close ?? x.close ?? 0) / (x.close || 1))))
    const recent = b.slice(-20)
    const avgVol = recent.reduce((a, x) => a + (x.volume ?? 0), 0) / recent.length
    const change = prev && prev.split_adj_close && last.split_adj_close ? (last.split_adj_close / prev.split_adj_close - 1) * 100 : null
    return { last, change, hi, lo, avgVol }
  }, [data])

  const tableRows: Row[] = useMemo(() => (data ? [...data.bars].reverse().map((b) => ({ ...b, id: `${data.symbol}:${b.date}` })) : []), [data])

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <h1 className="text-[length:var(--text-xl)]">Stock lookup</h1>
        <Typeahead<Item>
          label="Find a stock"
          isLabelHidden
          placeholder="Symbol, company or old symbol"
          width={360}
          searchSource={source}
          value={picked}
          hasEntriesOnFocus
          maxMenuItems={12}
          emptySearchText="No stored stock matches. Only stocks in your NSE data are listed."
          onChange={(item) => { setPicked(item); if (item) onSymbol(item.id) }}
          renderItem={(item) => {
            const h = item.auxiliaryData
            const desc = [h?.company, h?.matched_former ? `formerly ${h.matched_former}` : ''].filter(Boolean).join(' · ')
            return <TypeaheadItem item={item} description={desc || undefined} />
          }}
        />
      </div>
      {data && (
        <div className="flex flex-wrap items-start gap-2">
          <PaperBuyButton key={data.symbol} symbol={data.symbol} source="lookup" />
          <TimeMachineButton key={`tm-${data.symbol}`} symbol={data.symbol} />
          {onDeepResearch && <Button label="Deep research" size="sm" variant="secondary" onClick={() => onDeepResearch(data.symbol)}
                                     tooltip="Read the company's annual report and call transcripts with Gemini" />}
        </div>
      )}

      {error && <Banner status="warning" title={`Nothing stored for ${symbol.toUpperCase()}`} description={error} collapsible={false} />}

      {!symbol && !error && (
        <div className="panel py-10">
          <EmptyState
            title="Search for a stock"
            description="Type a symbol like TVSMOTOR, part of a company name, or a symbol the company used before. History comes from the NSE files you have fetched with tradeos eod. Company names and old symbols need tradeos nse-masters."
          />
        </div>
      )}

      {loading && !data && <Skeleton height={420} />}

      {data && stats && (
        <>
          <div className="flex flex-wrap items-baseline gap-x-4 gap-y-1">
            <span className="reading-s">{data.symbol}</span>
            {data.company && <span className="text-[length:var(--text-md)]">{data.company}</span>}
            {data.former.length > 0 && <span className="text-sm is-muted">formerly {data.former.join(', ')}</span>}
            <span className="measured is-muted ml-auto">{data.first_date} to {data.last_date} · {data.days.toLocaleString('en-IN')} trading days</span>
          </div>

          <div className="panels grid-cols-2 md:grid-cols-5">
            <Reading label={`Close ${stats.last.date}`} value={price(stats.last.close)} cls="is-cool"
                     sub={stats.change == null ? undefined : pct(stats.change, 2, true) + ' on the day'} />
            <Reading label="52-week high" value={price(stats.hi)} sub="split-adjusted" />
            <Reading label="52-week low" value={price(stats.lo)} sub="split-adjusted" />
            <Reading label="Avg volume, 20 days" value={compact(stats.avgVol)} sub="shares a day" />
            <Reading label="Data quality" value={`${data.counts.VERIFIED ?? 0} / ${data.days}`}
                     sub={`verified${data.counts.INVALID ? ` · ${data.counts.INVALID} invalid` : ''}${data.counts.NOT_CHECKED ? ` · ${data.counts.NOT_CHECKED} not checked` : ''}`} />
          </div>

          <Panel
            title="Price and volume"
            note={
              <span className="flex flex-wrap items-center gap-3">
                {data.has_splits && (
                  <SegmentedControl label="Price basis" size="sm" value={mode} onChange={setMode}>
                    <SegmentedControlItem value="actual" label="Actual" />
                    <SegmentedControlItem value="adjusted" label="Split-adjusted" />
                  </SegmentedControl>
                )}
                <SegmentedControl label="Levels" size="sm" value={showLevels ? 'on' : 'off'} onChange={(v) => setShowLevels(v === 'on')}>
                  <SegmentedControlItem value="on" label="S/R on" />
                  <SegmentedControlItem value="off" label="Off" />
                </SegmentedControl>
                <SegmentedControl label="Chart" size="sm" value={chartStyle} onChange={setChartStyle}>
                  <SegmentedControlItem value="candles" label="Candles" />
                  <SegmentedControlItem value="line" label="Line" />
                </SegmentedControl>
                <SegmentedControl label="Range" size="sm" value={range} onChange={setRange}>
                  {RANGES.map((r) => <SegmentedControlItem key={r.value} value={r.value} label={r.label} />)}
                </SegmentedControl>
              </span>
            }
          >
            <PriceChart candles={candles} style={chartStyle === 'line' ? 'line' : 'candles'} height={420} levels={showLevels ? levelLines : undefined}
                        label={`${data.symbol} daily ${chartStyle === 'line' ? 'close' : 'candles'} and volume`} />
            <p className="mt-2 text-sm is-muted">
              Actual NSE prices. Amber dots mark days that are not verified; backtests skip them.
              {lv?.support && <> Blue lines are support, amber resistance: the nearest of each, plus levels touched 3+ times within 15% (swing lows/highs of the last year). Nearest support {lv.support.price.toLocaleString('en-IN')} ({lv.support.distance_pct.toFixed(1)}%){lv.resistance && <>, resistance {lv.resistance.price.toLocaleString('en-IN')} (+{lv.resistance.distance_pct.toFixed(1)}%)</>}.</>}
              {data.has_splits ? ' This stock had a split or bonus, so actual prices jump on that day.' : ''}
            </p>
          </Panel>

          <Panel title="Daily rows" note="newest first, actual NSE prices" bodyClassName="p-2">
            <Table data={tableRows.slice(0, shown)} columns={columns} idKey="id" density="compact" verticalAlign="middle" />
            {tableRows.length > shown && (
              <div className="flex justify-center p-3">
                <Button label={`Show ${Math.min(100, tableRows.length - shown)} more`} variant="secondary" size="sm" onClick={() => setShown(shown + 100)} />
              </div>
            )}
          </Panel>
        </>
      )}
    </div>
  )
}
