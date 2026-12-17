// Buy verdict bar on the Stock lookup page.
//  Left: the chart verdict (trend, momentum, volume, levels and recent patterns scored together)
//        on a Strong sell .. Strong buy scale, with a buy price, stop and targets.
//  Right: your own buy rules as a percent bar: Buy once enough rules (and every must-pass rule)
//        pass, otherwise Wait, with what is still missing. Rules are edited here and saved.
// Backend: src/tradeos/verdict.py.
import { useEffect, useMemo, useRef, useState } from 'react'
import { Button } from '@astryxdesign/core/Button'
import { Selector } from '@astryxdesign/core/Selector'
import { TextInput } from '@astryxdesign/core/TextInput'
import { Switch } from '@astryxdesign/core/Switch'
import { Skeleton } from '@astryxdesign/core/Skeleton'
import { Banner } from '@astryxdesign/core/Banner'
import { Check, Minus, X } from 'lucide-react'
import { Panel } from './Panel'
import { InfoTip } from './ui'
import { FilterRow, ready, slug } from './ScreenBuilder'
import { api2, verdictApi, type BuyRule, type BuyRuleSet, type ChartVerdict, type RuleResult, type RuleVerdict,
         type ScreenField, type StockVerdict, type VerdictKey } from '../api2'
import { fmtDate, pct, signClass } from '../format'

const money = (v: number | null | undefined) => (v == null ? '–' : v.toLocaleString('en-IN', { minimumFractionDigits: 2, maximumFractionDigits: 2 }))

const SEGMENTS: { key: VerdictKey; label: string; from: number; to: number }[] = [
  { key: 'strong_sell', label: 'Strong sell', from: -100, to: -50 },
  { key: 'sell', label: 'Sell', from: -50, to: -20 },
  { key: 'wait', label: 'Wait', from: -20, to: 20 },
  { key: 'buy', label: 'Buy', from: 20, to: 50 },
  { key: 'strong_buy', label: 'Strong buy', from: 50, to: 100 },
]
const TONE: Record<VerdictKey, string> = { strong_buy: 'ok', buy: 'ok', wait: 'warn', sell: 'bad', strong_sell: 'bad', none: 'muted' }

export function BuyVerdict({ symbol }: { symbol: string }) {
  const [data, setData] = useState<StockVerdict | null>(null)
  const [err, setErr] = useState<string | null>(null)
  const [editing, setEditing] = useState(false)
  const [setId, setSetId] = useState<string | undefined>(() => localStorage.getItem('tradeos-buy-rules') ?? undefined)

  const load = (sid?: string) => {
    setErr(null)
    verdictApi.get(symbol, sid).then((d) => {
      setData(d)
      // A remembered set that was deleted: fall back to what the server picked.
      if (sid && d.rules && d.rules.set.id !== sid) setSetId(d.rules.set.id)
    }).catch((e) => { setData(null); setErr(String(e).replace(/^Error: /, '')) })
  }
  useEffect(() => { setData(null); if (symbol) load(setId) }, [symbol, setId])  // eslint-disable-line react-hooks/exhaustive-deps

  const pickSet = (id: string) => { localStorage.setItem('tradeos-buy-rules', id); setSetId(id) }

  if (err) return <Banner status="warning" title="Buy verdict not available" description={err} collapsible={false} />
  if (!data) return <Skeleton height={260} />
  return (
    <Panel title={<span className="inline-flex items-center gap-2">Buy verdict
      <InfoTip text="Left: what the chart says, scored from trend, momentum, volume, support and resistance, and recent patterns. Right: your own rules, as a percent. Neither is advice or a tested strategy; test a rule set on history before trusting it." /></span>}
           note={data.date ? `as of ${fmtDate(data.date)} close` : undefined}>
      <div className={`verdict-grid ${editing ? 'is-editing' : ''}`}>
        <ChartSide v={data.chart} />
        <RulesSide symbol={symbol} rules={data.rules} onEditing={setEditing} sets={data.sets} onPick={pickSet}
                   onSaved={(id) => { pickSet(id); load(id) }} onDropped={() => { localStorage.removeItem('tradeos-buy-rules'); setSetId(undefined); load() }} />
      </div>
    </Panel>
  )
}

// ---- left: chart verdict -------------------------------------------------------------------

