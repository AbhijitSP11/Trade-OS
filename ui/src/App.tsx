import { useCallback, useEffect, useState } from 'react'
import { Tab, TabList } from '@astryxdesign/core/TabList'
import { SideNav, SideNavHeading, SideNavItem, SideNavSection } from '@astryxdesign/core/SideNav'
import {
  Inbox as InboxIcon, Wallet, Activity, LineChart, Play, Star, NotebookPen, TvMinimalPlay, Briefcase, Filter, LayoutGrid,
  CandlestickChart, Radar as RadarIcon, Compass, FileSearch, GraduationCap, Search, ShieldCheck, History, Settings2, Moon, Sun, Newspaper, type LucideIcon,
} from 'lucide-react'
import type { ColorMode } from './useColorMode'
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
import { News } from './pages/News'
import { Paper } from './pages/Paper'
import { Market } from './pages/Market'
import { Explore } from './pages/Explore'
import { TopProgress } from './components/TopProgress'
import { TimeMachinePage } from './pages/TimeMachinePage'
import type { TmLevels } from './components/TimeMachine'
import { Practice } from './pages/Practice'
import { DeepResearch } from './pages/DeepResearch'
import { CommandBar, type Command } from './components/CommandBar'
import { api2, type SystemStatus } from './api2'
import { fmtDate } from './format'

type NavTab = { id: string; label: string; icon: LucideIcon }
const NAV: { title: string; tabs: NavTab[] }[] = [
  { title: 'Today', tabs: [
    { id: 'inbox', label: 'Inbox', icon: InboxIcon }, { id: 'market', label: 'Market', icon: Activity },
    { id: 'paper', label: 'Paper desk', icon: Wallet }, { id: 'portfolio', label: 'Portfolio', icon: Briefcase },
  ] },
  { title: 'Research', tabs: [
    { id: 'watchlist', label: 'Watchlist', icon: Star }, { id: 'news', label: 'News', icon: Newspaper }, { id: 'screener', label: 'Screener', icon: Filter },
    { id: 'radar', label: 'Radar', icon: RadarIcon }, { id: 'sectors', label: 'Sectors', icon: LayoutGrid },
    { id: 'patterns', label: 'Patterns', icon: CandlestickChart }, { id: 'explore', label: 'Explore', icon: Compass },
    { id: 'timemachine', label: 'Time Machine', icon: History },
    { id: 'stock', label: 'Stock lookup', icon: Search }, { id: 'deep', label: 'Deep research', icon: FileSearch },
  ] },
  { title: 'Strategy', tabs: [
    { id: 'results', label: 'Backtest results', icon: LineChart }, { id: 'run', label: 'Run a backtest', icon: Play },
    { id: 'journal', label: 'Journal', icon: NotebookPen }, { id: 'practice', label: 'Practice', icon: GraduationCap },
  ] },
  { title: 'Sources', tabs: [
    { id: 'youtube', label: 'YouTube', icon: TvMinimalPlay }, { id: 'quality', label: 'Data quality', icon: ShieldCheck },
    { id: 'data', label: 'Setup', icon: Settings2 },
  ] },
]
const TABS = NAV.flatMap((g) => g.tabs)

function setParam(key: string, value: string) {
  const params = new URLSearchParams(window.location.search)
  params.set(key, value)
  window.history.replaceState(null, '', `?${params.toString()}`)
}

