import { fmtDate } from '../format'
import { useCallback, useEffect, useRef, useState } from 'react'
import { Token } from '@astryxdesign/core/Token'
import { Skeleton } from '@astryxdesign/core/Skeleton'
import { Banner } from '@astryxdesign/core/Banner'
import { Button } from '@astryxdesign/core/Button'
import { TextInput } from '@astryxdesign/core/TextInput'
import { Selector } from '@astryxdesign/core/Selector'
import { Switch } from '@astryxdesign/core/Switch'
import { api, type Lab, type LabCond, type LabExits, type LabItem, type LabResult } from '../api'
import { Panel } from '../components/Panel'
import { PaperBuyButton } from '../components/Bits'
import { TimeMachineButton } from '../components/TimeMachine'
import { pct } from '../format'

type Tone = 'blue' | 'gray' | 'yellow' | 'red' | 'green'
const VERDICT: Record<LabResult['verdict'], { label: string; tone: Tone }> = {
  passed: { label: 'Passed', tone: 'green' }, mixed: { label: 'Mixed', tone: 'yellow' },
  failed: { label: 'Failed', tone: 'red' }, too_few: { label: 'Too few trades', tone: 'gray' },
}
const OP_WORDS: Record<string, string> = { '>=': 'at least', '<=': 'at most', '>': 'above', '<': 'below', '==': 'is' }

function msg(e: unknown) { return String(e).replace(/^Error: /, '') }
const anchor = (id: string) => `strategy-${id}`

/** Strategies heard in videos: rules you check, a backtest + walk-forward test, and today's picks. */
export function StrategyLab({ onOpenStock }: { onOpenStock: (s: string) => void }) {
  const [lab, setLab] = useState<Lab | null>(null)
  const [error, setError] = useState<string | null>(null)
  const timer = useRef<number | null>(null)
  const load = useCallback(async function poll() {
    try {
      const d = await api.ytLab()
      setLab(d); setError(null)
      if (timer.current) window.clearTimeout(timer.current)
      if (d.job.running) timer.current = window.setTimeout(poll, 2000)
    } catch (e) { setError(msg(e)) }
  }, [])
  useEffect(() => { load(); return () => { if (timer.current) window.clearTimeout(timer.current) } }, [load])

  if (error) return <Banner status="error" title="Could not load strategies" description={error} collapsible={false} />
  if (!lab) return <Skeleton height={300} />
  if (lab.items.length === 0) {
    return <Panel title="Strategies described in videos"><p className="text-sm is-muted">None yet. When Gemini hears a method in a video
      ("buy when…"), it shows up here to be turned into rules and tested.</p></Panel>
  }
  const jump = (id: string) => document.getElementById(anchor(id))?.scrollIntoView({ behavior: 'smooth', block: 'start' })

  return (
    <div className="space-y-5">
      <Panel title="Strategies from videos" note="Rules → test → paper trade. Click a row to jump to it." bodyClassName="p-0">
        <div className="table-scroll">
          <table className="data-table min-w-[640px]">
            <thead><tr><th>Strategy</th><th>Channel</th><th>Rules</th><th>Result</th><th className="text-right">A year</th><th className="text-right">Trades</th></tr></thead>
            <tbody>{lab.items.map((it) => {
              const r = it.result
              return (
                <tr key={it.id} className="cursor-pointer" onClick={() => jump(it.id)}>
                  <td><button type="button" className="link font-medium text-left" onClick={(e) => { e.stopPropagation(); jump(it.id) }}>{it.name}</button></td>
                  <td className="whitespace-nowrap">{it.channel_title ?? '–'}</td>
                  <td className="whitespace-nowrap">{!it.rules ? <span className="is-muted">not written</span> : it.rules.checked ? 'Checked' : <span className="is-warn">Not checked</span>}</td>
                  <td className="whitespace-nowrap">{r ? <><Token size="sm" label={VERDICT[r.verdict].label} color={VERDICT[r.verdict].tone} />
                    {r.synthetic && <span className="ml-1 text-xs is-muted">synthetic</span>}{it.stale && <span className="ml-1 text-xs is-warn">old rules</span>}</>
                    : lab.job.running && lab.job.id === it.id ? <span className="is-muted">testing…</span> : <span className="is-muted">not tested</span>}</td>
                  <td className="text-right measured">{r ? pct(r.summary.cagr_pct, 1) : '–'}</td>
                  <td className="text-right measured">{r?.summary.trades ?? '–'}</td>
                </tr>)
            })}</tbody>
          </table>
        </div>
      </Panel>
      {!lab.has_prices && (
        <p className="callout is-warn">No real price history on this computer yet (tradeos eod --backfill), so tests can only run on synthetic data, which
          shows the test works but says nothing about the strategy.</p>
      )}
      {lab.items.map((it) => <StrategyCard key={it.id} it={it} lab={lab} reload={load} onOpenStock={onOpenStock} />)}
    </div>
  )
}

