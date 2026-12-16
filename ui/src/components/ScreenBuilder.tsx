// Filter builder for the Screener: pick a field, a test (>=, <=, >, <, crosses above/below, or
// yes/no) and a number or another field. Same rules as screener/custom.py check(), so a screen
// built here saves without errors.
import { Selector } from '@astryxdesign/core/Selector'
import { TextInput } from '@astryxdesign/core/TextInput'
import { Button } from '@astryxdesign/core/Button'
import { IconButton } from '@astryxdesign/core/IconButton'
import { X } from 'lucide-react'
import type { ScreenCondition, ScreenOp, ScreenRow } from '../api'
import type { ScreenField } from '../api2'

const NUM_OPS: { value: ScreenOp; label: string }[] = [
  { value: '>=', label: 'at least' }, { value: '<=', label: 'at most' },
  { value: '>', label: 'above' }, { value: '<', label: 'below' },
  { value: 'crosses_above', label: 'crosses above' }, { value: 'crosses_below', label: 'crosses below' },
]
const NUMBER = '__number__'
const GROUPS = ['Price and indicators', 'Weekly', 'Candles', 'Delivery', 'Company numbers']

/** Field options grouped into sections (price, weekly, candles, delivery, company numbers). */
function grouped(fields: ScreenField[]) {
  const by = new Map<string, ScreenField[]>()
  for (const f of fields) {
    const g = f.group ?? 'Price and indicators'
    by.set(g, [...(by.get(g) ?? []), f])
  }
  const order = [...GROUPS, ...[...by.keys()].filter((g) => !GROUPS.includes(g))]
  return order.filter((g) => by.has(g)).map((g) => ({
    type: 'section' as const, title: g, options: by.get(g)!.map((f) => ({ value: f.id, label: f.label })),
  }))
}

/** Does one row pass one condition? Mirrors screener/engine.condition_mask. */
export function passes(r: ScreenRow, c: ScreenCondition): boolean {
  const v = r[c.field]
  if (v === null || v === undefined) return false
  const other = (k: string) => r[k] as number | null | undefined
  if (c.op === 'crosses_above' || c.op === 'crosses_below') {
    const pv = other(`p_${c.field}`)
    const b = typeof c.value === 'string' ? other(c.value) : (c.value as number)
    const pb = typeof c.value === 'string' ? other(`p_${c.value}`) : (c.value as number)
    if (pv == null || b == null || pb == null) return false
    return c.op === 'crosses_above' ? (v as number) > b && pv <= pb : (v as number) < b && pv >= pb
  }
  if (c.op === '==') return v === c.value
  const b = typeof c.value === 'string' ? other(c.value) : (c.value as number)
  if (b == null) return false
  const a = v as number
  if (c.op === '>=') return a >= b
  if (c.op === '<=') return a <= b
  if (c.op === '>') return a > b
  return a < b
}

export function describe(c: ScreenCondition, fields: Record<string, ScreenField>): string {
  const name = (k: string) => fields[k]?.label ?? k
  if (c.op === '==') return `${name(c.field)}: ${c.value ? 'yes' : 'no'}`
  const op = NUM_OPS.find((o) => o.value === c.op)?.label ?? c.op
  return `${name(c.field)} ${op} ${typeof c.value === 'string' ? name(c.value) : String(c.value)}`
}

/** True when the condition is complete enough to apply. */
export function ready(c: ScreenCondition): boolean {
  if (c.op === '==') return typeof c.value === 'boolean'
  if (typeof c.value === 'number') return Number.isFinite(c.value)
  return typeof c.value === 'string' && c.value.length > 0
}