function ChartSide({ v }: { v: ChartVerdict }) {
  const [open, setOpen] = useState(false)
  const pos = v.score == null ? 50 : (v.score + 100) / 2
  const plan = 'entry' in v.plan ? v.plan : null
  const h = v.history
  return (
    <div className="verdict-side">
      <div className="verdict-head">
        <span className="eyebrow">Chart verdict</span>
        <span className={`verdict-label tone-${TONE[v.verdict]}`}>{v.label}</span>
        <span className="text-sm is-muted">score {v.score == null ? '–' : `${v.score > 0 ? '+' : ''}${v.score.toFixed(0)}`} of ±100 ·
          {' '}{v.bullish} bullish, {v.bearish} bearish, {v.neutral} neutral</span>
      </div>

      <div className="verdict-scale" role="img" aria-label={`Chart verdict ${v.label}, score ${v.score ?? 'none'} on a scale from -100 to 100`}>
        {SEGMENTS.map((s) => (
          <div key={s.key} className={`seg seg-${s.key} ${s.key === v.verdict ? 'is-on' : ''}`} style={{ flexGrow: s.to - s.from }}>
            <span>{s.label}</span>
          </div>
        ))}
        {v.score != null && <div className="verdict-marker" style={{ left: `${pos}%` }} />}
      </div>

      <div className="verdict-groups">
        {v.groups.map((g) => (
          <div key={g.group} className="vg">
            <span className="text-xs is-muted">{g.group}</span>
            <div className="vg-bar"><div className={`vg-fill ${(g.score ?? 0) >= 0 ? 'up' : 'down'}`}
                 style={{ width: `${Math.abs(g.score ?? 0) / 2}%`, [(g.score ?? 0) >= 0 ? 'left' : 'right']: '50%' }} /></div>
            <span className={`text-xs measured ${signClass(g.score)}`}>{g.score == null ? '–' : `${g.score > 0 ? '+' : ''}${g.score.toFixed(0)}`}</span>
          </div>
        ))}
      </div>

      {plan && (
        <dl className="verdict-plan">
          <div><dt>Buy at</dt><dd className="measured">{money(plan.entry)}</dd><small>{plan.entry_note}</small></div>
          <div><dt>Sell if it closes below</dt><dd className="measured is-bad">{money(plan.stop)}</dd><small>{plan.stop_note} {plan.stop_pct.toFixed(1)}% risk.</small></div>
          <div><dt>Target</dt><dd className="measured is-ok">{plan.target_1 ? `${money(plan.target_1)} / ` : ''}{money(plan.target_2)}</dd>
            <small>{[plan.target_1_note, plan.target_2_note].filter(Boolean).join(' Then ')}{plan.reward_risk ? ` Reward ${plan.reward_risk.toFixed(1)}x the risk.` : ''}</small></div>
        </dl>
      )}

      <span className="justify-self-start"><Button label={open ? 'Hide the readings' : `Why ${v.label.toLowerCase()}? See all ${v.checks.length} readings`} size="sm" variant="ghost" onClick={() => setOpen(!open)} /></span>
      {open && (
        <>
          <ul className="verdict-checks">
            {v.checks.map((c, i) => (
              <li key={i}>
                <SignalIcon s={c.signal === 'bullish' ? 'pass' : c.signal === 'bearish' ? 'fail' : 'missing'} />
                <span><b>{c.label}</b> <span className="is-muted">· {c.group}</span><br /><small className="is-muted">{c.reading}</small></span>
                <span className={`measured ${signClass(c.points)}`}>{c.points > 0 ? '+' : ''}{c.points}</span>
              </li>))}
          </ul>
          {plan && <p className="footnote">Sell when: {plan.sell_when.join(' ')}</p>}
        </>
      )}
      {h && (
        <p className="footnote">
          On this stock since {fmtDate(h.from)}, {h.horizon} sessions after the score said Buy it moved {pct(h.buy.avg, 1, true)} on average
          {' '}({h.buy.n} times, up {pct(h.buy.up_pct, 0)}), after Sell {pct(h.sell.avg, 1, true)} ({h.sell.n}), any day {pct(h.all.avg, 1, true)}.
          {' '}{h.note}
        </p>
      )}
    </div>
  )
}

function SignalIcon({ s }: { s: 'pass' | 'fail' | 'missing' }) {
  return <span className={`sig sig-${s}`} aria-label={s}>{s === 'pass' ? <Check size={12} /> : s === 'fail' ? <X size={12} /> : <Minus size={12} />}</span>
}

// ---- right: your rules ----------------------------------------------------------------------

type Draft = { label: string; buy_at: number; rules: BuyRule[] }