export default function App({ mode, onToggleMode }: { mode: ColorMode; onToggleMode: () => void }) {
  const [tab, setTab] = useUrlState('tab', 'results')
  const [report, setReport] = useUrlState('report', '')
  const [stock, setStock] = useUrlState('stock', '')
  const [reports, setReports] = useState<ReportListItem[] | null>(null)
  const [status, setStatus] = useState<DataStatus | null>(null)
  const [settings, setSettings] = useState<Settings | null>(null)
  const [serverError, setServerError] = useState<string | null>(null)
  const [unread, setUnread] = useState(0)
  const [system, setSystem] = useState<SystemStatus | null>(null)
  const [ctx, setCtx] = useState<{ symbol: string; nav: number; levels?: TmLevels }>({ symbol: '', nav: 0 })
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
      timemachine: () => setTab('timemachine'),
    }
    setCtx((x) => ({ symbol: sym, nav: x.nav + 1, levels: c.levels }))
    go[c.action]?.()
  }, [setTab, setStock])

  const refresh = useCallback(async () => {
    try {
      const [list, st, cfg] = await Promise.all([api.reports(), api.status(), api.settings()])
      setReports(list); setStatus(st); setSettings(cfg); setServerError(null)
      api2.system().then(setSystem).catch(() => setSystem(null))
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
  // Patterns tab > Same setup: from a stock's date range, or a saved card ("card:<id>").
  const openSetup = (s: string, start: string, end: string) => {
    const p = new URLSearchParams(window.location.search)
    p.set('psec', 'setups')
    if (s.startsWith('card:')) { p.set('scard', s.slice(5)); p.delete('ssym') } else { p.set('ssym', s); p.set('sfrom', start); p.set('sto', end); p.delete('scard') }
    window.history.pushState(null, '', `?${p.toString()}`)
    setTab('patterns')
  }
  const selected = report || reports?.[0]?.id || null
  const canRunReal = !!status && status.price_symbols > 0 && status.constituents > 0

  const current = TABS.find((t) => t.id === tab) ?? TABS[0]
  const section = NAV.find((g) => g.tabs.some((t) => t.id === current.id))?.title
  const label = (t: NavTab) => t.id === 'inbox' && unread ? `Inbox (${unread})` : t.label

  return (
    <div className="app">
      <aside className="sidebar">
        <SideNav header={<SideNavHeading heading="Trade OS" subheading="Swing research desk"
                                         icon={<span className="brand-mark"><CandlestickChart className="nav-icon" aria-hidden /></span>} />}>
          {NAV.map((g) => (
            <SideNavSection key={g.title} title={g.title}>
              {g.tabs.map((t) => (
                <SideNavItem key={t.id} label={t.label} icon={<t.icon className="nav-icon" aria-hidden />}
                             isSelected={t.id === current.id} onClick={() => setTab(t.id)}
                             endContent={t.id === 'inbox' && unread ? <span className="nav-count">{unread}</span> : undefined} />
              ))}
            </SideNavSection>
          ))}
        </SideNav>
      </aside>

      <div className="app-main">
      <header className="topbar">
        <TopProgress />
        <div className="shell topbar-row">
          <nav className="crumbs" aria-label="Breadcrumb">
            {section && <><span>{section}</span><span aria-hidden className="crumb-sep">/</span></>}
            <span className="crumb-current" aria-current="page">{current.label}</span>
          </nav>
          <div className="flex items-center gap-2">
            <CommandBar tabs={TABS} onCommand={onCommand} />
            <button type="button" className="icon-btn" onClick={onToggleMode}
                    aria-label={mode === 'dark' ? 'Switch to light theme' : 'Switch to dark theme'}
                    title={mode === 'dark' ? 'Light theme' : 'Dark theme'}>
              {mode === 'dark' ? <Sun className="nav-icon" aria-hidden /> : <Moon className="nav-icon" aria-hidden />}
            </button>
            <DataFreshness status={status} system={system} error={serverError} onOpen={() => setTab('quality')} />
            <span className="paper-badge" title="Trade OS never places a real order">Paper only</span>
          </div>
        </div>
        <div className="mobile-tabs shell">
          <TabList value={current.id} onChange={setTab} aria-label="Sections">
            {TABS.map((t) => <Tab key={t.id} value={t.id} label={label(t)} />)}
          </TabList>
        </div>
      </header>

      <main className="shell py-6">
        {tab === 'results' && (
          <Results reports={reports} reportsError={serverError} selected={selected} onSelect={setReport}
                   settings={settings} onGoRun={() => setTab('run')} />
        )}
        {tab === 'run' && (
          <Run canRunReal={canRunReal} onDone={async (id) => { await refresh(); setReport(id); setTab('results') }} />
        )}
        {tab === 'watchlist' && <Watchlist onOpenStock={(s) => { setStock(s); setTab('stock') }} />}
        {tab === 'journal' && <Journal onOpenStock={(s) => { setStock(s); setTab('stock') }} onSetup={openSetup} />}
        {tab === 'portfolio' && <Portfolio onOpenStock={(s) => { setStock(s); setTab('stock') }} />}
        {tab === 'screener' && <Screener onOpenStock={(s) => { setStock(s); setTab('stock') }} />}
        {tab === 'sectors' && <Sectors onOpenStock={(s) => { setStock(s); setTab('stock') }} />}
        {tab === 'youtube' && <YouTube onOpenStock={(s) => { setStock(s); setTab('stock') }} />}
        {tab === 'patterns' && <Patterns onOpenStock={(s) => { setStock(s); setTab('stock') }} />}
        {tab === 'radar' && <Radar onOpenStock={(s) => { setStock(s); setTab('stock') }} onPaperBuy={(s) => onCommand({ kind: 'stock', symbol: s, action: 'buy' })}
                                     onTimeMachine={(s, levels) => onCommand({ kind: 'stock', symbol: s, action: 'timemachine', levels })} />}
        {tab === 'stock' && <Lookup symbol={stock} onSymbol={setStock} onSetup={openSetup} onDeepResearch={(s) => { setCtx((x) => ({ symbol: s, nav: x.nav + 1 })); setTab('deep') }} />}
        {tab === 'deep' && <DeepResearch key={ctx.nav} initialSymbol={ctx.symbol || undefined} onOpenStock={open} />}
        {tab === 'news' && <News key={ctx.nav} initialSymbol={ctx.symbol} onOpenStock={open} />}
        {tab === 'inbox' && <Inbox key={ctx.nav} initialSymbol={ctx.symbol} onOpenStock={open} onChange={loadUnread} />}
        {tab === 'paper' && <Paper key={ctx.nav} initialSymbol={ctx.symbol} onOpenStock={open} />}
        {tab === 'market' && <Market onOpenStock={open} />}
        {tab === 'explore' && <Explore key={ctx.nav} initialSymbol={ctx.symbol} onOpenStock={open} />}
        {tab === 'timemachine' && <TimeMachinePage key={ctx.nav} initialSymbol={ctx.symbol} levels={ctx.levels} onOpenStock={open} />}
        {tab === 'practice' && <Practice key={ctx.nav} initialSymbol={ctx.symbol} />}
        {tab === 'quality' && <Quality />}
        {tab === 'data' && <Data status={status} error={serverError} />}
      </main>

      <footer className="shell pb-8 mt-auto text-xs is-muted">
        Simulation only. Trade OS places no real orders and is not investment advice.
        {' '}Charts by <a className="link" href="https://www.tradingview.com/" target="_blank" rel="noopener noreferrer">TradingView</a> Lightweight Charts.
      </footer>
      </div>
    </div>
  )
}

/** Top bar pill: how current the stored prices are, so every screen's numbers can be trusted at a glance. */
function DataFreshness({ status, system, error, onOpen }: { status: DataStatus | null; system: SystemStatus | null; error: string | null; onOpen: () => void }) {
  if (error) return <span className="fresh-pill"><span className="status-dot is-bad" />API offline</span>
  if (!status) return null
  const last = status.eod_last_date ?? status.price_last_date
  // The server compares prices with NSE's calendar, and counts every other fault too.
  const broken = system?.checks.filter((c) => c.state === 'bad') ?? []
  const tone = !system ? '' : broken.length ? 'is-bad' : system.warn ? 'is-warn' : 'is-ok'
  const title = broken.length ? `${broken.map((c) => `${c.label}: ${c.detail}`).join('\n')}\nClick for Data quality.`
    : last ? `Prices to ${fmtDate(last)}. Click for Data quality.` : 'No prices stored yet. Click for Data quality.'
  return (
    <button type="button" className="fresh-pill" onClick={onOpen} title={title}>
      <span className={`status-dot ${tone}`} />{last ? <>Data <b>{fmtDate(last, true)}</b></> : 'No data'}{broken.length > 0 && <span>&nbsp;· {broken.length} broken</span>}
    </button>
  )
}
