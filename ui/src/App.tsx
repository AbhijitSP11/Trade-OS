import { useCallback, useEffect, useState } from 'react'
import { api, type DataStatus, type EquityPoint, type ReportListItem, type Settings, type Summary, type Trade } from './api'
import { DrawdownChart, EquityChart } from './components/Charts'
import { ExitReasons } from './components/ExitReasons'
import { RulesPanel } from './components/RulesPanel'
import { RunPanel } from './components/RunPanel'
import { SetupStatus } from './components/SetupStatus'
import { TradesTable } from './components/TradesTable'
import { Badge, Card, Empty, Kpi } from './components/ui'
import { lakhs, num, pct, rupees, tone } from './format'

export default function App() {
  const [reports, setReports] = useState<ReportListItem[]>([])
  const [selected, setSelected] = useState<string | null>(null)
  const [summary, setSummary] = useState<Summary | null>(null)
  const [equity, setEquity] = useState<EquityPoint[]>([])
  const [trades, setTrades] = useState<Trade[]>([])
  const [status, setStatus] = useState<DataStatus | null>(null)
  const [settings, setSettings] = useState<Settings | null>(null)
  const [error, setError] = useState<string | null>(null)

  const loadList = useCallback(async (pick?: string) => {
    const list = await api.reports()
    setReports(list)
    setSelected((cur) => pick ?? cur ?? list[0]?.id ?? null)
  }, [])

  useEffect(() => {
    Promise.all([loadList(), api.status().then(setStatus), api.settings().then(setSettings)])
      .catch(() => setError('Cannot reach the Trade OS server. Start it with `tradeos serve`.'))
  }, [loadList])

  useEffect(() => {
    if (!selected) return
    Promise.all([api.report(selected), api.equity(selected), api.trades(selected)])
      .then(([s, e, t]) => { setSummary(s); setEquity(e); setTrades(t) })
      .catch((e) => setError(String(e)))
  }, [selected])

  const current = reports.find((r) => r.id === selected)
  const canRunReal = !!status && status.price_symbols > 0 && status.constituents > 0

  return (
    <div className="min-h-full">
      <header className="sticky top-0 z-10 border-b border-line bg-bg/90 backdrop-blur">
        <div className="mx-auto flex max-w-7xl flex-wrap items-center gap-3 px-4 py-3">
          <div className="flex items-center gap-2">
            <span className="text-base font-semibold tracking-tight">Trade OS</span>
            <Badge tone="accent">Paper only</Badge>
          </div>
          <div className="ml-auto flex items-center gap-2">
            <label htmlFor="report" className="text-xs text-muted">Report</label>
            <select
              id="report"
              value={selected ?? ''}
              onChange={(e) => setSelected(e.target.value)}
              className="max-w-xs rounded-lg border border-line bg-panel px-3 py-1.5 text-sm"
            >
              {reports.length === 0 && <option value="">No reports yet</option>}
              {reports.map((r) => (
                <option key={r.id} value={r.id}>
                  {r.id}{r.synthetic ? ' (synthetic)' : ''} · {pct(r.cagr_pct)} CAGR
                </option>
              ))}
            </select>
          </div>
        </div>
      </header>

      <main className="mx-auto max-w-7xl space-y-4 px-4 py-5">
        {error && <div role="alert" className="rounded-xl border border-down/40 bg-down/10 px-4 py-3 text-sm text-down">{error}</div>}

        {current?.synthetic && (
          <div className="rounded-xl border border-warn/40 bg-warn/10 px-4 py-3 text-sm text-warn">
            Synthetic demo data. These are random walks, not real stocks, and the numbers say nothing about the strategy.
          </div>
        )}
        {summary?.notes?.filter((n) => !n.startsWith('SYNTHETIC')).map((n) => (
          <div key={n} className="rounded-xl border border-line bg-panel px-4 py-2 text-xs text-muted">{n}</div>
        ))}

        {summary ? (
          <>
            <div className="grid grid-cols-2 gap-3 md:grid-cols-4 xl:grid-cols-8">
              <Kpi label="CAGR" value={pct(summary.cagr_pct)} valueClass={tone(summary.cagr_pct)}
                   sub={summary.benchmark_cagr_pct != null ? `TRI ${pct(summary.benchmark_cagr_pct)}` : undefined} />
              <Kpi label="Total return" value={pct(summary.total_return_pct, 0)} valueClass={tone(summary.total_return_pct)}
                   sub={lakhs(summary.end_equity)} />
              <Kpi label="Max drawdown" value={pct(summary.max_drawdown_pct)} valueClass="text-down"
                   sub={summary.benchmark_max_drawdown_pct != null ? `TRI ${pct(summary.benchmark_max_drawdown_pct)}` : undefined} />
              <Kpi label="Sharpe" value={num(summary.sharpe)} />
              <Kpi label="Trades" value={summary.trades} sub={`${num(summary.avg_days_held, 0)} days avg`} />
              <Kpi label="Win rate" value={pct(summary.win_rate_pct)} sub={`PF ${num(summary.profit_factor)}`} />
              <Kpi label="Avg trade" value={pct(summary.expectancy_pct, 2, true)} valueClass={tone(summary.expectancy_pct)}
                   sub={`+${num(summary.avg_win_pct, 1)} / ${num(summary.avg_loss_pct, 1)}`} />
              <Kpi label="Costs paid" value={rupees(summary.total_costs)} sub={`Divs ${rupees(summary.total_dividends)}`} />
            </div>

            <div className="grid gap-4 lg:grid-cols-3">
              <Card title={`Equity vs Nifty 50 TRI · ${summary.start} to ${summary.end}`} className="lg:col-span-2">
                <EquityChart data={equity} />
                <div className="mt-3 border-t border-line pt-3">
                  <div className="mb-1 text-xs text-muted">Drawdown</div>
                  <DrawdownChart data={equity} />
                </div>
              </Card>
              <div className="space-y-4">
                <Card title="How trades ended">
                  {summary.exit_reasons ? <ExitReasons reasons={summary.exit_reasons} /> : <Empty>No trades</Empty>}
                </Card>
                <Card title="Rules in force">{settings ? <RulesPanel s={settings} /> : <Empty>Loading…</Empty>}</Card>
              </div>
            </div>

            <Card title="Trades">
              {trades.length ? <TradesTable trades={trades} /> : <Empty>No trades in this run.</Empty>}
            </Card>
          </>
        ) : (
          !error && (
            <Card>
              <Empty>No backtest yet. Run the synthetic demo on the right to see the dashboard, then load real data.</Empty>
            </Card>
          )
        )}

        <div className="grid gap-4 lg:grid-cols-2">
          <Card title="Run a backtest">
            <RunPanel canRunReal={canRunReal} onDone={(id) => { loadList(id); api.status().then(setStatus) }} />
          </Card>
          <Card title="Data setup">{status ? <SetupStatus s={status} /> : <Empty>Loading…</Empty>}</Card>
        </div>

        <footer className="pb-6 pt-2 text-center text-xs text-muted">
          Simulation only. Trade OS places no real orders. Not investment advice.
        </footer>
      </main>
    </div>
  )
}
