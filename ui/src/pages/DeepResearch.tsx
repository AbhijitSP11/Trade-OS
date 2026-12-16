import { PrintButton, PrintCover } from '../components/Print'
import { fmtDate } from '../format'
import { PageHeader } from '../components/ui'
import { useCallback, useEffect, useRef, useState } from 'react'
import { Token } from '@astryxdesign/core/Token'
import { Skeleton } from '@astryxdesign/core/Skeleton'
import { Banner } from '@astryxdesign/core/Banner'
import { Button } from '@astryxdesign/core/Button'
import { TextInput } from '@astryxdesign/core/TextInput'
import { Selector } from '@astryxdesign/core/Selector'
import { deepApi, type Cite, type DeepDoc, type DeepHome, type DeepKind, type DeepReport, type DeepSection, type DeepStock, type DTable, type Quote } from '../deepApi'
import { Panel } from '../components/Panel'
import { PageTabs } from '../components/PageTabs'
import { useUrlState } from '../useUrlState'

type Tone = 'blue' | 'gray' | 'yellow' | 'red' | 'green'
type View = 'report' | 'docs' | 'history'
const VERDICT: Record<DeepReport['verdict'], { label: string; tone: Tone }> = {
  buy: { label: 'Buy', tone: 'green' }, hold: { label: 'Hold', tone: 'yellow' }, avoid: { label: 'Avoid', tone: 'red' },
}
const PROMISE: Record<DeepReport['promises'][number]['status'], { label: string; tone: Tone }> = {
  kept: { label: 'Kept', tone: 'green' }, partly: { label: 'Partly kept', tone: 'yellow' }, missed: { label: 'Missed', tone: 'red' },
  too_early: { label: 'Too early', tone: 'gray' }, unclear: { label: 'Unclear', tone: 'gray' },
}
const SEVERITY: Record<string, Tone> = { high: 'red', medium: 'yellow', low: 'gray' }
const MATCH: Record<string, { label: string; tone: Tone }> = {
  yes: { label: 'Numbers agree', tone: 'green' }, partly: { label: 'Partly', tone: 'yellow' }, no: { label: 'Numbers disagree', tone: 'red' },
}
const NEED: Record<string, { label: string; tone: Tone }> = {
  must: { label: 'Must have', tone: 'blue' }, should: { label: 'Should have', tone: 'gray' }, nice: { label: 'Nice to have', tone: 'gray' },
}
const KIND_SHORT: Record<DeepKind, string> = {
  annual_report: 'Annual report', transcript: 'Call transcript', presentation: 'Presentation', rating: 'Credit rating', other: 'Other',
}
const words = (s: string) => s.replace(/_/g, ' ')
const day = (s?: string | null) => (s ? new Date(s).toLocaleDateString('en-IN', { day: 'numeric', month: 'short', year: 'numeric' }) : '–')
function msg(e: unknown) { return String(e).replace(/^Error: /, '') }

/** Company documents you download (annual report, call transcripts, presentation, rating), read by Gemini into a verdict. */
export function DeepResearch({ initialSymbol, onOpenStock }: { initialSymbol?: string; onOpenStock: (s: string) => void }) {
  const [symbol, setSymbol] = useUrlState('deep', initialSymbol ?? '')
  const [home, setHome] = useState<DeepHome | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [typed, setTyped] = useState('')
  const loadHome = useCallback(() => { deepApi.home().then((h) => { setHome(h); setError(null) }).catch((e) => setError(msg(e))) }, [])
  useEffect(() => { loadHome() }, [loadHome])
  useEffect(() => { if (initialSymbol) setSymbol(initialSymbol) }, [initialSymbol, setSymbol])

  if (error) return <Banner status="error" title="Could not load deep research" description={error} collapsible={false} />
  if (!home) return <Skeleton height={300} />
  const open = () => { const s = typed.trim().toUpperCase(); if (s) { setSymbol(s); setTyped('') } }

  return (
    <div className="space-y-5">
      <PageHeader eyebrow="Research" title="Deep research"
                  description="An analyst-style note on one company from its own filings: annual report, earnings calls, investor deck and credit rating. Every point cites a page, quotes are checked against the PDF, and earlier promises are carried forward."
                  meta={[`${home.stocks.length} ${home.stocks.length === 1 ? 'company' : 'companies'} researched`, 'Documents → Gemini → verdict']} />
      <Panel className="no-print" title="Open a company" note="Trade OS keeps only the pages that matter: MD&A, chairman's letter, related parties, contingent liabilities, auditor's report, segments.">
        <div className="space-y-3">
          <div className="flex flex-wrap items-end gap-2">
            <TextInput label="Stock symbol" size="sm" width={200} value={typed} onChange={setTyped} placeholder="e.g. TATAMOTORS" onEnter={open} />
            <Button label="Open" size="sm" variant="primary" isDisabled={!typed.trim()} onClick={open} />
          </div>
          {home.stocks.length > 0 && (
            <div className="flex flex-wrap gap-2">
              {home.stocks.map((s) => (
                <button key={s.symbol} type="button" className={`filter-chip ${s.symbol === symbol ? 'is-active' : ''}`} onClick={() => setSymbol(s.symbol)}
                        title={s.one_line || `${s.docs} document(s)`}>
                  {s.symbol}{s.verdict && <span className="ml-1 text-xs is-muted">· {VERDICT[s.verdict].label}</span>}
                </button>
              ))}
            </div>
          )}
          {!home.gemini_key && (
            <p className="callout is-warn">GEMINI_API_KEY is not set in .env, so reports cannot be written yet. Use the same free key as the YouTube page,
              then restart Trade OS. You can still add documents.</p>
          )}
        </div>
      </Panel>
      {symbol ? <StockResearch key={symbol} symbol={symbol} home={home} onChange={loadHome} onOpenStock={onOpenStock} />
        : <WhereToGet home={home} />}
    </div>
  )
}

function WhereToGet({ home }: { home: DeepHome }) {
  return (
    <Panel title="What to download" note="About 5 minutes per company. Downloading by hand is fine; only automated scraping is banned." bodyClassName="p-0">
      <div className="table-scroll">
        <table className="data-table min-w-[640px]">
          <thead><tr><th>Document</th><th>Need</th><th>What Gemini gets from it</th><th>Where to find it</th></tr></thead>
          <tbody>{home.guide.map((g) => (
            <tr key={g.label}>
              <td className="font-medium">{g.label}</td>
              <td className="whitespace-nowrap"><Token size="sm" label={NEED[g.need].label} color={NEED[g.need].tone} /></td>
              <td className="text-sm">{g.why}</td>
              <td className="text-sm is-muted">{g.where}</td>
            </tr>))}</tbody>
        </table>
      </div>
    </Panel>
  )
}

