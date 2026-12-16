import { PrintButton, PrintCover } from '../components/Print'
import { axisDate } from '../format'
import { PageHeader, StatGrid, Stat, Delta } from '../components/ui'
import { fmtDate } from '../format'
import { useEffect, useMemo, useState } from 'react'
import { Bar, BarChart, CartesianGrid, Legend, Line, LineChart, ReferenceLine, ResponsiveContainer, Tooltip, Treemap, XAxis, YAxis } from 'recharts'
import { SegmentedControl, SegmentedControlItem } from '@astryxdesign/core/SegmentedControl'
import { Skeleton } from '@astryxdesign/core/Skeleton'
import { Banner } from '@astryxdesign/core/Banner'
import { EmptyState } from '@astryxdesign/core/EmptyState'
import { api2, type Breadth, type Heatmap, type Mover } from '../api2'
import { Panel } from '../components/Panel'
import { MoodPanel } from '../components/MoodPanel'
import { Signed, axis, tooltip } from '../components/Bits'
import { pct } from '../format'
import { useUrlState } from '../useUrlState'

const PERIODS = [{ id: '1d', label: '1D' }, { id: '1w', label: '1W' }, { id: '1m', label: '1M' }, { id: '3m', label: '3M' }]

export function Market({ onOpenStock }: { onOpenStock: (s: string) => void }) {
  const [b, setB] = useState<Breadth | null>(null)
  const [error, setError] = useState<string | null>(null)
  useEffect(() => { api2.breadth().then(setB).catch((e) => setError(String(e))) }, [])

  if (error) return <Banner status="error" title="Could not load market breadth" description={error} collapsible={false} />
  if (!b) return <Skeleton height={420} />
  if (!b.date || !b.today) {
    return <div className="panel py-10"><EmptyState title="No market data yet" description="Breadth runs on the NSE data you have fetched. Run tradeos eod --backfill." /></div>
  }
  const t = b.today
  const series = b.series

  return (
    <div className="space-y-4">
      <PageHeader eyebrow="Today" title="Market"
                  description={t.reading}
                  meta={[`${b.universe} Nifty 500 stocks`, `close of ${fmtDate(b.date)}`]}
            actions={<PrintButton file={`Market brief ${b.date}`} />} />
      <PrintCover kind="Daily market brief" title={`Indian market, close of ${fmtDate(b.date)}`} subtitle={t.reading}
                  facts={[['Rose / fell', `${t.advancers} / ${t.decliners}`], ['Above 50-day avg', pct(t.above_50d_pct, 0)],
                          ['Above 200-day avg', pct(t.above_200d_pct, 0)], ['52-week highs / lows', t.has_52w ? `${t.new_highs} / ${t.new_lows}` : '–'],
                          ['Universe', `${b.universe} Nifty 500 stocks`]]}
                  note="Breadth describes the market; it is not a signal. Heatmap box size is average daily traded value." />
      <MoodPanel />

      <StatGrid label="Breadth today">
        <Stat label="Rose / fell today" value={`${t.advancers} / ${t.decliners}`} sub={`${t.unchanged} unchanged`}
              tone={t.advancers > t.decliners ? 'ok' : t.advancers < t.decliners ? 'bad' : undefined}
              spark={series.slice(-30).map((x) => x.ad_line)} tip="Stocks up and down on the day. The small line is the advance-decline line over 30 sessions." />
        <Stat label="Above 50-day average" value={pct(t.above_50d_pct, 0)}
              delta={<Delta v={t.above_50d_pct != null && t.above_50d_week_ago != null ? t.above_50d_pct - t.above_50d_week_ago : null} d={0} suffix=" pts" />}
              sub="vs a week ago" spark={series.slice(-60).map((x) => x.above_50d_pct ?? NaN)}
              tip="Share of stocks above their 50-day average: short-term health. Above 50% is broad strength." />
        <Stat label="Above 200-day average" value={pct(t.above_200d_pct, 0)}
              delta={<Delta v={t.above_200d_pct != null && t.above_200d_week_ago != null ? t.above_200d_pct - t.above_200d_week_ago : null} d={0} suffix=" pts" />}
              sub="vs a week ago" spark={series.slice(-60).map((x) => x.above_200d_pct ?? NaN)}
              tip="Share of stocks above their 200-day average: the long-term trend of the whole market." />
        <Stat label="52-week highs / lows" value={t.has_52w ? `${t.new_highs} / ${t.new_lows}` : '–'}
              sub={t.has_52w ? `of ${t.has_52w} with a year of data` : 'needs a year of data'}
              tone={t.has_52w ? (t.new_highs > t.new_lows ? 'ok' : t.new_highs < t.new_lows ? 'bad' : undefined) : undefined} />
      </StatGrid>

      <div className="grid gap-4 lg:grid-cols-2">
        <Panel title="Share of stocks above their averages" note={`Last ${series.length} sessions`}>
          <div className="h-60" role="img" aria-label="Share of stocks above their 50 and 200-day averages">
            <ResponsiveContainer width="100%" height="100%">
              <LineChart data={series} margin={{ top: 8, right: 12, bottom: 0, left: 0 }}>
                <CartesianGrid stroke="var(--color-rule)" vertical={false} />
                <XAxis dataKey="date" {...axis} minTickGap={50} tickFormatter={axisDate('long')} />
                <YAxis {...axis} width={40} domain={[0, 100]} tickFormatter={(v: number) => `${v}%`} />
                <ReferenceLine y={50} stroke="var(--color-rule-2)" />
                <Tooltip {...tooltip} formatter={(v) => pct(Number(v), 0)} />
                <Legend wrapperStyle={{ fontSize: 12 }} />
                <Line dataKey="above_50d_pct" name="Above 50-day" stroke="var(--color-cool)" dot={false} isAnimationActive={false} />
                <Line dataKey="above_200d_pct" name="Above 200-day" stroke="var(--color-series-2)" dot={false} isAnimationActive={false} />
              </LineChart>
            </ResponsiveContainer>
          </div>
        </Panel>
        <Panel title="Advance-decline line" note="Running total of stocks up minus stocks down">
          <div className="h-60" role="img" aria-label="Advance-decline line">
            <ResponsiveContainer width="100%" height="100%">
              <LineChart data={series} margin={{ top: 8, right: 12, bottom: 0, left: 0 }}>
                <CartesianGrid stroke="var(--color-rule)" vertical={false} />
                <XAxis dataKey="date" {...axis} minTickGap={50} tickFormatter={axisDate('long')} />
                <YAxis {...axis} width={50} />
                <Tooltip {...tooltip} />
                <Line dataKey="ad_line" name="A/D line" stroke="var(--color-cool)" dot={false} isAnimationActive={false} />
              </LineChart>
            </ResponsiveContainer>
          </div>
        </Panel>
      </div>

      <Panel title="New 52-week highs and lows" note="Highs above the line, lows below">
        <div className="h-44" role="img" aria-label="New 52-week highs and lows per day">
          <ResponsiveContainer width="100%" height="100%">
            <BarChart data={series.map((s) => ({ date: s.date, highs: s.new_highs, lows: -s.new_lows }))} margin={{ top: 8, right: 12, bottom: 0, left: 0 }} stackOffset="sign">
              <XAxis dataKey="date" {...axis} minTickGap={50} tickFormatter={axisDate('long')} />
              <YAxis {...axis} width={40} tickFormatter={(v: number) => String(Math.abs(v))} />
              <ReferenceLine y={0} stroke="var(--color-rule-2)" />
              <Tooltip {...tooltip} formatter={(v) => Math.abs(Number(v))} />
              <Bar dataKey="highs" name="New highs" fill="var(--color-ok)" stackId="a" isAnimationActive={false} />
              <Bar dataKey="lows" name="New lows" fill="var(--color-bad)" stackId="a" isAnimationActive={false} />
            </BarChart>
          </ResponsiveContainer>
        </div>
      </Panel>

      <HeatmapPanel onOpenStock={onOpenStock} />

      <div className="grid gap-4 lg:grid-cols-3">
        <MoverList title="Top gainers" rows={b.movers?.gainers ?? []} onOpenStock={onOpenStock} />
        <MoverList title="Top losers" rows={b.movers?.losers ?? []} onOpenStock={onOpenStock} />
        <MoverList title="Volume spikes" rows={b.movers?.volume ?? []} onOpenStock={onOpenStock} volume />
      </div>
      <p className="footnote">Nifty 500 members on today's list, NSE closes adjusted for splits; movers trade ₹10 cr+ a day. Breadth describes the market; it is not a signal.</p>
    </div>
  )
}

