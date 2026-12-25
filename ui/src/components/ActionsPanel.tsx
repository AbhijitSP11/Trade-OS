import { useCallback, useEffect, useState } from 'react'
import { Button } from '@astryxdesign/core/Button'
import { Selector } from '@astryxdesign/core/Selector'
import { TextInput } from '@astryxdesign/core/TextInput'
import { api2, type ActionEntry, type ActionsData } from '../api2'
import { fmtDate } from '../format'
import { Panel } from './Panel'

const KINDS = [
  { value: 'rights', label: 'Rights issue', ratio: 'New shares taken per share held', amount: 'Price paid per new share' },
  { value: 'merger', label: 'Merger', ratio: 'New shares per old share', amount: 'Cash per old share, if any', other: true },
  { value: 'demerger', label: 'Demerger', ratio: 'New shares per share held', cost: true, other: true },
  { value: 'shares', label: 'Split or bonus', ratio: 'Shares after per share before' },
  { value: 'dividend', label: 'Dividend', amount: 'Rupees per share' },
  { value: 'real', label: 'It was a real fall' },
] as const

const said = (e: ActionEntry) => [KINDS.find((k) => k.value === e.kind)?.label ?? e.kind, e.ratio != null && `${e.ratio} for 1`, e.new_symbol && `into ${e.new_symbol}`,
  e.amount ? `Rs ${e.amount}` : false, e.cost_pct != null && `${e.cost_pct}% of the cost`].filter(Boolean).join(', ')

/** Splits, dividends and the like for the stocks you hold, and the form for what no list says. */
export function ActionsPanel({ symbols, onChange }: { symbols: string[]; onChange: () => void }) {
  const [d, setD] = useState<ActionsData | null>(null)
  const [kind, setKind] = useState<string>('demerger')
  const [f, setF] = useState<Record<string, string>>({})
  const [msg, setMsg] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const key = symbols.join(',')
  const load = useCallback(() => { api2.actions(key ? key.split(',') : []).then(setD).catch((e) => setMsg(String(e))) }, [key])
  useEffect(load, [load])
  const k = KINDS.find((x) => x.value === kind)!
  const field = (name: string, label: string, width = 210, placeholder = '') => (
    <TextInput label={label} value={f[name] ?? ''} onChange={(v) => setF((x) => ({ ...x, [name]: v }))} width={width} size="sm" placeholder={placeholder} />
  )
  const run = async (fn: () => Promise<unknown>, done?: () => void) => {
    setBusy(true); setMsg(null)
    try { await fn(); done?.(); load(); onChange() } catch (e) { setMsg(String(e).replace(/^Error: /, '')) } finally { setBusy(false) }
  }
  const num = (v?: string) => (v?.trim() ? Number(v) : null)
  const save = () => run(() => api2.addAction({ kind, symbol: f.symbol ?? '', ex_date: (f.ex_date ?? '').trim(), source: f.source ?? '',
    ratio: 'ratio' in k ? num(f.ratio) : null, amount: 'amount' in k ? num(f.amount) : null, cost_pct: 'cost' in k ? num(f.cost_pct) : null,
    new_symbol: 'other' in k ? f.new_symbol ?? '' : null }), () => setF({}))
  const unclear = (d?.listed ?? []).filter((r) => r.problem)
  return (
    <Panel title="Splits, dividends, rights and mergers" note="What changed your shares besides buying and selling">
      <div className="space-y-4 text-sm">
        {unclear.length > 0 && (
          <div>
            <div className="font-medium">Listed, but not used until you enter it</div>
            <ul className="mt-1 space-y-1">{unclear.map((r) => <li key={`${r.symbol}${r.ex_date}${r.kind}`}>{r.symbol}, {fmtDate(r.ex_date)}: {r.problem}</li>)}</ul>
          </div>
        )}
        {(d?.entered.length ?? 0) > 0 && (
          <ul className="space-y-1">
            {d!.entered.map((e) => (
              <li key={e.id} className="flex flex-wrap items-center gap-3">
                <span className="font-medium">{e.symbol}</span><span>{fmtDate(e.ex_date)}: {said(e)}</span><span className="is-muted">from {e.source}</span>
                <Button label="Take back" size="sm" variant="secondary" isDisabled={busy} onClick={() => run(() => api2.dropAction(e.id))} />
              </li>
            ))}
          </ul>
        )}
        <div className="flex flex-wrap items-end gap-3">
          <Selector label="What happened" size="sm" width={170} value={kind} onChange={(v) => setKind(v ?? 'demerger')} options={KINDS.map(({ value, label }) => ({ value, label }))} />
          {field('symbol', 'Stock', 120)}
          {field('ex_date', 'Ex-date', 130, 'YYYY-MM-DD')}
          {'ratio' in k && field('ratio', k.ratio)}
          {'other' in k && field('new_symbol', 'Symbol of the new share', 170)}
          {'cost' in k && field('cost_pct', 'Percent of cost to the new share', 210)}
          {'amount' in k && field('amount', k.amount, 200)}
          {field('source', 'Where you know it from', 220, "e.g. the company's letter")}
          <Button label="Save" size="sm" variant="primary" isDisabled={busy} onClick={save} />
        </div>
        <p className="is-muted">Used for your portfolio and the paper desk. Your statement itself is never changed.</p>
        {msg && <p className="is-bad">{msg}</p>}
      </div>
    </Panel>
  )
}