export function FilterRow({ cond, fields, onChange, onRemove }: {
  cond: ScreenCondition; fields: ScreenField[]; onChange: (c: ScreenCondition) => void; onRemove: () => void
}) {
  const byId = Object.fromEntries(fields.map((f) => [f.id, f]))
  const field = byId[cond.field]
  const isBool = field?.kind === 'bool'
  const crossing = cond.op.startsWith('crosses')
  const against = typeof cond.value === 'string' ? cond.value : NUMBER
  const numFields = fields.filter((f) => f.kind === 'num' && f.id !== cond.field && (!crossing || f.crossable))

  const setField = (id: string) => {
    const f = byId[id]
    if (!f) return
    if (f.kind === 'bool') onChange({ field: id, op: '==', value: true })
    else onChange({ field: id, op: cond.op === '==' || (cond.op.startsWith('crosses') && !f.crossable) ? '>=' : cond.op,
                    value: typeof cond.value === 'number' ? cond.value : NaN })
  }
  const setOp = (op: ScreenOp) => {
    let value = cond.value
    if (op.startsWith('crosses') && typeof value === 'string' && !byId[value]?.crossable) value = NaN
    onChange({ ...cond, op, value })
  }
  return (
    <div className="screen-filter">
      <Selector label="Field" isLabelHidden size="sm" width={250} hasSearch value={cond.field} onChange={(v) => v && setField(v)}
                options={grouped(fields)} />
      {isBool ? (
        <Selector label="Test" isLabelHidden size="sm" width={110} value={cond.value ? 'yes' : 'no'}
                  onChange={(v) => onChange({ ...cond, op: '==', value: v === 'yes' })}
                  options={[{ value: 'yes', label: 'is yes' }, { value: 'no', label: 'is no' }]} />
      ) : (
        <>
          <Selector label="Test" isLabelHidden size="sm" width={140} value={cond.op} onChange={(v) => v && setOp(v as ScreenOp)}
                    options={NUM_OPS.map((o) => ({ ...o, disabled: o.value.startsWith('crosses') && !field?.crossable }))} />
          <Selector label="Compare with" isLabelHidden size="sm" width={210} hasSearch value={against}
                    onChange={(v) => onChange({ ...cond, value: !v || v === NUMBER ? NaN : v })}
                    options={[{ value: NUMBER, label: 'a number' }, ...grouped(numFields)]} />
          {against === NUMBER && (
            <TextInput label="Number" isLabelHidden size="sm" width={100} placeholder="number"
                       value={typeof cond.value === 'number' && Number.isFinite(cond.value) ? String(cond.value) : ''}
                       onChange={(v) => onChange({ ...cond, value: v.trim() === '' ? NaN : Number(v) })} />
          )}
        </>
      )}
      <IconButton label="Remove filter" icon={<X size={14} />} variant="ghost" size="sm" onClick={onRemove} />
    </div>
  )
}

export function AddFilter({ fields, onAdd }: { fields: ScreenField[]; onAdd: (c: ScreenCondition) => void }) {
  return <Button label="Add filter" size="sm" variant="secondary" isDisabled={!fields.length}
                 onClick={() => onAdd({ field: 'rsi14', op: '>=', value: NaN })} />
}

/** CSV of the rows with the given columns, downloaded in the browser (nothing is sent anywhere). */
export function downloadCsv(rows: ScreenRow[], cols: string[], name: string) {
  const cell = (v: unknown) => {
    if (v === null || v === undefined) return ''
    const s = typeof v === 'number' ? String(Math.round(v * 10000) / 10000) : String(v)
    return /[",\n]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s
  }
  const text = [cols.join(','), ...rows.map((r) => cols.map((c) => cell(r[c])).join(','))].join('\n')
  const url = URL.createObjectURL(new Blob([text], { type: 'text/csv' }))
  const a = document.createElement('a')
  a.href = url
  a.download = `${name}.csv`
  a.click()
  URL.revokeObjectURL(url)
}

export function slug(label: string): string {
  const s = label.toLowerCase().replace(/[^a-z0-9]+/g, '_').replace(/^_+|_+$/g, '').slice(0, 40)
  return s.length >= 2 ? s : `my_screen_${Date.now() % 100000}`
}
