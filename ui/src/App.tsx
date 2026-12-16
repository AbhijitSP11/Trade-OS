import { useCallback, useEffect, useState } from 'react'
import { TopNav, TopNavHeading } from '@astryxdesign/core/TopNav'
import { Tab, TabList } from '@astryxdesign/core/TabList'
import { Token } from '@astryxdesign/core/Token'
import { api, type DataStatus, type ReportListItem, type Settings } from './api'
import { useUrlState } from './useUrlState'
import { Results } from './pages/Results'
import { Run } from './pages/Run'
import { Data } from './pages/Data'
import { Quality } from './pages/Quality'
import { Lookup } from './pages/Lookup'
import { Portfolio } from './pages/Portfolio'
import { Screener } from './pages/Screener'
import { Sectors } from './pages/Sectors'
import { Radar } from './pages/Radar'
import { Watchlist } from './pages/Watchlist'
import { Journal } from './pages/Journal'
import { Patterns } from './pages/Patterns'
import { YouTube } from './pages/YouTube'
import { Inbox } from './pages/Inbox'
import { Paper } from './pages/Paper'
import { Market } from './pages/Market'
import { Explore } from './pages/Explore'
import { Practice } from './pages/Practice'
import { CommandBar, type Command } from './components/CommandBar'
import { api2 } from './api2'

const TABS = [
  { id: 'inbox', label: 'Inbox' }, { id: 'paper', label: 'Paper desk' }, { id: 'market', label: 'Market' },
  { id: 'results', label: 'Results' }, { id: 'run', label: 'Run' }, { id: 'watchlist', label: 'Watchlist' },
  { id: 'journal', label: 'Journal' }, { id: 'youtube', label: 'YouTube' }, { id: 'portfolio', label: 'Portfolio' },
  { id: 'screener', label: 'Screener' }, { id: 'sectors', label: 'Sectors' }, { id: 'patterns', label: 'Patterns' },
  { id: 'radar', label: 'Radar' }, { id: 'explore', label: 'Explore' }, { id: 'practice', label: 'Practice' },
  { id: 'stock', label: 'Stock lookup' }, { id: 'quality', label: 'Data quality' }, { id: 'data', label: 'Setup' },
]

function setParam(key: string, value: string) {
  const params = new URLSearchParams(window.location.search)
  params.set(key, value)
  window.history.replaceState(null, '', `?${params.toString()}`)
}

