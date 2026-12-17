import { PrintButton, PrintCover } from '../components/Print'
import { PageHeader, StatGrid, Stat, BarCell } from '../components/ui'
import { PageTabs } from '../components/PageTabs'
import { fmtDate } from '../format'
import { useCallback, useEffect, useMemo, useState } from 'react'
import { Table, pixel, proportional, useTableSortable, useTableSortableState } from '@astryxdesign/core/Table'
import type { TableColumn } from '@astryxdesign/core/Table'
import { Token } from '@astryxdesign/core/Token'
import { Skeleton } from '@astryxdesign/core/Skeleton'
import { Banner } from '@astryxdesign/core/Banner'
import { EmptyState } from '@astryxdesign/core/EmptyState'
import { Button } from '@astryxdesign/core/Button'
import { TextInput } from '@astryxdesign/core/TextInput'
import { TextArea } from '@astryxdesign/core/TextArea'
import { NewsList } from '../components/News'
import { RulebookTest } from './RulebookTest'
import { api, type NewsData, type CheckRow, type RulesResponse, type StockScore, type Verdict, type WatchlistData, type WatchRow, type ClaudeSignal } from '../api'
import { Panel } from '../components/Panel'
import { pct, signClass } from '../format'
import { useUrlState } from '../useUrlState'

const ALL = 'all'
const VERDICTS: Verdict[] = ['Buy candidate', 'Watch', 'Not worth it']
const VERDICT_TOKEN: Record<string, 'green' | 'yellow' | 'red' | 'gray'> = { 'Buy candidate': 'green', Watch: 'yellow', 'Not worth it': 'red' }
const STATUS_TOKEN: Record<string, 'green' | 'red' | 'gray' | 'yellow'> = { pass: 'green', clear: 'green', fail: 'red', hit: 'red', missing: 'gray' }
const STATUS_LABEL: Record<string, string> = { pass: 'Pass', clear: 'Clear', fail: 'Fail', hit: 'Hit', missing: 'No data' }
const signed = (v: number | null | undefined, d = 1) => <span className={`measured ${signClass(v)}`}>{pct(v, d, true)}</span>
const CALL_TOKEN: Record<string, 'green' | 'yellow' | 'red'> = { Buy: 'green', Hold: 'yellow', Avoid: 'red', Sell: 'red' }
const RULE_CALL: Record<string, string> = { 'Buy candidate': 'Buy', Watch: 'Hold', 'Not worth it': 'Avoid' }
const claudeTip = (c: ClaudeSignal) => [`Claude ${c.call} on ${c.date} at ${c.price.toFixed(2)}`,
  c.entry != null ? `entry ${c.entry.toFixed(2)}` : '', c.stop != null ? `stop ${c.stop.toFixed(2)}` : '', c.target != null ? `target ${c.target.toFixed(2)}` : '',
  c.return_pct != null ? `${c.status === 'open' ? 'so far' : c.horizon} ${pct(c.return_pct, 1, true)}` : ''].filter(Boolean).join(' · ')
const show = (v: unknown) => (v == null ? '–' : typeof v === 'number' ? (Number.isInteger(v) ? String(v) : v.toFixed(2)) : String(v))

