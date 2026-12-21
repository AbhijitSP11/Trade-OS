import { PrintButton, PrintCover } from '../components/Print'
import { PageHeader, StatGrid, Stat, Delta, EmptyGuide } from '../components/ui'
import { Search as SearchIcon } from 'lucide-react'
import { fmtDate } from '../format'
import type { Mover } from '../api2'
import { useEffect, useMemo, useState } from 'react'
import { Typeahead, TypeaheadItem } from '@astryxdesign/core/Typeahead'
import type { SearchableItem, SearchSource } from '@astryxdesign/core/Typeahead'
import { SegmentedControl, SegmentedControlItem } from '@astryxdesign/core/SegmentedControl'
import { Table, pixel, proportional } from '@astryxdesign/core/Table'
import type { TableColumn } from '@astryxdesign/core/Table'
import { Token } from '@astryxdesign/core/Token'
import { Skeleton } from '@astryxdesign/core/Skeleton'
import { Banner } from '@astryxdesign/core/Banner'
import { Button } from '@astryxdesign/core/Button'
import { PaperBuyButton } from '../components/Bits'
import { TimeMachineButton } from '../components/TimeMachine'
import { api, type QualityStatus, type StockBar, type StockHistory, type StockHit, type StockPatterns } from '../api'
import { Panel } from '../components/Panel'
import { PriceChart, type Candle, type ChartMark, type ChartOutline, type Level } from '../components/PriceChart'
import { StockPatternsPanel } from '../components/StockPatterns'
import { StockNewsPanel } from '../components/News'
import { BuyVerdict } from '../components/BuyVerdict'
import { api2, type Levels } from '../api2'
import { pct, signClass } from '../format'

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
  { key: 'date', header: 'Date', width: pixel(112), renderCell: (r) => <span className="measured">{fmtDate(r.date)}</span> },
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


