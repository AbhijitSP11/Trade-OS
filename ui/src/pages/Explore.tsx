import { fmtDate } from '../format'
import { axisDate } from '../format'
import { PageHeader } from '../components/ui'
import { useEffect, useMemo, useState, type ReactElement } from 'react'
import { Bar, BarChart, CartesianGrid, Cell, Legend, Line, LineChart, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { SegmentedControl, SegmentedControlItem } from '@astryxdesign/core/SegmentedControl'
import { Table, pixel, proportional } from '@astryxdesign/core/Table'
import type { TableColumn } from '@astryxdesign/core/Table'
import { Banner } from '@astryxdesign/core/Banner'
import { Button } from '@astryxdesign/core/Button'
import { TextInput } from '@astryxdesign/core/TextInput'
import { Selector } from '@astryxdesign/core/Selector'
import { Switch } from '@astryxdesign/core/Switch'
import { Token } from '@astryxdesign/core/Token'
import { api2, type CompareRow, type Cond, type ExploreFields, type ExploreResult, type Season, type StockCompare } from '../api2'
import { Panel } from '../components/Panel'
import { Signed, axis, tooltip } from '../components/Bits'
import { pct, signClass } from '../format'
import { useUrlState } from '../useUrlState'

const SERIES = ['var(--color-series-1)', 'var(--color-series-2)', 'var(--color-series-3)', 'var(--color-series-4)', 'var(--color-accent)']

export function Explore({ onOpenStock, initialSymbol = '' }: { onOpenStock: (s: string) => void; initialSymbol?: string }) {
  const [mode, setMode] = useUrlState('explore', 'next')
  return (
    <div className="space-y-4">
      <PageHeader eyebrow="Research" title="Explore"
                  description="Ask the price history questions: what usually happened after days like this, which months a stock tends to do well, and how stocks compare."
                  actions={
                    <SegmentedControl label="Tool" size="sm" value={mode} onChange={setMode}>
                      <SegmentedControlItem value="next" label="What happened next" />
                      <SegmentedControlItem value="season" label="Seasonality" />
                      <SegmentedControlItem value="compare" label="Compare stocks" />
                    </SegmentedControl>
                  } />
      {mode === 'next' && <NextExplorer onOpenStock={onOpenStock} />}
      {mode === 'season' && <Seasonality initial={initialSymbol} />}
      {mode === 'compare' && <Compare initial={initialSymbol} onOpenStock={onOpenStock} />}
    </div>
  )
}

// ---- what happened next ------------------------------------------------------------------

function NextExplorer({ onOpenStock }: { onOpenStock: (s: string) => void }) {
  const [meta, setMeta] = useState<ExploreFields | null>(null)
  const [conds, setConds] = useState<Cond[]>([{ field: 'ret_3d', op: '<=', value: -10 }])
  const [sector, setSector] = useState('')
  const [symbols, setSymbols] = useState('')
  const [holdout, setHoldout] = useState(false)
  const [res, setRes] = useState<ExploreResult | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  useEffect(() => { api2.exploreFields().then(setMeta).catch((e) => setError(String(e))) }, [])

  const run = async () => {
    setBusy(true); setError(null)
    try {
      setRes(await api2.explore({ conditions: conds, sector: sector || null, include_holdout: holdout,
        symbols: symbols ? symbols.split(/[ ,]+/).filter(Boolean) : null }))
    } catch (e) { setError(String(e)) } finally { setBusy(false) }
  }
  const set = (i: number, patch: Partial<Cond>) => setConds(conds.map((c, j) => (j === i ? { ...c, ...patch } : c)))
  const fieldOpts = (meta?.fields ?? []).map((f) => ({ value: f.id, label: `${f.id} · ${f.label}` }))

  return (
    <>
      <Panel title="Find past days like this" note="Each condition is checked at the day's close. All must hold.">
        <div className="space-y-2">
          {conds.map((c, i) => (
            <div key={i} className="flex flex-wrap items-end gap-2">
              <Selector label={i === 0 ? 'Measure' : ''} isLabelHidden={i > 0} size="sm" width={340} value={c.field}
                        onChange={(v) => set(i, { field: v ?? c.field })} options={fieldOpts} />
              <Selector label="Is" isLabelHidden size="sm" width={110} value={c.op} onChange={(v) => set(i, { op: (v ?? '>=') as Cond['op'] })}
                        options={[{ value: '>=', label: 'at least' }, { value: '<=', label: 'at most' }]} />
              <TextInput label="Value" isLabelHidden value={String(c.value)} onChange={(v) => set(i, { value: Number(v) })} width={110} size="sm" />
              {conds.length > 1 && <Button label="Remove" size="sm" variant="secondary" onClick={() => setConds(conds.filter((_, j) => j !== i))} />}
            </div>
          ))}
          <div className="flex flex-wrap gap-2">
            <Button label="Add condition" size="sm" variant="secondary" isDisabled={conds.length >= 8}
                    onClick={() => setConds([...conds, { field: 'volume_ratio', op: '>=', value: 2 }])} />
            {(meta?.examples ?? []).map((e) => <Button key={e.label} label={e.label} size="sm" variant="secondary" onClick={() => setConds(e.conditions)} />)}
          </div>
          <div className="flex flex-wrap items-end gap-3 pt-2">
            <Selector label="Stocks" size="sm" width={260} value={sector || 'all'} onChange={(v) => setSector(v === 'all' || !v ? '' : v)}
                      options={[{ value: 'all', label: 'All Nifty 500' }, ...(meta?.sectors ?? []).map((s) => ({ value: s, label: s }))]} />
            <TextInput label="Or these symbols" value={symbols} onChange={(v) => setSymbols(v.toUpperCase())} placeholder="TCS, INFY" width={200} size="sm" />
            <Switch label="Include the held-back period" value={holdout} onChange={setHoldout} />
            <Button label={busy ? 'Searching…' : 'Find and measure'} size="sm" variant="primary" isDisabled={busy} onClick={run} />
          </div>
        </div>
      </Panel>
      {error && <Banner status="error" title="Could not run that" description={error} collapsible={false} />}
      {res && <NextResult r={res} onOpenStock={onOpenStock} />}
    </>
  )
}

function NextResult({ r, onOpenStock }: { r: ExploreResult; onOpenStock: (s: string) => void }) {
  const fh = r.first_hit
  type Rec = Record<string, string | number | null> & { key: string }
  const recent = useMemo<Rec[]>(() => r.recent.map((x, i) => ({ ...x, key: `${x.symbol}-${x.date}-${i}` })), [r])
  const cols = useMemo<TableColumn<Rec>[]>(() => [
    { key: 'date', header: 'Date', width: pixel(110), renderCell: (x) => <span className="measured">{typeof x.date === "string" ? fmtDate(x.date) : x.date}</span> },
    { key: 'symbol', header: 'Stock', width: proportional(1, { minWidth: 110 }), renderCell: (x) => (
      <button type="button" className="hover:underline font-medium" onClick={() => onOpenStock(String(x.symbol))}>{x.symbol}</button>) },
    { key: 'day_pct', header: 'Day', width: pixel(80), align: 'end', renderCell: (x) => <Signed v={x.day_pct as number | null} /> },
    { key: 'ret_3d', header: '3 days', width: pixel(80), align: 'end', renderCell: (x) => <Signed v={x.ret_3d as number | null} /> },
    { key: 'fwd_5', header: '+5 d', width: pixel(80), align: 'end', renderCell: (x) => <Signed v={x.fwd_5 as number | null} /> },
    { key: 'fwd_20', header: '+20 d', width: pixel(80), align: 'end', renderCell: (x) => <Signed v={x.fwd_20 as number | null} /> },
    { key: 'fwd_60', header: '+60 d', width: pixel(80), align: 'end', renderCell: (x) => <Signed v={x.fwd_60 as number | null} /> },
    { key: 'first_hit', header: 'First hit', width: pixel(90), renderCell: (x) => (
      <Token label={String(x.first_hit)} size="sm" color={x.first_hit === 'target' ? 'green' : x.first_hit === 'stop' ? 'red' : 'gray'} />) },
  ], [onOpenStock])
  return (
    <>
      <div className="flex flex-wrap items-baseline gap-3">
        <span className="reading-s">{r.events} matches</span>
        <span className="measured is-muted">in {r.stocks} stocks, {fmtDate(r.start)} to {fmtDate(r.end)} · {r.matches_before_cooldown} before the {r.cooldown}-session cooldown</span>
        {r.small_sample && <Token label="Too few to trust" size="sm" color="yellow" />}
      </div>
      {r.notes.length > 0 && <ul className="text-sm is-muted list-disc pl-5">{r.notes.map((n) => <li key={n}>{n}</li>)}</ul>}
      <div className="grid gap-4 lg:grid-cols-[minmax(0,3fr)_minmax(0,2fr)]">
        <Panel title="What followed" note="Close-to-close return after the matching day, against any day in the same stocks and years">
          <table className="w-full text-sm">
            <thead><tr className="text-left is-muted"><th className="py-1">After</th><th className="text-right">Average</th><th className="text-right">Median</th>
              <th className="text-right">Up</th><th className="text-right">10% / 90%</th><th className="text-right">Any day</th><th className="text-right">Edge</th></tr></thead>
            <tbody>
              {r.summary.map((s) => (
                <tr key={s.horizon} className="border-t border-[var(--color-rule)]">
                  <td className="py-2">{s.horizon} sessions</td>
                  <td className="text-right"><Signed v={s.event_mean} /></td><td className="text-right"><Signed v={s.event_median} /></td>
                  <td className="text-right measured">{pct(s.event_up_pct, 0)}</td>
                  <td className="text-right measured">{pct(s.event_p10, 0, true)} / {pct(s.event_p90, 0, true)}</td>
                  <td className="text-right"><Signed v={s.base_mean} /></td>
                  <td className="text-right font-semibold"><Signed v={s.edge} /></td>
                </tr>
              ))}
            </tbody>
          </table>
          <p className="mt-3 text-sm">
            Buying at that close with a {fh.stop_pct.toFixed(0)}% stop and {fh.target_pct.toFixed(0)}% target: the target came first in{' '}
            <span className="measured font-semibold">{pct(fh.target_first_pct, 0)}</span> of the cases that reached either within {fh.window} sessions
            <span className="is-muted"> ({fh.target} target, {fh.stop} stop, {fh.neither} neither, {fh.open} still open)</span>.
          </p>
        </Panel>
        <Panel title="20-session result per year" note="An edge from one year is luck">
          <div className="h-52" role="img" aria-label="Average 20-session result per year">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={r.by_year} margin={{ top: 8, right: 12, bottom: 0, left: 0 }}>
                <XAxis dataKey="year" {...axis} />
                <YAxis {...axis} width={44} tickFormatter={(v: number) => `${v.toFixed(0)}%`} />
                <ReferenceLine y={0} stroke="var(--color-rule-2)" />
                <Tooltip {...tooltip} formatter={(v, _n, it) => [pct(Number(v), 2, true), `${(it as unknown as { payload: { events: number } }).payload.events} matches`]} />
                <Bar dataKey="mean_20" isAnimationActive={false}>
                  {r.by_year.map((y) => <Cell key={y.year} fill={(y.mean_20 ?? 0) >= 0 ? 'var(--color-ok)' : 'var(--color-bad)'} />)}
                </Bar>
              </BarChart>
            </ResponsiveContainer>
          </div>
        </Panel>
      </div>
      <Panel title="Spread of 20-session results" note="How many matches ended in each band (clipped at ±30%)">
        <div className="h-44" role="img" aria-label="Histogram of 20-session results">
          <ResponsiveContainer width="100%" height="100%">
            <BarChart data={r.histogram.map((h) => ({ ...h, band: `${h.from}` }))} margin={{ top: 8, right: 12, bottom: 0, left: 0 }}>
              <XAxis dataKey="band" {...axis} interval={3} tickFormatter={(v: string) => `${v}%`} />
              <YAxis {...axis} width={36} />
              <Tooltip {...tooltip} labelFormatter={(v) => `${v}% to ${Number(v) + 2.5}%`} />
              <Bar dataKey="count" isAnimationActive={false}>
                {r.histogram.map((h) => <Cell key={h.from} fill={h.from >= 0 ? 'var(--color-ok)' : 'var(--color-bad)'} fillOpacity={0.8} />)}
              </Bar>
            </BarChart>
          </ResponsiveContainer>
        </div>
      </Panel>
      <Panel title="Latest matches" note="Up to 100, newest first" bodyClassName="p-2">
        <Table data={recent} columns={cols} idKey="key" density="compact" verticalAlign="middle" hasHover />
      </Panel>
    </>
  )
}

// ---- seasonality ---------------------------------------------------------------------------

function Seasonality({ initial }: { initial: string }) {
  const [input, setInput] = useState(initial)
  const [sector, setSector] = useState('')
  const [sectors, setSectors] = useState<string[]>([])
  const [s, setS] = useState<Season | null>(null)
  const [error, setError] = useState<string | null>(null)
  const load = (sym: string, sec: string) => api2.seasonality(sym, sec).then((x) => { setS(x); setError(null) }).catch((e) => setError(String(e)))
  useEffect(() => { api2.exploreFields().then((m) => setSectors(m.sectors)).catch(() => {}); load(initial, '') }, [initial])
  const months = s?.months.map((m) => m.month) ?? []
  const cell = (v: number | null | undefined, partial = false) => {
    if (v == null) return <td className="text-center is-muted">–</td>
    const a = Math.min(0.85, Math.abs(v) / 12)
    return <td className={`text-right measured px-1 ${partial ? 'italic' : ''}`}
               style={{ background: `color-mix(in srgb, var(${v >= 0 ? '--color-ok' : '--color-bad'}) ${Math.round(a * 100)}%, transparent)` }}>{v.toFixed(1)}</td>
  }
  return (
    <>
      <Panel title="Month by month" note="Blank stock = the Nifty 50">
        <div className="flex flex-wrap items-end gap-3">
          <TextInput label="Stock" value={input} onChange={(v) => setInput(v.toUpperCase().trim())} placeholder="Nifty 50" width={150} size="sm" />
          <Selector label="Or a sector" size="sm" width={260} value={sector || 'none'} onChange={(v) => setSector(v === 'none' || !v ? '' : v)}
                    options={[{ value: 'none', label: 'No sector' }, ...sectors.map((x) => ({ value: x, label: x }))]} />
          <Button label="Show" size="sm" variant="primary" onClick={() => load(sector ? '' : input, sector)} />
        </div>
      </Panel>
      {error && <Banner status="error" title="Could not load seasonality" description={error} collapsible={false} />}
      {s && (
        <Panel title={s.label} note={`${s.first} to ${s.last}. ${s.note}`}>
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead><tr className="is-muted"><th className="text-left py-1">Year</th>{months.map((m) => <th key={m} className="text-right px-1">{m}</th>)}<th className="text-right px-1">Year</th></tr></thead>
              <tbody>
                {s.years.map((y) => (
                  <tr key={y.year} className="border-t border-[var(--color-rule)]">
                    <td className="py-1 measured">{y.year}</td>
                    {months.map((m) => <SeasonCell key={m} v={y[m] as number | null} partial={y.partial.includes(m)} render={cell} />)}
                    <td className={`text-right measured px-1 font-semibold ${signClass(y.year_ret)}`}>{y.year_ret.toFixed(1)}</td>
                  </tr>
                ))}
                <tr className="border-t-2 border-[var(--color-rule-2)] font-semibold">
                  <td className="py-1">Average</td>{s.months.map((m) => <SeasonCell key={m.month} v={m.avg} render={cell} />)}<td />
                </tr>
                <tr className="border-t border-[var(--color-rule)]">
                  <td className="py-1 is-muted">Up years</td>
                  {s.months.map((m) => <td key={m.month} className="text-right measured px-1">{m.up_pct == null ? '–' : `${m.up_pct.toFixed(0)}%`}</td>)}<td />
                </tr>
              </tbody>
            </table>
          </div>
          <p className="mt-2 text-sm is-muted">Returns in %, month-end close to month-end close. Italic = month still in progress.</p>
        </Panel>
      )}
    </>
  )
}

function SeasonCell({ v, partial = false, render }: { v: number | null; partial?: boolean; render: (v: number | null, p?: boolean) => ReactElement }) {
  return render(v, partial)
}

// ---- compare --------------------------------------------------------------------------------

function Compare({ initial, onOpenStock }: { initial: string; onOpenStock: (s: string) => void }) {
  const [input, setInput] = useUrlState('cmp', initial)
  const [period, setPeriod] = useState('1y')
  const [c, setC] = useState<StockCompare | null>(null)
  const [error, setError] = useState<string | null>(null)
  const syms = input.split(/[ ,]+/).map((x) => x.trim().toUpperCase()).filter(Boolean)
  const run = () => api2.compareStocks(syms, period).then((x) => { setC(x); setError(null) }).catch((e) => setError(String(e)))
  useEffect(() => { if (syms.length) run() }, [period]) // eslint-disable-line react-hooks/exhaustive-deps

  const cols = useMemo<TableColumn<CompareRow>[]>(() => [
    { key: 'symbol', header: 'Stock', width: proportional(1.4, { minWidth: 170 }), renderCell: (r) => (
      <button type="button" className="text-left hover:underline" onClick={() => onOpenStock(r.symbol)}>
        <span className="font-medium">{r.symbol}</span> <span className="is-muted text-sm">{r.sector}</span></button>) },
    { key: 'total_return_pct', header: 'Return', width: pixel(90), align: 'end', renderCell: (r) => <Signed v={r.total_return_pct} /> },
    { key: 'volatility_pct', header: 'Volatility', width: pixel(90), align: 'end', renderCell: (r) => <span className="measured">{pct(r.volatility_pct, 0)}</span> },
    { key: 'max_drawdown_pct', header: 'Worst fall', width: pixel(90), align: 'end', renderCell: (r) => <span className="measured is-bad">{pct(r.max_drawdown_pct, 1)}</span> },
    { key: 'current_drawdown_pct', header: 'Below peak', width: pixel(95), align: 'end', renderCell: (r) => <span className="measured">{pct(r.current_drawdown_pct, 1)}</span> },
    { key: 'avg_delivery_20d', header: 'Delivery 20d', width: pixel(100), align: 'end', renderCell: (r) => <span className="measured">{pct(r.avg_delivery_20d, 0)}</span> },
    { key: 'rsi14', header: 'RSI', width: pixel(60), align: 'end', renderCell: (r) => <span className="measured">{r.rsi14 == null ? '–' : r.rsi14.toFixed(0)}</span> },
    { key: 'trend', header: 'Trend', width: pixel(100), renderCell: (r) => <span className="text-sm">{r.trend ?? '–'}</span> },
    { key: 'score', header: 'Score', width: pixel(70), align: 'end', renderCell: (r) => <span className="measured">{r.score == null ? '–' : r.score.toFixed(0)}</span> },
    { key: 'verdict', header: 'Verdict', width: pixel(120), renderCell: (r) => <span className="text-sm">{r.verdict ?? '–'}</span> },
  ], [onOpenStock])

  return (
    <>
      <Panel title="Pick up to 5 stocks" note="Growth of ₹100 from the first day they all traded">
        <div className="flex flex-wrap items-end gap-3">
          <TextInput label="Symbols" value={input} onChange={(v) => setInput(v.toUpperCase())} placeholder="TCS, INFY, WIPRO" width={320} size="sm" />
          <SegmentedControl label="Period" size="sm" value={period} onChange={setPeriod}>
            {['3m', '6m', '1y', '3y', '5y', 'max'].map((p) => <SegmentedControlItem key={p} value={p} label={p.toUpperCase()} />)}
          </SegmentedControl>
          <Button label="Compare" size="sm" variant="primary" isDisabled={!syms.length} onClick={run} />
        </div>
      </Panel>
      {error && <Banner status="error" title="Could not compare" description={error} collapsible={false} />}
      {c && (
        <>
          <Panel title="Growth of ₹100" note={`${fmtDate(c.start)} to ${fmtDate(c.end)}${c.benchmark ? ' · dashed = Nifty 50 ETF' : ''}`}>
            <div className="h-72" role="img" aria-label="Growth of 100 rupees for each stock">
              <ResponsiveContainer width="100%" height="100%">
                <LineChart data={c.series} margin={{ top: 8, right: 12, bottom: 0, left: 0 }}>
                  <CartesianGrid stroke="var(--color-rule)" vertical={false} />
                  <XAxis dataKey="date" {...axis} minTickGap={50} tickFormatter={axisDate('long')} />
                  <YAxis {...axis} width={44} domain={['auto', 'auto']} />
                  <ReferenceLine y={100} stroke="var(--color-rule-2)" />
                  <Tooltip {...tooltip} formatter={(v) => Number(v).toFixed(1)} />
                  <Legend wrapperStyle={{ fontSize: 12 }} />
                  {c.benchmark && <Line dataKey={c.benchmark} name="Nifty 50" stroke="var(--color-muted)" strokeDasharray="4 3" dot={false} isAnimationActive={false} />}
                  {c.symbols.map((s, i) => <Line key={s} dataKey={s} stroke={SERIES[i]} strokeWidth={2} dot={false} isAnimationActive={false} />)}
                </LineChart>
              </ResponsiveContainer>
            </div>
          </Panel>
          <Panel title="Side by side" bodyClassName="p-2">
            <Table data={c.rows} columns={cols} idKey="symbol" density="compact" verticalAlign="middle" />
          </Panel>
          {c.correlation && (
            <Panel title="How closely they move together" note="Correlation of daily returns: 1 = in lockstep, 0 = unrelated">
              <table className="text-sm">
                <thead><tr><th />{c.symbols.map((s) => <th key={s} className="px-3 text-right">{s}</th>)}</tr></thead>
                <tbody>
                  {c.correlation.map((row) => (
                    <tr key={String(row.symbol)}><td className="pr-3 font-medium">{row.symbol}</td>
                      {c.symbols.map((s) => <td key={s} className="px-3 text-right measured">{Number(row[s]).toFixed(2)}</td>)}</tr>
                  ))}
                </tbody>
              </table>
            </Panel>
          )}
        </>
      )}
    </>
  )
}