export function Watchlist({ onOpenStock }: { onOpenStock: (s: string) => void }) {
  const [data, setData] = useState<WatchlistData | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [verdict, setVerdict] = useUrlState('verdict', ALL)
  const [selected, setSelected] = useUrlState('watch', '')
  const [busy, setBusy] = useState(false)
  const [notice, setNotice] = useState<string | null>(null)
  const [draft, setDraft] = useState<string | null>(null)
  const [tab, setTab] = useUrlState('wtab', 'list')

  const load = useCallback(() => api.watchlist().then((d) => { setData(d); setError(null) }).catch((e) => setError(String(e))), [])
  useEffect(() => { load() }, [load])

  const rows = useMemo(() => (data?.active ?? []).filter((r) => verdict === ALL || r.verdict === verdict), [data, verdict])

  const update = async () => {
    setBusy(true); setNotice(null)
    try {
      const r = await api.watchUpdate()
      setNotice(r.date ? `Scored with ${r.rulebook} on ${r.date}: ${r.active} active, added ${r.added.join(', ') || 'none'}, archived ${r.archived.join(', ') || 'none'}.`
        : 'No market data yet: run tradeos daily first.')
      await load()
    } catch (e) { setNotice(String(e)) } finally { setBusy(false) }
  }

  if (error) return <Banner status="error" title="Could not load the watchlist" description={error} collapsible={false} />
  if (!data) return <Skeleton height={420} />

  const count = (v: Verdict) => data.active.filter((r) => r.verdict === v).length
  const scored = data.active.filter((r) => r.score != null)
  const avgScore = scored.length ? scored.reduce((a, r) => a + (r.score ?? 0), 0) / scored.length : null
  const incomplete = data.active.filter((r) => r.incomplete).length

  return (
    <div className="space-y-4">
      <PageHeader eyebrow="Research" title="Watchlist"
                  description="Stocks that pass your rulebook's filters, scored 0 to 100 by its rules, with a Buy candidate, Watch or Not worth it verdict."
                  meta={[`${data.active.length} active`, `rulebook ${data.rulebook.label}`, data.date ? `close of ${fmtDate(data.date)}` : null]}
                  actions={<PrintButton file={`Watchlist ${data.date ?? ''}`} />} />
      <PrintCover kind="Watchlist report" title={`Watchlist, ${data.date ? fmtDate(data.date) : 'today'}`}
                  subtitle={`Scored by rulebook ${data.rulebook.label}: Buy candidate at ${data.rulebook.verdict.buy_min}+, Watch at ${data.rulebook.verdict.watch_min}+.`}
                  facts={[['On the list', String(data.active.length)], ['Buy candidates', String(count('Buy candidate'))], ['Watch', String(count('Watch'))],
                          ['Not worth it', String(count('Not worth it'))], ['Average score', avgScore == null ? '–' : avgScore.toFixed(0)], ['Missing data', String(incomplete)]]}
                  note="A Buy candidate is a stock your rules like, not an order. Same data, same rules, same answer." />

      {notice && <Banner status="info" title={notice} collapsible={false} />}

      <StatGrid label="Watchlist summary">
        <Stat label="On the list" value={data.active.length} sub={`${data.archived.length} archived`} />
        <Stat label="Buy candidates" value={count('Buy candidate')} tone={count('Buy candidate') ? 'ok' : undefined}
              tip={`Score of ${data.rulebook.verdict.buy_min} or more, complete data and no disqualifier.`} />
        <Stat label="Watch" value={count('Watch')} tone={count('Watch') ? 'warn' : undefined} tip="Score between the Watch line and the Buy line." />
        <Stat label="Not worth it" value={count('Not worth it')} />
        <Stat label="Average score" value={avgScore == null ? '–' : avgScore.toFixed(0)} sub="out of 100" />
        <Stat label="Missing data" value={incomplete} tone={incomplete ? 'warn' : undefined}
              tip="Stocks where some rules had no data (often company numbers). They can never be Buy candidates until the data is there."
              sub={incomplete ? 'add fundamentals.csv' : 'all complete'} />
      </StatGrid>

      <PageTabs label="Watchlist sections" value={tab as 'list' | 'rules' | 'test'} onChange={setTab} tabs={[
        { id: 'list', label: 'Stocks', count: data.active.length },
        { id: 'rules', label: `Rulebook ${data.rulebook.label}` },
        { id: 'test', label: 'How the rules did in the past' },
      ]} />

      {tab === 'list' && <>
        <div className="flex flex-wrap items-end justify-between gap-3 no-print">
          <div className="flex flex-wrap gap-2" role="group" aria-label="Verdicts">
            <Button label={`All (${data.active.length})`} size="sm" variant={verdict === ALL ? 'primary' : 'secondary'} onClick={() => setVerdict(ALL)} />
            {VERDICTS.map((v) => (
              <Button key={v} label={`${v} (${count(v)})`} size="sm" variant={verdict === v ? 'primary' : 'secondary'} onClick={() => setVerdict(v)} />
            ))}
          </div>
          <div className="flex flex-wrap items-end gap-2">
            <AddStock onAdded={(s) => { setNotice(`${s} added by hand. It is tracked like the others and never archived automatically.`); load() }} />
            <Button label={busy ? 'Scoring…' : 'Score today'} size="sm" variant="secondary" isDisabled={busy} onClick={update} />
          </div>
        </div>

        <Panel title="On the list"
               note={`Highest score first. Change since added is compared with ${data.benchmark ?? 'the Nifty 50'} over the same days.`}
               bodyClassName="p-2">
          {data.active.length === 0
            ? <EmptyState title="Nothing on the watchlist yet"
                          description="Stocks that pass your filters join each evening when you run tradeos daily. You can also score today now, or add a stock by hand." />
            : rows.length === 0
              ? <p className="px-2 py-3 text-sm is-muted">No stocks with this verdict.</p>
              : <WatchTable rows={rows} selected={selected} onSelect={setSelected} onOpenStock={onOpenStock} />}
        </Panel>

        {selected && <Breakdown symbol={selected} onClose={() => setSelected('')} onDropped={() => { setSelected(''); load() }} onOpenStock={onOpenStock} />}

        {selected && <Breakdown symbol={selected} onClose={() => setSelected('')} onDropped={() => { setSelected(''); load() }} onOpenStock={onOpenStock} />}
        <Archived rows={data.archived} onOpenStock={onOpenStock} />
      </>}
      {tab === 'rules' && <Rules onSaved={load} onTestDraft={(t) => { setDraft(t); setTab('test') }} />}
      {tab === 'test' && <RulebookTest draft={draft} onDraftHandled={() => setDraft(null)} />}

      <p className="footnote">
        The score and verdict are plain arithmetic on your rulebook, so the same data always gives the same answer. A Buy candidate is a stock
        your rules like, not an order: Trade OS places no trades. Stocks with missing data are marked incomplete and cannot be Buy candidates.
      </p>
    </div>
  )
}

