import { Token } from '@astryxdesign/core/Token'
import type { CheckItem } from '../api'

const TOKEN: Record<CheckItem['status'], { label: string; color: 'green' | 'yellow' | 'red' | 'gray' }> = {
  pass: { label: 'Pass', color: 'green' },
  warn: { label: 'Check', color: 'yellow' },
  fail: { label: 'Fail', color: 'red' },
  info: { label: 'Note', color: 'gray' },
}

export function Checklist({ items }: { items: CheckItem[] }) {
  return (
    <ul className="divide-y divide-[var(--color-rule)]">
      {items.map((i) => (
        <li key={i.id} className="grid grid-cols-[64px_minmax(0,220px)_minmax(0,1fr)] items-baseline gap-3 py-2">
          <Token label={TOKEN[i.status].label} size="sm" color={TOKEN[i.status].color} />
          <span className="font-medium">{i.label}</span>
          <span className="text-sm is-muted">{i.detail}</span>
        </li>
      ))}
    </ul>
  )
}

export function checklistNote(items: CheckItem[]): string {
  const n = (s: CheckItem['status']) => items.filter((i) => i.status === s).length
  const parts = [`${n('pass')} pass`]
  if (n('warn')) parts.push(`${n('warn')} to check`)
  if (n('fail')) parts.push(`${n('fail')} fail`)
  return parts.join(' · ')
}