function RulesSide({ symbol, rules, sets, onPick, onSaved, onDropped, onEditing }: {
  symbol: string; rules: RuleVerdict | null; sets: BuyRuleSet[]; onPick: (id: string) => void; onEditing: (on: boolean) => void
  onSaved: (id: string) => void; onDropped: () => void
}) {
  const [editing, setEditingState] = useState(false)
  const setEditing = (on: boolean) => { setEditingState(on); onEditing(on) }
  const [draft, setDraft] = useState<Draft | null>(null)
  const [live, setLive] = useState<RuleVerdict | null>(null)
  const [fields, setFields] = useState<ScreenField[]>([])
  const [msg, setMsg] = useState<string | null>(null)
  const timer = useRef<number | undefined>(undefined)

  const current = rules?.set
  const startEdit = async (blank = false) => {
    setMsg(null)
    if (!fields.length) api2.screenFields().then(setFields).catch(() => setFields([]))
    if (blank || !current) {
      setDraft({ label: 'My buy rules', buy_at: 80, rules: [{ field: 'above_sma200', op: '==', value: true, weight: 1, must: true }] })
    } else {
      const all = await verdictApi.sets()
      const s = all.find((x) => x.id === current.id)
      setDraft({ label: s?.starter ? `My ${s.label.toLowerCase()}` : (s?.label ?? current.label), buy_at: s?.buy_at ?? 80,
                 rules: (s?.rules ?? []).map((r) => ({ field: r.field, op: r.op, value: r.value, weight: r.weight, must: r.must })) })
    }
    setEditing(true)
  }

  // Re-score the draft as it changes, so the bar moves while you edit.
  useEffect(() => {
    if (!editing || !draft) { setLive(null); return }
    window.clearTimeout(timer.current)
    if (!draft.rules.length || !draft.rules.every((r) => ready(r) && r.weight > 0)) return
    timer.current = window.setTimeout(() => {
      verdictApi.check(symbol, draft).then((v) => { setLive(v); setMsg(null) }).catch((e) => setMsg(String(e).replace(/^Error: /, '')))
    }, 350)
    return () => window.clearTimeout(timer.current)
  }, [draft, editing, symbol])

  const shown = editing ? live : rules
  const save = async () => {
    if (!draft) return
    let id = slug(draft.label).replace(/^my_screen_/, 'my_rules_')
    if (id.startsWith('starter_')) id = `my_${id}`
    try {
      const s = await verdictApi.save({ id, label: draft.label, description: '', buy_at: draft.buy_at, rules: draft.rules })
      setEditing(false); setDraft(null); onSaved(s.id)
    } catch (e) { setMsg(String(e).replace(/^Error: /, '')) }
  }
  const drop = async () => {
    if (!current || current.starter) return
    await verdictApi.drop(current.id).catch(() => null)
    setEditing(false); onDropped()
  }
  const setRule = (i: number, r: Partial<BuyRule>) => draft && setDraft({ ...draft, rules: draft.rules.map((x, j) => (j === i ? { ...x, ...r } : x)) })

  return (
    <div className="verdict-side">
      <div className="verdict-head">
        <span className="eyebrow">Your buy rules</span>
        {shown ? <span className={`verdict-label tone-${shown.verdict === 'buy' ? 'ok' : 'warn'}`}>{shown.label}</span>
               : <span className="verdict-label tone-muted">–</span>}
        {!editing && (
          <Selector label="Rule set" isLabelHidden size="sm" width={240} value={current?.id ?? ''} onChange={(v) => v && onPick(v)}
                    options={[...sets.filter((s) => !s.starter).map((s) => ({ value: s.id, label: s.label })),
                              ...sets.filter((s) => s.starter).map((s) => ({ value: s.id, label: `${s.label} (starter)` }))]} />
        )}
      </div>

      <RuleBar v={shown} buyAt={editing ? draft?.buy_at ?? 100 : shown?.buy_at ?? 100} />
      {shown && <p className="text-sm">{shown.reason}</p>}

      {editing && draft ? (
        <div className="space-y-2">
          <div className="flex flex-wrap items-end gap-2">
            <TextInput label="Name" size="sm" width={220} value={draft.label} onChange={(v) => setDraft({ ...draft, label: v })} />
            <TextInput label="Buy when this % passes" size="sm" width={170} value={String(draft.buy_at)}
                       onChange={(v) => setDraft({ ...draft, buy_at: Math.max(1, Math.min(100, Number(v) || 0)) })} />
          </div>
          {draft.rules.map((r, i) => {
            const res = live?.rules[i]
            return (
              <div key={i} className="rule-edit">
                {res && <SignalIcon s={res.status} />}
                <FilterRow cond={{ field: r.field, op: r.op, value: r.value }} fields={fields}
                           onChange={(c) => setRule(i, { field: c.field, op: c.op, value: c.value })}
                           onRemove={() => setDraft({ ...draft, rules: draft.rules.filter((_, j) => j !== i) })} />
                <TextInput label="Weight" isLabelHidden size="sm" width={70} placeholder="weight" value={Number.isFinite(r.weight) ? String(r.weight) : ''}
                           onChange={(v) => setRule(i, { weight: v.trim() === '' ? NaN : Number(v) })} />
                <Switch label="Must pass" value={r.must} onChange={(v) => setRule(i, { must: v })} />
              </div>)
          })}
          <div className="flex flex-wrap gap-2">
            <Button label="Add rule" size="sm" variant="secondary" isDisabled={draft.rules.length >= 20}
                    onClick={() => setDraft({ ...draft, rules: [...draft.rules, { field: 'rsi14', op: '<=', value: NaN, weight: 1, must: false }] })} />
            <Button label="Save rule set" size="sm" variant="primary" onClick={save}
                    isDisabled={!draft.rules.length || !draft.rules.every((r) => ready(r) && r.weight > 0)} />
            <Button label="Cancel" size="sm" variant="ghost" onClick={() => { setEditing(false); setDraft(null); setMsg(null) }} />
          </div>
          <p className="footnote">Weight is how much a rule counts toward the percent. A must-pass rule blocks Buy on its own, whatever the percent.
            Any Screener field works, including another field as the comparison (close above the 20-day EMA).</p>
        </div>
      ) : (
        <>
          {shown && <RuleList rules={shown.rules} />}
          <div className="flex flex-wrap gap-2 no-print">
            <Button label={current?.starter ? 'Copy and edit' : 'Edit rules'} size="sm" variant="secondary" onClick={() => startEdit(false)} />
            <Button label="New rule set" size="sm" variant="ghost" onClick={() => startEdit(true)} />
            {current && !current.starter && <Button label="Delete set" size="sm" variant="ghost" onClick={drop} />}
          </div>
        </>
      )}
      {msg && <p className="text-sm is-bad">{msg}</p>}
    </div>
  )
}

