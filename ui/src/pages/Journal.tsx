import { EmptyGuide } from '../components/ui'
import { NotebookPen } from 'lucide-react'
import { fmtDate } from '../format'
import { PageHeader } from '../components/ui'
import { useEffect, useMemo, useState } from 'react'
import { Table, pixel, proportional } from '@astryxdesign/core/Table'
import type { TableColumn } from '@astryxdesign/core/Table'
import { Token } from '@astryxdesign/core/Token'
import { Skeleton } from '@astryxdesign/core/Skeleton'
import { Banner } from '@astryxdesign/core/Banner'
import { Button } from '@astryxdesign/core/Button'
import { api, type Grade, type JournalData, type JournalInsights, type NewsData, type PatternCard, type PatternProof, type ReviewEvent, type ScoreRow, type Signal } from '../api'
import { Panel } from '../components/Panel'
import { pct, signClass } from '../format'

const CALL_TOKEN: Record<string, 'green' | 'yellow' | 'red' | 'gray'> = { Buy: 'green', Hold: 'yellow', Avoid: 'red', Sell: 'red' }
const HIT_TOKEN: Record<string, 'green' | 'red' | 'gray'> = { target: 'green', stop: 'red', neither: 'gray' }
const EVENT_LABEL: Record<string, string> = { target_hit: 'Target hit', stop_hit: 'Stop hit', above_range: 'Beat its range', below_range: 'Missed its range' }
const signed = (v: number | null | undefined, d = 1) => <span className={`measured ${signClass(v)}`}>{pct(v, d, true)}</span>
const rate = (v: number | null | undefined) => <span className="measured">{v == null ? '–' : `${v.toFixed(0)}%`}</span>
const yesNo = (v: boolean | null | undefined) => (v == null ? <span className="is-muted">–</span> : v ? <span className="is-ok">Yes</span> : <span className="is-bad">No</span>)

type Row = Signal & { key: string; grades: Record<string, Grade> }

export function Journal({ onOpenStock, onSetup }: { onOpenStock: (s: string) => void; onSetup?: (symbol: string, start: string, end: string) => void }) {
  const [data, setData] = useState<JournalData | null>(null)
  const [error, setError] = useState<string | null>(null)
  useEffect(() => { api.journal().then(setData).catch((e) => setError(String(e))) }, [])

  const rows = useMemo<Row[]>(() => (data?.signals ?? []).slice().reverse().map((s) => ({
    ...s, key: s.signal_id,
    grades: Object.fromEntries(data!.grades.filter((g) => g.signal_id === s.signal_id).map((g) => [g.horizon, g])),
  })), [data])

  if (error) return <Banner status="error" title="Could not load the journal" description={error} collapsible={false} />
  if (!data) return <Skeleton height={420} />

  return (
    <div className="space-y-4">
      <PageHeader eyebrow="Strategy" title="Signals journal"
                  description="Every forecast Claude locks in, graded at 3, 6 and 12 months against the Nifty, so you can see whose calls hold up."
                  meta={[`${data.signals.length} signals`, `${data.grades.filter((g) => g.status === 'graded').length} grades done`]} />
      {data.tampered.length > 0 && (
        <Banner status="error" title="Some entries changed after they were logged" description={data.tampered.join(', ')} collapsible={false} />
      )}

      {data.signals.length === 0 ? (
        <Panel>
          <EmptyGuide icon={NotebookPen} title="No signals yet"
                      text="The journal is how you find out whether a forecast, a rule or a YouTube channel is worth listening to."
                      steps={[<>In Claude Code, run <code>/predict SYMBOL</code> for a stock on your watchlist.</>,
                              'Claude writes a Buy, Hold or Avoid call with 3, 6 and 12 month forecasts; it is locked with a checksum.',
                              'Each horizon is graded against the Nifty 50 when its trading days pass. Run /review to learn from the results.']} />
        </Panel>
      ) : (
        <>
          <Scorecard rows={data.scorecard} keyName="source" title="Scorecard by source" />
          {data.by_author.some((r) => r.author) && <Scorecard rows={data.by_author.filter((r) => r.author)} keyName="author" title="Scorecard by channel or author" />}
          <Insights />
          <Panel title="Signals" note="Newest first. Each horizon is graded once its trading days have passed; until then it shows the result so far." bodyClassName="p-2">
            <SignalTable rows={rows} onOpenStock={onOpenStock} />
          </Panel>
          <Events events={data.events} onOpenStock={onOpenStock} onSetup={onSetup} />
        </>
      )}

      <Patterns data={data} onOpenStock={onOpenStock} onSetup={onSetup} onProved={() => api.journal().then(setData).catch(() => {})} />
      <NewsPanel />

      <p className="footnote">
        Signals are locked when logged and never change your rule score or verdict. Grading compares each one with the Nifty 50 over the
        same days. Brier score: 0 is perfect, 0.25 is a coin toss. Small samples say little; treat early numbers as leads.
      </p>
    </div>
  )
}