export function Lookup({ symbol, onSymbol, onDeepResearch, onSetup }: {
  symbol: string; onSymbol: (s: string) => void; onDeepResearch?: (s: string) => void
  onSetup?: (symbol: string, start: string, end: string) => void
}) {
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
  const [pats, setPats] = useState<StockPatterns | null>(null)
  const [showPats, setShowPats] = useState(true)
  useEffect(() => { setPats(null); if (symbol) api.stockPatterns(symbol).then(setPats).catch(() => setPats(null)) }, [symbol])
  const chartMarks = useMemo<ChartMark[] | undefined>(() => (showPats && pats
    // Chart patterns get a label; candle patterns only a small arrow, and only over the last 60 sessions, to keep the chart readable.
    ? (() => {
        const recentFrom = data && data.bars.length > 60 ? data.bars[data.bars.length - 60].date : ''
        return pats.marks.filter((m) => m.direction !== 'neutral' && (m.kind === 'chart' || m.date >= recentFrom))
          .map((m) => ({ date: m.date, text: m.kind === 'chart' ? m.label : '', direction: m.direction }))
      })() : undefined), [pats, showPats, data])
  // Outlines are on split-adjusted prices, like the levels.
  const chartOutlines = useMemo<ChartOutline[] | undefined>(() => (showPats && pats && !(mode !== 'adjusted' && data?.has_splits)
    ? pats.shapes : undefined), [pats, showPats, mode, data])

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
      <PageHeader eyebrow={data ? 'Stock lookup' : 'Research'} title={data ? data.symbol : 'Stock lookup'}
                  description={data ? (data.company || 'Daily price history, levels, patterns and research for one stock.') : 'Search any stored stock by symbol, company name or a symbol it used before.'}
                  meta={data ? [data.former.length ? `formerly ${data.former.join(', ')}` : null, `${fmtDate(data.first_date)} to ${fmtDate(data.last_date)}`,
                                `${data.days.toLocaleString('en-IN')} trading days`] : undefined}
                  actions={<>
                    {data && <PrintButton file={`${data.symbol} stock report`} />}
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
                  </>} />
      {data && (
        <div className="flex flex-wrap items-start gap-2 no-print">
          <PaperBuyButton key={data.symbol} symbol={data.symbol} source="lookup" />
          <TimeMachineButton key={`tm-${data.symbol}`} symbol={data.symbol} />
          {onDeepResearch && <Button label="Deep research" size="sm" variant="secondary" onClick={() => onDeepResearch(data.symbol)}
                                     tooltip="Read the company's annual report and call transcripts with Gemini" />}
        </div>
      )}

      {error && <Banner status="warning" title={`Nothing stored for ${symbol.toUpperCase()}`} description={error} collapsible={false} />}

      {!symbol && !error && <LookupStart onPick={onSymbol} />}

      {loading && !data && <Skeleton height={420} />}

      {data && stats && (
        <>
          <PrintCover kind="Stock report" title={`${data.symbol}${data.company ? ` · ${data.company}` : ''}`}
                      subtitle={`Daily NSE prices ${fmtDate(data.first_date)} to ${fmtDate(data.last_date)}${data.former.length ? `, formerly ${data.former.join(', ')}` : ''}`}
                      facts={[['Close', `${price(stats.last.close)} on ${fmtDate(stats.last.date)}`], ['Day change', pct(stats.change, 2, true)],
                              ['52-week range', `${price(stats.lo)} to ${price(stats.hi)}`], ['Avg volume, 20 days', compact(stats.avgVol)],
                              ['Verified days', `${data.counts.VERIFIED ?? 0} of ${data.days}`],
                              ['Nearest support', lv?.support ? `${lv.support.price.toLocaleString('en-IN')} (${lv.support.distance_pct.toFixed(1)}%)` : '–'],
                              ['Nearest resistance', lv?.resistance ? `${lv.resistance.price.toLocaleString('en-IN')} (+${lv.resistance.distance_pct.toFixed(1)}%)` : '–']]} />
          <StatGrid label={`${data.symbol} key numbers`}>
            <Stat label={`Close, ${fmtDate(stats.last.date, true)}`} value={price(stats.last.close)} large
                  delta={<Delta v={stats.change} d={2} title="Change on the day" />} sub="on the day"
                  spark={data.bars.slice(-60).map((b) => b.split_adj_close ?? b.close ?? NaN)} />
            <Stat label="52-week high" value={price(stats.hi)}
                  sub={stats.hi && stats.last.split_adj_close ? `${pct((stats.last.split_adj_close / stats.hi - 1) * 100, 1)} from high` : 'split-adjusted'}
                  tip="Highest split-adjusted close over the last 252 sessions." />
            <Stat label="52-week low" value={price(stats.lo)}
                  sub={stats.lo && stats.last.split_adj_close ? `${pct((stats.last.split_adj_close / stats.lo - 1) * 100, 1, true)} above low` : 'split-adjusted'} />
            <Stat label="Avg volume, 20 days" value={compact(stats.avgVol)} sub="shares a day" />
            <Stat label="Data quality" value={`${(((data.counts.VERIFIED ?? 0) / Math.max(1, data.days)) * 100).toFixed(0)}%`}
                  tone={data.counts.INVALID ? 'warn' : undefined}
                  tip="Share of days whose close matched a second source. Unverified days are skipped by backtests."
                  sub={`${(data.counts.VERIFIED ?? 0).toLocaleString('en-IN')} of ${data.days.toLocaleString('en-IN')} verified${data.counts.INVALID ? ` · ${data.counts.INVALID} invalid` : ''}`} />
          </StatGrid>

          <BuyVerdict key={`verdict-${data.symbol}`} symbol={data.symbol} />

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
                <SegmentedControl label="Patterns" size="sm" value={showPats ? 'on' : 'off'} onChange={(v) => setShowPats(v === 'on')}>
                  <SegmentedControlItem value="on" label="Patterns on" />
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
                        marks={chartMarks} outlines={chartOutlines}
                        label={`${data.symbol} daily ${chartStyle === 'line' ? 'close' : 'candles'} and volume`} />
            <p className="mt-2 footnote">
              Actual NSE prices. Amber dots mark days that are not verified; backtests skip them.
              {lv?.support && <> Blue lines are support, amber resistance: the nearest of each, plus levels touched 3+ times within 15% (swing lows/highs of the last year). Nearest support {lv.support.price.toLocaleString('en-IN')} ({lv.support.distance_pct.toFixed(1)}%){lv.resistance && <>, resistance {lv.resistance.price.toLocaleString('en-IN')} (+{lv.resistance.distance_pct.toFixed(1)}%)</>}.</>}
              {data.has_splits ? ' This stock had a split or bonus, so actual prices jump on that day.' : ''}
              {showPats && pats && (pats.marks.length > 0 || pats.shapes.length > 0) && <> Labelled arrows mark chart patterns; small arrows mark candle patterns in the last 60 sessions (green bullish, red bearish). Track records are below.</>}
            </p>
          </Panel>

          {pats && <StockPatternsPanel data={pats} lastDate={data.last_date} onSetup={onSetup}
                                       startDate={data.bars.length > 21 ? data.bars[data.bars.length - 21].date : undefined} />}

          <StockNewsPanel symbol={data.symbol} onOpenStock={onSymbol} />

          <Panel className="no-print" title="Daily rows" note="newest first, actual NSE prices" bodyClassName="p-2">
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

/** Empty Stock lookup: how to search, plus today's biggest movers to start from. */
function LookupStart({ onPick }: { onPick: (s: string) => void }) {
  const [movers, setMovers] = useState<{ gainers: Mover[]; losers: Mover[]; volume: Mover[] } | null>(null)
  useEffect(() => {
    api2.breadth().then((b) => setMovers({ gainers: b.movers?.gainers ?? [], losers: b.movers?.losers ?? [], volume: b.movers?.volume ?? [] })).catch(() => setMovers(null))
  }, [])
  const list = (title: string, rows: Mover[], extra: (m: Mover) => string) => (
    <Panel title={title} bodyClassName="p-0">
      {rows.length === 0 ? <p className="p-4 text-sm is-muted">Nothing yet.</p> : (
        <ul className="divide-y divide-[var(--color-rule)]">
          {rows.slice(0, 6).map((m) => (
            <li key={m.symbol}>
              <button type="button" onClick={() => onPick(m.symbol)}
                      className="w-full flex items-center justify-between gap-3 px-4 py-2 text-start hover:bg-[var(--color-paper-3)]">
                <span className="cell-sym"><b>{m.symbol}</b><small>{m.company || m.sector || ''}</small></span>
                <span className={`text-sm measured ${title.includes('volume') ? '' : signClass(m.day_pct)}`}>{extra(m)}</span>
              </button>
            </li>))}
        </ul>)}
    </Panel>
  )
  return (
    <div className="space-y-4">
      <Panel>
        <EmptyGuide icon={SearchIcon} title="Find a stock"
                    text="Use the search box above, or press / anywhere. Every stock you have NSE prices for is searchable."
                    steps={['Type a symbol (TVSMOTOR), part of a company name (TVS Motor) or a symbol it used before.',
                            'See its chart with support and resistance, key numbers and every stored daily row.',
                            'From here: paper buy it, replay the trade in the Time Machine, or open deep research.']} />
      </Panel>
      {movers && (movers.gainers.length > 0 || movers.losers.length > 0) && (
        <div className="grid gap-4 md:grid-cols-3">
          {list('Top gainers today', movers.gainers, (m) => pct(m.day_pct, 1, true))}
          {list('Top losers today', movers.losers, (m) => pct(m.day_pct, 1, true))}
          {list('Unusual volume', movers.volume, (m) => `${m.volume_ratio?.toFixed(1) ?? '–'}x`)}
        </div>
      )}
    </div>
  )
}