function StockResearch({ symbol, home, onChange, onOpenStock }: { symbol: string; home: DeepHome; onChange: () => void; onOpenStock: (s: string) => void }) {
  const [data, setData] = useState<DeepStock | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [view, setView] = useState<View>('report')
  const [shown, setShown] = useState<DeepReport | null>(null)
  const [runErr, setRunErr] = useState<string | null>(null)
  const timer = useRef<number | null>(null)
  const lastJob = useRef<string | null>(null)
  const load = useCallback(async function poll() {
    try {
      const d = await deepApi.stock(symbol)
      setData(d); setError(null)
      const j = d.job
      if (timer.current) window.clearTimeout(timer.current)
      if (j?.running) { timer.current = window.setTimeout(poll, 2000); return }
      // A run just finished: show its report (or its error) once.
      if (j && j.finished && lastJob.current !== j.finished) {
        lastJob.current = j.finished
        if (j.error) setRunErr(j.error)
      }
      setShown(d.latest)
      if (!d.latest && d.docs.length === 0) setView('docs')
    } catch (e) { setError(msg(e)) }
  }, [symbol])
  useEffect(() => { load(); return () => { if (timer.current) window.clearTimeout(timer.current) } }, [load])

  if (error) return <Banner status="error" title={`Could not load ${symbol}`} description={error} collapsible={false} />
  if (!data) return <Skeleton height={300} />

  const job = data.job
  const busy = !!job?.running
  const run = async () => {
    setRunErr(null)
    try { await deepApi.run(symbol); setView('report'); await load(); onChange() } catch (e) { setRunErr(msg(e)) }
  }
  const canRun = home.gemini_key && data.plan.docs.length > 0 && !busy
  const runButton = (
    <div className="flex flex-wrap items-center gap-2">
      {data.docs.length > 0 && (
        <a className="link text-sm font-medium" href={deepApi.packUrl(symbol)} download
           title="One Markdown file with the brief, tables and pages: attach it in Claude on your own plan for the deepest write-up">Export research pack</a>
      )}
      <Button label={busy ? `Writing… ${job!.step}/${job!.total}` : data.latest ? 'Write a new report' : 'Write the report'}
              variant="primary" size="sm" isDisabled={!canRun} onClick={run}
              tooltip={!home.gemini_key ? 'Needs GEMINI_API_KEY in .env' : data.plan.docs.length === 0 ? 'Add at least one PDF first'
                : `${home.prefer_pro ? 'Best Pro model your key allows, else ' : ''}${home.fallback_model}; one call per section, a few minutes`} />
    </div>
  )

  return (
    <div className="space-y-5">
      <PageTabs label={`${symbol} deep research`} value={view} onChange={(v) => { setView(v); window.scrollTo({ top: 0 }) }}
                tabs={[{ id: 'report', label: 'Report' }, { id: 'docs', label: 'Documents', count: data.docs.length },
                       { id: 'history', label: 'Past reports', count: data.reports.length }]}
                end={runButton} />
      {runErr && <p className="callout is-bad">{runErr}</p>}
      {busy && view === 'report' && (
        <Panel title="Writing the report">
          <div className="space-y-2">
            <div className="bar-track" role="progressbar" aria-valuemin={0} aria-valuemax={job!.total} aria-valuenow={job!.step}>
              <div className="bar-fill" style={{ width: `${Math.round(100 * job!.step / Math.max(1, job!.total))}%`, background: "var(--color-accent)" }} />
            </div>
            <p className="text-sm">Step {job!.step} of {job!.total}: {job!.text}</p>
            <p className="text-xs is-muted">One Gemini call per section, then the verdict. Usually 2-6 minutes; you can leave this page.</p>
          </div>
        </Panel>
      )}
      {view === 'report' && (shown ? (shown.version === 2 ? <ReportV2 r={shown} symbol={symbol} onOpenStock={onOpenStock} />
        : <ReportView r={shown} symbol={symbol} onOpenStock={onOpenStock} />)
        : <Panel title={symbol}><p className="text-sm is-muted">{data.docs.length === 0
            ? 'No documents yet. Add the PDFs under Documents, then write the report.'
            : `${data.docs.length} document(s) ready. Press "Write the report" to have Gemini read them.`}</p></Panel>)}
      {view === 'docs' && <Documents symbol={symbol} data={data} home={home} reload={async () => { await load(); onChange() }} />}
      {view === 'history' && (
        <Panel title="Past reports" note="Each run is kept, so you can see how the view changed as new documents came in" bodyClassName="p-0">
          {data.reports.length === 0 ? <p className="panel-body text-sm is-muted">None yet.</p> : (
            <div className="table-scroll">
              <table className="data-table min-w-[560px]">
                <thead><tr><th>Written</th><th>Verdict</th><th>Summary</th><th className="text-right">Documents</th></tr></thead>
                <tbody>{data.reports.map((r) => (
                  <tr key={r.id} className="cursor-pointer" onClick={async () => { setShown(await deepApi.report(symbol, r.id)); setView('report') }}>
                    <td className="whitespace-nowrap">{day(r.created)}</td>
                    <td className="whitespace-nowrap"><Token size="sm" label={VERDICT[r.verdict].label} color={VERDICT[r.verdict].tone} />
                      <span className="ml-1 text-xs is-muted">{r.confidence}</span></td>
                    <td className="text-sm">{r.one_line}</td>
                    <td className="text-right measured">{r.docs}</td>
                  </tr>))}</tbody>
              </table>
            </div>
          )}
        </Panel>
      )}
    </div>
  )
}

// ---- documents -------------------------------------------------------------------------------

