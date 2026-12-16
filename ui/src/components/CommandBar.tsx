import type { TmLevels } from './TimeMachine'
import { useEffect, useMemo, useState } from 'react'
import { CommandPalette } from '@astryxdesign/core/CommandPalette'
import type { SearchSource, SearchableItem } from '@astryxdesign/core/Typeahead'
import { Search } from 'lucide-react'
import { api } from '../api'

export type Command = { kind: 'tab'; tab: string } | { kind: 'stock'; symbol: string; action: string; levels?: TmLevels }

// Bloomberg-style short codes after a symbol: "TCS CMP" compares, "TCS BUY" opens a paper buy.
export const CODES: { code: string; action: string; label: string }[] = [
  { code: 'DES', action: 'lookup', label: 'Open in Stock lookup' },
  { code: 'CMP', action: 'compare', label: 'Compare with other stocks' },
  { code: 'SEAS', action: 'season', label: 'Seasonality' },
  { code: 'BUY', action: 'buy', label: 'Paper buy' },
  { code: 'ALRT', action: 'alert', label: 'Set an alert' },
  { code: 'REPLAY', action: 'replay', label: 'Practice on its past chart' },
  { code: 'TIME', action: 'timemachine', label: 'Time Machine: replay a trade 10,000 times' },
]

type Item = SearchableItem<{ group: string; cmd: Command; hint?: string }>

export function CommandBar({ tabs, onCommand }: { tabs: { id: string; label: string }[]; onCommand: (c: Command) => void }) {
  const [open, setOpen] = useState(false)
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const t = e.target as HTMLElement
      const typing = t && (t.tagName === 'INPUT' || t.tagName === 'TEXTAREA' || t.isContentEditable)
      if ((e.key === '/' && !typing) || (e.key.toLowerCase() === 'k' && (e.metaKey || e.ctrlKey))) {
        e.preventDefault(); setOpen(true)
      }
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [])

  const byId = useMemo(() => new Map<string, Command>(), [])
  const source = useMemo<SearchSource<Item>>(() => {
    const tabItems = (q: string): Item[] => tabs
      .filter((t) => !q || t.label.toLowerCase().includes(q.toLowerCase()) || t.id.includes(q.toLowerCase()))
      .map((t) => ({ id: `tab:${t.id}`, label: `Go to ${t.label}`, auxiliaryData: { group: 'Tabs', cmd: { kind: 'tab', tab: t.id } } }))
    const stockItems = (sym: string, code: string | undefined, company = ''): Item[] => CODES
      .filter((c) => !code || c.code.startsWith(code))
      .map((c) => ({ id: `stock:${sym}:${c.action}`, label: `${sym} ${c.code} · ${c.label}${company ? ` · ${company}` : ''}`,
                     auxiliaryData: { group: sym, cmd: { kind: 'stock', symbol: sym, action: c.action } } }))
    const remember = (items: Item[]) => { items.forEach((i) => byId.set(i.id, i.auxiliaryData!.cmd)); return items }
    return {
      bootstrap: () => remember(tabItems('')),
      search: async (query: string) => {
        const q = query.trim()
        const [first, code] = q.toUpperCase().split(/\s+/)
        const out: Item[] = []
        if (first && /^[A-Z0-9&.-]{2,20}$/.test(first)) {
          let hits: { symbol: string; company: string }[] = []
          try { hits = (await api.stocks(first)).slice(0, 4) } catch { hits = [] }
          const exact = hits.find((h) => h.symbol === first)
          if (exact || !hits.length) out.push(...stockItems(first, code, exact?.company))
          if (!code) for (const h of hits.filter((h) => h.symbol !== first).slice(0, 3)) out.push(...stockItems(h.symbol, undefined, h.company).slice(0, 1))
        }
        out.push(...tabItems(q))
        return remember(out)
      },
    }
  }, [tabs, byId])

  return (
    <>
      <button type="button" className="search-trigger" onClick={() => setOpen(true)} aria-label="Search stocks or go to a page">
        <Search className="nav-icon" aria-hidden />
        <span className="search-trigger-text">Search a stock or page</span>
        <kbd>/</kbd>
      </button>
      <CommandPalette isOpen={open} onOpenChange={setOpen} searchSource={source} label="Go to a tab or a stock"
                      emptyBootstrapText="Type a tab, or a symbol then a code: TCS CMP, INFY BUY, HDFCBANK SEAS"
                      onValueChange={(id) => { const c = byId.get(id); if (c) onCommand(c) }} />
    </>
  )
}