function StrategyCard({ it, lab, reload, onOpenStock }: { it: LabItem; lab: Lab; reload: () => void; onOpenStock: (s: string) => void }) {
  const [editing, setEditing] = useState(false)
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState<string | null>(null)
  const testing = lab.job.running && lab.job.id === it.id
  const draft = async () => {
    setBusy(true); setErr(null)
    try { await api.ytLabDraft(it.id); await reload() } catch (e) { setErr(msg(e)) } finally { setBusy(false) }
  }
  const test = async (demo: boolean) => {
    setErr(null)
    try { await api.ytLabTest(it.id, demo); await reload() } catch (e) { setErr(msg(e)) }
  }
  const r = it.rules
  return (
    <section id={anchor(it.id)} className="panel scroll-mt-40">
      <header className="panel-head flex-wrap">
        <div className="min-w-0">
          <h2 className="panel-title">{it.name}</h2>
          <p className="text-sm is-muted">{[it.channel_title, it.timeframe, it.published?.slice(0, 10)].filter(Boolean).join(' · ')}
            {it.title && <> · <a className="link" href={`https://www.youtube.com/watch?v=${it.video_id}`} target="_blank" rel="noreferrer">{it.title}</a></>}</p>
        </div>
        {it.result && <Token label={VERDICT[it.result.verdict].label} color={VERDICT[it.result.verdict].tone} />}
      </header>
      <div className="panel-body space-y-4">
        <blockquote className="quote">{it.rules_text}</blockquote>

        {err && <p className="callout is-bad">{err}</p>}

        {!r && !editing && (
          <div className="space-y-2">
            <p className="text-sm">To test it, the words have to become rules a backtest can run. Gemini can draft them for you to check, or you can write them.</p>
            <div className="flex flex-wrap gap-2">
              <Button label={busy ? 'Drafting…' : 'Draft rules with Gemini'} variant="primary" size="sm" isDisabled={busy} onClick={draft} />
              <Button label="Write rules myself" variant="secondary" size="sm" onClick={() => setEditing(true)} />
            </div>
          </div>
        )}

        {r && !editing && (
          <div className="space-y-3">
            <div className="flex flex-wrap items-center gap-2">
              <h3 className="text-sm font-semibold">Rules</h3>
              {r.checked ? <Token size="sm" label="Checked by you" color="green" /> : <Token size="sm" label="Not checked yet" color="yellow" />}
              {r.drafted_by === 'gemini' && <span className="text-xs is-muted">drafted by Gemini</span>}
            </div>
            <ul className="list-disc pl-5 text-sm space-y-1">
              {it.rules_words.map((w, i) => <li key={i}>{w}</li>)}
              <li className="is-muted">Plus your liquidity and price floor, and only stocks in the Nifty 500 at the time.</li>
            </ul>
            <p className="text-sm"><span className="is-muted">When more stocks match than there are free slots, buy the ones with the </span>
              {r.descending ? 'highest' : 'lowest'} {lab.fields.find((f) => f.id === r.sort)?.label ?? r.sort}.</p>
            <p className="text-sm"><span className="is-muted">Exits: </span>{exitWords(r.exits ?? lab.exits)}{r.exits ? ' (from the video)' : ' (your standard exits)'}</p>
            {r.assumptions.length > 0 && (
              <div className="callout is-warn"><b>Choices made where the video was vague:</b>
                <ul className="list-disc pl-5 mt-1">{r.assumptions.map((a, i) => <li key={i}>{a}</li>)}</ul></div>
            )}
            {r.cannot_test && <p className="callout"><b>Left out, cannot be tested on daily prices:</b> {r.cannot_test}</p>}
            <div className="flex flex-wrap items-center gap-2 pt-1">
              <Button label={testing ? 'Testing…' : it.result ? 'Test again' : 'Test this strategy'} variant="primary" size="sm"
                      isDisabled={lab.job.running || !lab.has_prices} onClick={() => test(false)}
                      tooltip={lab.has_prices ? 'Backtest up to the held-back date, then walk-forward' : 'Needs real price history first'} />
              {!lab.has_prices && <Button label="Try on synthetic data" variant="secondary" size="sm" isDisabled={lab.job.running} onClick={() => test(true)} />}
              <Button label="Edit rules" variant="secondary" size="sm" onClick={() => setEditing(true)} />
              {r.drafted_by === 'gemini' && <Button label={busy ? 'Drafting…' : 'Redraft with Gemini'} variant="ghost" size="sm" isDisabled={busy} onClick={draft} />}
              {!r.checked && <span className="text-sm is-warn">Read the rules first: a test of the wrong rules says nothing about the video.</span>}
            </div>
            {testing && <p className="text-sm is-muted" aria-live="polite"><span className="spinner inline-block align-middle mr-2" />{lab.job.message}</p>}
            {!testing && lab.job.id === it.id && lab.job.error && <p className="callout is-bad">{lab.job.error}</p>}
          </div>
        )}

        {editing && <RuleEditor it={it} lab={lab} onDone={async (saved) => { setEditing(false); if (saved) await reload() }} />}

        {it.result && !editing && <Result r={it.result} stale={it.stale} text={lab.verdict_text} onOpenStock={onOpenStock} />}
      </div>
    </section>
  )
}

