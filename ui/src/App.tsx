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

export default function App() {
  const [tab, setTab] = useUrlState('tab', 'results')
  const [report, setReport] = useUrlState('report', '')
  const [stock, setStock] = useUrlState('stock', '')
  const [reports, setReports] = useState<ReportListItem[] | null>(null)
  const [status, setStatus] = useState<DataStatus | null>(null)
  const [settings, setSettings] = useState<Settings | null>(null)
  const [serverError, setServerError] = useState<string | null>(null)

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
                <Tab value="results" label="Results" />
                <Tab value="run" label="Run" />
                <Tab value="watchlist" label="Watchlist" />
                <Tab value="journal" label="Journal" />
                <Tab value="youtube" label="YouTube" />
                <Tab value="portfolio" label="Portfolio" />
                <Tab value="screener" label="Screener" />
                <Tab value="sectors" label="Sectors" />
                <Tab value="patterns" label="Patterns" />
                <Tab value="radar" label="Radar" />
                <Tab value="stock" label="Stock lookup" />
                <Tab value="quality" label="Data quality" />
                <Tab value="data" label="Setup" />
              </TabList>
            }
            endContent={<Token label="Paper only" size="sm" color="yellow" description="Trade OS never places a real order" />}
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
        {tab === 'radar' && <Radar onOpenStock={(s) => { setStock(s); setTab('stock') }} />}
        {tab === 'stock' && <Lookup symbol={stock} onSymbol={setStock} />}
        {tab === 'quality' && <Quality />}
        {tab === 'data' && <Data status={status} error={serverError} />}
      </main>

      <footer className="shell pb-8 text-sm is-muted">
        Simulation only. Trade OS places no real orders and is not investment advice.
      </footer>
    </div>
  )
}