function Documents({ symbol, data, home, reload }: { symbol: string; data: DeepStock; home: DeepHome; reload: () => Promise<void> }) {
  const input = useRef<HTMLInputElement | null>(null)
  const [busy, setBusy] = useState<string | null>(null)
  const [errs, setErrs] = useState<string[]>([])
  const upload = async (files: FileList | null) => {
    if (!files?.length) return
    const bad: string[] = []
    for (const f of Array.from(files)) {
      setBusy(`Reading ${f.name}… (a 300-page report takes up to a minute)`)
      try { await deepApi.add(symbol, f) } catch (e) { bad.push(`${f.name}: ${msg(e)}`) }
    }
    setErrs(bad); setBusy(null)
    if (input.current) input.current.value = ''
    await reload()
  }
  const have = (k: DeepKind) => data.docs.filter((d) => d.kind === k).length
  const planned = new Map(data.plan.docs.map((d) => [d.id, d]))

  return (
    <div className="space-y-5">
      <Panel title={`Add ${symbol} documents`} note="PDF only. Kind and period are guessed; fix them in the list if wrong.">
        <div className="space-y-3">
          <div className="flex flex-wrap items-center gap-2">
            <input ref={input} type="file" accept="application/pdf,.pdf" multiple className="sr-only" id="deep-upload"
                   onChange={(e) => upload(e.target.files)} />
            <Button label={busy ? 'Reading…' : 'Choose PDFs'} variant="primary" size="sm" isDisabled={!!busy} onClick={() => input.current?.click()} />
            {busy && <span className="text-sm is-muted">{busy}</span>}
          </div>
          {errs.map((e) => <p key={e} className="callout is-bad">{e}</p>)}
          <ul className="text-sm space-y-1">
            {home.guide.map((g) => {
              const n = have(g.kind)
              const ok = g.label.includes('year before') ? have('annual_report') >= 2 : g.kind === 'transcript' ? n >= 2 : n >= 1
              return (
                <li key={g.label} className="flex flex-wrap items-baseline gap-2">
                  <span className={ok ? 'is-ok' : g.need === 'must' ? 'is-warn' : 'is-muted'}>{ok ? '✓' : '○'}</span>
                  <span className="font-medium">{g.label}</span>
                  <span className="is-muted">· {g.where}</span>
                </li>)
            })}
          </ul>
        </div>
      </Panel>

      <Panel title="Documents" note={data.plan.docs.length ? `Gemini will read ${data.plan.docs.reduce((a, d) => a + d.pages.length, 0)} pages, about ${Math.round(data.plan.chars / 4000)}k tokens` : undefined}
             bodyClassName="p-0">
        {data.docs.length === 0 ? <p className="panel-body text-sm is-muted">None yet.</p> : (
          <ul className="divide-y divide-[var(--color-rule)]">
            {data.docs.map((d) => <DocRow key={d.id} d={d} symbol={symbol} home={home} plan={planned.get(d.id)} reload={reload} />)}
          </ul>
        )}
        {data.plan.skipped.map((s) => <p key={s.id} className="callout is-warn m-4">{s.name}: {s.why}</p>)}
      </Panel>
    </div>
  )
}

function DocRow({ d, symbol, home, plan, reload }: { d: DeepDoc; symbol: string; home: DeepHome; plan?: DeepStock['plan']['docs'][number]; reload: () => Promise<void> }) {
  const [period, setPeriod] = useState(d.period)
  const [err, setErr] = useState<string | null>(null)
  const save = async (patch: { kind?: string; period?: string }) => {
    setErr(null)
    try { await deepApi.update(symbol, d.id, patch); await reload() } catch (e) { setErr(msg(e)) }
  }
  const drop = async () => { try { await deepApi.remove(symbol, d.id); await reload() } catch (e) { setErr(msg(e)) } }
  return (
    <li className="p-4 space-y-2">
      <div className="flex flex-wrap items-end gap-3">
        <div className="min-w-0 grow">
          <a className="link font-medium break-all" href={deepApi.fileUrl(symbol, d.id)} target="_blank" rel="noreferrer">{d.name}</a>
          <p className="text-xs is-muted">{d.pages} pages · {(d.bytes / 1e6).toFixed(1)} MB · added {day(d.added)}{plan && ` · sent as ${plan.label}`}</p>
        </div>
        <Selector label="Kind" size="sm" width={180} value={d.kind} onChange={(v) => v && v !== d.kind && save({ kind: v })}
                  options={home.kinds.map((k) => ({ value: k.id, label: KIND_SHORT[k.id] }))} />
        <TextInput label="Period" size="sm" width={110} value={period} onChange={setPeriod} placeholder="FY26 / Q2 FY27"
                   onEnter={() => period !== d.period && save({ period })} />
        {period !== d.period && <Button label="Save period" size="sm" variant="secondary" onClick={() => save({ period })} />}
        <Button label="Remove" size="sm" variant="secondary" onClick={drop} />
      </div>
      {err && <p className="callout is-bad">{err}</p>}
      {d.scanned ? (
        <p className="callout is-warn">This PDF is scanned images, not text, so pages cannot be picked. {d.bytes <= 14e6
          ? 'It is small enough to send to Gemini whole.' : 'It is too big to send whole: download a text version or save just the pages you need.'}</p>
      ) : (
        <p className="text-sm"><span className="is-muted">Pages kept: </span>{d.kept_pages.length} of {d.pages}
          {plan?.trimmed && <span className="is-warn"> (trimmed to {plan.pages.length} to fit the size limit)</span>}
          {d.sections.length > 0 && <> · {d.sections.map((s) => `${s.label} p.${s.pages[0]}${s.pages.length > 1 ? `–${s.pages[s.pages.length - 1]}` : ''}`).join(' · ')}</>}</p>
      )}
      {d.audit_flags.length > 0 && (
        <p className="text-sm is-warn">Auditor words found: {d.audit_flags.map((f) => `"${f.text}" p.${f.page}`).join(', ')}</p>
      )}
      {d.pick_note && <p className="text-xs is-muted">{d.pick_note}</p>}
    </li>
  )
}

// ---- the report ----------------------------------------------------------------------------

function Cites({ c, symbol, r }: { c: Cite[]; symbol: string; r: DeepReport }) {
  if (!c.length) return null
  return (
    <span className="ml-1 text-xs whitespace-nowrap">
      {c.map((x, i) => {
        const d = r.docs.find((dd) => dd.label === x.label)
        const text = `${x.label}${x.page ? ` p.${x.page}` : ''}`
        const title = x.label === 'NUM' ? 'Trade OS numbers' : x.label === 'EARLIER' ? 'Guidance noted in an earlier report'
          : d ? `${KIND_SHORT[d.kind]} ${d.period}: ${d.name}` : 'Not one of the documents sent'
        return (
          <span key={i} className="mr-1">
            {x.doc_id ? <a className={`link ${x.ok ? '' : 'is-warn'}`} href={deepApi.fileUrl(symbol, x.doc_id, x.page)} target="_blank" rel="noreferrer"
                           title={x.ok ? title : `${title}. This page was not sent to Gemini: check it`}>{text}{!x.ok && ' ?'}</a>
              : <span className={x.ok ? 'is-muted' : 'is-warn'} title={title}>{text}</span>}
          </span>)
      })}
    </span>
  )
}