function exitWords(e: LabExits) {
  const p = (x?: number) => (x == null ? '–' : `${Math.round(x * 1000) / 10}%`)
  return `stop ${p(e.stop_pct)}, target ${p(e.target_pct)}, sell after ${e.time_exit_trading_days ?? '–'} trading days`
}

function Result({ r, stale, text, onOpenStock }: { r: LabResult; stale: boolean; text: Record<string, string>; onOpenStock: (s: string) => void }) {
  const s = r.summary
  const chips: [string, string, string][] = [
    ['A year', pct(s.cagr_pct, 1), s.benchmark_cagr_pct != null ? `Nifty ${pct(s.benchmark_cagr_pct, 1)}` : ''],
    ['Sharpe', s.sharpe == null ? '–' : s.sharpe.toFixed(2), '0.5+ is decent'],
    ['Worst fall', pct(s.max_drawdown_pct, 1), ''],
    ['Trades', String(s.trades ?? '–'), s.win_rate_pct != null ? `${pct(s.win_rate_pct, 0)} won` : ''],
  ]
  return (
    <div className="space-y-3 border-t border-[var(--color-rule)] pt-4">
      <div className="flex flex-wrap items-center gap-2">
        <h3 className="text-sm font-semibold">Test result</h3>
        <span className="text-xs is-muted">{fmtDate(r.start)} to {fmtDate(r.end)} · tested {new Date(r.tested_at).toLocaleString('en-IN', { dateStyle: 'medium', timeStyle: 'short' })}</span>
      </div>
      {r.synthetic && <p className="callout is-warn">Synthetic data: random walks, not real stocks. This shows the test ran, not whether the strategy works.</p>}
      {stale && <p className="callout is-warn">The rules changed after this test. Test again to see the new rules' result.</p>}
      {!r.rules_checked && <p className="callout">These rules had not been checked by you when tested.</p>}
      <p className="text-sm font-medium">{text[r.verdict]}</p>
      <div className="grid grid-cols-2 sm:grid-cols-4 gap-2">
        {chips.map(([k, v, sub]) => (
          <div key={k} className="metric"><div className="metric-label">{k}</div><div className="metric-value">{v}</div>{sub && <div className="metric-sub">{sub}</div>}</div>))}
      </div>
      <ul className="list-disc pl-5 text-sm space-y-1">{r.why.map((w, i) => <li key={i}>{w}</li>)}</ul>
      {r.walk_forward.windows.length > 0 && (
        <details className="text-sm">
          <summary className="cursor-pointer is-muted">Each walk-forward period ({r.walk_forward.windows.length})</summary>
          <ul className="mt-2 flex flex-wrap gap-2">{r.walk_forward.windows.map((w) => (
            <li key={w.test} className={`stat-chip ${w.return_pct == null ? '' : w.return_pct > 0 ? 'is-ok' : 'is-bad'}`} title={`${w.trades} trades`}>
              <span className="is-muted">{w.test.slice(0, 7)}</span> <b>{pct(w.return_pct, 1, true)}</b></li>))}
          </ul>
        </details>
      )}
      <p className="text-xs is-muted">Exits used: {exitWords(r.exits)}. Held back from {r.holdout_start}, not used. Full report: {r.report} (Backtest results tab).</p>
      {r.today.date && (
        <div className="space-y-2">
          <h3 className="text-sm font-semibold">Stocks the rules pick on {r.today.date}</h3>
          {r.today.symbols.length === 0 ? <p className="text-sm is-muted">None that day.</p> : (
            <>
              {r.synthetic ? <p className="text-sm is-warn">Made-up stocks from the synthetic data: nothing to paper-buy.</p>
                : (r.verdict === 'failed' || r.verdict === 'too_few') &&
                <p className="text-sm is-warn">The test did not support this strategy: paper-buying these is for watching only.</p>}
              <ul className="video-list rounded border border-[var(--color-rule)]">{r.today.symbols.map((sym) => (
                <li key={sym} className="flex flex-wrap items-center justify-between gap-2 px-3 py-2">
                  <button type="button" className="link font-medium" onClick={() => onOpenStock(sym)}>{sym}</button>
                  {!r.synthetic && <span className="flex flex-wrap gap-2"><TimeMachineButton symbol={sym} levels={{ stopPct: r.exits?.stop_pct, targetPct: r.exits?.target_pct, horizon: r.exits?.time_exit_trading_days }} /><PaperBuyButton symbol={sym} source="youtube" /></span>}
                </li>))}
              </ul>
            </>
          )}
        </div>
      )}
    </div>
  )
}

function RuleEditor({ it, lab, onDone }: { it: LabItem; lab: Lab; onDone: (saved: boolean) => void }) {
  const r = it.rules
  const [conds, setConds] = useState<LabCond[]>(r?.conditions.length ? r.conditions : [{ field: 'breakout_55', op: '==', value: true }])
  const [sort, setSort] = useState(r?.sort ?? 'volume_ratio')
  const [desc, setDesc] = useState(r?.descending ?? true)
  const [ownExits, setOwnExits] = useState(!!r?.exits)
  const [exits, setExits] = useState<LabExits>(r?.exits ?? lab.exits)
  const [checked, setChecked] = useState(r?.checked ?? false)
  const [err, setErr] = useState<string | null>(null)
  const kind = (f: string) => lab.fields.find((x) => x.id === f)?.kind ?? 'num'
  const fieldOpts = lab.fields.map((f) => ({ value: f.id, label: f.label }))
  const numOpts = lab.fields.filter((f) => f.kind === 'num').map((f) => ({ value: f.id, label: f.label }))
  const set = (i: number, patch: Partial<LabCond>) => setConds(conds.map((c, j) => (j === i ? { ...c, ...patch } : c)))
  const changeField = (i: number, f: string) => set(i, kind(f) === 'bool' ? { field: f, op: '==', value: true, value_field: undefined }
    : { field: f, op: conds[i].op === '==' ? '>=' : conds[i].op, value: typeof conds[i].value === 'number' ? conds[i].value : 0 })
  const save = async () => {
    setErr(null)
    try {
      await api.ytLabSave(it.id, { conditions: conds, sort, descending: desc, exits: ownExits ? exits : null,
        assumptions: r?.assumptions ?? [], cannot_test: r?.cannot_test ?? '', checked })
      onDone(true)
    } catch (e) { setErr(msg(e)) }
  }
  const pctIn = (k: 'stop_pct' | 'target_pct') => (
    <TextInput label={k === 'stop_pct' ? 'Stop %' : 'Target %'} size="sm" width={100}
               value={exits[k] == null ? '' : String(Math.round(exits[k]! * 1000) / 10)}
               onChange={(v) => setExits({ ...exits, [k]: v === '' ? undefined : Number(v) / 100 })} />)
  return (
    <div className="space-y-4 rounded-[var(--radius-card)] border border-[var(--color-rule-2)] p-4">
      <h3 className="text-sm font-semibold">Buy when all of these are true at the day's close</h3>
      <ol className="space-y-2">{conds.map((c, i) => (
        <li key={i} className="rule-row">
          <Selector label="Measure" isLabelHidden={i > 0} size="sm" width="100%" value={c.field} onChange={(v) => v && changeField(i, v)} options={fieldOpts} />
          {kind(c.field) === 'bool' ? (
            <Selector label="Is" isLabelHidden={i > 0} size="sm" width="100%" value={c.value ? 'yes' : 'no'} onChange={(v) => set(i, { value: v === 'yes' })}
                      options={[{ value: 'yes', label: 'yes' }, { value: 'no', label: 'no' }]} />
          ) : (
            <Selector label="Is" isLabelHidden={i > 0} size="sm" width="100%" value={c.op} onChange={(v) => v && set(i, { op: v as LabCond['op'] })}
                      options={['>=', '<=', '>', '<'].map((o) => ({ value: o, label: OP_WORDS[o] }))} />
          )}
          {kind(c.field) === 'num' && (
            <Selector label="Than" isLabelHidden={i > 0} size="sm" width="100%" value={c.value_field ?? '__number'}
                      onChange={(v) => set(i, v === '__number' || !v ? { value_field: undefined, value: 0 } : { value_field: v, value: undefined })}
                      options={[{ value: '__number', label: 'a number…' }, ...numOpts]} />
          )}
          {kind(c.field) === 'num' && !c.value_field && (
            <TextInput label="Number" isLabelHidden={i > 0} size="sm" width="100%" value={c.value == null ? '' : String(c.value)}
                       onChange={(v) => set(i, { value: v === '' ? undefined : Number(v) })} />
          )}
          {/* keep the columns lined up when a row has fewer parts */}
          {kind(c.field) === 'bool' && <><span className="rule-gap" /><span className="rule-gap" /></>}
          {kind(c.field) === 'num' && c.value_field && <span className="rule-gap" />}
          <Button label="Remove" size="sm" variant="ghost" isDisabled={conds.length < 2} onClick={() => setConds(conds.filter((_, j) => j !== i))} />
        </li>))}
      </ol>
      <Button label="Add condition" size="sm" variant="secondary" isDisabled={conds.length >= 12}
              onClick={() => setConds([...conds, { field: 'volume_ratio', op: '>=', value: 1.5 }])} />
      <div className="flex flex-wrap items-end gap-3">
        <Selector label="If too many match, prefer the" size="sm" width={140} value={desc ? 'high' : 'low'} onChange={(v) => setDesc(v !== 'low')}
                  options={[{ value: 'high', label: 'highest' }, { value: 'low', label: 'lowest' }]} />
        <Selector label="Of" size="sm" width={300} value={sort} onChange={(v) => v && setSort(v)} options={numOpts} />
      </div>
      <div className="space-y-2">
        <Switch label="Use the video's own exits instead of my standard ones" value={ownExits} onChange={setOwnExits} />
        {ownExits && (
          <div className="flex flex-wrap items-end gap-3">
            {pctIn('stop_pct')}{pctIn('target_pct')}
            <TextInput label="Sell after (trading days)" size="sm" width={160} value={exits.time_exit_trading_days == null ? '' : String(exits.time_exit_trading_days)}
                       onChange={(v) => setExits({ ...exits, time_exit_trading_days: v === '' ? undefined : Number(v) })} />
          </div>
        )}
      </div>
      <Switch label="I have read these rules and they match what the video says" value={checked} onChange={setChecked} />
      {err && <p className="callout is-bad">{err}</p>}
      <div className="flex flex-wrap gap-2">
        <Button label="Save rules" size="sm" variant="primary" onClick={save} />
        <Button label="Cancel" size="sm" variant="secondary" onClick={() => onDone(false)} />
      </div>
    </div>
  )
}