function AddStock({ onAdded }: { onAdded: (s: string) => void }) {
  const [symbol, setSymbol] = useState('')
  const [err, setErr] = useState<string | null>(null)
  const add = async () => {
    if (!symbol.trim()) return
    try { const e = await api.watchAdd(symbol.trim()); setSymbol(''); setErr(null); onAdded(e.symbol) } catch (e) { setErr(String(e).replace(/^Error: /, '')) }
  }
  return (
    <div className="flex items-end gap-2">
      <TextInput label="Add a stock" isLabelHidden value={symbol} onChange={(v) => setSymbol(v.toUpperCase())} placeholder="NSE symbol" width={150} size="sm"
                 status={err ? { type: 'error', message: err } : undefined} statusVariant="tooltip" />
      <Button label="Add" size="sm" variant="secondary" onClick={add} />
    </div>
  )
}

function WatchTable({ rows, selected, onSelect, onOpenStock }: { rows: WatchRow[]; selected: string; onSelect: (s: string) => void; onOpenStock: (s: string) => void }) {
  const { sortedData, sortConfig } = useTableSortableState<WatchRow>({ data: rows, defaultSort: [{ sortKey: 'score', direction: 'descending' }] })
  const sortable = useTableSortable<WatchRow>(sortConfig)
  const cols = useMemo<TableColumn<WatchRow>[]>(() => [
    { key: 'symbol', header: 'Stock', width: proportional(1.3, { minWidth: 170 }), sortable: true, renderCell: (r) => (
      <div className="min-w-0">
        <div className="flex items-center gap-2">
          <button type="button" className="link-sym" onClick={() => onOpenStock(r.symbol)}>{r.symbol}</button>
          {r.source === 'manual' && <Token label="Manual" size="sm" color="blue" />}
          {r.incomplete && <Token label="Incomplete" size="sm" color="gray" description="Some rules had no data for this stock" />}
        </div>
        <div className="text-xs is-muted truncate">{r.company || r.sector || ''}</div>
      </div>) },
    { key: 'verdict', header: 'Verdict', width: pixel(118), sortable: true, renderCell: (r) => <Token label={r.verdict ?? '–'} size="sm" color={VERDICT_TOKEN[r.verdict ?? ''] ?? 'gray'} /> },
    { key: 'claude', header: 'Claude', width: pixel(96), renderCell: (r) => {
      const c = r.claude
      if (!c) return <span className="is-muted text-xs" title="No forecast yet: run /predict SYMBOL in Claude Code">–</span>
      const differs = r.verdict != null && RULE_CALL[r.verdict] !== c.call
      return (
        <span className="flex items-center gap-1" title={claudeTip(c) + (differs ? ' · differs from your rules' : '')}>
          <Token label={c.call} size="sm" color={CALL_TOKEN[c.call]} />
          {c.first_hit && <span className={`text-xs ${c.first_hit === 'target' ? 'is-ok' : 'is-bad'}`}>{c.first_hit === 'target' ? 'hit' : 'stop'}</span>}
          {differs && !c.first_hit && <span className="text-xs is-muted">≠</span>}
        </span>)
    } },
    { key: 'score', header: 'Score', width: pixel(120), sortable: true, renderCell: (r) => (
      <span title={r.incomplete ? `${show(r.score_if_complete)} if the missing data passed` : undefined}>
        <BarCell value={r.score} tone={r.verdict === 'Buy candidate' ? 'ok' : r.verdict === 'Watch' ? 'warn' : 'bad'} />
      </span>) },
    { key: 'score_change_5d', header: '5-day', width: pixel(72), align: 'end', sortable: true, renderCell: (r) => (
      <span className={`measured ${signClass(r.score_change_5d)}`}>{r.score_change_5d == null ? '–' : `${r.score_change_5d > 0 ? '+' : ''}${r.score_change_5d.toFixed(0)}`}</span>) },
    { key: 'added_date', header: 'Added', width: pixel(100), sortable: true, renderCell: (r) => <span className="measured" title={`${r.days_on_list} sessions on the list`}>{fmtDate(r.added_date)}</span> },
    { key: 'since_added_pct', header: 'Since added', width: pixel(100), align: 'end', sortable: true, renderCell: (r) => signed(r.since_added_pct) },
    { key: 'vs_bench_pct', header: 'vs Nifty', width: pixel(84), align: 'end', sortable: true, renderCell: (r) => signed(r.vs_bench_pct) },
    { key: 'reason', header: 'Why', width: proportional(2, { minWidth: 180 }), renderCell: (r) => <span className="cell-clip" title={r.reason ?? ''}>{r.reason ?? ''}</span> },
    { key: 'entry_id', header: '', width: pixel(92), renderCell: (r) => (
      <Button label={selected === r.symbol ? 'Open' : 'Details'} size="sm" variant={selected === r.symbol ? 'primary' : 'secondary'} onClick={() => onSelect(r.symbol)} />) },
  ], [onOpenStock, onSelect, selected])
  return <Table data={sortedData} columns={cols} idKey="entry_id" density="compact" verticalAlign="middle" hasHover plugins={{ sortable }} />
}

