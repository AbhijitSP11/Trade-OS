import { useCallback, useEffect, useRef, useState } from 'react'
import { CartesianGrid, Legend, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { Button } from '@astryxdesign/core/Button'
import { DateInput } from '@astryxdesign/core/DateInput'
import { Switch } from '@astryxdesign/core/Switch'
import { Banner } from '@astryxdesign/core/Banner'
import { Selector } from '@astryxdesign/core/Selector'
import { api, type GroupStat, type RuleStat, type RulebookRun, type RulebookRunItem, type CompareJob } from '../api'
import { Panel } from '../components/Panel'
import { num, pct, signClass } from '../format'

type ISODate = `${number}${number}${number}${number}-${number}${number}-${number}${number}`

const axis = { stroke: 'var(--color-muted)', tick: { fill: 'var(--color-muted)', fontSize: 12 }, tickLine: false, axisLine: false }
const tip = { contentStyle: { background: 'var(--color-paper-3)', border: '1px solid var(--color-rule)', borderRadius: 6, fontSize: 13 } }

/** "How these rules did in the past": replay the rulebook at month-ends and show what followed. */
export function RulebookTest({ draft, onDraftHandled }: { draft: string | null; onDraftHandled: () => void }) {
  const [start, setStart] = useState<ISODate>('2016-01-01')
  const [end, setEnd] = useState<ISODate>(new Date().toISOString().slice(0, 10) as ISODate)
  const [demo, setDemo] = useState(false)
  const [runs, setRuns] = useState<RulebookRunItem[]>([])
  const [chosen, setChosen] = useState('')
  const [run, setRun] = useState<RulebookRun | null>(null)
  const [job, setJob] = useState<CompareJob | null>(null)
  const [error, setError] = useState<string | null>(null)
  const timer = useRef<number | null>(null)

  const loadList = useCallback(async (pick?: string) => {
    const list = await api.rulebookTests()
    setRuns(list)
    const id = pick ?? list[0]?.id ?? ''
    setChosen(id)
  }, [])

  useEffect(() => {
    loadList().catch(() => {})
    api.rulebookTestStatus().then((j) => { if (j.running) { setJob(j); poll() } }).catch(() => {})
    return () => { if (timer.current) window.clearTimeout(timer.current) }
  }, []) // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    if (!chosen) { setRun(null); return }
    api.rulebookTest(chosen).then(setRun).catch((e) => setError(String(e)))
  }, [chosen])

  function poll() {
    timer.current = window.setTimeout(async () => {
      try {
        const j = await api.rulebookTestStatus()
        setJob(j)
        if (j.running) poll()
        else if (j.id) await loadList(j.id)
        else if (j.error) setError(j.error)
      } catch (e) { setError(String(e)) }
    }, 1500)
  }

  const start_ = useCallback(async (compareText?: string) => {
    setError(null)
    try {
      setJob(await api.startRulebookTest({ start, end, universe: 'pit', demo, use_holdout: false, top_n: 5, compare_text: compareText ?? null }))
      poll()
    } catch (e) { setError(e instanceof Error ? e.message : String(e)) }
  }, [start, end, demo]) // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    if (draft) { start_(draft); onDraftHandled() }
  }, [draft]) // eslint-disable-line react-hooks/exhaustive-deps

  const busy = !!job?.running

  return (
    <Panel title="How these rules did in the past"
           note="Scores every stock at each past month-end with only what was known then, then checks the next 3, 6 and 12 months">
      <div className="space-y-4">
        <div className="flex flex-wrap items-end gap-3">
          <DateInput label="From" value={start} onChange={(v) => v && setStart(v)} format="date" presentation="popover" />
          <DateInput label="To" value={end} onChange={(v) => v && setEnd(v)} format="date" presentation="popover" />
          <Switch label="Synthetic demo data" value={demo} onChange={setDemo} />
          <Button label={busy ? 'Testing…' : 'Test the rulebook'} variant="primary" size="sm" isDisabled={busy} onClick={() => start_()} />
        </div>
        {busy && <p className="text-sm measured is-muted" aria-live="polite">Running: {job?.message}</p>}
        {error && <Banner status="error" title="That did not run" description={error} collapsible={false} />}
        {runs.length > 1 && (
          <Selector label="Past tests" value={chosen} onChange={(v) => v && setChosen(v)} width={420}
                    options={runs.map((r) => ({ value: r.id, label: `${r.created?.slice(0, 16).replace('T', ' ')} · ${r.rulebook}${r.compare_to ? ' vs draft' : ''}${r.synthetic ? ' · synthetic' : ''}` }))} />
        )}
        {!run && !busy && <p className="text-sm is-muted">No test yet. Without your fundamentals file only the price rules can be tested; the rest show as no data.</p>}
        {run && <Result r={run} />}
      </div>
    </Panel>
  )
}