function Scorecard({ rows, keyName, title }: { rows: ScoreRow[]; keyName: 'source' | 'author'; title: string }) {
  const data = rows.map((r) => ({ ...r, key: `${r[keyName]}-${r.horizon}` }))
  const cols = useMemo<TableColumn<ScoreRow & { key: string }>[]>(() => [
    { key: keyName, header: keyName === 'source' ? 'Source' : 'Channel / author', width: proportional(1, { minWidth: 140 }), renderCell: (r) => <span className="font-medium">{r[keyName]}</span> },
    { key: 'horizon', header: 'Horizon', width: pixel(80), renderCell: (r) => <span className="measured">{r.horizon}</span> },
    { key: 'graded', header: 'Graded', width: pixel(80), align: 'end', renderCell: (r) => <span className="measured">{r.graded}</span> },
    { key: 'call_correct_pct', header: 'Calls right', width: pixel(100), align: 'end', renderCell: (r) => rate(r.call_correct_pct) },
    { key: 'in_range_pct', header: 'In range', width: pixel(90), align: 'end', renderCell: (r) => rate(r.in_range_pct) },
    { key: 'avg_excess_pct', header: 'Avg vs Nifty', width: pixel(110), align: 'end', renderCell: (r) => signed(r.avg_excess_pct) },
    { key: 'brier', header: 'Brier', width: pixel(80), align: 'end', renderCell: (r) => <span className="measured">{r.brier == null ? '–' : r.brier.toFixed(3)}</span> },
    { key: 'target_first', header: 'Target / stop first', width: pixel(140), align: 'end', renderCell: (r) => <span className="measured">{r.target_first} / {r.stop_first}</span> },
  ], [keyName])
  if (rows.length === 0) {
    return <Panel title={title}><p className="text-sm is-muted">No horizon has been reached yet. The first 3-month grades arrive 63 trading days after the first signal.</p></Panel>
  }
  return <Panel title={title} bodyClassName="p-2"><Table data={data} columns={cols} idKey="key" density="compact" verticalAlign="middle" /></Panel>
}