function ReportView({ r, symbol, onOpenStock }: { r: DeepReport; symbol: string; onOpenStock: (s: string) => void }) {
  const C = ({ c }: { c: Cite[] }) => <Cites c={c} symbol={symbol} r={r} />
  const ps = r.promise_score
  // "D1" -> "Annual report FY26", so a row says where a promise was made without a lookup.
  const docName = (label: string) => {
    const d = r.docs.find((x) => x.label === label.trim())
    return d ? `${KIND_SHORT[d.kind]}${d.period ? ` ${d.period}` : ''}` : label === 'EARLIER' ? 'Earlier report' : label
  }
  const outlook = Object.entries(r.outlook).filter(([, v]) => v)
  return (
    <div className="space-y-5">
      <PrintCover kind="Company research report"
                  title={r.context.company && r.context.company !== symbol ? `${r.context.company} (${symbol})` : symbol}
                  subtitle={r.one_line}
                  facts={[['Verdict', `${VERDICT[r.verdict].label}, ${r.confidence} confidence`],
                          ['Last close', r.context.close != null ? `₹${r.context.close.toLocaleString('en-IN')} on ${fmtDate(r.context.date)}` : '–'],
                          ['Your rule score', r.context.rule_score != null ? `${Math.round(r.context.rule_score)} / 100` : '–'],
                          ['Report written', day(r.created)],
                          ['Documents read', String(r.docs.length)],
                          ['Promises kept', r.promise_score.kept_pct == null ? '–' : `${r.promise_score.kept_pct}% of ${r.promise_score.judged}`],
                          ['Red flags', String(r.red_flags.length)]]}
                  note="Gemini's reading of the company's own filings, with page references (D1 p.12 = document 1, page 12; the list is at the end). Tables are computed by Trade OS. Not investment advice." />
      <section className="panel">
        <header className="panel-head flex-wrap">
          <div className="min-w-0">
            <h2 className="panel-title">{r.context.company && r.context.company !== symbol ? `${r.context.company} (${symbol})` : symbol}
              <button type="button" className="link text-sm font-normal ml-2" onClick={() => onOpenStock(symbol)}>Open stock page</button></h2>
            <p className="text-sm is-muted">Written {day(r.created)} by {r.model} from {r.docs.length} document(s)
              {r.context.close != null && ` · close ₹${r.context.close.toLocaleString('en-IN')} on ${r.context.date}`}
              {r.context.rule_score != null && ` · your rule score ${Math.round(r.context.rule_score)}`}</p>
          </div>
          <div className="flex items-center gap-2">
            <Token label={VERDICT[r.verdict].label} color={VERDICT[r.verdict].tone} />
            <span className="text-sm is-muted">{r.confidence} confidence</span>
            <PrintButton file={`${symbol} research report`} />
          </div>
        </header>
        <div className="panel-body space-y-3">
          <p className="text-base font-medium">{r.one_line}</p>
          <p className="text-sm">{r.summary}</p>
          <div className="flex flex-wrap gap-x-6 gap-y-1 text-sm">
            <span><span className="is-muted">Promises kept: </span>{ps.kept_pct == null ? 'nothing to judge yet' : `${ps.kept_pct}% of ${ps.judged}`}</span>
            <span><span className="is-muted">Red flags: </span>{r.red_flags.length || 'none found'}</span>
            <span><span className="is-muted">Tone: </span>{r.tone.label}</span>
          </div>
          {r.unchecked_cites > 0 && <p className="callout is-warn">{r.unchecked_cites} reference(s), marked "?", point at pages Gemini was not given. Check those by hand.</p>}
          {!r.had_numbers && <p className="callout">No Upstox statements were stored for this stock, so promises were checked against the documents only.</p>}
          <p className="text-xs is-muted">Gemini's reading of the documents, not advice. Click a page reference to open the PDF at that page.</p>
        </div>
      </section>

      <div className="grid gap-5 lg:grid-cols-2">
        <Panel title="For">{r.for.length ? <ul className="list-disc pl-5 text-sm space-y-1">{r.for.map((x, i) => <li key={i}>{x.point}<C c={x.cites} /></li>)}</ul> : <p className="text-sm is-muted">None given.</p>}</Panel>
        <Panel title="Against">{r.against.length ? <ul className="list-disc pl-5 text-sm space-y-1">{r.against.map((x, i) => <li key={i}>{x.point}<C c={x.cites} /></li>)}</ul> : <p className="text-sm is-muted">None given.</p>}</Panel>
      </div>

      <Panel title="Did management keep its promises?" note={r.earlier_used ? `Includes ${r.earlier_used} target(s) noted in the last report` : 'Add older reports or transcripts to check more promises'} bodyClassName="p-0">
        {r.promises.length === 0 ? <p className="panel-body text-sm is-muted">No earlier promises in the material to check against.</p> : (
          <div className="table-scroll">
            <table className="data-table min-w-[720px]">
              <thead><tr><th>Promise</th><th>Made in</th><th>Due</th><th>Result</th><th>Evidence</th></tr></thead>
              <tbody>{r.promises.map((p, i) => (
                <tr key={i}>
                  <td className="text-sm">{p.promise}</td><td className="whitespace-nowrap text-sm">{docName(p.made_in)}</td><td className="whitespace-nowrap text-sm">{p.due}</td>
                  <td className="whitespace-nowrap"><Token size="sm" label={PROMISE[p.status].label} color={PROMISE[p.status].tone} /></td>
                  <td className="text-sm">{p.evidence}<C c={p.cites} /></td>
                </tr>))}</tbody>
            </table>
          </div>
        )}
      </Panel>

      <Panel title="Red flags" note="Related parties, auditor, contingent liabilities, debt, governance">
        {r.red_flags.length === 0 ? <p className="text-sm is-muted">None found in the pages read.</p> : (
          <ul className="space-y-2">{r.red_flags.map((f, i) => (
            <li key={i} className="flex flex-wrap items-baseline gap-2 text-sm">
              <Token size="sm" label={f.severity} color={SEVERITY[f.severity]} /><span className="font-medium">{words(f.area)}</span>
              <span>{f.detail}<C c={f.cites} /></span>
            </li>))}</ul>
        )}
      </Panel>

      <Panel title="Guidance given" bodyClassName="p-0">
        {r.guidance.length === 0 ? <p className="panel-body text-sm is-muted">No forward-looking targets found.</p> : (
          <div className="table-scroll">
            <table className="data-table min-w-[560px]">
              <thead><tr><th>What</th><th>Target</th><th>For</th><th>Said in</th></tr></thead>
              <tbody>{r.guidance.map((g, i) => (
                <tr key={i}><td className="text-sm">{g.metric}</td><td className="text-sm font-medium">{g.target}</td>
                  <td className="whitespace-nowrap text-sm">{g.period}</td><td className="text-sm whitespace-nowrap"><C c={g.cites} /></td></tr>))}</tbody>
            </table>
          </div>
        )}
      </Panel>

      {r.numbers_vs_words.length > 0 && (
        <Panel title="What management says versus the numbers">
          <ul className="space-y-2">{r.numbers_vs_words.map((n, i) => (
            <li key={i} className="text-sm"><Token size="sm" label={MATCH[n.match].label} color={MATCH[n.match].tone} />
              <span className="ml-2">{n.claim}</span><span className="is-muted"> · numbers: </span>{n.numbers_say}<C c={n.cites} /></li>))}</ul>
        </Panel>
      )}

      <div className="grid gap-5 lg:grid-cols-2">
        <Panel title="Outlook">
          {outlook.length === 0 ? <p className="text-sm is-muted">Not covered.</p> : (
            <dl className="text-sm space-y-2">{outlook.map(([k, v]) => <div key={k}><dt className="is-muted capitalize">{words(k)}</dt><dd>{v}</dd></div>)}</dl>
          )}
        </Panel>
        <Panel title="Segments and tone">
          <div className="space-y-3 text-sm">
            {r.segments.length > 0 && <ul className="list-disc pl-5 space-y-1">{r.segments.map((s, i) => <li key={i}><b>{s.name}</b>: {s.note}<C c={s.cites} /></li>)}</ul>}
            <p><span className="is-muted">Management tone: </span><b>{r.tone.label}</b>{r.tone.evidence && ` · ${r.tone.evidence}`}<C c={r.tone.cites} /></p>
          </div>
        </Panel>
      </div>

      <div className="grid gap-5 lg:grid-cols-2">
        <Panel title="Catalysts">{r.catalysts.length ? <ul className="list-disc pl-5 text-sm space-y-1">{r.catalysts.map((c, i) => <li key={i}>{c.event}{c.when && <span className="is-muted"> · {c.when}</span>}<C c={c.cites} /></li>)}</ul> : <p className="text-sm is-muted">None given.</p>}</Panel>
        <Panel title="Risks">{r.risks.length ? <ul className="list-disc pl-5 text-sm space-y-1">{r.risks.map((x, i) => <li key={i}>{x.risk}<C c={x.cites} /></li>)}</ul> : <p className="text-sm is-muted">None given.</p>}</Panel>
      </div>

      {(r.watch_next.length > 0 || r.missing.length > 0) && (
        <div className="grid gap-5 lg:grid-cols-2">
          {r.watch_next.length > 0 && <Panel title="Check at the next results"><ul className="list-disc pl-5 text-sm space-y-1">{r.watch_next.map((w, i) => <li key={i}>{w}</li>)}</ul></Panel>}
          {r.missing.length > 0 && <Panel title="Would have helped"><ul className="list-disc pl-5 text-sm space-y-1">{r.missing.map((w, i) => <li key={i}>{w}</li>)}</ul></Panel>}
        </div>
      )}

      <Panel title="Documents read" bodyClassName="p-0">
        <div className="table-scroll">
          <table className="data-table min-w-[560px]">
            <thead><tr><th>Ref</th><th>Document</th><th>Period</th><th className="text-right">Pages read</th></tr></thead>
            <tbody>{r.docs.map((d) => (
              <tr key={d.label}><td className="font-medium">{d.label}</td>
                <td className="text-sm"><a className="link" href={deepApi.fileUrl(symbol, d.id)} target="_blank" rel="noreferrer">{KIND_SHORT[d.kind]}</a>
                  <span className="is-muted"> · {d.name}</span></td>
                <td className="whitespace-nowrap text-sm">{d.period || '–'}</td>
                <td className="text-right measured">{d.inline ? `all ${d.of_pages} (scanned)` : `${d.pages.length} of ${d.of_pages}`}{d.trimmed && ' (trimmed)'}</td></tr>))}</tbody>
          </table>
        </div>
      </Panel>
    </div>
  )
}

