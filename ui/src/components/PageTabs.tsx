import { useEffect, type ReactNode } from 'react'

export type PageTab<T extends string> = { id: T; label: string; count?: number | null; tone?: 'bad' | 'warn' }

/** Section navigation for a page with several parts: sticks under the top bar, scrolls sideways on a phone. */
export function PageTabs<T extends string>({ tabs, value, onChange, label, end }: {
  tabs: PageTab<T>[]; value: T; onChange: (id: T) => void; label: string; end?: ReactNode
}) {
  // Stick right under the top bar, whose height changes when the phone tab strip shows.
  useEffect(() => {
    const bar = document.querySelector('.topbar')
    if (!bar) return
    const set = () => document.documentElement.style.setProperty('--topbar-h', `${bar.getBoundingClientRect().height}px`)
    const ro = new ResizeObserver(set)
    ro.observe(bar); set()
    return () => ro.disconnect()
  }, [])
  return (
    <div className="page-tabs">
      <div className="page-tabs-row" role="tablist" aria-label={label}>
        {tabs.map((t) => (
          <button key={t.id} type="button" role="tab" aria-selected={t.id === value}
                  className={`page-tab ${t.id === value ? 'is-active' : ''}`} onClick={() => onChange(t.id)}>
            {t.label}
            {t.count != null && <span className={`page-tab-count ${t.tone ? `is-${t.tone}` : ''}`}>{t.count}</span>}
          </button>
        ))}
      </div>
      {end && <div className="page-tabs-end">{end}</div>}
    </div>
  )
}