function SignalTable({ rows, onOpenStock }: { rows: Row[]; onOpenStock: (s: string) => void }) {
  const [open, setOpen] = useState<string | null>(null)
  const g = (r: Row, h: string) => {
    const x = r.grades[h]
    if (!x) return <span className="is-muted">–</span>
    return (
      <span title={x.status === 'open' ? `${x.sessions} of ${x.sessions_needed} sessions` : `vs Nifty ${pct(x.excess_pct, 1, true)}`}>
        {signed(x.return_pct)}{x.status === 'open' && <span className="is-muted text-xs"> so far</span>}
      </span>
    )
  }
  const cols = useMemo<TableColumn<Row>[]>(() => [
    { key: 'date', header: 'Date', width: pixel(110), renderCell: (r) => <span className="measured">{fmtDate(r.date)}</span> },
    { key: 'symbol', header: 'Stock', width: proportional(1, { minWidth: 110 }), renderCell: (r) => (
      <button type="button" className="link-sym" onClick={() => onOpenStock(r.symbol)}>{r.symbol}</button>) },
    { key: 'source', header: 'Source', width: pixel(110), renderCell: (r) => <span className="text-sm">{r.author || r.source}</span> },
    { key: 'call', header: 'Call', width: pixel(80), renderCell: (r) => <Token label={r.call} size="sm" color={CALL_TOKEN[r.call]} /> },
    { key: 'rule_verdict', header: 'Rules said', width: pixel(130), renderCell: (r) => <span className="text-sm">{r.rule_verdict ?? '–'} {r.rule_score != null && <span className="measured is-muted">({r.rule_score})</span>}</span> },
    { key: 'price', header: 'Price', width: pixel(84), align: 'end', renderCell: (r) => <span className="measured">{r.price.toFixed(2)}</span> },
    { key: 'g3', header: '3 months', width: pixel(110), align: 'end', renderCell: (r) => g(r, '3m') },
    { key: 'g6', header: '6 months', width: pixel(110), align: 'end', renderCell: (r) => g(r, '6m') },
    { key: 'g1', header: '1 year', width: pixel(110), align: 'end', renderCell: (r) => g(r, '1y') },
    { key: 'hit', header: 'First hit', width: pixel(96), renderCell: (r) => {
      const x = r.grades[r.horizons[r.horizons.length - 1]]
      return x?.first_hit ? <Token label={x.first_hit} size="sm" color={HIT_TOKEN[x.first_hit] ?? 'gray'} /> : <span className="is-muted">–</span>
    } },
    { key: 'more', header: '', width: pixel(90), renderCell: (r) => <Button label={open === r.key ? 'Hide' : 'Details'} size="sm" variant="secondary" onClick={() => setOpen(open === r.key ? null : r.key)} /> },
  ], [onOpenStock, open])
  const sel = rows.find((r) => r.key === open)
  return (
    <>
      <Table data={rows} columns={cols} idKey="key" density="compact" verticalAlign="middle" hasHover />
      {sel && (
        <div className="grid gap-3 p-3 text-sm md:grid-cols-2">
          <div>
            <h3 className="font-medium pb-1">Why ({sel.signal_id})</h3>
            <ul className="list-disc pl-5 space-y-1">{sel.reasons.map((x) => <li key={x}>{x}</li>)}</ul>
            {sel.invalidation && <p className="pt-2"><span className="is-muted">Wrong if: </span>{sel.invalidation}</p>}
            <p className="pt-2 measured">Entry {sel.entry?.toFixed(2) ?? '–'} · Stop {sel.stop?.toFixed(2) ?? '–'} · Target {sel.target?.toFixed(2) ?? '–'}</p>
          </div>
          <div>
            <h3 className="font-medium pb-1">Forecast vs result</h3>
            {sel.horizons.map((h) => {
              const f = sel.forecasts[h]; const x = sel.grades[h]
              return (
                <p key={h} className="measured">
                  {h}: forecast {f?.return_range ? `${f.return_range[0]}% to ${f.return_range[1]}%` : '–'}
                  {f?.beat_benchmark != null && `, ${f.beat_benchmark ? 'beats' : 'lags'} Nifty at ${Math.round((f.confidence ?? 0) * 100)}%`}
                  {' → '}{x?.return_pct != null ? `${pct(x.return_pct, 1, true)}${x.status === 'open' ? ' so far' : ''}` : 'no bars yet'}
                  {x?.status === 'graded' && <> · in range {yesNo(x.in_range)} · beat call {yesNo(x.beat_correct)}</>}
                </p>
              )
            })}
          </div>
        </div>
      )}
    </>
  )
}

function Events({ events, onOpenStock, onSetup }: { events: ReviewEvent[]; onOpenStock: (s: string) => void; onSetup?: (symbol: string, start: string, end: string) => void }) {
  if (events.length === 0) {
    return <Panel title="What changed before hits and misses"><p className="text-sm is-muted">Nothing yet. When a signal reaches its target or stop, or ends outside its forecast range, the numbers that moved most before it show here. Run /review in Claude Code for a written post-mortem.</p></Panel>
  }
  return (
    <Panel title="What changed before hits and misses" note="Signal day vs the session before the event: stored snapshots, plus price and volume numbers rebuilt from your daily bars. Flips first, then the biggest moves.">
      <div className="grid gap-4 lg:grid-cols-2">
        {events.map((e) => (
          <div key={e.signal_id} className="text-sm">
            <p className="pb-1">
              <button type="button" className="link-sym" onClick={() => onOpenStock(e.symbol)}>{e.symbol}</button>
              {' '}<Token label={EVENT_LABEL[e.event] ?? e.event} size="sm" color={e.event === 'target_hit' || e.event === 'above_range' ? 'green' : 'red'} />
              <span className="measured is-muted"> {fmtDate(e.signal_date)} → {fmtDate(e.event_date)}</span>
              {onSetup && <>{' '}<button type="button" className="link" onClick={() => onSetup(e.symbol, e.signal_date, e.event_date)}
                                         title="Scan every stock for the same changes today, and see how often they worked before">Same setup now</button></>}
            </p>
            {e.changes.length === 0 ? <p className="is-muted">{e.note || 'No snapshot changes recorded.'}</p> : (
              <ul className="space-y-0.5">
                {e.changes.slice(0, 8).map((c) => (
                  <li key={c.field} className="measured">
                    {c.field}: {String(c.before)} → {String(c.after)}{c.change_pct != null && <span className={signClass(c.change_pct)}> ({pct(c.change_pct, 0, true)})</span>}
                  </li>
                ))}
              </ul>
            )}
          </div>
        ))}
      </div>
    </Panel>
  )
}