// ---- the analyst report (version 2) --------------------------------------------------------

const SECTION_TABLES: Record<string, string[]> = { financials: ['annual', 'quarterly', 'valuation', 'peers'], governance: ['shareholding'] }
const QUOTE: Record<Quote['status'], { label: string; tone: Tone; title: string }> = {
  page: { label: 'Found on page', tone: 'green', title: 'The quote is in the PDF text of the cited page' },
  nearby: { label: 'Found, other page', tone: 'yellow', title: 'The quote is in the document, but on a different page than cited' },
  not_found: { label: 'Not found', tone: 'red', title: 'These words are not in the PDF text: treat the quote as unreliable' },
  unchecked: { label: 'Not checked', tone: 'gray', title: 'Scanned PDF or no document cited, so it could not be checked' },
}
const SCENARIO: Record<'bull' | 'base' | 'bear', { label: string; tone: Tone }> = {
  bull: { label: 'Bull case', tone: 'green' }, base: { label: 'Base case', tone: 'blue' }, bear: { label: 'Bear case', tone: 'red' },
}
const cell = (v: string | number | null) => v == null ? '–' : typeof v === 'number' ? v.toLocaleString('en-IN', { maximumFractionDigits: 2 }) : v

function TableView({ t }: { t: DTable }) {
  const neg = (v: unknown) => typeof v === 'number' && v < 0
  return (
    <div className="space-y-2">
      <h4 className="text-sm font-semibold">{t.title}</h4>
      <div className="table-scroll">
        <table className="data-table min-w-[520px]">
          <thead><tr>{t.columns.map((c, i) => <th key={i} className={i ? 'text-right' : ''}>{c}</th>)}</tr></thead>
          <tbody>{t.rows.map((r, i) => (
            <tr key={i}>{r.map((v, j) => <td key={j} className={j ? `text-right measured ${neg(v) ? 'is-bad' : ''}` : 'text-sm'}>{cell(v)}</td>)}</tr>
          ))}</tbody>
        </table>
      </div>
      {t.peers && t.peers.rows.length > 0 && (
        <div className="table-scroll">
          <table className="data-table min-w-[520px]">
            <thead><tr>{t.peers.columns.map((c, i) => <th key={i} className={i ? 'text-right' : ''}>{c}</th>)}</tr></thead>
            <tbody>{t.peers.rows.map((r, i) => <tr key={i}>{r.map((v, j) => <td key={j} className={j ? 'text-right measured' : 'font-medium'}>{cell(v)}</td>)}</tr>)}</tbody>
          </table>
        </div>
      )}
      {t.note && <p className="text-xs is-muted">{t.note}</p>}
    </div>
  )
}

