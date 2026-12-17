import { fmtDate } from '../format'
import { PageHeader } from '../components/ui'
import { PageTabs } from '../components/PageTabs'
import { useEffect, useMemo, useState } from 'react'
import { CartesianGrid, Line, LineChart, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { Table, pixel, proportional, useTableSortable, useTableSortableState } from '@astryxdesign/core/Table'
import type { TableColumn } from '@astryxdesign/core/Table'
import { Token } from '@astryxdesign/core/Token'
import { Skeleton } from '@astryxdesign/core/Skeleton'
import { Banner } from '@astryxdesign/core/Banner'
import { Button } from '@astryxdesign/core/Button'
import { TextInput } from '@astryxdesign/core/TextInput'
import { TextArea } from '@astryxdesign/core/TextArea'
import { SegmentedControl, SegmentedControlItem } from '@astryxdesign/core/SegmentedControl'
import { api, type ChartMatch, type ChartSpec, type Links, type Lookalike, type PatternHit, type PatternStat, type Patterns as PatternsData, type Peers } from '../api'
import { Panel } from '../components/Panel'
import { num, pct, signClass } from '../format'
import { useUrlState } from '../useUrlState'
import { SameSetup } from './SameSetup'
import { axis, tooltip } from '../components/Bits'

const tip = tooltip
const DIR_TOKEN: Record<string, 'green' | 'red' | 'gray'> = { bullish: 'green', bearish: 'red', neutral: 'gray' }

function errText(e: unknown) {
  const s = String(e).replace(/^Error: /, '')
  const m = s.match(/^\d+ (.*)$/s)
  try { return m ? (JSON.parse(m[1]).detail ?? m[1]) : s } catch { return m ? m[1] : s }
}

function TrackRecord({ v }: { v: boolean | null }) {
  if (v == null) return <span className="is-muted">no direction</span>
  return <Token label={v ? 'Holds up' : 'Not proven'} size="sm" color={v ? 'blue' : 'gray'} />
}

export function Patterns({ onOpenStock }: { onOpenStock: (s: string) => void }) {
  const [section, setSection] = useUrlState('psec', 'candles')
  const [demoParam, setDemoParam] = useUrlState('demo', '0')
  const demo = demoParam === '1'
  const [symbol, setSymbol] = useUrlState('like', '')

  return (
    <div className="space-y-4">
      <PageHeader eyebrow="Research" title="Patterns and links"
                  description="Candle and chart patterns with their real track record, stocks showing the same setup as a past move, charts that looked like today's, your own saved chart shapes, and sectors that move one after another."
                  actions={demo ? <Token label="Synthetic data" size="sm" color="yellow" description="Made-up prices: the numbers mean nothing" /> : undefined} />
      <PageTabs label="Pattern sections" value={section as 'candles' | 'setups' | 'lookalike' | 'mine' | 'links'} onChange={setSection} tabs={[
        { id: 'candles', label: 'Candle and chart patterns' }, { id: 'setups', label: 'Same setup now' }, { id: 'lookalike', label: 'Look-alike charts' },
        { id: 'mine', label: 'My chart patterns' }, { id: 'links', label: 'Sector links' },
      ]} />
      {section === 'candles' && <Candles demo={demo} onDemo={() => setDemoParam('1')} onLookalike={(s) => { setSymbol(s); setSection('lookalike') }} onOpenStock={onOpenStock} />}
      {section === 'setups' && <SameSetup demo={demo} onDemo={() => setDemoParam('1')} onOpenStock={onOpenStock} />}
      {section === 'lookalike' && <LookalikeSearch demo={demo} symbol={symbol} onSymbol={setSymbol} onOpenStock={onOpenStock} />}
      {section === 'links' && <SectorLinks demo={demo} onDemo={() => setDemoParam('1')} />}
      {section === 'mine' && <MyPatterns demo={demo} onDemo={() => setDemoParam('1')} onOpenStock={onOpenStock} />}
      {demo && <Button label="Back to my data" size="sm" variant="secondary" onClick={() => setDemoParam('0')} />}
    </div>
  )
}

function NoData({ error, onDemo }: { error: string; onDemo: () => void }) {
  return (
    <div className="space-y-3">
      <Banner status="info" title="Needs your price history" description={error} collapsible={false} />
      <Button label="Try it with synthetic data" size="sm" variant="secondary" onClick={onDemo} />
    </div>
  )
}

function Candles({ demo, onDemo, onLookalike, onOpenStock }: { demo: boolean; onDemo: () => void; onLookalike: (s: string) => void; onOpenStock: (s: string) => void }) {
  const [data, setData] = useState<PatternsData | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [only, setOnly] = useState<'proven' | 'all'>('proven')
  useEffect(() => { setData(null); setError(null); api.patterns(demo).then(setData).catch((e) => setError(errText(e))) }, [demo])
  if (error) return <NoData error={error} onDemo={onDemo} />
  if (!data) return <Skeleton height={420} />
  const hits = data.hits.filter((h) => only === 'all' || h.holds_up)
  return (
    <div className="space-y-4">
      <Panel title="Patterns in the last 3 sessions" note={`${data.stocks} stocks · close of ${data.date}`} bodyClassName="p-2">
        <div className="flex flex-wrap items-center justify-between gap-2 px-2 pb-2">
          <SegmentedControl label="Show" size="sm" value={only} onChange={(v) => setOnly(v as 'proven' | 'all')}>
            <SegmentedControlItem value="proven" label={`Track record holds up (${data.hits.filter((h) => h.holds_up).length})`} />
            <SegmentedControlItem value="all" label={`All (${data.hits.length})`} />
          </SegmentedControl>
          <span className="text-sm is-muted">Past edge: average move over the next {data.horizon} sessions, minus the move after any day.</span>
        </div>
        {hits.length === 0
          ? <p className="px-2 py-3 text-sm is-muted">No pattern with a track record that holds up in the last 3 sessions.</p>
          : <HitsTable rows={hits} onLookalike={onLookalike} onOpenStock={onOpenStock} />}
      </Panel>
      <Panel title="Track record of each pattern"
             note={data.stats[0] ? `${data.stats[0].period.from} to ${data.cutoff}, found before ${data.stats[0].period.split}, checked after` : undefined}
             bodyClassName="p-2">
        <StatsTable rows={data.stats} />
      </Panel>
      {data.notes.map((n) => <p key={n} className="text-sm is-muted max-w-[90ch]">Note: {n}</p>)}
    </div>
  )
}

type HitRow = PatternHit & { key: string }

function HitsTable({ rows, onLookalike, onOpenStock }: { rows: PatternHit[]; onLookalike: (s: string) => void; onOpenStock: (s: string) => void }) {
  const data = useMemo<HitRow[]>(() => rows.map((r) => ({ ...r, key: `${r.symbol}-${r.date}-${r.pattern}` })), [rows])
  const { sortedData, sortConfig } = useTableSortableState<HitRow>({ data, defaultSort: [{ sortKey: 'date', direction: 'descending' }] })
  const sortable = useTableSortable<HitRow>(sortConfig)
  const cols = useMemo<TableColumn<HitRow>[]>(() => [
    { key: 'date', header: 'Day', width: pixel(110), sortable: true, renderCell: (r) => <span className="measured">{fmtDate(r.date)}</span> },
    { key: 'symbol', header: 'Stock', width: pixel(130), sortable: true,
      renderCell: (r) => <button type="button" className="link font-medium" onClick={() => onOpenStock(r.symbol)}>{r.symbol}</button> },
    { key: 'label', header: 'Pattern', width: proportional(1), sortable: true },
    { key: 'direction', header: 'Points', width: pixel(100), renderCell: (r) => <Token label={r.direction} size="sm" color={DIR_TOKEN[r.direction] ?? 'gray'} /> },
    { key: 'edge_10', header: 'Past edge', width: pixel(100), sortable: true,
      renderCell: (r) => <span className={`measured ${signClass(r.edge_10)}`}>{pct(r.edge_10, 2, true)}</span> },
    { key: 'up_pct', header: 'Up after', width: pixel(90), renderCell: (r) => <span className="measured">{pct(r.up_pct, 0)}</span> },
    { key: 'holds_up', header: 'Track record', width: pixel(120), renderCell: (r) => <TrackRecord v={r.holds_up} /> },
    { key: 'sector', header: 'Sector', width: proportional(1), renderCell: (r) => <span className="is-muted">{r.sector || '–'}</span> },
    { key: 'look', header: '', width: pixel(130), renderCell: (r) => <Button label="Look-alikes" size="sm" variant="secondary" onClick={() => onLookalike(r.symbol)} /> },
  ], [onLookalike, onOpenStock])
  return <Table data={sortedData} columns={cols} idKey="key" density="compact" verticalAlign="middle" hasHover plugins={{ sortable }} />
}

function StatsTable({ rows }: { rows: PatternStat[] }) {
  const data = useMemo(() => rows.map((r) => ({ ...r, key: r.id })), [rows])
  const cols = useMemo<TableColumn<(typeof data)[number]>[]>(() => [
    { key: 'label', header: 'Pattern', width: proportional(1.4), renderCell: (r) => <span title={r.description}>{r.label}</span> },
    { key: 'direction', header: 'Points', width: pixel(100), renderCell: (r) => <Token label={r.direction} size="sm" color={DIR_TOKEN[r.direction] ?? 'gray'} /> },
    { key: 'all_n', header: 'Times seen', width: pixel(100), renderCell: (r) => <span className="measured">{r.all_n.toLocaleString('en-IN')}</span> },
    { key: 'edge_5', header: 'Edge 5d', width: pixel(85), renderCell: (r) => <span className={`measured ${signClass(r.edge_5)}`}>{pct(r.edge_5, 2, true)}</span> },
    { key: 'edge_10', header: '10d', width: pixel(80), renderCell: (r) => <span className={`measured ${signClass(r.edge_10)}`}>{pct(r.edge_10, 2, true)}</span> },
    { key: 'edge_20', header: '20d', width: pixel(80), renderCell: (r) => <span className={`measured ${signClass(r.edge_20)}`}>{pct(r.edge_20, 2, true)}</span> },
    { key: 'all_up_pct', header: 'Up after', width: pixel(110),
      renderCell: (r) => <span className="measured">{pct(r.all_up_pct, 0)} <span className="is-muted">vs {pct(r.all_base_up_pct, 0)}</span></span> },
    { key: 'find_t', header: 't found', width: pixel(80), renderCell: (r) => <span className="measured">{num(r.find_t, 1)}</span> },
    { key: 'verify_edge', header: 'Edge after', width: pixel(95), renderCell: (r) => <span className={`measured ${signClass(r.verify_edge)}`}>{pct(r.verify_edge, 2, true)}</span> },
    { key: 'holds_up', header: 'Track record', width: pixel(120), renderCell: (r) => <TrackRecord v={r.holds_up} /> },
  ], [])
  return <Table data={data} columns={cols} idKey="key" density="compact" verticalAlign="middle" />
}

function LookalikeSearch({ demo, symbol, onSymbol, onOpenStock }: { demo: boolean; symbol: string; onSymbol: (s: string) => void; onOpenStock: (s: string) => void }) {
  const [input, setInput] = useState(symbol)
  const [date, setDate] = useState('')
  const [bars, setBars] = useState('20')
  const [csv, setCsv] = useState('')
  const [mode, setMode] = useState<'stock' | 'csv'>('stock')
  const [res, setRes] = useState<Lookalike | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  const run = async (sym = input) => {
    setBusy(true); setError(null)
    try {
      const n = Math.max(10, Math.min(120, Number(bars) || 20))
      setRes(mode === 'csv' ? await api.lookalikeCsv(csv, n, demo) : await api.lookalike(sym.trim().toUpperCase(), n, date, demo))
      if (mode === 'stock') onSymbol(sym.trim().toUpperCase())
    } catch (e) { setError(errText(e)); setRes(null) } finally { setBusy(false) }
  }
  useEffect(() => { if (symbol) { setInput(symbol); run(symbol) } }, [demo]) // eslint-disable-line react-hooks/exhaustive-deps

  return (
    <div className="space-y-4">
      <Panel title="Find past charts shaped like this one" note="Compares the shape of the last closes with every past window of every stock">
        <div className="space-y-3">
          <SegmentedControl label="Chart from" size="sm" value={mode} onChange={(v) => setMode(v as 'stock' | 'csv')}>
            <SegmentedControlItem value="stock" label="A stock" />
            <SegmentedControlItem value="csv" label="My own candles (CSV)" />
          </SegmentedControl>
          <div className="flex flex-wrap items-end gap-3">
            {mode === 'stock' && <TextInput label="Stock" value={input} onChange={(v) => setInput(v.toUpperCase())} placeholder="NSE symbol" width={160} size="sm" />}
            {mode === 'stock' && <TextInput label="Chart ends on (optional)" value={date} onChange={setDate} placeholder="YYYY-MM-DD" width={170} size="sm" />}
            <TextInput label="Bars" value={bars} onChange={setBars} width={80} size="sm" />
            <Button label={busy ? 'Searching…' : 'Search'} variant="primary" size="sm" isDisabled={busy || (mode === 'stock' ? !input : !csv)} onClick={() => run()} />
          </div>
          {mode === 'csv' && (
            <TextArea label="Candles" description="Paste a CSV with a close column (date, open, high, low, volume optional), oldest first or with dates. Only the shape of the last closes is used."
                      value={csv} onChange={setCsv} rows={8} hasSpellCheck={false} />
          )}
          {error && <Banner status="error" title="Could not search" description={error} collapsible={false} />}
        </div>
      </Panel>
      {res && <LookalikeResult r={res} onOpenStock={onOpenStock} />}
    </div>
  )
}

function LookalikeResult({ r, onOpenStock }: { r: Lookalike; onOpenStock: (s: string) => void }) {
  const chart = useMemo(() => {
    const n = r.avg_path.length
    return Array.from({ length: n }, (_, i) => {
      const row: Record<string, number | null> = { x: i - (r.bars - 1), avg: r.avg_path[i], query: i < r.query_path.length ? r.query_path[i] : null }
      r.matches.slice(0, 8).forEach((m, k) => { row[`m${k}`] = m.path[i] ?? null })
      return row
    })
  }, [r])
  return (
    <div className="space-y-4">
      <Panel title={`What followed the ${r.matches.length} closest matches`}
             note={`${r.query.symbol}${r.query.end_date ? ` to ${r.query.end_date}` : ''} · ${r.windows_searched.toLocaleString('en-IN')} past windows before ${r.cutoff}`}>
        <div className="grid gap-4 lg:grid-cols-[minmax(0,1fr)_minmax(0,420px)]">
          <div className="h-72" role="img" aria-label="Your chart, the closest past matches and their average path afterwards">
            <ResponsiveContainer width="100%" height="100%">
              <LineChart data={chart} margin={{ top: 8, right: 12, bottom: 0, left: 0 }}>
                <CartesianGrid stroke="var(--color-rule)" vertical={false} />
                <XAxis dataKey="x" {...axis} tickFormatter={(v: number) => (v === 0 ? 'now' : v > 0 ? `+${v}` : String(v))} />
                <YAxis {...axis} domain={['auto', 'auto']} width={44} tickFormatter={(v: number) => v.toFixed(0)} />
                <Tooltip {...tip} formatter={(v) => Number(v).toFixed(1)} labelFormatter={(v) => `${v} sessions`} />
                <ReferenceLine x={0} stroke="var(--color-rule-2)" />
                {r.matches.slice(0, 8).map((_, k) => (
                  <Line key={k} dataKey={`m${k}`} stroke="var(--color-muted)" strokeOpacity={0.35} dot={false} strokeWidth={1} isAnimationActive={false} legendType="none" name={`match ${k + 1}`} />
                ))}
                <Line dataKey="avg" name="Average of matches" stroke="var(--color-cool)" dot={false} strokeWidth={2} isAnimationActive={false} />
                <Line dataKey="query" name="Your chart" stroke="var(--color-series-2)" dot={false} strokeWidth={2} isAnimationActive={false} />
              </LineChart>
            </ResponsiveContainer>
          </div>
          <table className="w-full text-sm self-start">
            <thead>
              <tr className="is-muted text-left">
                <th className="font-normal py-1">After</th><th className="font-normal text-right">Average</th><th className="font-normal text-right">Up</th>
                <th className="font-normal text-right">Any chart</th><th className="font-normal text-right">Range (10-90%)</th>
              </tr>
            </thead>
            <tbody className="measured">
              {Object.entries(r.summary).map(([n, s]) => (
                <tr key={n} className="border-t border-[var(--color-rule)]">
                  <td className="py-1">{n} days</td>
                  <td className={`text-right ${signClass(s.avg)}`}>{pct(s.avg, 1, true)}</td>
                  <td className="text-right">{pct(s.up_pct, 0)}</td>
                  <td className="text-right is-muted">{pct(s.base_avg, 1, true)} · {pct(s.base_up_pct, 0)}</td>
                  <td className="text-right is-muted">{pct(s.p10, 1, true)} to {pct(s.p90, 1, true)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <p className="mt-3 text-sm is-muted">Amber is your chart, rebased to 100 at its last close; grey lines are the closest past matches; blue is their average, which continues to the right into what happened next.
          “Any chart” is what followed every past window, for comparison. If the two are close, the shape tells you little.</p>
      </Panel>
      <Panel title="Closest matches" bodyClassName="p-2">
        <table className="w-full text-sm">
          <thead><tr className="is-muted text-left"><th className="font-normal py-1 px-2">Stock</th><th className="font-normal">Chart ended</th><th className="font-normal text-right">Distance</th>
            <th className="font-normal text-right">5 days</th><th className="font-normal text-right">10 days</th><th className="font-normal text-right px-2">20 days</th></tr></thead>
          <tbody className="measured">
            {r.matches.slice(0, 15).map((m) => (
              <tr key={`${m.symbol}-${m.end_date}`} className="border-t border-[var(--color-rule)]">
                <td className="py-1 px-2"><button type="button" className="link font-medium" onClick={() => onOpenStock(m.symbol)}>{m.symbol}</button></td>
                <td>{fmtDate(m.end_date)}</td><td className="text-right">{m.distance.toFixed(2)}</td>
                <td className={`text-right ${signClass(m.ret_5)}`}>{pct(m.ret_5, 1, true)}</td>
                <td className={`text-right ${signClass(m.ret_10)}`}>{pct(m.ret_10, 1, true)}</td>
                <td className={`text-right px-2 ${signClass(m.ret_20)}`}>{pct(m.ret_20, 1, true)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </Panel>
      {r.notes.map((n) => <p key={n} className="text-sm is-muted">Note: {n}</p>)}
    </div>
  )
}

function SectorLinks({ demo, onDemo }: { demo: boolean; onDemo: () => void }) {
  const [data, setData] = useState<Links | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [showAll, setShowAll] = useState(false)
  useEffect(() => { setData(null); setError(null); api.links(demo).then(setData).catch((e) => setError(errText(e))) }, [demo])
  if (error) return <NoData error={error} onDemo={onDemo} />
  if (!data) return <Skeleton height={420} />
  if (!data.date) return <Banner status="info" title="No sector links yet" description={data.notes.join(' ')} collapsible={false} />
  const movers = data.ripples?.movers ?? []
  const links = (data.links ?? []).filter((l) => showAll || l.proven).slice(0, 40)
  return (
    <div className="space-y-4">
      <Panel title={`Ripple alerts for ${data.ripples?.date}`} note="Sectors that moved unusually today, net of the market, and who followed them before">
        {movers.length === 0
          ? <p className="text-sm is-muted">No sector made an unusual move (beyond 2 standard deviations of its last 60 sessions) on the latest day.</p>
          : <div className="space-y-3">{movers.map((m) => (
              <div key={m.sector} className="text-sm">
                <div><span className="font-medium">{m.sector}</span> <span className={`measured ${signClass(m.excess_pct)}`}>{pct(m.excess_pct, 2, true)}</span> <span className="is-muted">vs market (z {num(m.z, 1)})</span></div>
                {m.followers.length === 0
                  ? <div className="is-muted">No sector has a track record of following it.</div>
                  : <ul className="mt-1 space-y-0.5 pl-4">{m.followers.map((f) => (
                      <li key={f.sector}>
                        {f.sector}: {f.kind}, typically <span className={`measured ${signClass(f.expected_5d_pct)}`}>{pct(f.expected_5d_pct, 2, true)}</span> over the next 5 days
                        <span className="is-muted"> ({f.events} past events, {pct(f.hit_pct, 0)} went that way)</span> {f.proven ? <Token label="Proven" size="sm" color="blue" /> : <Token label="Not proven" size="sm" color="gray" />}
                      </li>))}
                    </ul>}
              </div>))}
            </div>}
      </Panel>
      <div className="grid gap-4 xl:grid-cols-[minmax(0,1fr)_minmax(0,1fr)]">
        <Panel title="Sector lead-lag" note={`${data.proven} of ${data.pairs_tested} pairs proven`} bodyClassName="p-2">
          <div className="px-2 pb-2">
            <SegmentedControl label="Show" size="sm" value={showAll ? 'all' : 'proven'} onChange={(v) => setShowAll(v === 'all')}>
              <SegmentedControlItem value="proven" label="Proven" />
              <SegmentedControlItem value="all" label="Strongest tested" />
            </SegmentedControl>
          </div>
          {links.length === 0
            ? <p className="px-2 py-3 text-sm is-muted">No pair held up in both halves of the past. That is a normal answer: most apparent links are luck.</p>
            : <table className="w-full text-sm">
                <thead><tr className="is-muted text-left"><th className="font-normal py-1 px-2">When this moves</th><th className="font-normal">This</th><th className="font-normal text-right">Next 5 days</th>
                  <th className="font-normal text-right">Events</th><th className="font-normal text-right">t before / after</th><th className="font-normal text-right px-2"></th></tr></thead>
                <tbody>{links.map((l) => (
                  <tr key={`${l.leader}-${l.follower}`} className="border-t border-[var(--color-rule)]">
                    <td className="py-1 px-2">{l.leader}</td><td>{l.follower} <span className="is-muted">{l.kind}</span></td>
                    <td className={`text-right measured ${signClass(l.all_avg)}`}>{pct(l.all_avg, 2, true)}</td>
                    <td className="text-right measured">{l.all_n}</td>
                    <td className="text-right measured">{num(l.find_t, 1)} / {num(l.verify_t, 1)}</td>
                    <td className="text-right px-2">{l.proven ? <Token label="Proven" size="sm" color="blue" /> : null}</td>
                  </tr>))}
                </tbody>
              </table>}
        </Panel>
        {data.correlation && <Heatmap c={data.correlation} />}
      </div>
      <PeerSearch demo={demo} />
      {data.notes.map((n) => <p key={n} className="text-sm is-muted max-w-[90ch]">Note: {n}</p>)}
    </div>
  )
}

function Heatmap({ c }: { c: NonNullable<Links['correlation']> }) {
  const short = (s: string) => (s.length > 18 ? `${s.slice(0, 17)}…` : s)
  const color = (v: number | null) => {
    if (v == null) return 'transparent'
    const a = Math.min(1, Math.abs(v) / 0.6)
    return v >= 0 ? `color-mix(in oklab, var(--color-cool) ${Math.round(a * 85)}%, transparent)` : `color-mix(in oklab, var(--color-bad) ${Math.round(a * 85)}%, transparent)`
  }
  return (
    <Panel title="How sectors move together" note={`Correlation of daily moves net of the market, last ${c.sessions} sessions`}>
      <div className="overflow-x-auto">
        <table className="text-xs measured border-separate" style={{ borderSpacing: 2 }}>
          <tbody>
            {c.sectors.map((a, i) => (
              <tr key={a}>
                <th className="pr-2 text-right font-normal font-sans whitespace-nowrap" title={a}>{short(a)}</th>
                {c.matrix[i].map((v, j) => (
                  <td key={j} title={`${a} / ${c.sectors[j]}: ${v == null ? 'n/a' : v.toFixed(2)}`}
                      className="h-6 w-6 min-w-6 text-center" style={{ background: i === j ? 'var(--color-rule)' : color(v) }}>
                    {i === j ? '' : ''}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p className="mt-2 text-sm is-muted">Blue: tend to move the same way on the same day; red: opposite. Hover a cell for the number. Same-day moves are not a signal; the lead-lag table is.</p>
    </Panel>
  )
}

function PeerSearch({ demo }: { demo: boolean }) {
  const [sym, setSym] = useState('')
  const [res, setRes] = useState<Peers | null>(null)
  const [err, setErr] = useState<string | null>(null)
  const go = async () => {
    try { setRes(await api.peers(sym.trim().toUpperCase(), demo)); setErr(null) } catch (e) { setErr(errText(e)); setRes(null) }
  }
  return (
    <Panel title="Which stocks move with this one?" note="Daily moves net of the market, last year">
      <div className="flex items-end gap-2">
        <TextInput label="Stock" value={sym} onChange={(v) => setSym(v.toUpperCase())} placeholder="NSE symbol" width={160} size="sm"
                   status={err ? { type: 'error', message: err } : undefined} statusVariant="tooltip" />
        <Button label="Find peers" size="sm" variant="secondary" isDisabled={!sym} onClick={go} />
      </div>
      {res && (
        <table className="mt-3 w-full text-sm">
          <thead><tr className="is-muted text-left"><th className="font-normal py-1">Stock</th><th className="font-normal">Sector</th><th className="font-normal text-right">Correlation</th><th className="font-normal text-right">Last day vs market</th></tr></thead>
          <tbody>{res.peers.map((p) => (
            <tr key={p.symbol} className="border-t border-[var(--color-rule)]">
              <td className="py-1 font-medium">{p.symbol}</td><td className="is-muted">{p.sector}{p.same_sector ? ' (same)' : ''}</td>
              <td className="text-right measured">{p.correlation.toFixed(2)}</td>
              <td className={`text-right measured ${signClass(p.last_day_excess_pct)}`}>{pct(p.last_day_excess_pct, 2, true)}</td>
            </tr>))}
          </tbody>
        </table>
      )}
    </Panel>
  )
}

const EXAMPLE = `{
  "name": "Hammer after a pullback",
  "direction": "bullish",
  "context": {"trend_before": {"bars": 10, "return_pct": [null, -3]}},
  "candles": [
    {"color": "red", "body_pct": [40, null]},
    {"color": "any", "body_pct": [5, 35], "lower_wick_pct": [55, null], "upper_wick_pct": [null, 15]}
  ]
}`

function MyPatterns({ demo, onDemo, onOpenStock }: { demo: boolean; onDemo: () => void; onOpenStock: (s: string) => void }) {
  const [specs, setSpecs] = useState<ChartSpec[] | null>(null)
  const [picked, setPicked] = useUrlState('cp', '')
  const [res, setRes] = useState<ChartMatch | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [text, setText] = useState('')
  const [saveErr, setSaveErr] = useState<string | null>(null)
  const load = () => api.chartPatterns().then(setSpecs).catch((e) => setError(errText(e)))
  useEffect(() => { load() }, [])
  useEffect(() => {
    if (!picked) { setRes(null); return }
    setBusy(true); setError(null)
    api.chartPatternMatches(picked, demo).then(setRes).catch((e) => { setError(errText(e)); setRes(null) }).finally(() => setBusy(false))
  }, [picked, demo])
  const save = async () => {
    try { const s = await api.saveChartPattern(text); setText(''); setSaveErr(null); await load(); setPicked(s.slug) } catch (e) { setSaveErr(errText(e)) }
  }
  return (
    <div className="space-y-4">
      <div className="grid gap-4 lg:grid-cols-[minmax(0,1fr)_minmax(0,1fr)]">
        <Panel title="Your patterns" note="Saved in data/manual/chart_patterns">
          {!specs ? <Skeleton height={80} /> : specs.length === 0
            ? <p className="text-sm is-muted">None yet. In Claude Code, attach a chart screenshot and type /chart: Claude measures the candles, writes the pattern and saves it here. Or paste one on the right.</p>
            : <ul className="space-y-1 text-sm">{specs.map((s) => (
                <li key={s.slug} className="flex items-center justify-between gap-2">
                  <button type="button" className={`link text-left ${picked === s.slug ? 'font-medium' : ''}`} onClick={() => setPicked(s.slug)}>{s.name}</button>
                  <span className="flex items-center gap-2">
                    {s.direction && <Token label={s.direction} size="sm" color={DIR_TOKEN[s.direction] ?? 'gray'} />}
                    <span className="is-muted measured">{s.candles?.length ?? 0} candles</span>
                    <Button label="Delete" size="sm" variant="secondary" onClick={async () => { await api.deleteChartPattern(s.slug); if (picked === s.slug) setPicked(''); load() }} />
                  </span>
                </li>))}
              </ul>}
        </Panel>
        <Panel title="Add a pattern" note="JSON: candles oldest first, each limit a [min, max] range">
          <TextArea label="Pattern" isLabelHidden value={text} onChange={setText} rows={9} hasSpellCheck={false} placeholder={EXAMPLE} />
          <div className="mt-2 flex items-center gap-2">
            <Button label="Save and search" size="sm" variant="primary" isDisabled={!text.trim()} onClick={save} />
            <Button label="Use the example" size="sm" variant="secondary" onClick={() => setText(EXAMPLE)} />
          </div>
          {saveErr && <p className="mt-2 text-sm is-bad">{saveErr}</p>}
          <p className="mt-2 text-xs is-muted">Fields per candle: color, body_pct, upper_wick_pct, lower_wick_pct, size_vs_avg, change_pct, gap_pct, volume_vs_avg,
            close_vs_prev_body, engulfs_prev, inside_prev. Context: trend_before, close_vs_sma, from_52w_high_pct.</p>
        </Panel>
      </div>
      {error && <NoData error={error} onDemo={onDemo} />}
      {busy && <Skeleton height={200} />}
      {res && !busy && <MatchResult r={res} onOpenStock={onOpenStock} />}
    </div>
  )
}

function MatchResult({ r, onOpenStock }: { r: ChartMatch; onOpenStock: (s: string) => void }) {
  const s = r.stats
  const hv = s.halves
  return (
    <div className="space-y-4">
      <Panel title={`${r.pattern.name}: ${r.matches_total.toLocaleString('en-IN')} times in ${r.stocks_with_matches} of ${r.stocks_searched} stocks`}
             note={`Outcomes before ${r.cutoff}`}>
        <div className="grid gap-4 lg:grid-cols-[minmax(0,1fr)_minmax(0,360px)]">
          <table className="w-full text-sm self-start">
            <thead><tr className="is-muted text-left"><th className="font-normal py-1">After</th><th className="font-normal text-right">Times</th><th className="font-normal text-right">Average</th>
              <th className="font-normal text-right">Edge vs any day</th><th className="font-normal text-right">Up</th><th className="font-normal text-right">Range (10-90%)</th></tr></thead>
            <tbody className="measured">{(['5', '10', '20'] as const).map((k) => { const x = s[k]; return x ? (
              <tr key={k} className="border-t border-[var(--color-rule)]">
                <td className="py-1">{k} days</td><td className="text-right">{x.n.toLocaleString('en-IN')}</td>
                <td className={`text-right ${signClass(x.avg)}`}>{pct(x.avg, 1, true)}</td>
                <td className={`text-right ${signClass(x.edge)}`}>{pct(x.edge, 2, true)}</td>
                <td className="text-right">{pct(x.up_pct, 0)} <span className="is-muted">vs {pct(x.base_up_pct, 0)}</span></td>
                <td className="text-right is-muted">{pct(x.p10, 1, true)} to {pct(x.p90, 1, true)}</td>
              </tr>) : null })}
            </tbody>
          </table>
          <div className="space-y-2 text-sm">
            <div>Track record: <TrackRecord v={s.holds_up ?? null} /></div>
            {hv?.find && <p className="is-muted">Found before {hv.split}: edge {pct(hv.find.edge, 2, true)} over 10 days (t {num(hv.find.t, 1)}, {hv.find.n} times).
              After: edge {pct(hv.verify?.edge, 2, true)} ({hv.verify?.n} times).</p>}
            <p className="is-muted">Holds up means it pointed the way its direction says, clearly (t of 2 or more) before the split, and the same way after.</p>
          </div>
        </div>
      </Panel>
      <div className="grid gap-4 lg:grid-cols-2">
        <Panel title={`Showing it in the last 5 sessions to ${r.latest}`} bodyClassName="p-2">
          {r.recent.length === 0 ? <p className="px-2 py-3 text-sm is-muted">No stock shows it right now.</p> : (
            <table className="w-full text-sm [&_td]:px-2 [&_th]:px-2"><tbody>{r.recent.map((m) => (
              <tr key={`${m.symbol}-${m.date}`} className="border-t border-[var(--color-rule)]">
                <td className="py-1 measured">{fmtDate(m.date)}</td>
                <td><button type="button" className="link font-medium" onClick={() => onOpenStock(m.symbol)}>{m.symbol}</button></td>
                <td className="is-muted">{m.sector}</td></tr>))}
            </tbody></table>)}
        </Panel>
        <Panel title="Latest past matches and what followed" bodyClassName="p-2">
          <table className="w-full text-sm [&_td]:px-2 [&_th]:px-2">
            <thead><tr className="is-muted text-left"><th className="font-normal py-1">Day</th><th className="font-normal">Stock</th><th className="font-normal text-right">5d</th><th className="font-normal text-right">10d</th><th className="font-normal text-right">20d</th></tr></thead>
            <tbody className="measured">{r.history.slice(0, 15).map((m) => (
              <tr key={`${m.symbol}-${m.date}`} className="border-t border-[var(--color-rule)]">
                <td className="py-1">{fmtDate(m.date)}</td><td className="font-sans">{m.symbol}</td>
                <td className={`text-right ${signClass(m.ret_5)}`}>{pct(m.ret_5, 1, true)}</td>
                <td className={`text-right ${signClass(m.ret_10)}`}>{pct(m.ret_10, 1, true)}</td>
                <td className={`text-right ${signClass(m.ret_20)}`}>{pct(m.ret_20, 1, true)}</td></tr>))}
            </tbody>
          </table>
        </Panel>
      </div>
      {r.notes.map((n) => <p key={n} className="text-sm is-muted">Note: {n}</p>)}
    </div>
  )
}