/** Claude's newest locked signal beside the rule verdict. Separate from the score: it never changes it. */
function ClaudeLine({ c, verdict }: { c: ClaudeSignal | null; verdict: Verdict }) {
  if (!c) {
    return <p className="pb-3 text-sm is-muted">No Claude forecast yet. Run <code>/predict SYMBOL</code> in Claude Code to lock one; it is graded at 3, 6 and 12 months.</p>
  }
  const differs = RULE_CALL[verdict] !== c.call
  const num = (v: number | null) => (v == null ? '–' : v.toFixed(2))
  return (
    <div className="flex flex-wrap items-center gap-x-3 gap-y-1 pb-3 text-sm">
      <span className="is-muted">Claude's signal</span>
      <Token label={c.call} size="sm" color={CALL_TOKEN[c.call]} />
      <span className="measured">on {fmtDate(c.date)} at {c.price.toFixed(2)} · entry {num(c.entry)} · stop {num(c.stop)} · target {num(c.target)}</span>
      {c.return_pct != null && <span className="measured">{c.status === 'open' ? 'so far' : c.horizon} {signed(c.return_pct)}{c.excess_pct != null && <> ({signed(c.excess_pct)} vs Nifty)</>}</span>}
      {c.first_hit && <Token label={c.first_hit === 'target' ? 'Target hit' : 'Stop hit'} size="sm" color={c.first_hit === 'target' ? 'green' : 'red'} />}
      {differs && <span className="is-muted">Differs from your rules ({verdict}).</span>}
      <span className="is-muted text-xs">Graded in the Journal; never changes the score.</span>
    </div>
  )
}