function Result({ r }: { r: RulebookRun }) {
  const p = r.portfolio
  const ic3 = r.ic?.['3m']
  const c = r.compare
  return (
    <div className="space-y-4">
      <p className="text-sm">
        Rulebook <span className="measured">{r.rulebook}</span> replayed at <span className="measured">{r.month_ends}</span> month-ends,
        {' '}{r.start} to {r.end}, <span className="measured">{r.stocks}</span> stocks, <span className="measured">{r.observations?.toLocaleString('en-IN')}</span> scores.
      </p>
      {r.notes?.map((n) => <p key={n} className="text-sm is-muted">Note: {n}</p>)}

      <div className="grid gap-3 sm:grid-cols-3">
        <Stat label="Score vs next 3 months" value={ic3 ? num(ic3.mean, 2) : '–'}
              hint={ic3 ? `Rank correlation, positive in ${ic3.positive_pct.toFixed(0)}% of ${ic3.months} months. Above 0.05 is useful.` : 'Not enough data'} />
        <Stat label={`Top ${p?.top_n ?? 5} scores each month`} value={pct(p?.cagr_pct, 1, true)} tone={signClass(p?.cagr_pct)}
              hint={`a year, after costs, vs ${pct(p?.benchmark_cagr_pct, 1, true)} for the benchmark. Worst fall ${pct(p?.max_drawdown_pct)}.`} />
        {c ? <Stat label="Your draft, top scores" value={pct(c.portfolio?.cagr_pct, 1, true)} tone={signClass(c.portfolio?.cagr_pct)}
                   hint={`3-month rank correlation ${num(c.ic?.['3m']?.mean, 2)} vs ${num(ic3?.mean, 2)} for the saved rules.`} />
           : <Stat label="Months held" value={String(p?.months ?? '–')} hint={`${p?.empty_months ?? 0} months had no stock passing the filters.`} />}
      </div>

      <div className="grid gap-4 lg:grid-cols-2">
        <Groups title="By score band" rows={r.bands} k="band" />
        <Groups title="By verdict" rows={r.verdicts} k="verdict" />
      </div>
      {c && (
        <div className="grid gap-4 lg:grid-cols-2">
          <Groups title="Your draft, by score band" rows={c.bands} k="band" />
          <Groups title="Your draft, by verdict" rows={c.verdicts} k="verdict" />
        </div>
      )}

      {r.curve?.length > 0 && (
        <div className="h-64" role="img" aria-label="Growth of 100 in the monthly top-scores portfolio and the benchmark">
          <ResponsiveContainer width="100%" height="100%">
            <LineChart data={r.curve.map((x) => ({ date: x.date, rules: x.equity * 100, benchmark: x.benchmark_equity == null ? null : x.benchmark_equity * 100 }))}
                       margin={{ top: 8, right: 12, bottom: 0, left: 0 }}>
              <CartesianGrid stroke="var(--color-rule)" vertical={false} />
              <XAxis dataKey="date" {...axis} tickFormatter={(d: string) => d.slice(0, 7)} minTickGap={64} />
              <YAxis {...axis} scale="log" domain={['auto', 'auto']} width={52} tickFormatter={(v: number) => v.toFixed(0)} />
              <Tooltip {...tip} formatter={(v) => Number(v).toFixed(1)} />
              <Legend wrapperStyle={{ fontSize: 12 }} />
              <Line dataKey="benchmark" name="Benchmark" stroke="var(--color-muted)" strokeDasharray="4 3" dot={false} strokeWidth={1.25} isAnimationActive={false} connectNulls />
              <Line dataKey="rules" name={`Top ${p?.top_n ?? 5} by score`} stroke="var(--color-cool)" dot={false} strokeWidth={1.75} isAnimationActive={false} />
            </LineChart>
          </ResponsiveContainer>
        </div>
      )}

      <RuleTable rules={r.rules} />
      <p className="text-xs is-muted max-w-[80ch]">
        Each month-end uses only prices up to that day, that day’s Nifty 500 members and fundamentals rows already dated by then. Outcomes stop
        at the end date, so the held-back period stays unseen. A big gap in a band or rule only means something if it holds across many months;
        a t value under 2 is easily luck.
      </p>
    </div>
  )
}