const PROOF_TOKEN: Record<PatternProof['verdict'], 'green' | 'yellow' | 'red' | 'gray'> = {
  proven: 'green', weak: 'yellow', unstable: 'yellow', 'too few': 'gray', 'no edge': 'red', untestable: 'gray', 'no data': 'gray',
}

function Patterns({ data, onOpenStock, onProved, onSetup }: { data: JournalData; onOpenStock: (s: string) => void; onProved: () => void; onSetup?: (symbol: string, start: string, end: string) => void }) {
  const [job, setJob] = useState<{ card: string; message: string } | null>(null)
  const [err, setErr] = useState<string | null>(null)
  if (data.patterns.length === 0) return null

  const prove = async (p: PatternCard) => {
    setErr(null); setJob({ card: p.id, message: 'starting' })
    try {
      await api.provePattern(p.id)
      for (;;) {
        await new Promise((r) => setTimeout(r, 1500))
        const s = await api.proveStatus()
        if (!s.running) { if (s.error) setErr(s.error); break }
        setJob({ card: p.id, message: s.message })
      }
      onProved()
    } catch (e) { setErr(String(e)) } finally { setJob(null) }
  }

  return (
    <Panel title={`Pattern cards (${data.patterns.length})`} note="Saved from reviews with /patterns or the Patterns tab. Checked every evening on the whole Nifty 500; a match is a lead until the card is tested on past prices and comes out proven.">
      {err && <Banner status="error" title="The test did not finish" description={err} collapsible={false} />}
      <div className="space-y-4 text-sm">
        {data.patterns.map((p) => {
          const m = data.matches.filter((x) => x.pattern === p.id)
          const pr = p.proof
          const h = pr?.horizons?.['63d']
          return (
            <div key={p.id}>
              <div className="flex flex-wrap items-center gap-2">
                <span className="font-medium">{p.name}</span>
                {pr ? <Token label={pr.verdict === 'proven' ? 'Proven' : pr.verdict} size="sm" color={PROOF_TOKEN[pr.verdict] ?? 'gray'} />
                  : <Token label="Not tested" size="sm" color="gray" />}
                <Button label={job?.card === p.id ? `Testing… ${job.message}` : pr ? 'Test again' : 'Test on history'} size="sm" variant="secondary"
                        isDisabled={job != null} onClick={() => prove(p)} />
                {onSetup && <Button label="Scan and track record" size="sm" variant="secondary" onClick={() => onSetup(`card:${p.id}`, '', '')} />}
              </div>
              <p className="is-muted measured">within {p.window_sessions} sessions: {p.conditions.map((c) => `${c.field} ${c.change.replace('_', ' ')}${c.value != null ? ` ${c.value}` : ''}`).join(' · ')}</p>
              {pr && (
                <p>
                  {pr.reason}
                  {h && h.n > 0 && <span className="measured is-muted"> {pr.matches} past matches: {pct(h.avg_excess, 1, true)} vs Nifty after 63 sessions, an average day {pct(h.base_avg_excess, 1, true)}.</span>}
                  <span className="is-muted text-xs"> Tested {fmtDate(pr.tested_at.slice(0, 10))}.</span>
                </p>
              )}
              <p>Matching today: {m.length === 0 ? <span className="is-muted">none</span> : m.map((x, i) => (
                <span key={x.symbol}>{i > 0 && ', '}<button type="button" className={`hover:underline${x.watched ? ' font-medium' : ''}`} title={x.watched ? 'On your watchlist' : undefined} onClick={() => onOpenStock(x.symbol)}>{x.symbol}</button></span>))}</p>
            </div>
          )
        })}
      </div>
    </Panel>
  )
}