function Breakdown({ symbol, onClose, onDropped, onOpenStock }: { symbol: string; onClose: () => void; onDropped: () => void; onOpenStock: (s: string) => void }) {
  const [d, setD] = useState<StockScore | null>(null)
  const [err, setErr] = useState<string | null>(null)
  const [news, setNews] = useState<NewsData | null>(null)
  useEffect(() => {
    setD(null); setNews(null)
    api.watchStock(symbol).then(setD).catch((e) => setErr(String(e)))
    api.news(symbol, 30).then(setNews).catch(() => setNews(null))
  }, [symbol])
  if (err) return <Banner status="error" title={`Could not score ${symbol}`} description={err} collapsible={false} />
  if (!d) return <Skeleton height={300} />
  const groups = Array.from(new Set(d.breakdown.scores.map((s) => s.group || 'Score')))
  return (
    <Panel title={<>{d.symbol} <span className="is-muted font-normal">· {d.company}</span></>}
           note={`Rulebook ${d.rulebook} · close ${d.close.toFixed(2)} on ${fmtDate(d.date)}`}>
      <div className="flex flex-wrap items-center gap-3 pb-3">
        <span className="measured text-[length:var(--text-xl)] font-semibold">{d.score}</span>
        <span className="is-muted">of 100</span>
        <Token label={d.verdict} color={VERDICT_TOKEN[d.verdict]} />
        <span className="text-sm">{d.reason}</span>
        <span className="ml-auto flex gap-2">
          <Button label="Price chart" size="sm" variant="secondary" onClick={() => onOpenStock(d.symbol)} />
          <Button label="Remove from list" size="sm" variant="secondary" onClick={async () => { await api.watchDrop(d.symbol).catch(() => null); onDropped() }} />
          <Button label="Close" size="sm" variant="secondary" onClick={onClose} />
        </span>
      </div>
      <ClaudeLine c={d.claude ?? null} verdict={d.verdict} />
      <div className="grid gap-4 lg:grid-cols-2">
        <CheckTable title="Filters" rows={d.breakdown.filters} />
        <CheckTable title="Disqualifiers" rows={d.breakdown.disqualifiers} />
        {groups.map((g) => {
          const rs = d.breakdown.scores.filter((s) => (s.group || 'Score') === g)
          const got = rs.reduce((a, s) => a + (s.earned ?? 0), 0)
          const max = rs.reduce((a, s) => a + (s.points ?? 0), 0)
          return <CheckTable key={g} title={`${g}: ${got} of ${max} points`} rows={rs} points />
        })}
      </div>
      {news && (
        <div className="pt-4">
          <h3 className="font-medium pb-2">News, last 30 days</h3>
          <NewsList news={news} compact />
          {news.related.length > 0 && (
            <p className="pt-2 text-sm"><span className="is-muted">Same sector ({news.sector}) in the news: </span>
              {news.related.map((r) => `${r.symbol} (${r.headlines})`).join(', ')}</p>
          )}
        </div>
      )}
      {d.history.length > 1 && (
        <p className="pt-3 text-sm is-muted">
          Score history: {d.history.slice(-10).map((h) => `${h.date.slice(5)} ${h.score}`).join(' · ')}
        </p>
      )}
    </Panel>
  )
}

function CheckTable({ title, rows, points = false }: { title: string; rows: CheckRow[]; points?: boolean }) {
  const cols = useMemo<TableColumn<CheckRow>[]>(() => [
    { key: 'label', header: title, width: proportional(2, { minWidth: 200 }), renderCell: (r) => (
      <div><div className="text-sm">{r.label}</div><div className="text-xs is-muted measured">{r.rule}</div></div>) },
    { key: 'value', header: 'Value', width: pixel(90), align: 'end', renderCell: (r) => <span className="measured">{show(r.value)}</span> },
    ...(points ? [{ key: 'earned', header: 'Points', width: pixel(70), align: 'end' as const, renderCell: (r: CheckRow) => <span className="measured">{r.earned}/{r.points}</span> }] : []),
    { key: 'status', header: '', width: pixel(84), renderCell: (r) => <Token label={STATUS_LABEL[r.status]} size="sm" color={STATUS_TOKEN[r.status]} /> },
  ], [title, points])
  if (rows.length === 0) return null
  return <Table data={rows} columns={cols} idKey="id" density="compact" verticalAlign="middle" />
}

function Archived({ rows, onOpenStock }: { rows: WatchRow[]; onOpenStock: (s: string) => void }) {
  const [open, setOpen] = useState(false)
  const cols = useMemo<TableColumn<WatchRow>[]>(() => [
    { key: 'symbol', header: 'Stock', width: proportional(1, { minWidth: 120 }), renderCell: (r) => (
      <button type="button" className="link-sym" onClick={() => onOpenStock(r.symbol)}>{r.symbol}</button>) },
    { key: 'added_date', header: 'Added', width: pixel(104), renderCell: (r) => <span className="measured">{fmtDate(r.added_date)}</span> },
    { key: 'archived_date', header: 'Archived', width: pixel(104), renderCell: (r) => <span className="measured">{fmtDate(r.archived_date)}</span> },
    { key: 'since_added_pct', header: 'Since added', width: pixel(100), align: 'end', renderCell: (r) => signed(r.since_added_pct) },
    { key: 'archived_reason', header: 'Why', width: proportional(2, { minWidth: 220 }), renderCell: (r) => <span className="cell-clip" title={r.archived_reason ?? ''}>{r.archived_reason ?? ''}</span> },
  ], [onOpenStock])
  if (rows.length === 0) return null
  return (
    <Panel title={`Archived (${rows.length})`} note="Kept so later reviews still count them." bodyClassName="p-2">
      {open ? <Table data={rows} columns={cols} idKey="entry_id" density="compact" verticalAlign="middle" hasHover />
        : <Button label="Show archived stocks" size="sm" variant="secondary" onClick={() => setOpen(true)} />}
    </Panel>
  )
}

