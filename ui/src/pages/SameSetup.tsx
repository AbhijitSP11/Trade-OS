import { useEffect, useState } from 'react'
import { Button } from '@astryxdesign/core/Button'
import { Banner } from '@astryxdesign/core/Banner'
import { Skeleton } from '@astryxdesign/core/Skeleton'
import { TextInput } from '@astryxdesign/core/TextInput'
import { Selector } from '@astryxdesign/core/Selector'
import { Token } from '@astryxdesign/core/Token'
import { api, type PatternCard, type Setup, type SetupCondition, type SetupResult } from '../api'
import { Panel } from '../components/Panel'
import { StatGrid, Stat } from '../components/ui'
import { fmtDate, num, pct, signClass } from '../format'
import { useUrlState } from '../useUrlState'

const CHANGE_LABEL: Record<string, string> = {
  rise_pct: 'rises by % at least', fall_pct: 'falls by % at least', rise_by: 'rises by at least', fall_by: 'falls by at least',
  flip_true: 'turns true', flip_false: 'turns false', above: 'ends above', below: 'ends below',
}
const changeOpts = Object.entries(CHANGE_LABEL).map(([value, label]) => ({ value, label }))

function errText(e: unknown) {
  const s = String(e).replace(/^Error: /, '')
  const m = s.match(/^\d+ (.*)$/s)
  try { return m ? (JSON.parse(m[1]).detail ?? m[1]) : s } catch { return m ? m[1] : s }
}

const show = (v: unknown) => (v == null ? '–' : typeof v === 'boolean' ? (v ? 'yes' : 'no') : typeof v === 'number' ? num(v, Math.abs(v) >= 100 ? 0 : 2) : String(v))