function MoverList({ title, rows, onOpenStock, volume = false }: { title: string; rows: Mover[]; onOpenStock: (s: string) => void; volume?: boolean }) {
  return (
    <Panel title={title}>
      {rows.length === 0 ? <p className="text-sm is-muted">None.</p> : (
        <ul className="space-y-1">
          {rows.map((r) => (
            <li key={r.symbol} className="flex items-baseline justify-between gap-2">
              <button type="button" className="text-left hover:underline truncate" onClick={() => onOpenStock(r.symbol)}>
                <span className="font-medium">{r.symbol}</span> <span className="is-muted text-sm">{r.company}</span>
              </button>
              <span className="shrink-0">{volume && r.volume_ratio != null && <span className="measured mr-2">{r.volume_ratio.toFixed(1)}x</span>}<Signed v={r.day_pct} /></span>
            </li>
          ))}
        </ul>
      )}
    </Panel>
  )
}

type Node = { name: string; size?: number; ret?: number | null; children?: Node[] }

function HeatmapPanel({ onOpenStock }: { onOpenStock: (s: string) => void }) {
  const [period, setPeriod] = useUrlState('heat', '1d')
  const [h, setH] = useState<Heatmap | null>(null)
  useEffect(() => { api2.heatmap(period).then(setH).catch(() => setH(null)) }, [period])
  const data = useMemo<Node[]>(() => (h?.sectors ?? []).map((s) => ({
    name: s.sector, children: s.stocks.map((x) => ({ name: x.symbol, size: x.value, ret: x.ret })),
  })), [h])
  const scale = period === '1d' ? 3 : period === '1w' ? 6 : period === '1m' ? 12 : 25
  const Cell = (props: { x: number; y: number; width: number; height: number; name: string; depth: number; ret?: number | null }) => {
    const { x, y, width, height, name, depth, ret } = props
    if (depth === 1) return <rect x={x} y={y} width={width} height={height} fill="none" stroke="var(--color-paper-2)" strokeWidth={4} style={{ pointerEvents: 'none' }} />
    if (depth !== 2) return <g />
    const fill = heatColor(ret, scale)
    const big = width > 70 && height > 40
    return (
      <g style={{ cursor: 'pointer' }} onClick={() => onOpenStock(name)}>
        <rect x={x} y={y} width={width} height={height} fill={fill} stroke="var(--color-paper-2)" strokeWidth={1} />
        {width > 40 && height > 24 && (
          <>
            <text x={x + width / 2} y={y + height / 2 + (big ? -1 : 4)} textAnchor="middle" fontSize={big ? 12.5 : 10.5} fontWeight={650} fill="#fff" style={{ pointerEvents: 'none' }}>{name}</text>
            {big && <text x={x + width / 2} y={y + height / 2 + 14} textAnchor="middle" fontSize={11} fill="rgb(255 255 255 / 0.85)" style={{ pointerEvents: 'none', fontVariantNumeric: 'tabular-nums' }}>{pct(ret ?? null, 1, true)}</text>}
          </>
        )}
      </g>
    )
  }
  const SectorLabel = ({ x, y, width, height, name, depth }: { x: number; y: number; width: number; height: number; name: string; depth: number }) => {
    if (depth !== 1 || width < 70 || height < 40) return <g />
    return (
        <g>
          {<>
            <rect x={x + 2} y={y + 2} width={width - 4} height={17} fill="var(--color-paper-2)" fillOpacity={0.82} />
            <text x={x + 7} y={y + 14} fontSize={10.5} fontWeight={600} fill="var(--color-ink-2)" style={{ textTransform: 'uppercase', letterSpacing: '0.04em' }}>
              {name.length * 6.5 > width - 14 ? `${name.slice(0, Math.max(3, Math.floor((width - 20) / 6.5)))}…` : name}
            </text>
          </>}
        </g>
    )
  }
  return (
    <Panel title="Heatmap" note="Box size = average daily traded value; colour = return. Click a stock to open it.">
      <div className="pb-3 flex flex-wrap items-center justify-between gap-3">
        <SegmentedControl label="Period" size="sm" value={period} onChange={setPeriod}>
          {PERIODS.map((p) => <SegmentedControlItem key={p.id} value={p.id} label={p.label} />)}
        </SegmentedControl>
        <HeatLegend scale={scale} />
      </div>
      {!h || h.sectors.length === 0 ? <p className="text-sm is-muted">No sector data (add the Nifty 500 list on the Setup tab).</p> : (
        <div className="h-[560px] relative" role="img" aria-label={`Nifty 500 heatmap by sector, ${h.label}`}>
          <ResponsiveContainer width="100%" height="100%">
            <Treemap data={data} dataKey="size" isAnimationActive={false} content={<Cell x={0} y={0} width={0} height={0} name="" depth={0} />}>
              <Tooltip {...tooltip} formatter={(_v, _n, item) => {
                const p = (item as unknown as { payload?: Node }).payload
                return [pct(p?.ret ?? null, 2, true), p?.name ?? '']
              }} />
            </Treemap>
          </ResponsiveContainer>
          {/* Sector names on top: the same layout drawn again with labels only, so the stock boxes never cover them. */}
          <div className="absolute inset-0 pointer-events-none" aria-hidden>
            <ResponsiveContainer width="100%" height="100%">
              <Treemap data={data} dataKey="size" isAnimationActive={false} content={<SectorLabel x={0} y={0} width={0} height={0} name="" depth={0} />} />
            </ResponsiveContainer>
          </div>
        </div>
      )}
    </Panel>
  )
}

/* Diverging heatmap scale with solid colours (no transparency), so white labels stay readable in both themes. */
const HEAT_STEPS = ['#e5484d', '#b8363c', '#7d2c31', '#4b4e57', '#276b47', '#2c8f57', '#2fb36a']
function heatColor(ret: number | null | undefined, scale: number) {
  if (ret == null) return '#4a4d55'
  const t = Math.max(-1, Math.min(1, ret / scale))
  if (Math.abs(t) < 0.08) return HEAT_STEPS[3]
  const i = Math.min(2, Math.floor(Math.abs(t) * 3))
  return t > 0 ? HEAT_STEPS[4 + i] : HEAT_STEPS[2 - i]
}
function HeatLegend({ scale }: { scale: number }) {
  return (
    <span className="heat-legend" aria-label={`Colour scale from -${scale}% to +${scale}%`}>
      -{scale}%
      <span className="heat-legend-scale">{HEAT_STEPS.map((c) => <span key={c} style={{ background: c }} />)}</span>
      +{scale}%
    </span>
  )
}
