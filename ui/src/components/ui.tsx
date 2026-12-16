/**
 * Shared screen building blocks: every page is built from the same few pieces so the app reads as one product.
 *   PageHeader   title, one line on what the screen is for, as-of facts and actions
 *   StatGrid     the screen's key numbers, each with an optional change and help tip
 *   InfoTip      a small (i) that explains a term on hover or keyboard focus
 *   EmptyGuide   an empty state that says what to do next, step by step
 *   SymbolCell   symbol + company in one table cell, clickable
 *   Spark        a tiny trend line for a stat or a table cell
 */
import { useId, type ReactNode } from 'react'
import { Info, type LucideIcon } from 'lucide-react'

export function PageHeader({ title, eyebrow, description, meta, actions }: {
  title: ReactNode
  eyebrow?: ReactNode
  description?: ReactNode
  meta?: (ReactNode | null | false | undefined)[]
  actions?: ReactNode
}) {
  const items = (meta ?? []).filter(Boolean)
  return (
    <header className="page-head">
      <div className="page-head-text">
        {eyebrow && <span className="page-eyebrow">{eyebrow}</span>}
        <h1 className="page-title">{title}</h1>
        {description && <p className="page-desc">{description}</p>}
        {items.length > 0 && <div className="page-meta">{items.map((m, i) => <span key={i}>{m}</span>)}</div>}
      </div>
      {actions && <div className="page-actions">{actions}</div>}
    </header>
  )
}

export function InfoTip({ text, label = 'What is this?' }: { text: ReactNode; label?: string }) {
  const id = useId()
  return (
    <span className="info-tip" tabIndex={0} role="button" aria-label={label} aria-describedby={id}>
      <Info aria-hidden />
      <span className="info-tip-pop" role="tooltip" id={id}>{text}</span>
    </span>
  )
}

export type Tone = 'ok' | 'bad' | 'warn' | 'cool'

/** A change figure: +2.4% in green, -1.1% in red, 0 in grey. */
export function Delta({ v, d = 1, suffix = '%', title }: { v: number | null | undefined; d?: number; suffix?: string; title?: string }) {
  if (v == null || !Number.isFinite(v)) return null
  const cls = v > 0 ? 'is-ok' : v < 0 ? 'is-bad' : 'is-flat'
  return <span className={`delta ${cls}`} title={title}>{v > 0 ? '+' : ''}{v.toFixed(d)}{suffix}</span>
}

export function Stat({ label, value, sub, delta, tip, tone, valueClass = '', spark, large }: {
  label: ReactNode
  value: ReactNode
  sub?: ReactNode
  delta?: ReactNode
  tip?: ReactNode
  tone?: Tone
  valueClass?: string
  spark?: number[]
  large?: boolean
}) {
  return (
    <div className={`stat ${tone ? `tone-${tone}` : ''}`}>
      <div className="stat-label">{label}{tip && <InfoTip text={tip} />}</div>
      <div className={`stat-value ${large ? 'is-lg' : ''} ${valueClass}`}>{value}</div>
      {(sub || delta) && <div className="stat-sub">{delta}{sub && <span>{sub}</span>}</div>}
      {spark && spark.length > 1 && <Spark values={spark} className="stat-spark" />}
    </div>
  )
}

export function StatGrid({ children, label, flush, className = '' }: { children: ReactNode; label?: string; flush?: boolean; className?: string }) {
  return <section className={`stat-grid ${flush ? 'is-flush' : ''} ${className}`} aria-label={label}>{children}</section>
}

export function Spark({ values, className = '', height = 26, width = 72 }: { values: number[]; className?: string; height?: number; width?: number }) {
  const v = values.filter((x) => Number.isFinite(x))
  if (v.length < 2) return null
  const lo = Math.min(...v), hi = Math.max(...v), span = hi - lo || 1
  const pts = v.map((x, i) => `${(i / (v.length - 1)) * width},${height - 2 - ((x - lo) / span) * (height - 4)}`).join(' ')
  const up = v[v.length - 1] >= v[0]
  return (
    <svg className={className} viewBox={`0 0 ${width} ${height}`} preserveAspectRatio="none" aria-hidden>
      <polyline points={pts} fill="none" stroke={up ? 'var(--color-ok)' : 'var(--color-bad)'} strokeWidth={1.5} vectorEffect="non-scaling-stroke" />
    </svg>
  )
}

export function EmptyGuide({ icon: Icon, title, text, steps, action }: {
  icon?: LucideIcon
  title: ReactNode
  text?: ReactNode
  steps?: ReactNode[]
  action?: ReactNode
}) {
  return (
    <div className="empty-guide">
      {Icon && <span className="empty-guide-icon"><Icon aria-hidden /></span>}
      <div className="empty-guide-title">{title}</div>
      {text && <p className="empty-guide-text">{text}</p>}
      {steps && steps.length > 0 && <ol className="empty-steps">{steps.map((s, i) => <li key={i}><span>{s}</span></li>)}</ol>}
      {action && <div className="flex flex-wrap gap-2 pt-1">{action}</div>}
    </div>
  )
}

export function SymbolCell({ symbol, name, onOpen }: { symbol: string; name?: string | null; onOpen?: (s: string) => void }) {
  return (
    <span className="cell-sym">
      {onOpen ? <button type="button" className="link-sym" onClick={() => onOpen(symbol)}>{symbol}</button> : <b>{symbol}</b>}
      {name && <small title={name}>{name}</small>}
    </span>
  )
}

/** A 0-100 (or 0-max) value with a small bar, for scores and ratings in tables. */
export function BarCell({ value, max = 100, tone }: { value: number | null | undefined; max?: number; tone?: Tone }) {
  if (value == null) return <span className="is-muted">–</span>
  const w = Math.max(0, Math.min(100, (value / max) * 100))
  const color = tone === 'ok' ? 'var(--color-ok)' : tone === 'bad' ? 'var(--color-bad)' : tone === 'warn' ? 'var(--color-amber)' : 'var(--color-accent)'
  return (
    <span className="cell-bar">
      <span className="num font-semibold">{Math.round(value)}</span>
      <span className="cell-bar-track"><span className="cell-bar-fill" style={{ width: `${w}%`, background: color }} /></span>
    </span>
  )
}