/** Patterns tab > Same setup: what changed before a move, and every stock showing those changes now. */
export function SameSetup({ demo, onDemo, onOpenStock }: { demo: boolean; onDemo: () => void; onOpenStock: (s: string) => void }) {
  const [sym, setSym] = useUrlState('ssym', '')
  const [from, setFrom] = useUrlState('sfrom', '')
  const [to, setTo] = useUrlState('sto', '')
  const [card, setCard] = useUrlState('scard', '')
  const [form, setForm] = useState({ sym, from, to })
  const [cards, setCards] = useState<PatternCard[]>([])
  const [res, setRes] = useState<SetupResult | null>(null)
  const [draft, setDraft] = useState<Setup | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [saveId, setSaveId] = useState('')
  const [saved, setSaved] = useState<string | null>(null)

  useEffect(() => { api.setupCards().then(setCards).catch(() => setCards([])) }, [saved])
  const take = (p: Promise<SetupResult>) => {
    setBusy(true); setError(null); setSaved(null)
    p.then((r) => { setRes(r); setDraft(r.setup) }).catch((e) => { setError(errText(e)); setRes(null) }).finally(() => setBusy(false))
  }
  useEffect(() => {
    if (card) take(api.setupCard(card, demo))
    else if (sym && from && to) { setForm({ sym, from, to }); take(api.setupFromEvent(sym, from, to, demo)) }
  }, [sym, from, to, card, demo]) // eslint-disable-line react-hooks/exhaustive-deps

  const setCond = (i: number, c: Partial<SetupCondition>) =>
    draft && setDraft({ ...draft, conditions: draft.conditions.map((x, j) => (j === i ? { ...x, ...c } : x)) })
  const fields = res?.fields ?? {}

  return (
    <div className="space-y-4">
      <Panel title="Find stocks showing the same setup now"
             note="Pick a stock and the dates around a move (a target hit, a miss, a breakout), or a saved pattern card">
        <div className="space-y-3">
          <div className="flex flex-wrap items-end gap-3">
            <TextInput label="Stock" value={form.sym} onChange={(v) => setForm({ ...form, sym: v.toUpperCase() })} placeholder="NSE symbol" width={150} size="sm" />
            <TextInput label="From (signal day)" value={form.from} onChange={(v) => setForm({ ...form, from: v })} placeholder="YYYY-MM-DD" width={160} size="sm" />
            <TextInput label="To (the move)" value={form.to} onChange={(v) => setForm({ ...form, to: v })} placeholder="YYYY-MM-DD" width={160} size="sm" />
            <Button label={busy ? 'Scanning…' : 'Scan'} variant="primary" size="sm" isDisabled={busy || !form.sym || !form.from || !form.to}
                    onClick={() => { setCard(''); setSym(form.sym.trim()); setFrom(form.from.trim()); setTo(form.to.trim()) }} />
            {cards.length > 0 && (
              <Selector label="Or a saved card" size="sm" width={260} value={card || null} hasClear placeholder="Choose a card"
                        options={cards.map((c) => ({ value: c.id, label: c.name }))} onChange={(v) => setCard(v ?? "")} />
            )}
          </div>
          {error && (
            <div className="space-y-2">
              <Banner status="info" title="Could not scan" description={error} collapsible={false} />
              {!demo && <Button label="Try it with synthetic data" size="sm" variant="secondary" onClick={onDemo} />}
            </div>)}
        </div>
      </Panel>

      {busy && !res && <Skeleton height={360} />}

      {res && draft && (
        <>
          {res.source && (
            <Panel title={`What changed in ${res.source.symbol}, ${fmtDate(res.source.start)} to ${fmtDate(res.source.end)}`}
                   note={`${res.source.window} sessions · biggest changes first`}>
              <ul className="grid gap-x-6 gap-y-0.5 text-sm md:grid-cols-2">
                {res.source.changes.slice(0, 10).map((c) => (
                  <li key={c.field} className="measured">
                    <span title={c.field}>{fields[c.field] ?? c.field}</span>: {show(c.before)} → {show(c.after)}
                    {c.change_pct != null && <span className={signClass(c.change_pct)}> ({pct(c.change_pct, 0, true)})</span>}
                  </li>))}
              </ul>
            </Panel>)}

          <Panel title={res.card ? `Pattern card: ${res.card.name}` : 'The setup'}
                 note="Drafted from the biggest price and volume changes, each at half its size so near misses count. Edit and scan again.">
            <div className="space-y-2">
              <TextInput label="Within sessions" value={String(draft.window_sessions)} width={130} size="sm"
                         onChange={(v) => setDraft({ ...draft, window_sessions: Math.max(1, Math.min(250, Number(v) || 1)) })} />
              {draft.conditions.map((c, i) => (
                <div key={i} className="flex flex-wrap items-end gap-2">
                  <Selector label={i === 0 ? 'Number' : ''} isLabelHidden={i > 0} size="sm" width={320} value={c.field}
                            options={Object.entries(fields).map(([value, label]) => ({ value, label }))
                              .concat(fields[c.field] ? [] : [{ value: c.field, label: c.field }])}
                            onChange={(v) => v && setCond(i, { field: v })} />
                  <Selector label="Change" isLabelHidden size="sm" width={200} value={c.change} options={changeOpts}
                            onChange={(v) => v && setCond(i, { change: v, value: v.startsWith('flip') ? null : (c.value ?? 0) })} />
                  {!c.change.startsWith('flip') && (
                    <TextInput label="Value" isLabelHidden value={String(c.value ?? '')} width={100} size="sm"
                               onChange={(v) => setCond(i, { value: Number(v) })} />)}
                  {draft.conditions.length > 1 && <Button label="Remove" size="sm" variant="secondary"
                                                          onClick={() => setDraft({ ...draft, conditions: draft.conditions.filter((_, j) => j !== i) })} />}
                </div>))}
              <div className="flex flex-wrap items-end gap-2 pt-1">
                <Button label="Add condition" size="sm" variant="secondary"
                        onClick={() => setDraft({ ...draft, conditions: [...draft.conditions, { field: 'volume_ratio', change: 'rise_by', value: 1 }] })} />
                <Button label={busy ? 'Scanning…' : 'Scan again'} size="sm" variant="primary" isDisabled={busy} onClick={() => take(api.setupScan(draft, demo))} />
                {!demo && !res.card && <>
                  <TextInput label="Save as card, id" value={saveId} onChange={setSaveId} placeholder="e.g. volume-wakeup" width={180} size="sm" />
                  <Button label="Save card" size="sm" variant="secondary" isDisabled={!saveId.trim()}
                          onClick={() => api.setupSave({ ...draft, name: draft.name || saveId }, saveId).then((c) => setSaved(c.id)).catch((e) => setError(errText(e)))} />
                </>}
              </div>
              {saved && <p className="text-sm">Saved as <b>{saved}</b>. It is checked on the whole Nifty 500 every evening and listed in the Journal.</p>}
            </div>
          </Panel>

          <SetupTrack r={res} />
          <SetupMatches r={res} onOpenStock={onOpenStock} />
          {res.notes.map((n) => <p key={n} className="text-sm is-muted max-w-[90ch]">Note: {n}</p>)}
        </>
      )}
    </div>
  )
}