function RuleBar({ v, buyAt }: { v: RuleVerdict | null; buyAt: number }) {
  const p = v?.percent ?? 0
  return (
    <div className="rule-bar-wrap">
      <div className="rule-bar" role="progressbar" aria-valuemin={0} aria-valuemax={100} aria-valuenow={p}
           aria-label={`${p.toFixed(0)} percent of your rules pass; buy at ${buyAt} percent`}>
        <div className={`rule-fill ${v?.verdict === 'buy' ? 'is-buy' : ''}`} style={{ width: `${p}%` }} />
        <div className="rule-threshold" style={{ left: `${buyAt}%` }} title={`Buy at ${buyAt}%`} />
      </div>
      <div className="rule-bar-legend text-xs">
        <span className="measured"><b>{v ? `${p.toFixed(0)}%` : '–'}</b> {v ? `· ${v.passed} of ${v.total} rules pass${v.missing ? `, ${v.missing} without data` : ''}` : ''}</span>
        <span className="is-muted">buy at {buyAt}%</span>
      </div>
    </div>
  )
}

function gapText(r: RuleResult): string {
  if (r.status === 'missing') return 'no data for this stock'
  if (typeof r.now === 'boolean') return r.status === 'pass' ? '' : 'not yet'
  const now = typeof r.now === 'number' ? r.now.toLocaleString('en-IN', { maximumFractionDigits: 2 }) : String(r.now ?? '–')
  if (r.status === 'pass' || r.gap == null) return `now ${now}`
  const need = Math.abs(r.gap).toLocaleString('en-IN', { maximumFractionDigits: 2 })
  return `now ${now}, needs to ${r.gap > 0 ? 'rise' : 'fall'} ${need}${r.gap_pct != null ? ` (${Math.abs(r.gap_pct).toFixed(1)}%)` : ''}`
}

function RuleList({ rules }: { rules: RuleResult[] }) {
  const sorted = useMemo(() => [...rules].sort((a, b) => Number(b.must) - Number(a.must)), [rules])
  return (
    <ul className="verdict-checks">
      {sorted.map((r, i) => (
        <li key={i}>
          <SignalIcon s={r.status} />
          <span><b>{r.text.charAt(0).toUpperCase() + r.text.slice(1)}</b>{r.must && <span className="must-tag">must pass</span>}
            <br /><small className="is-muted">{gapText(r)}</small></span>
          <span className="text-xs is-muted measured" title="Weight">×{r.weight}</span>
        </li>))}
    </ul>
  )
}