export default function App() {
  const [tab, setTab] = useUrlState('tab', 'results')
  const [report, setReport] = useUrlState('report', '')
  const [stock, setStock] = useUrlState('stock', '')
  const [reports, setReports] = useState<ReportListItem[] | null>(null)
  const [status, setStatus] = useState<DataStatus | null>(null)
  const [settings, setSettings] = useState<Settings | null>(null)
  const [serverError, setServerError] = useState<string | null>(null)
  const [unread, setUnread] = useState(0)
  const [ctx, setCtx] = useState({ symbol: '', nav: 0 })
  const loadUnread = useCallback(() => { api2.inbox().then((i) => setUnread(i.unread)).catch(() => {}) }, [])
  useEffect(() => { loadUnread() }, [loadUnread, tab])

  const onCommand = useCallback((c: Command) => {
    if (c.kind === 'tab') { setTab(c.tab); return }
    const sym = c.symbol
    const go: Record<string, () => void> = {
      lookup: () => { setStock(sym); setTab('stock') },
      compare: () => { setParam('explore', 'compare'); setParam('cmp', sym); setTab('explore') },
      season: () => { setParam('explore', 'season'); setTab('explore') },
      buy: () => setTab('paper'),
      alert: () => setTab('inbox'),
      replay: () => setTab('practice'),
    }
    setCtx((x) => ({ symbol: sym, nav: x.nav + 1 }))
    go[c.action]?.()
  }, [setTab, setStock])

  const refresh = useCallback(async () => {
    try {
      const [list, st, cfg] = await Promise.all([api.reports(), api.status(), api.settings()])
      setReports(list); setStatus(st); setSettings(cfg); setServerError(null)
      return list
    } catch (e) {
      setServerError(String(e))
      return null
    }
  }, [])

  useEffect(() => { refresh() }, [refresh])

  // Pick up new reports and data (a CLI run, or a restarted API) when you come back to the tab.
  useEffect(() => {
    const onFocus = () => { refresh() }
    window.addEventListener('focus', onFocus)
    return () => window.removeEventListener('focus', onFocus)
  }, [refresh])

  const open = (s: string) => { setStock(s); setTab('stock') }
  const selected = report || reports?.[0]?.id || null
  const canRunReal = !!status && status.price_symbols > 0 && status.constituents > 0

  return (
    <div className="min-h-full">
      <div className="topbar">
        <div className="shell">
          <TopNav
            label="Trade OS"
            heading={<TopNavHeading heading="Trade OS" />}
            centerContent={
              <TabList value={tab} onChange={setTab} aria-label="Sections">
                {TABS.map((t) => <Tab key={t.id} value={t.id} label={t.id === 'inbox' && unread ? `Inbox (${unread})` : t.label} />)}
              </TabList>
            }
            endContent={<span className="flex items-center gap-2"><CommandBar tabs={TABS} onCommand={onCommand} />
              <Token label="Paper only" size="sm" color="yellow" description="Trade OS never places a real order" /></span>}
          />
        </div>
      </div>

      <main className="shell py-6">
        {tab === 'results' && (
          <Results reports={reports} reportsError={serverError} selected={selected} onSelect={setReport}
                   settings={settings} onGoRun={() => setTab('run')} />
        )}
        {tab === 'run' && (
          <Run canRunReal={canRunReal} onDone={async (id) => { await refresh(); setReport(id); setTab('results') }} />
        )}
        {tab === 'watchlist' && <Watchlist onOpenStock={(s) => { setStock(s); setTab('stock') }} />}
        {tab === 'journal' && <Journal onOpenStock={(s) => { setStock(s); setTab('stock') }} />}
        {tab === 'portfolio' && <Portfolio onOpenStock={(s) => { setStock(s); setTab('stock') }} />}
        {tab === 'screener' && <Screener onOpenStock={(s) => { setStock(s); setTab('stock') }} />}
        {tab === 'sectors' && <Sectors onOpenStock={(s) => { setStock(s); setTab('stock') }} />}
        {tab === 'youtube' && <YouTube onOpenStock={(s) => { setStock(s); setTab('stock') }} />}
        {tab === 'patterns' && <Patterns onOpenStock={(s) => { setStock(s); setTab('stock') }} />}
        {tab === 'radar' && <Radar onOpenStock={(s) => { setStock(s); setTab('stock') }} onPaperBuy={(s) => onCommand({ kind: 'stock', symbol: s, action: 'buy' })} />}
        {tab === 'stock' && <Lookup symbol={stock} onSymbol={setStock} />}
        {tab === 'inbox' && <Inbox key={ctx.nav} initialSymbol={ctx.symbol} onOpenStock={open} onChange={loadUnread} />}
        {tab === 'paper' && <Paper key={ctx.nav} initialSymbol={ctx.symbol} onOpenStock={open} />}
        {tab === 'market' && <Market onOpenStock={open} />}
        {tab === 'explore' && <Explore key={ctx.nav} initialSymbol={ctx.symbol} onOpenStock={open} />}
        {tab === 'practice' && <Practice key={ctx.nav} initialSymbol={ctx.symbol} />}
        {tab === 'quality' && <Quality />}
        {tab === 'data' && <Data status={status} error={serverError} />}
      </main>

      <footer className="shell pb-8 text-sm is-muted">
        Simulation only. Trade OS places no real orders and is not investment advice.
      </footer>
    </div>
  )
}
