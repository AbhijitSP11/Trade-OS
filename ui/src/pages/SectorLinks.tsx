/**
 * Sectors > Links and Sectors > Ripple alerts.
 *   Links          rolling correlation heatmap (now or change vs the window before), one pair through time with
 *                  its lag profile, who leads whom, how tightly each sector moves, and stock links inside a sector.
 *   Ripple alerts  today's alerts from backtested patterns only, every pattern with its test results and why it
 *                  is or is not allowed to alert, and the live record of alerts already sent.
 */
import { useEffect, useMemo, useState, type ReactElement } from 'react'
import { Bar, BarChart, CartesianGrid, Cell, Line, LineChart, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { SegmentedControl, SegmentedControlItem } from '@astryxdesign/core/SegmentedControl'
import { Token } from '@astryxdesign/core/Token'
import { Skeleton } from '@astryxdesign/core/Skeleton'
import { Banner } from '@astryxdesign/core/Banner'
import { Button } from '@astryxdesign/core/Button'
import { api, type CorrWindow, type Links, type PairLinks, type RippleAlert, type RipplePattern, type SectorLinks as SectorLinksData } from '../api'
import { Panel } from '../components/Panel'
import { EmptyGuide, InfoTip, Stat, StatGrid } from '../components/ui'
import { axis, tooltip } from '../components/Bits'
import { axisDate, fmtDate, num, pct, signClass } from '../format'
import { useUrlState } from '../useUrlState'
import { Network } from 'lucide-react'

function errText(e: unknown) {
  const s = String(e).replace(/^Error: /, '')
  const m = s.match(/^\d+ (.*)$/s)
  try { return m ? (JSON.parse(m[1]).detail ?? m[1]) : s } catch { return m ? m[1] : s }
}

const signed = (v: number | null | undefined, d = 2) => <span className={`measured ${signClass(v ?? null)}`}>{pct(v ?? null, d, true)}</span>
const share = (v: number | null | undefined) => <span className="measured">{v == null ? '–' : `${Math.round(v)}%`}</span>
const short = (s: string, n = 22) => (s.length > n ? `${s.slice(0, n - 1)}…` : s)

/** Load the links overview once for both sections. */
export function useLinks(demo: boolean) {
  const [data, setData] = useState<Links | null>(null)
  const [error, setError] = useState<string | null>(null)
  useEffect(() => { setData(null); setError(null); api.links(demo).then(setData).catch((e) => setError(errText(e))) }, [demo])
  return { data, error }
}

function Gate({ data, error, onDemo, children }: { data: Links | null; error: string | null; onDemo: () => void; children: (d: Links) => ReactElement }) {
  if (error) {
    return (
      <div className="panel">
        <EmptyGuide icon={Network} title="Sector links need stored price history" text={error}
                    steps={['Fetch daily prices: tradeos eod --backfill', 'Add the Nifty 500 constituents file (sector labels) on the Setup tab', 'Reload this page']}
                    action={<Button label="Try it on synthetic data" size="sm" variant="secondary" onClick={onDemo} />} />
      </div>
    )
  }
  if (!data) return <Skeleton height={420} />
  if (!data.date) return <Banner status="info" title="No sector links yet" description={data.notes.join(' ')} collapsible={false} />
  return children(data)
}

// ---------------------------------------------------------------------------------------------- Links

export function LinksSection({ demo, onDemo, onOpenStock, links }: { demo: boolean; onDemo: () => void; onOpenStock: (s: string) => void; links: ReturnType<typeof useLinks> }) {
  return <Gate data={links.data} error={links.error} onDemo={onDemo}>{(d) => <LinksBody d={d} demo={demo} onOpenStock={onOpenStock} />}</Gate>
}

function LinksBody({ d, demo, onOpenStock }: { d: Links; demo: boolean; onOpenStock: (s: string) => void }) {
  const [win, setWin] = useUrlState('lwin', '120')
  const [view, setView] = useUrlState('lview', 'now')
  const [pair, setPair] = useUrlState('lpair', '')
  const [inside, setInside] = useUrlState('lsec', '')
  const r = d.rolling!
  const w = r.windows.find((x) => String(x.sessions) === win) ?? r.windows[r.windows.length - 1]
  const [pa, pb] = pair.includes('|') ? pair.split('|') : [null, null]
  const cohesion = d.cohesion ?? []
  const leaders = d.leaders ?? []
  const insideSector = inside && cohesion.some((c) => c.sector === inside) ? inside : cohesion[0]?.sector ?? ''
  const strongest = w.biggest_changes[0]

  return (
    <div className="space-y-4">
      <StatGrid label="Sector links at a glance">
        <Stat label="Sectors compared" value={r.sectors.length} sub={`${w.sessions}-session window to ${fmtDate(w.to, true)}`} />
        <Stat label="Lead-lag pairs proven" value={`${d.proven ?? 0} of ${d.pairs_tested ?? 0}`}
              tip="A pair is proven when sector A's unusual moves were followed by B in the first 70% of the past and still in the last 30%." />
        <Stat label="Leaders" value={leaders.filter((x) => x.role === 'leader').length} sub="sectors that move first more often than they follow" />
        <Stat label="Biggest shift" value={strongest ? `${strongest.change > 0 ? '+' : ''}${strongest.change.toFixed(2)}` : '–'}
              sub={strongest ? `${short(strongest.a, 16)} / ${short(strongest.b, 16)}` : 'needs a longer history'}
              tip="Change in correlation versus the same-length window just before." />
      </StatGrid>

      <div className="grid gap-4 xl:grid-cols-[minmax(0,1.35fr)_minmax(0,1fr)]">
        <Panel title="How sectors move together" note="Correlation of daily moves net of the market. Click a cell to open the pair.">
          <div className="flex flex-wrap items-center gap-x-5 gap-y-2 pb-3">
            <SegmentedControl label="Window" size="sm" value={String(w.sessions)} onChange={setWin}>
              {r.windows.map((x) => <SegmentedControlItem key={x.sessions} value={String(x.sessions)} label={`${x.sessions}d`} />)}
            </SegmentedControl>
            <SegmentedControl label="Show" size="sm" value={w.prior ? view : 'now'} onChange={setView}>
              <SegmentedControlItem value="now" label="Now" />
              <SegmentedControlItem value="change" label="Change" isDisabled={!w.prior} />
            </SegmentedControl>
            <HeatLegend change={view === 'change' && !!w.prior} />
          </div>
          <CorrGrid names={r.sectors} w={w} change={view === 'change' && !!w.prior} picked={pair} onPick={(a, b) => setPair(`${a}|${b}`)} />
          <p className="mt-2 text-xs is-muted">
            {view === 'change' && w.prior
              ? `Green: moving together more than in ${fmtDate(w.prior_from, true)} to ${fmtDate(w.prior_to, true)}; red: less.`
              : `${fmtDate(w.from, true)} to ${fmtDate(w.to, true)}. Blue: same way on the same day; red: opposite.`} Same-day moves are not a signal on their own.
          </p>
        </Panel>
        <div className="space-y-4">
          {pa && pb ? <PairPanel a={pa} b={pb} demo={demo} onClose={() => setPair('')} />
            : (
              <Panel title="Links forming and breaking" note={`Biggest changes vs the ${w.sessions} sessions before`} bodyClassName="p-2">
                {w.biggest_changes.length === 0 ? <p className="p-2 text-sm is-muted">Needs at least {w.sessions * 2} sessions of history.</p> : (
                  <table className="data-table w-full">
                    <thead><tr><th>Pair</th><th className="text-right">Before</th><th className="text-right">Now</th><th className="text-right">Change</th></tr></thead>
                    <tbody>{w.biggest_changes.slice(0, 10).map((c) => (
                      <tr key={`${c.a}|${c.b}`}>
                        <td><button type="button" className="link-sym text-left font-normal" onClick={() => setPair(`${c.a}|${c.b}`)}>{short(c.a, 20)} / {short(c.b, 20)}</button></td>
                        <td className="text-right measured">{c.before.toFixed(2)}</td><td className="text-right measured">{c.now.toFixed(2)}</td>
                        <td className={`text-right measured ${signClass(c.change)}`}>{c.change > 0 ? '+' : ''}{c.change.toFixed(2)}</td>
                      </tr>))}
                    </tbody>
                  </table>)}
              </Panel>)}
          <Panel title="Who moves first" note="From proven lead-lag pairs, before the held-back period" bodyClassName="p-2">
            <table className="data-table w-full">
              <thead><tr><th>Sector</th><th>Role</th><th>Leads</th><th>Follows</th></tr></thead>
              <tbody>{leaders.filter((x) => x.leads.length || x.follows.length).slice(0, 12).map((x) => (
                <tr key={x.sector}>
                  <td>{short(x.sector, 26)}</td>
                  <td><Token size="sm" label={x.role} color={x.role === 'leader' ? 'blue' : x.role === 'follower' ? 'yellow' : 'gray'} /></td>
                  <td className="text-xs">{x.leads.map((s) => short(s, 18)).join(', ') || '–'}</td>
                  <td className="text-xs">{x.follows.map((s) => short(s, 18)).join(', ') || '–'}</td>
                </tr>))}
                {!leaders.some((x) => x.leads.length || x.follows.length) && (
                  <tr><td colSpan={4} className="is-muted">No sector pair held up in both halves of the past. That is a normal answer: most apparent links are luck.</td></tr>)}
              </tbody>
            </table>
          </Panel>
        </div>
      </div>

      <div className="grid gap-4 xl:grid-cols-[minmax(0,1fr)_minmax(0,1fr)]">
        <Panel title="How tightly each sector moves" note="Average correlation between a sector's own stocks. Click a sector to look inside." bodyClassName="p-2">
          <div className="overflow-x-auto"><table className="data-table w-full">
            <thead><tr><th>Sector</th><th className="text-right">Stocks</th><th className="text-right">Last 60d</th><th className="text-right">Last year</th>
              <th className="text-right">Year before</th><th className="text-right">Change</th></tr></thead>
            <tbody>{cohesion.map((c) => (
              <tr key={c.sector} className={c.sector === insideSector ? 'is-selected' : ''}>
                <td><button type="button" className={`link-sym text-left ${c.sector === insideSector ? '' : 'font-normal'}`} onClick={() => setInside(c.sector)}>{short(c.sector, 28)}</button></td>
                <td className="text-right measured">{c.stocks}</td>
                <td className="text-right measured">{num(c.avg_corr_60)}</td><td className="text-right measured">{num(c.avg_corr_250)}</td>
                <td className="text-right measured">{num(c.avg_corr_year_ago)}</td>
                <td className={`text-right measured ${signClass(c.change)}`}>{c.change == null ? '–' : `${c.change > 0 ? '+' : ''}${c.change.toFixed(2)}`}</td>
              </tr>))}
            </tbody>
          </table></div>
        </Panel>
        {insideSector && <InsideSector key={insideSector + demo} sector={insideSector} demo={demo} onOpenStock={onOpenStock} />}
      </div>

      <LeadLagTable d={d} />
    </div>
  )
}

function heat(v: number | null, change: boolean) {
  if (v == null) return 'transparent'
  const a = Math.min(1, Math.abs(v) / (change ? 0.4 : 0.6))
  const hue = change ? (v >= 0 ? 'var(--color-ok)' : 'var(--color-bad)') : (v >= 0 ? 'var(--color-cool)' : 'var(--color-bad)')
  return `color-mix(in oklab, ${hue} ${Math.round(a * 88)}%, transparent)`
}

function HeatLegend({ change }: { change: boolean }) {
  const stops = change ? [-0.4, -0.2, 0, 0.2, 0.4] : [-0.6, -0.3, 0, 0.3, 0.6]
  return (
    <span className="heat-legend" aria-hidden>
      {stops[0]}<span className="heat-legend-scale">{stops.map((s) => <span key={s} style={{ background: s === 0 ? 'var(--color-paper-3)' : heat(s, change) }} />)}</span>+{stops[4]}
    </span>
  )
}

function CorrGrid({ names, w, change, picked, onPick }: { names: string[]; w: CorrWindow; change: boolean; picked: string; onPick: (a: string, b: string) => void }) {
  const val = (i: number, j: number) => {
    const now = w.matrix[i][j]
    if (!change) return now
    const before = w.prior?.[i][j]
    return now == null || before == null ? null : now - before
  }
  return (
    <div className="corr-scroll">
      <table className="corr-grid" role="grid" aria-label="Sector correlation heatmap">
        <thead><tr><th />{names.map((n, j) => <th key={n} className="corr-col" title={n}><span>{j + 1}</span></th>)}</tr></thead>
        <tbody>{names.map((a, i) => (
          <tr key={a}>
            <th className="corr-row" title={a}><span className="corr-idx">{i + 1}</span>{short(a, 24)}</th>
            {names.map((b, j) => {
              const v = val(i, j)
              const on = picked === `${a}|${b}` || picked === `${b}|${a}`
              return (
                <td key={b}>
                  {i === j ? <span className="corr-cell is-self" /> : (
                    <button type="button" className={`corr-cell ${on ? 'is-on' : ''}`} style={{ background: heat(v, change) }}
                            title={`${a} / ${b}: ${v == null ? 'n/a' : (change && v > 0 ? '+' : '') + v.toFixed(2)}`}
                            aria-label={`${a} and ${b}: ${v == null ? 'no data' : v.toFixed(2)}`} onClick={() => onPick(a, b)}>
                      {v != null && Math.abs(v) >= (change ? 0.2 : 0.3) ? (Math.round(v * 10) / 10).toFixed(1).replace('0.', '.') : ''}
                    </button>)}
                </td>)
            })}
          </tr>))}
        </tbody>
      </table>
    </div>
  )
}

function PairPanel({ a, b, demo, onClose }: { a: string; b: string; demo: boolean; onClose: () => void }) {
  const [win, setWin] = useState(60)
  const [p, setP] = useState<PairLinks | null>(null)
  const [err, setErr] = useState<string | null>(null)
  useEffect(() => { setP(null); setErr(null); api.pairLinks(a, b, win, demo).then(setP).catch((e) => setErr(errText(e))) }, [a, b, win, demo])
  const lags = p?.a_leads_b.lags ?? []
  const best = lags.filter((l) => l.lag !== 0 && l.significant).sort((x, y) => Math.abs(y.corr ?? 0) - Math.abs(x.corr ?? 0))[0]
  return (
    <Panel title={`${short(a, 26)} / ${short(b, 26)}`} note="Rolling correlation through time and who moves first">
      <div className="flex flex-wrap items-center justify-between gap-2 pb-2">
        <SegmentedControl label="Rolling window" size="sm" value={String(win)} onChange={(v) => setWin(Number(v))}>
          {[20, 60, 120].map((x) => <SegmentedControlItem key={x} value={String(x)} label={`${x}d`} />)}
        </SegmentedControl>
        <Button label="Close" size="sm" variant="secondary" onClick={onClose} />
      </div>
      {err ? <Banner status="error" title="Could not load the pair" description={err} collapsible={false} /> : !p ? <Skeleton height={300} /> : (
        <>
          <div className="h-44" role="img" aria-label={`Rolling ${win}-session correlation of ${a} and ${b}`}>
            <ResponsiveContainer width="100%" height="100%">
              <LineChart data={p.series} margin={{ left: 0, right: 12, top: 6, bottom: 0 }}>
                <CartesianGrid vertical={false} stroke="var(--color-rule)" />
                <XAxis dataKey="date" {...axis} minTickGap={56} tickFormatter={axisDate('long')} />
                <YAxis domain={[-1, 1]} ticks={[-1, -0.5, 0, 0.5, 1]} stroke="var(--color-muted)" fontSize={12} width={36} />
                <ReferenceLine y={0} stroke="var(--color-rule-2)" />
                <Tooltip {...tooltip} formatter={(v) => [Number(v).toFixed(2), 'correlation']} />
                <Line type="linear" dataKey="corr" stroke="var(--color-cool)" dot={false} strokeWidth={1.75} isAnimationActive={false} />
              </LineChart>
            </ResponsiveContainer>
          </div>
          <div className="mt-3 text-sm font-medium">Correlation of {short(a, 24)} today with {short(b, 24)} k days later
            <InfoTip text={`Bars right of zero: ${a} moves first. Left of zero: ${b} moves first. Shaded bars clear the noise band (±${num(p.a_leads_b.band ?? null)}). Uses dates before ${fmtDate(p.cutoff)} only.`} />
          </div>
          <div className="h-36" role="img" aria-label="Lag profile">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={lags} margin={{ left: 0, right: 12, top: 6, bottom: 0 }}>
                <CartesianGrid vertical={false} stroke="var(--color-rule)" />
                <XAxis dataKey="lag" {...axis} tickFormatter={(v: number) => (v > 0 ? `+${v}` : String(v))} />
                <YAxis stroke="var(--color-muted)" fontSize={12} width={44} tickFormatter={(v: number) => v.toFixed(2)} />
                <ReferenceLine y={0} stroke="var(--color-rule-2)" />
                <Tooltip {...tooltip} formatter={(v) => [Number(v).toFixed(3), 'correlation']} labelFormatter={(l) => `lag ${l} day(s)`} />
                <Bar dataKey="corr" isAnimationActive={false}>
                  {lags.map((l) => <Cell key={l.lag} fill={l.lag === 0 ? 'var(--color-muted)' : 'var(--color-cool)'} fillOpacity={l.significant ? 0.95 : 0.3} />)}
                </Bar>
              </BarChart>
            </ResponsiveContainer>
          </div>
          <p className="text-xs is-muted">
            {best ? (best.lag > 0 ? `${a} tends to move about ${best.lag} day(s) before ${b}.` : `${b} tends to move about ${-best.lag} day(s) before ${a}.`)
              : 'No lag clears the noise band: neither tends to move first.'} The proven pairs table below uses unusual moves only, which is stricter.
          </p>
        </>)}
    </Panel>
  )
}

function InsideSector({ sector, demo, onOpenStock }: { sector: string; demo: boolean; onOpenStock: (s: string) => void }) {
  const [d, setD] = useState<SectorLinksData | null>(null)
  const [err, setErr] = useState<string | null>(null)
  const [win, setWin] = useState<'250' | '60'>('250')
  useEffect(() => { api.sectorLinks(sector, demo).then(setD).catch((e) => setErr(errText(e))) }, [sector, demo])
  if (err) return <Banner status="error" title={`Could not load ${sector}`} description={err} collapsible={false} />
  if (!d) return <Skeleton height={360} />
  const m = win === '60' ? d.matrix_60 : d.matrix
  const movers = d.first_movers.filter((r) => r.role !== 'no clear order')
  return (
    <Panel title={`Inside ${sector}`} note={`${m.stocks.length} most traded of ${d.stocks_total} stocks · average correlation ${num(m.avg_corr)}`}>
      <div className="pb-3">
        <SegmentedControl label="Window" size="sm" value={win} onChange={(v) => setWin(v as '250' | '60')}>
          <SegmentedControlItem value="250" label="Last year" /><SegmentedControlItem value="60" label="Last 60d" />
        </SegmentedControl>
      </div>
      <CorrGrid names={m.stocks} w={{ sessions: m.sessions, from: '', to: '', matrix: m.matrix, prior: null, prior_from: null, prior_to: null, biggest_changes: [] }}
                change={false} picked="" onPick={(a) => onOpenStock(a)} />
      <div className="mt-4 text-sm font-medium">Who moves first inside the sector
        <InfoTip text={`Compares each stock's move today with the rest of the sector over the next 3 days, and the other way round. Shown only when the order held in both halves of the past (before ${fmtDate(d.cutoff)}).`} />
      </div>
      {movers.length === 0 ? <p className="text-sm is-muted mt-1">No stock clearly moves before or after the rest of {sector}.</p> : (
        <table className="data-table w-full mt-1">
          <thead><tr><th>Stock</th><th>Order</th><th className="text-right">Gap, find half</th><th className="text-right">Gap, check half</th></tr></thead>
          <tbody>{movers.map((r) => (
            <tr key={r.symbol}>
              <td><button type="button" className="link-sym" onClick={() => onOpenStock(r.symbol)}>{r.symbol}</button></td>
              <td><Token size="sm" label={r.role} color={r.role === 'moves first' ? 'blue' : 'yellow'} /></td>
              <td className="text-right measured">{num(r.find_gap)}</td><td className="text-right measured">{num(r.verify_gap)}</td>
            </tr>))}
          </tbody>
        </table>)}
      <p className="mt-2 text-xs is-muted">Click a heatmap cell to open that stock.</p>
    </Panel>
  )
}

function LeadLagTable({ d }: { d: Links }) {
  const [showAll, setShowAll] = useState(false)
  const links = (d.links ?? []).filter((l) => showAll || l.proven).slice(0, 40)
  return (
    <Panel title="Sector lead-lag pairs" note={`When one sector moves unusually, what the other did over the next 5 days · ${d.proven} of ${d.pairs_tested} proven`} bodyClassName="p-2">
      <div className="px-2 pb-2">
        <SegmentedControl label="Show" size="sm" value={showAll ? 'all' : 'proven'} onChange={(v) => setShowAll(v === 'all')}>
          <SegmentedControlItem value="proven" label="Proven" />
          <SegmentedControlItem value="all" label="Strongest tested" />
        </SegmentedControl>
      </div>
      {links.length === 0
        ? <p className="px-2 py-3 text-sm is-muted">No pair held up in both halves of the past. That is a normal answer: most apparent links are luck.</p>
        : <div className="overflow-x-auto"><table className="data-table w-full">
            <thead><tr><th>When this moves</th><th>This</th><th className="text-right">Next 5 days</th><th className="text-right">Events</th>
              <th className="text-right">t find / check</th><th /></tr></thead>
            <tbody>{links.map((l) => (
              <tr key={`${l.leader}-${l.follower}`}>
                <td>{l.leader}</td><td>{l.follower} <span className="is-muted">{l.kind}</span></td>
                <td className="text-right">{signed(l.all_avg)}</td>
                <td className="text-right measured">{l.all_n}</td>
                <td className="text-right measured">{num(l.find_t, 1)} / {num(l.verify_t, 1)}</td>
                <td className="text-right">{l.proven ? <Token label="Proven" size="sm" color="blue" /> : null}</td>
              </tr>))}
            </tbody>
          </table></div>}
    </Panel>
  )
}

// ---------------------------------------------------------------------------------------------- Ripple alerts

export function RippleSection({ onDemo, onOpenStock, links }: { onDemo: () => void; onOpenStock: (s: string) => void; links: ReturnType<typeof useLinks> }) {
  return <Gate data={links.data} error={links.error} onDemo={onDemo}>{(d) => <RippleBody d={d} onOpenStock={onOpenStock} />}</Gate>
}

const STATUS: Record<string, { label: string; color: 'green' | 'gray' | 'yellow' }> = {
  active: { label: 'Active', color: 'green' }, 'not active': { label: 'Not alerting', color: 'gray' }, paused: { label: 'Paused', color: 'yellow' },
}

function RippleBody({ d, onOpenStock }: { d: Links; onOpenStock: (s: string) => void }) {
  const today = d.today!
  const pats = d.patterns ?? []
  const [show, setShow] = useUrlState('rshow', 'active')
  const [open, setOpen] = useUrlState('rpat', '')
  const listed = show === 'all' ? pats : pats.filter((p) => p.status !== 'not active')
  const log = d.log ?? []
  const graded = log.filter((r) => r.hit != null)
  const liveHit = graded.length ? (graded.filter((r) => r.hit).length / graded.length) * 100 : null
  const rules = d.rules ?? {}
  const picked = pats.find((p) => p.id === open)

  return (
    <div className="space-y-4">
      <StatGrid label="Ripple alerts at a glance">
        <Stat label="Alerts today" value={today.alerts.length} sub={`close of ${fmtDate(today.date)}`} tone={today.alerts.length ? 'cool' : undefined} />
        <Stat label="Unusual sector moves" value={today.movers.length} sub="beyond 2 standard deviations, net of market" />
        <Stat label="Patterns allowed to alert" value={`${d.active ?? 0} of ${pats.length}`}
              tip="Every candidate pattern is replayed on past data. Only those that pass all the rules below may alert." />
        <Stat label="Live record" value={liveHit == null ? '–' : `${Math.round(liveHit)}%`}
              sub={graded.length ? `${graded.filter((r) => r.hit).length} of ${graded.length} alerts played out` : 'no graded alerts yet'} />
      </StatGrid>

      <Panel title={`Today's ripple alerts`} note="Only from patterns that passed the backtest. Also sent to the Inbox after tradeos daily.">
        {today.alerts.length === 0
          ? <p className="text-sm is-muted">{today.movers.length
              ? 'Some sectors moved unusually today, but none has a backtested pattern behind it, so nothing alerts. See below for why.'
              : 'No sector made an unusual move on the latest day.'}</p>
          : <div className="grid gap-3 lg:grid-cols-2">{today.alerts.map((a) => <AlertCard key={a.id} a={a} onOpen={() => setOpen(a.pattern)} onOpenStock={onOpenStock} />)}</div>}
        {today.movers.some((m) => m.not_active.length || !m.active.length) && (
          <div className="mt-4">
            <div className="text-sm font-medium">Tested for these moves, not alerting</div>
            <ul className="mt-1 space-y-1 text-sm">{today.movers.filter((m) => !m.active.length || m.not_active.length).map((m) => (
              <li key={m.sector}>
                <span className="font-medium">{m.sector}</span> {signed(m.excess_pct)} <span className="is-muted">vs market.</span>{' '}
                {m.not_active.length === 0 ? <span className="is-muted">No sector has a tested record of following it.</span>
                  : <span className="is-muted">{m.not_active.map((x) => `${x.follower}: ${x.why}`).join('; ')}.</span>}
              </li>))}
            </ul>
          </div>)}
      </Panel>

      <div className="space-y-4">
        <Panel title="Ripple patterns and their backtest" note={`Replayed on ${pats[0] ? `${fmtDate(pats[0].period.from)} to ${fmtDate(pats[0].period.to)}` : 'past data'}. Click a row for the detail.`} bodyClassName="p-2">
          <div className="px-2 pb-2">
            <SegmentedControl label="Show" size="sm" value={show} onChange={setShow}>
              <SegmentedControlItem value="active" label="Allowed to alert" />
              <SegmentedControlItem value="all" label="All tested" />
            </SegmentedControl>
          </div>
          {listed.length === 0 ? <p className="px-2 py-3 text-sm is-muted">No pattern passed the backtest yet. That is the safe answer: nothing will alert until one does. Switch to All tested to see why each failed.</p> : (
            <div className="overflow-x-auto"><table className="data-table w-full">
              <thead><tr><th>When this moves</th><th>Then</th><th>Status</th><th className="text-right">Events</th><th className="text-right">Played out</th>
                <th className="text-right">Avg 5d</th><th className="text-right">After day 1</th><th className="text-right">Unseen period</th><th className="text-right">Live</th></tr></thead>
              <tbody>{listed.map((p) => (
                <tr key={p.id} className={`cursor-pointer ${p.id === open ? 'is-selected' : ''}`} onClick={() => setOpen(p.id === open ? '' : p.id)}>
                  <td className="whitespace-nowrap">{short(p.leader, 26)}</td>
                  <td className="whitespace-nowrap">{short(p.follower, 26)} <span className="is-muted">{p.kind === 'follows' ? 'follows' : 'reverses'}</span></td>
                  <td><Token size="sm" label={STATUS[p.status].label} color={STATUS[p.status].color} /></td>
                  <td className="text-right measured">{p.events}</td>
                  <td className="text-right">{share(p.hit_pct)}</td>
                  <td className="text-right">{signed(p.avg_pct)}</td>
                  <td className="text-right">{signed(p.after_first_day_avg)}</td>
                  <td className="text-right measured">{p.unseen.n ? `${Math.round(p.unseen.hit_pct ?? 0)}% of ${p.unseen.n}` : '–'}</td>
                  <td className="text-right measured">{p.live?.graded ? `${p.live.hits}/${p.live.graded}` : '–'}</td>
                </tr>))}
              </tbody>
            </table></div>)}
        </Panel>
        {picked ? <PatternDetail p={picked} onOpenStock={onOpenStock} /> : (
          <Panel title="Rules a pattern must pass to alert">
            <ol className="list-decimal pl-5 space-y-1 text-sm">
              <li>Proven: found in the first 70% of the past (t ≥ 3, 15+ events) and still pointing the same way in the last 30%.</li>
              <li>At least {rules.min_events ?? 20} past events.</li>
              <li>Played out in the expected direction at least {rules.min_hit_pct ?? 55}% of the time, and at least half the time in the last 30% alone.</li>
              <li>Average 5-day follow-through of at least {rules.min_avg_pct ?? 0.3}% net of the market.</li>
              <li>Not an echo: still works after taking out what a stronger leader of the same sector already explains.</li>
            </ol>
            <p className="mt-3 text-sm is-muted">
              Stocks named in an alert pass their own test ({rules.stock_min_events ?? 15}+ events, followed {rules.stock_min_hit_pct ?? 58}%+ of the time, same way in both halves).
              A pattern is paused if its live record falls under {rules.pause_hit_pct ?? 35}% after {rules.pause_after ?? 8} graded alerts.
              Everything uses dates before {fmtDate(d.cutoff)}; the unseen period after it is shown, never used to choose. Change the rules under [links] in settings.toml.
            </p>
          </Panel>)}
      </div>

      <Panel title="Alerts sent and how they played out" note="Each alert is graded 5 sessions after it fires" bodyClassName="p-2">
        {log.length === 0 ? <p className="px-2 py-3 text-sm is-muted">No ripple alert has fired yet. They are logged by tradeos daily.</p> : (
          <div className="overflow-x-auto"><table className="data-table w-full">
            <thead><tr><th>Date</th><th>Move</th><th>Expected</th><th className="text-right">Expected 5d</th><th className="text-right">Actual 5d</th><th>Result</th></tr></thead>
            <tbody>{log.map((r) => (
              <tr key={r.id}>
                <td className="measured">{fmtDate(r.date, true)}</td>
                <td>{short(r.leader, 22)} {r.direction}</td>
                <td>{short(r.follower, 22)} {r.expect}</td>
                <td className="text-right">{signed(r.expected_pct)}</td>
                <td className="text-right">{signed(r.outcome_pct)}</td>
                <td>{r.hit == null ? <span className="is-muted">waiting</span> : <Token size="sm" label={r.hit ? 'Played out' : 'Missed'} color={r.hit ? 'green' : 'red'} />}</td>
              </tr>))}
            </tbody>
          </table></div>)}
      </Panel>
      {d.notes.map((n) => <p key={n} className="footnote">{n}</p>)}
    </div>
  )
}

function AlertCard({ a, onOpen, onOpenStock }: { a: RippleAlert; onOpen: () => void; onOpenStock: (s: string) => void }) {
  return (
    <div className="ripple-card">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div>
          <div className="text-sm"><span className="font-semibold">{a.leader}</span> moved {a.direction} {signed(a.excess_pct)} <span className="is-muted">vs market</span></div>
          <div className="mt-1 text-base">
            Expect <span className="font-semibold">{a.follower}</span> <span className={a.expect === 'up' ? 'is-ok' : 'is-bad'}>{a.expect}</span>, about {signed(a.expected_pct)} over 5 days
          </div>
        </div>
        <Button label="Backtest" size="sm" variant="secondary" onClick={onOpen} />
      </div>
      <div className="mt-2 text-xs is-muted">Played out {Math.round(a.hit_pct)}% of {a.events} past times (net of the market, close to close).</div>
      {a.stocks.length > 0 && (
        <div className="mt-2 flex flex-wrap gap-1.5">
          {a.stocks.map((s) => (
            <button key={s.symbol} type="button" className="ripple-stock" onClick={() => onOpenStock(s.symbol)} title={`${s.events} events, avg ${s.avg_pct.toFixed(2)}%`}>
              {s.symbol} <span className="measured is-muted">{Math.round(s.hit_pct)}%</span>
            </button>))}
        </div>)}
    </div>
  )
}

function PatternDetail({ p, onOpenStock }: { p: RipplePattern; onOpenStock: (s: string) => void }) {
  const path = useMemo(() => [{ day: 0, v: 0 }, ...p.path.map((v, i) => ({ day: i + 1, v }))], [p])
  const row = (label: string, s: { n: number; hit_pct: number | null; avg: number | null; t?: number | null }) => (
    <tr><td>{label}</td><td className="text-right measured">{s.n}</td><td className="text-right">{share(s.hit_pct)}</td><td className="text-right">{signed(s.avg)}</td>
      <td className="text-right measured">{num(s.t ?? null, 1)}</td></tr>)
  return (
    <Panel title={`${short(p.leader, 24)} → ${short(p.follower, 24)}`} note={`${p.kind === 'follows' ? 'Follows' : 'Moves the other way'} · ${STATUS[p.status].label}`}>
      {p.reasons.length > 0 && <Banner status={p.status === 'paused' ? 'warning' : 'info'} title="Why it does not alert" description={p.reasons.join('; ')} collapsible={false} />}
      <div className="mt-2 text-sm font-medium">Average path after the move, in the expected direction</div>
      <div className="h-36" role="img" aria-label="Average follow-through by day">
        <ResponsiveContainer width="100%" height="100%">
          <LineChart data={path} margin={{ left: 0, right: 12, top: 6, bottom: 0 }}>
            <CartesianGrid vertical={false} stroke="var(--color-rule)" />
            <XAxis dataKey="day" {...axis} tickFormatter={(v: number) => (v === 0 ? 'move' : `+${v}d`)} />
            <YAxis stroke="var(--color-muted)" fontSize={12} width={40} tickFormatter={(v: number) => `${v.toFixed(1)}%`} />
            <ReferenceLine y={0} stroke="var(--color-rule-2)" />
            <Tooltip {...tooltip} formatter={(v) => [pct(Number(v), 2, true), 'average']} labelFormatter={(l) => (Number(l) === 0 ? 'day of the move' : `${l} day(s) later`)} />
            <Line type="linear" dataKey="v" stroke="var(--color-cool)" strokeWidth={1.75} dot={{ r: 2 }} isAnimationActive={false} />
          </LineChart>
        </ResponsiveContainer>
      </div>
      <table className="data-table w-full mt-2">
        <thead><tr><th>Slice</th><th className="text-right">Events</th><th className="text-right">Played out</th><th className="text-right">Avg</th><th className="text-right">t</th></tr></thead>
        <tbody>
          {row(`Find half, to ${fmtDate(p.period.split)}`, p.find)}
          {row('Check half', p.verify)}
          {row('After up moves', p.on_up_moves)}
          {row('After down moves', p.on_down_moves)}
          {row('Unseen period', p.unseen)}
        </tbody>
      </table>
      <p className="mt-2 text-xs is-muted">Worst case {pct(p.worst_pct, 2, true)}. After day 1 (what was left from the next close): {pct(p.after_first_day_avg, 2, true)}.</p>
      {p.stocks.length > 0 && (
        <>
          <div className="mt-3 text-sm font-medium">Stocks in {short(p.follower, 30)} that followed best</div>
          <table className="data-table w-full mt-1">
            <thead><tr><th>Stock</th><th className="text-right">Events</th><th className="text-right">Followed</th><th className="text-right">Avg 5d</th></tr></thead>
            <tbody>{p.stocks.map((s) => (
              <tr key={s.symbol}><td><button type="button" className="link-sym" onClick={() => onOpenStock(s.symbol)}>{s.symbol}</button></td>
                <td className="text-right measured">{s.events}</td><td className="text-right">{share(s.hit_pct)}</td><td className="text-right">{signed(s.avg_pct)}</td></tr>))}
            </tbody>
          </table>
        </>)}
    </Panel>
  )
}