function SetupTrack({ r }: { r: SetupResult }) {
  const h = r.history as Record<string, number | null | undefined> & SetupResult['history']
  if (!h.n) return <Panel title="Track record"><p className="text-sm is-muted">This setup never showed up before {h.cutoff ? fmtDate(String(h.cutoff)) : 'the held-back date'}, so there is no track record.</p></Panel>
  return (
    <Panel title="Track record: what followed this setup before" note={`${fmtDate(String(h.from))} to ${fmtDate(String(h.cutoff))} · found before ${fmtDate(String(h.split))}, checked after`}>
      <StatGrid label="Setup track record">
        <Stat label="Times seen" value={Number(h.n_10).toLocaleString('en-IN')} sub="first day of each run, all stocks" />
        <Stat label="Edge, 10 sessions" value={pct(h.edge_10, 2, true)} tone={(h.edge_10 ?? 0) >= 0 ? undefined : 'warn'}
              sub={`avg ${pct(h.avg_10, 2, true)} vs any day`} tip="Average return 10 sessions after the setup minus the average after any day." />
        <Stat label="Edge, 20 sessions" value={pct(h.edge_20, 2, true)} sub={`avg ${pct(h.avg_20, 2, true)}`} />
        <Stat label="Up after 10" value={pct(h.up_pct_10, 0)} sub={`vs ${pct(h.base_up_pct_10, 0)} for any day`} />
        <Stat label="Checked later" value={pct(h.verify_edge_10, 2, true)} sub={`t found ${num(h.find_t_10, 1)}, ${h.verify_n_10} later cases`}
              tip="Edge in the later 30% of dates. A setup holds up when its t in the earlier period is 2+ and the later edge has the same sign." />
      </StatGrid>
      <p className="mt-3 text-sm">
        <Token label={h.holds_up ? 'Holds up' : 'Not proven'} size="sm" color={h.holds_up ? 'blue' : 'gray'} />{' '}
        {h.holds_up ? `Moves ${h.direction} more than an average day, in both periods.` : 'The edge did not hold in both periods; treat matches as ideas only.'}
      </p>
      {h.recent && h.recent.length > 0 && (
        <p className="mt-2 text-sm is-muted measured">Latest past cases: {h.recent.slice(0, 8).map((x) => `${x.symbol} ${fmtDate(x.date, true)} ${x.ret_10 >= 0 ? '+' : ''}${x.ret_10.toFixed(1)}%`).join(' · ')}</p>)}
    </Panel>
  )
}

function SetupMatches({ r, onOpenStock }: { r: SetupResult; onOpenStock: (s: string) => void }) {
  const conds = r.setup.conditions.filter((c) => c.field in r.fields)
  const label = (f: string) => r.fields[f] ?? f
  return (
    <div className="grid gap-4 xl:grid-cols-2">
      <Panel title={`Every condition holds today (${r.matches.length})`} note={`${r.stocks} stocks · close of ${fmtDate(r.date)}`} bodyClassName="p-2">
        {r.matches.length === 0 ? <p className="px-2 py-3 text-sm is-muted">No stock shows every change today. See the closest ones.</p> : (
          <table className="w-full text-sm">
            <thead><tr className="is-muted text-left"><th className="font-normal py-1 px-2">Stock</th>
              {conds.map((c) => <th key={c.field} className="font-normal" title={label(c.field)}>{label(c.field)}</th>)}</tr></thead>
            <tbody className="measured">
              {r.matches.map((m) => (
                <tr key={m.symbol} className="border-t border-[var(--color-rule)]">
                  <td className="py-1 px-2"><button type="button" className="link font-medium" onClick={() => onOpenStock(m.symbol)}>{m.symbol}</button>
                    <span className="block text-xs is-muted">{m.sector}</span></td>
                  {conds.map((c) => <td key={c.field}>{show(m.before[c.field])} → {show(m.now[c.field])}</td>)}
                </tr>))}
            </tbody>
          </table>)}
      </Panel>
      <Panel title="Closest to the original move" note="Change in each number over the same window, nearest first, even if a condition is missed" bodyClassName="p-2">
        {r.closest.length === 0 ? <p className="px-2 py-3 text-sm is-muted">Needs at least one number condition to compare.</p> : (
          <table className="w-full text-sm">
            <thead><tr className="is-muted text-left"><th className="font-normal py-1 px-2">Stock</th>
              {Object.keys(r.closest[0].changes).map((f) => <th key={f} className="font-normal">{label(f)}</th>)}
              <th className="font-normal text-right px-2">Distance</th></tr></thead>
            <tbody className="measured">
              {r.closest.slice(0, 15).map((m) => (
                <tr key={m.symbol} className="border-t border-[var(--color-rule)]">
                  <td className="py-1 px-2"><button type="button" className="link font-medium" onClick={() => onOpenStock(m.symbol)}>{m.symbol}</button>
                    <span className="block text-xs is-muted">{m.sector}</span></td>
                  {Object.entries(m.changes).map(([f, v]) => <td key={f} className={signClass(v)}>{v >= 0 ? '+' : ''}{num(v, 2)}</td>)}
                  <td className="text-right px-2">{m.distance.toFixed(2)}</td>
                </tr>))}
            </tbody>
          </table>)}
      </Panel>
    </div>
  )
}