function Rules({ onSaved, onTestDraft }: { onSaved: () => void; onTestDraft: (text: string) => void }) {
  const [r, setR] = useState<RulesResponse | null>(null)
  const [text, setText] = useState('')
  const [editing, setEditing] = useState(false)
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null)
  const load = useCallback(() => api.rules().then((x) => { setR(x); setText(x.text) }), [])
  useEffect(() => { load() }, [load])
  if (!r) return null
  const rb = r.rulebook
  const save = async () => {
    try {
      const saved = await api.saveRules(text)
      setMsg({ ok: true, text: `Saved as rulebook ${saved.label}. Scores from now on use it; older scores keep the version they were made with.` })
      setEditing(false); await load(); onSaved()
    } catch (e) { setMsg({ ok: false, text: String(e).replace(/^Error: /, '') }) }
  }
  return (
    <Panel title={rb ? `Your rulebook (${rb.label})` : 'Your rulebook'}
           note={rb ? `${rb.meta.name ?? ''} · from ${rb.source} · ${r.versions.length} version${r.versions.length === 1 ? '' : 's'}` : undefined}>
      {r.error && <Banner status="error" title="The rulebook file has a problem" description={r.error} collapsible={false} />}
      {msg && <Banner status={msg.ok ? 'success' : 'error'} title={msg.text} collapsible={false} />}
      {rb && !editing && (
        <div className="space-y-3 text-sm">
          <p>
            Buy candidate at <span className="measured">{rb.verdict.buy_min}</span>+, Watch at <span className="measured">{rb.verdict.watch_min}</span>+.
            Up to <span className="measured">{rb.verdict.max_active}</span> stocks active; a stock added by the rules is archived after
            <span className="measured"> {rb.verdict.archive_after_failing_days}</span> sessions in a row failing a filter.
          </p>
          <div className="grid gap-4 md:grid-cols-3">
            <RuleList title="Filters (all must pass)" rules={rb.filters.map((x) => x.label)} />
            <RuleList title={`Score (${rb.total_points} points)`} rules={rb.scores.map((x) => `${x.points} · ${x.label}`)} />
            <RuleList title="Disqualifiers" rules={rb.disqualifiers.map((x) => x.label)} />
          </div>
          {rb.warnings.map((w) => <p key={w} className="is-muted">Note: {w}</p>)}
          <Button label="Edit rules" size="sm" variant="secondary" onClick={() => { setEditing(true); setMsg(null) }} />
        </div>
      )}
      {(editing || !rb) && (
        <div className="space-y-2">
          <TextArea label="Rulebook (TOML)" description="Each [[filter]], [[score]] and [[disqualifier]] has an id, label, field, op and value; score rules also have points. Saving checks the rules first."
                    value={text} onChange={(v) => setText(v)} rows={24} hasSpellCheck={false} />
          <div className="flex gap-2">
            <Button label="Save as new version" size="sm" variant="primary" onClick={save} />
            <Button label="Test draft against saved rules" size="sm" variant="secondary"
                    onClick={() => { onTestDraft(text); setMsg({ ok: true, text: 'Testing your draft beside the saved rules in the past. Results appear in the panel below.' }) }} />
            <Button label="Cancel" size="sm" variant="secondary" onClick={() => { setEditing(false); setText(r.text); setMsg(null) }} />
          </div>
          <p className="text-xs is-muted">Fundamentals fields (from data/manual/fundamentals.csv): {Object.keys(r.fundamentals_fields).join(', ')}.</p>
        </div>
      )}
    </Panel>
  )
}

function RuleList({ title, rules }: { title: string; rules: string[] }) {
  return (
    <div>
      <h3 className="font-medium pb-1">{title}</h3>
      <ul className="space-y-1">{rules.map((x) => <li key={x}>{x}</li>)}</ul>
    </div>
  )
}