/** Gemini's prose: paragraphs, "### " headings, "- " bullets, **bold**, and [D2 p.41] citations as links. */
function Prose({ text, cite }: { text: string; cite: (s: string) => React.ReactNode }) {
  const inline = (line: string) => line.split(/(\*\*[^*]+\*\*|\[[^\[\]]{1,60}\])/g).map((part, i) => {
    if (part.startsWith('**') && part.endsWith('**')) return <b key={i}>{part.slice(2, -2)}</b>
    if (/^\[\s*(D\d|NUM|EARLIER|TABLE)/i.test(part)) return <span key={i}>{cite(part.slice(1, -1))}</span>
    return <span key={i}>{part}</span>
  })
  const blocks: React.ReactNode[] = []
  let list: string[] = []
  const flush = () => { if (list.length) { blocks.push(<ul key={blocks.length} className="list-disc pl-5 space-y-1">{list.map((l, i) => <li key={i}>{inline(l)}</li>)}</ul>); list = [] } }
  for (const raw of text.split('\n')) {
    const line = raw.trim()
    if (!line) { flush(); continue }
    if (/^[-*•]\s+/.test(line)) { list.push(line.replace(/^[-*•]\s+/, '')); continue }
    flush()
    if (line.startsWith('#')) blocks.push(<h4 key={blocks.length} className="text-sm font-semibold pt-1">{line.replace(/^#+\s*/, '')}</h4>)
    else blocks.push(<p key={blocks.length}>{inline(line)}</p>)
  }
  flush()
  return <div className="text-sm leading-relaxed space-y-3 prose-report">{blocks}</div>
}

function ReportV2({ r, symbol, onOpenStock }: { r: DeepReport; symbol: string; onOpenStock: (s: string) => void }) {
  const docsByLabel = Object.fromEntries(r.docs.map((d) => [d.label, d]))
  const C = ({ c }: { c: Cite[] }) => <Cites c={c} symbol={symbol} r={r} />
  // A citation written inside the prose: parse it the way the server does, so it links to the page.
  const inlineCite = (s: string) => {
    const cites: Cite[] = []
    for (const m of s.matchAll(/(D\d{1,2})\s*,?\s*(?:p(?:age|g)?\.?\s*(\d{1,4}))?|(NUM|EARLIER|TABLES?)/gi)) {
      if (m[3]) { cites.push({ label: m[3].toUpperCase().startsWith('TABLE') ? 'TABLES' : m[3].toUpperCase(), ok: true }); continue }
      const d = docsByLabel[m[1].toUpperCase()]
      const page = m[2] ? Number(m[2]) : null
      cites.push({ label: m[1].toUpperCase(), doc_id: d?.id ?? null, page, ok: !!d })
    }
    return <C c={cites} />
  }
  const docName = (label: string) => {
    const d = docsByLabel[label.trim()]
    return d ? `${KIND_SHORT[d.kind]}${d.period ? ` ${d.period}` : ''}` : label === 'EARLIER' ? 'Earlier report' : label
  }
  const ps = r.promise_score
  const q = r.quotes_checked
  const sections = r.sections ?? []
  const jump = (k: string) => document.getElementById(`sec-${k}`)?.scrollIntoView({ behavior: 'smooth', block: 'start' })

  return (
    <div className="space-y-5">
      <PrintCover kind="Company research report"
                  title={r.context.company && r.context.company !== symbol ? `${r.context.company} (${symbol})` : symbol}
                  subtitle={r.one_line}
                  facts={[['Verdict', `${VERDICT[r.verdict].label}, ${r.confidence} confidence`],
                          ['Last close', r.context.close != null ? `₹${r.context.close.toLocaleString('en-IN')} on ${fmtDate(r.context.date)}` : '–'],
                          ['Your rule score', r.context.rule_score != null ? `${Math.round(r.context.rule_score)} / 100` : '–'],
                          ['Report written', day(r.created)],
                          ['Documents read', String(r.docs.length)],
                          ['Promises kept', r.promise_score.kept_pct == null ? '–' : `${r.promise_score.kept_pct}% of ${r.promise_score.judged}`],
                          ['Red flags', String(r.red_flags.length)]]}
                  note="Gemini's reading of the company's own filings, with page references (D1 p.12 = document 1, page 12; the list is at the end). Tables are computed by Trade OS. Not investment advice." />
      <section className="panel">
        <header className="panel-head flex-wrap">
          <div className="min-w-0">
            <h2 className="panel-title">{r.context.company && r.context.company !== symbol ? `${r.context.company} (${symbol})` : symbol}
              <button type="button" className="link text-sm font-normal ml-2" onClick={() => onOpenStock(symbol)}>Open stock page</button></h2>
            <p className="text-sm is-muted">Research report · {day(r.created)} · {r.docs.length} document(s)
              {r.context.close != null && ` · close ₹${r.context.close.toLocaleString('en-IN')} on ${r.context.date}`}
              {r.context.rule_score != null && ` · your rule score ${Math.round(r.context.rule_score)}`}</p>
          </div>
          <div className="flex items-center gap-2">
            <Token label={VERDICT[r.verdict].label} color={VERDICT[r.verdict].tone} />
            <span className="text-sm is-muted">{r.confidence} confidence</span>
            <PrintButton file={`${symbol} research report`} />
          </div>
        </header>
        <div className="panel-body space-y-4">
          <p className="text-base font-medium">{r.one_line}</p>
          <Prose text={r.executive_summary ?? ''} cite={inlineCite} />
          <div className="flex flex-wrap gap-2">
            <span className="stat-chip">Promises kept <b>{ps.kept_pct == null ? '–' : `${ps.kept_pct}%`}</b>{ps.judged ? ` of ${ps.judged}` : ''}</span>
            <span className={`stat-chip ${r.red_flags.some((f) => f.severity === 'high') ? 'is-bad' : r.red_flags.length ? 'is-warn' : ''}`}>Red flags <b>{r.red_flags.length}</b></span>
            {q && <span className={`stat-chip ${q.not_found ? 'is-warn' : ''}`} title="Quotes searched for in the PDF text">Quotes found in PDFs <b>{q.verified}/{q.total}</b></span>}
            <span className="stat-chip">Tone <b>{r.tone.label}</b></span>
          </div>
          {r.unchecked_cites > 0 && <p className="callout is-warn">{r.unchecked_cites} reference(s), marked "?", point at pages Gemini was not given. Check those by hand.</p>}
          {!r.had_numbers && <p className="callout">No Upstox data was stored for this stock, so there are no computed tables and promises were checked against the documents only. Run tradeos upstox-fund {symbol} first for a fuller report.</p>}
          <p className="text-xs is-muted">Written by {(r.models_used ?? [r.model]).join(' then ')} in {r.calls ?? '?'} calls
            {r.tokens?.in ? ` · ${Math.round((r.tokens.in ?? 0) / 1000)}k tokens read` : ''}. Gemini's reading of the documents, not advice.
            Numbers in tables are computed by Trade OS. Click a page reference to open the PDF at that page.</p>
          {(r.model_notes ?? []).map((n, i) => <p key={i} className="text-xs is-muted">Note: {n}</p>)}
        </div>
      </section>

      <div className="flex flex-wrap gap-2" role="navigation" aria-label="Report sections">
        <button type="button" className="filter-chip" onClick={() => jump('thesis')}>Thesis</button>
        {sections.map((s) => <button key={s.key} type="button" className="filter-chip" onClick={() => jump(s.key)}>{s.title}</button>)}
        <button type="button" className="filter-chip" onClick={() => jump('docs')}>Documents</button>
      </div>

      <section id="sec-thesis" className="panel scroll-mt-40 print-flow">
        <header className="panel-head"><h2 className="panel-title">Investment thesis</h2><span className="panel-note">Next 3 to 12 months</span></header>
        <div className="panel-body space-y-4">
          {r.thesis && (
            <div className="grid gap-4 lg:grid-cols-3">
              {(['bull', 'base', 'bear'] as const).map((k) => r.thesis![k]?.case ? (
                <div key={k} className="space-y-2 text-sm">
                  <Token size="sm" label={SCENARIO[k].label} color={SCENARIO[k].tone} />
                  <p>{r.thesis![k].case}</p>
                  {r.thesis![k].must_happen && <p><span className="is-muted">Must happen: </span>{r.thesis![k].must_happen}</p>}
                  {r.thesis![k].signposts && <p><span className="is-muted">Signposts: </span>{r.thesis![k].signposts}</p>}
                </div>) : null)}
            </div>
          )}
          {r.horizon && Object.values(r.horizon).some(Boolean) && (
            <dl className="grid gap-3 sm:grid-cols-3 text-sm">
              {(['3m', '6m', '12m'] as const).map((k) => r.horizon![k] ? <div key={k}><dt className="is-muted">{k.replace('m', ' months')}</dt><dd>{r.horizon![k]}</dd></div> : null)}
            </dl>
          )}
          <div className="grid gap-5 lg:grid-cols-2">
            <div><h3 className="text-sm font-semibold mb-1">For</h3>{r.for.length ? <ul className="list-disc pl-5 text-sm space-y-1">{r.for.map((x, i) => <li key={i}>{x.point}<C c={x.cites} /></li>)}</ul> : <p className="text-sm is-muted">None given.</p>}</div>
            <div><h3 className="text-sm font-semibold mb-1">Against</h3>{r.against.length ? <ul className="list-disc pl-5 text-sm space-y-1">{r.against.map((x, i) => <li key={i}>{x.point}<C c={x.cites} /></li>)}</ul> : <p className="text-sm is-muted">None given.</p>}</div>
          </div>
        </div>
      </section>

      {sections.map((s) => (
        <section key={s.key} id={`sec-${s.key}`} className="panel scroll-mt-40 print-flow">
          <header className="panel-head flex-wrap">
            <h2 className="panel-title">{s.title}</h2>
            <span className={`panel-note ${s.words < s.min_words * 0.6 ? 'is-warn' : ''}`}
                  title={`Asked for at least ${s.min_words} words`}>{s.words} words{s.words < s.min_words * 0.6 ? ' (shorter than asked: material may be thin)' : ''}</span>
          </header>
          <div className="panel-body space-y-5">
            {(SECTION_TABLES[s.key] ?? []).map((k) => r.tables?.[k] ? <TableView key={k} t={r.tables[k]} /> : null)}
            <Prose text={s.analysis} cite={inlineCite} />
            {s.key_points.length > 0 && (
              <div><h3 className="text-sm font-semibold mb-1">Key points</h3>
                <ul className="list-disc pl-5 text-sm space-y-1">{s.key_points.map((k, i) => <li key={i}>{k.point}<C c={k.cites} /></li>)}</ul></div>
            )}
            <SectionExtras s={s} C={C} docName={docName} />
            {s.quotes.length > 0 && (
              <div className="space-y-2"><h3 className="text-sm font-semibold">In management's words</h3>
                {s.quotes.map((x, i) => (
                  <figure key={i} className="space-y-1">
                    <blockquote className="quote">“{x.quote}”</blockquote>
                    <figcaption className="flex flex-wrap items-center gap-2 text-xs">
                      <C c={x.status === 'nearby' && x.page ? x.cites.map((c) => c.doc_id ? { ...c, page: x.page, ok: true } : c) : x.cites} />
                      <span title={QUOTE[x.status].title}><Token size="sm" label={QUOTE[x.status].label + (x.status === 'nearby' && x.page ? ` (p.${x.page})` : '')} color={QUOTE[x.status].tone} /></span>
                    </figcaption>
                  </figure>))}
              </div>
            )}
          </div>
        </section>
      ))}

      {(r.watch_next.length > 0 || r.missing.length > 0) && (
        <div className="grid gap-5 lg:grid-cols-2">
          {r.watch_next.length > 0 && <Panel title="Check at the next results"><ul className="list-disc pl-5 text-sm space-y-1">{r.watch_next.map((w, i) => <li key={i}>{w}</li>)}</ul></Panel>}
          {r.missing.length > 0 && <Panel title="Would have helped"><ul className="list-disc pl-5 text-sm space-y-1">{r.missing.map((w, i) => <li key={i}>{w}</li>)}</ul></Panel>}
        </div>
      )}

      <section id="sec-docs" className="panel scroll-mt-40">
        <header className="panel-head"><h2 className="panel-title">Documents read</h2></header>
        <div className="table-scroll">
          <table className="data-table min-w-[560px]">
            <thead><tr><th>Ref</th><th>Document</th><th>Period</th><th className="text-right">Pages kept</th></tr></thead>
            <tbody>{r.docs.map((d) => (
              <tr key={d.label}><td className="font-medium">{d.label}</td>
                <td className="text-sm"><a className="link" href={deepApi.fileUrl(symbol, d.id)} target="_blank" rel="noreferrer">{KIND_SHORT[d.kind]}</a>
                  <span className="is-muted"> · {d.name}</span></td>
                <td className="whitespace-nowrap text-sm">{d.period || '–'}</td>
                <td className="text-right measured">{d.inline ? `all ${d.of_pages} (scanned)` : `${d.pages.length} of ${d.of_pages}`}{d.trimmed && ' (trimmed)'}</td></tr>))}</tbody>
          </table>
        </div>
      </section>
    </div>
  )
}

type Row = Record<string, string> & { cite: string; cites: Cite[] }

function SectionExtras({ s, C, docName }: { s: DeepSection; C: (p: { c: Cite[] }) => React.ReactNode; docName: (l: string) => string }) {
  const list = (k: string) => (Array.isArray(s[k]) ? s[k] : []) as Row[]
  const segs = list('segments'), nvw = list('numbers_vs_words'), guid = list('guidance'), prom = list('promises')
  const flags = list('red_flags'), cats = list('catalysts'), risks = list('risks')
  const outlook = (s.outlook ?? {}) as Record<string, string>
  const tone = s.tone as (Row | undefined)
  return (
    <>
      {segs.length > 0 && (
        <div className="table-scroll"><table className="data-table min-w-[620px]">
          <thead><tr><th>Segment</th><th>Revenue share</th><th>Profit share</th><th>Trend</th><th>Note</th></tr></thead>
          <tbody>{segs.map((x, i) => <tr key={i}><td className="font-medium">{x.name}</td><td>{x.revenue_share || '–'}</td><td>{x.profit_share || '–'}</td>
            <td className="text-sm">{x.trend}</td><td className="text-sm">{x.note}<C c={x.cites} /></td></tr>)}</tbody>
        </table></div>
      )}
      {nvw.length > 0 && (
        <div className="space-y-2"><h3 className="text-sm font-semibold">What management says versus the numbers</h3>
          <ul className="space-y-2">{nvw.map((n, i) => (
            <li key={i} className="text-sm"><Token size="sm" label={MATCH[n.match]?.label ?? n.match} color={MATCH[n.match]?.tone ?? 'gray'} />
              <span className="ml-2">{n.claim}</span><span className="is-muted"> · numbers: </span>{n.numbers_say}<C c={n.cites} /></li>))}</ul></div>
      )}
      {guid.length > 0 && (
        <div className="space-y-2"><h3 className="text-sm font-semibold">Guidance given</h3>
          <div className="table-scroll"><table className="data-table min-w-[560px]">
            <thead><tr><th>What</th><th>Target</th><th>For</th><th>Said in</th></tr></thead>
            <tbody>{guid.map((g, i) => <tr key={i}><td className="text-sm">{g.metric}</td><td className="text-sm font-medium">{g.target}</td>
              <td className="whitespace-nowrap text-sm">{g.period}</td><td className="text-sm whitespace-nowrap">{docName(g.said_in)}<C c={g.cites} /></td></tr>)}</tbody>
          </table></div></div>
      )}
      {prom.length > 0 && (
        <div className="space-y-2"><h3 className="text-sm font-semibold">Promises checked</h3>
          <div className="table-scroll"><table className="data-table min-w-[720px]">
            <thead><tr><th>Promise</th><th>Made in</th><th>Due</th><th>Result</th><th>Evidence</th></tr></thead>
            <tbody>{prom.map((p, i) => {
              const st = PROMISE[p.status as keyof typeof PROMISE] ?? PROMISE.unclear
              return <tr key={i}><td className="text-sm">{p.promise}</td><td className="whitespace-nowrap text-sm">{docName(p.made_in)}</td>
                <td className="whitespace-nowrap text-sm">{p.due}</td><td className="whitespace-nowrap"><Token size="sm" label={st.label} color={st.tone} /></td>
                <td className="text-sm">{p.evidence}<C c={p.cites} /></td></tr>
            })}</tbody>
          </table></div></div>
      )}
      {s.key === 'governance' && (
        <div className="space-y-2"><h3 className="text-sm font-semibold">Red flags</h3>
          {flags.length === 0 ? <p className="text-sm is-muted">None found in the pages read.</p> : (
            <ul className="space-y-2">{flags.map((f, i) => (
              <li key={i} className="flex flex-wrap items-baseline gap-2 text-sm">
                <Token size="sm" label={f.severity} color={SEVERITY[f.severity] ?? 'gray'} /><span className="font-medium">{words(f.area)}</span>
                <span>{f.detail}<C c={f.cites} /></span></li>))}</ul>)}
        </div>
      )}
      {Object.values(outlook).some((v) => v && typeof v === 'string') && (
        <dl className="grid gap-3 sm:grid-cols-2 text-sm">{Object.entries(outlook).filter(([k, v]) => v && typeof v === 'string' && k !== 'cite').map(([k, v]) =>
          <div key={k}><dt className="is-muted capitalize">{words(k)}</dt><dd>{v}</dd></div>)}</dl>
      )}
      {(cats.length > 0 || risks.length > 0) && (
        <div className="grid gap-5 lg:grid-cols-2">
          <div><h3 className="text-sm font-semibold mb-1">Catalysts</h3>{cats.length ? <ul className="list-disc pl-5 text-sm space-y-1">{cats.map((c, i) => <li key={i}>{c.event}{c.when && <span className="is-muted"> · {c.when}</span>}<C c={c.cites} /></li>)}</ul> : <p className="text-sm is-muted">None given.</p>}</div>
          <div><h3 className="text-sm font-semibold mb-1">Risks</h3>{risks.length ? <ul className="list-disc pl-5 text-sm space-y-1">{risks.map((x, i) => <li key={i}>{x.risk}{x.trigger && <span className="is-muted"> · trigger: {x.trigger}</span>}<C c={x.cites} /></li>)}</ul> : <p className="text-sm is-muted">None given.</p>}</div>
        </div>
      )}
      {tone?.label && <p className="text-sm"><span className="is-muted">Management tone: </span><b>{tone.label}</b>{tone.evidence && ` · ${tone.evidence}`}<C c={tone.cites ?? []} /></p>}
    </>
  )
}