function Insights() {
  const [d, setD] = useState<JournalInsights | null>(null)
  const [hz, setHz] = useState('3m')
  useEffect(() => { api.journalInsights().then(setD).catch(() => setD(null)) }, [])
  if (!d) return null
  const few = (n: boolean) => n && <span className="is-muted text-xs"> (too few)</span>
  const bands = d.score_bands.bands.filter((b) => b.horizon === hz)
  const groups = d.agreement.groups.filter((g) => g.horizon === hz)
  const dis = d.agreement.disagreements.find((x) => x.horizon === hz)
  return (
    <Panel title="What the graded journal says" note="Live results only. Under 10 graded forecasts in a row is too few to trust; the rulebook backtest gives years of history.">
      <div className="flex gap-1 pb-3">
        {['3m', '6m', '1y'].map((h) => <Button key={h} label={h} size="sm" variant={h === hz ? 'primary' : 'secondary'} onClick={() => setHz(h)} />)}
      </div>
      <div className="grid gap-6 text-sm lg:grid-cols-3">
        <div>
          <h3 className="font-medium pb-1">Is Claude calibrated?</h3>
          <p className="pb-2">{d.calibration.verdict}</p>
          {d.calibration.buckets.map((b) => (
            <p key={b.bucket} className="measured">Says {b.bucket}: right {b.actual_pct.toFixed(0)}% of {b.graded}{few(b.too_few)}</p>
          ))}
          <p className="is-muted text-xs pt-1">All horizons together. Well calibrated means right about 80% of the time when it says 80%.</p>
        </div>
        <div>
          <h3 className="font-medium pb-1">Did higher rule scores do better?</h3>
          {bands.length === 0 ? <p className="is-muted">No graded results at {hz} yet.</p> : bands.map((b) => (
            <p key={b.band} className="measured">Score {b.band}: {signed(b.avg_excess_pct)} vs Nifty, beat {rate(b.beat_pct)} of {b.graded}{few(b.too_few)}</p>
          ))}
        </div>
        <div>
          <h3 className="font-medium pb-1">Claude vs your rules</h3>
          {groups.length === 0 ? <p className="is-muted">No graded Claude signals at {hz} yet.</p> : groups.map((g) => (
            <p key={`${g.claude}-${g.rules}`} className="measured">
              Claude {g.claude} / rules {g.rules}{g.agree ? '' : ' (differ)'}: {signed(g.avg_excess_pct)} vs Nifty, {g.graded}{few(g.too_few)}
            </p>
          ))}
          {dis && <p className="pt-1">When they differed ({dis.graded}): Claude right {rate(dis.claude_right_pct)}, rules right {rate(dis.rules_right_pct)}{few(dis.too_few)}</p>}
        </div>
      </div>
    </Panel>
  )
}

export function NewsList({ news, compact = false }: { news: NewsData; compact?: boolean }) {
  if (news.items.length === 0) return <p className="text-sm is-muted">No headlines stored for this period.</p>
  return (
    <ul className="space-y-1.5 text-sm">
      {news.items.slice(0, compact ? 8 : 40).map((n) => (
        <li key={n.id} className="flex gap-2">
          <Token label={n.sentiment_label} size="sm" color={n.sentiment_label === 'positive' ? 'green' : n.sentiment_label === 'negative' ? 'red' : 'gray'} />
          <span className="min-w-0">
            <a href={n.url} target="_blank" rel="noreferrer" className="hover:underline">{n.title}</a>
            <span className="is-muted text-xs measured"> · {!compact && `${n.symbol} · `}{n.source} · {n.published.slice(0, 16).replace('T', ' ')} UTC{n.thread_size > 1 && ` · ${n.thread_size} in story`}</span>
          </span>
        </li>
      ))}
    </ul>
  )
}

function NewsPanel() {
  const [news, setNews] = useState<NewsData | null>(null)
  const [msg, setMsg] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const load = () => api.news('', 7).then(setNews).catch((e) => setMsg(String(e)))
  useEffect(() => { load() }, [])
  const fetchNow = async () => {
    setBusy(true)
    try { const r = await api.fetchNews(); setMsg(`${r.new} new headlines for ${r.symbols} watched stocks.${r.errors.length ? ` Problems: ${r.errors.join('; ')}` : ''}`); load() }
    catch (e) { setMsg(String(e)) } finally { setBusy(false) }
  }
  return (
    <Panel title="News on watched stocks (7 days)" note="GDELT and Business Standard headlines; only headline and link are stored. Sentiment from a finance word list.">
      {msg && <p className="pb-2 text-sm">{msg}</p>}
      <div className="pb-3"><Button label={busy ? 'Fetching…' : 'Fetch news now'} size="sm" variant="secondary" isDisabled={busy} onClick={fetchNow} /></div>
      {news && news.sectors.length > 0 && (
        <p className="pb-3 text-sm">
          <span className="is-muted">Sector mood: </span>
          {news.sectors.map((s, i) => <span key={s.sector}>{i > 0 && ' · '}{s.sector} <span className={`measured ${signClass(s.avg_sentiment)}`}>{s.avg_sentiment >= 0 ? '+' : ''}{s.avg_sentiment.toFixed(2)}</span> ({s.headlines})</span>)}
        </p>
      )}
      {news ? <NewsList news={news} /> : <Skeleton height={120} />}
    </Panel>
  )
}