function Stat({ label, value, hint, tone = '' }: { label: string; value: string; hint: string; tone?: string }) {
  return (
    <div className="rounded-md border border-[var(--color-rule)] p-3">
      <div className="label">{label}</div>
      <div className={`measured text-[length:var(--text-xl)] ${tone}`}>{value}</div>
      <div className="text-xs is-muted">{hint}</div>
    </div>
  )
}

function Groups({ title, rows, k }: { title: string; rows: GroupStat[]; k: 'band' | 'verdict' }) {
  return (
    <div>
      <div className="label mb-1.5">{title}</div>
      <table className="w-full text-sm">
        <thead>
          <tr className="is-muted text-left">
            <th className="font-normal py-1">{k === 'band' ? 'Score' : 'Verdict'}</th>
            <th className="font-normal text-right">Scores</th>
            <th className="font-normal text-right">3m vs index</th>
            <th className="font-normal text-right">6m</th>
            <th className="font-normal text-right">1y</th>
            <th className="font-normal text-right">Beat 1y</th>
          </tr>
        </thead>
        <tbody className="measured">
          {rows.map((g) => (
            <tr key={String(g[k])} className="border-t border-[var(--color-rule)]">
              <td className="py-1">{g[k]}</td>
              <td className="text-right">{g.observations.toLocaleString('en-IN')}</td>
              <td className={`text-right ${signClass(g.avg_excess_3m)}`}>{pct(g.avg_excess_3m, 1, true)}</td>
              <td className={`text-right ${signClass(g.avg_excess_6m)}`}>{pct(g.avg_excess_6m, 1, true)}</td>
              <td className={`text-right ${signClass(g.avg_excess_1y)}`}>{pct(g.avg_excess_1y, 1, true)}</td>
              <td className="text-right">{pct(g.beat_pct_1y, 0)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

function RuleTable({ rules }: { rules: RuleStat[] }) {
  const kinds: Record<string, string> = { filter: 'Filter', score: 'Score', disqualifier: 'Disqualifier' }
  return (
    <div>
      <div className="label mb-1.5">Each rule: 3-month return vs the index when it passed, minus when it failed</div>
      <div className="overflow-x-auto">
        <table className="w-full text-sm">
          <thead>
            <tr className="is-muted text-left">
              <th className="font-normal py-1">Rule</th>
              <th className="font-normal">Kind</th>
              <th className="font-normal text-right">Passed</th>
              <th className="font-normal text-right">Failed</th>
              <th className="font-normal text-right">Difference</th>
              <th className="font-normal text-right">t</th>
              <th className="font-normal text-right">No data</th>
            </tr>
          </thead>
          <tbody className="measured">
            {rules.map((x) => (
              <tr key={x.id} className="border-t border-[var(--color-rule)]">
                <td className="py-1 font-sans">{x.label}{x.points ? <span className="is-muted"> · {x.points} pts</span> : null}</td>
                <td className="is-muted">{kinds[x.kind] ?? x.kind}</td>
                <td className="text-right">{pct(x.avg_when_true, 1, true)}</td>
                <td className="text-right">{pct(x.avg_when_false, 1, true)}</td>
                <td className={`text-right ${signClass(x.difference)}`}>{pct(x.difference, 1, true)}</td>
                <td className={`text-right ${x.t_stat != null && Math.abs(x.t_stat) >= 2 ? '' : 'is-muted'}`}>{num(x.t_stat, 1)}</td>
                <td className="text-right is-muted">{x.missing_pct.toFixed(0)}%</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  )
}
