import { useEffect, useState } from 'react'
import { Banner } from '@astryxdesign/core/Banner'
import { Selector } from '@astryxdesign/core/Selector'
import { Skeleton } from '@astryxdesign/core/Skeleton'
import { EmptyState } from '@astryxdesign/core/EmptyState'
import { Button } from '@astryxdesign/core/Button'
import { api, type EquityPoint, type ReportListItem, type Settings, type Summary, type Trade } from '../api'
import { DrawdownChart, EquityChart } from '../components/Charts'
import { ExitReasons } from '../components/ExitReasons'
import { Panel } from '../components/Panel'
import { RulesList } from '../components/RulesList'
import { TradesTable } from '../components/TradesTable'
import { lakhs, num, pct, rupees, signClass } from '../format'

type Loaded = { summary: Summary; equity: EquityPoint[]; trades: Trade[] }

function Reading({ label, value, cls = '', sub }: { label: string; value: string; cls?: string; sub?: string }) {
  return (
    <div className="px-4 py-3">
      <div className="label">{label}</div>
      <div className={`reading-s mt-1 ${cls}`}>{value}</div>
      {sub && <div className="measured is-muted mt-0.5">{sub}</div>}
    </div>
  )
}

export function Results({ reports, reportsError, selected, onSelect, settings, onGoRun }: {
  reports: ReportListItem[] | null
  reportsError: string | null
  selected: string | null
  onSelect: (id: string) => void
  settings: Settings | null
  onGoRun: () => void
}) {
  const [data, setData] = useState<Loaded | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [loading, setLoading] = useState(false)

  useEffect(() => {
    if (!selected) return
    let live = true
    setLoading(true); setError(null)
    Promise.all([api.report(selected), api.equity(selected), api.trades(selected)])
      .then(([summary, equity, trades]) => { if (live) setData({ summary, equity, trades }) })
      .catch((e) => { if (live) setError(String(e)) })
      .finally(() => { if (live) setLoading(false) })
    return () => { live = false }
  }, [selected])

  if (reportsError) {
    return <Banner status="error" title="The Trade OS server is not answering" description="Start it with: tradeos serve, then reload this page." collapsible={false} />
  }
  if (reports === null) return <ResultsSkeleton />
  if (reports.length === 0) {
    return (
      <div className="panel py-10">
        <EmptyState
          title="No backtests yet"
          description="Run the synthetic demo to see this screen filled in, then load real data from the Data tab."
          actions={<Button label="Run a backtest" variant="primary" onClick={onGoRun} />}
        />
      </div>
    )
  }

  const current = reports.find((r) => r.id === selected)
  const s = data?.summary
  const options = reports.map((r) => ({
    value: r.id,
    label: `${r.id}${r.synthetic ? ' (synthetic)' : ''}`,
    description: `${r.start} to ${r.end}, ${pct(r.cagr_pct)} a year`,
  }))

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <h1 className="text-[length:var(--text-xl)]">Backtest results</h1>
        <Selector label="Report" isLabelHidden options={options} value={selected ?? undefined} onChange={(v) => v && onSelect(v)} width={360} size="sm" />
      </div>

      {current?.synthetic && (
        <Banner status="warning" title="Synthetic demo data" description="Random walks, not real stocks. The figures below only show that the engine works." collapsible={false} />
      )}
      {s?.notes?.filter((n) => !n.startsWith('SYNTHETIC')).map((n) => (
        <Banner key={n} status={n.startsWith('WARNING') ? 'warning' : 'info'} title={n.replace(/^WARNING: /, '')} collapsible={false} />
      ))}
      {error && <Banner status="error" title="This report could not be read" description={error} collapsible={false} />}

      {loading && !data ? <ResultsSkeleton /> : s && data && (
        <>
          {/* Signature: the equity record, its lead reading set large */}
          <section className="panels lg:grid-cols-[minmax(0,1fr)_360px]" aria-label="Equity record">
            <div className="p-4">
              <div className="mb-3 flex flex-wrap items-baseline justify-between gap-3">
                <h2 className="panel-title">Equity against Nifty 50 TRI</h2>
                <span className="panel-note">
                  <span className="legend-swatch" style={{ borderColor: 'var(--color-cool)' }} />Strategy
                  <span className="legend-swatch ml-3" style={{ borderColor: 'var(--color-muted)', borderTopStyle: 'dashed' }} />Nifty 50 TRI
                  <span className="ml-3 measured">{s.start} to {s.end}</span>
                </span>
              </div>
              <EquityChart data={data.equity} />
              <div className="mt-2 border-t border-[var(--color-rule)] pt-3">
                <div className="label mb-1">Drawdown from the last peak</div>
                <DrawdownChart data={data.equity} />
              </div>
            </div>
            <div className="panels rounded-none border-0">
              <div className="px-4 py-5">
                <div className="label">Return a year</div>
                <div className="reading mt-2">{pct(s.cagr_pct)}</div>
                <div className="measured is-muted mt-2">
                  Nifty 50 TRI {pct(s.benchmark_cagr_pct)}
                  {s.excess_cagr_pct != null && <span className={`ml-2 ${signClass(s.excess_cagr_pct)}`}>{pct(s.excess_cagr_pct, 1, true)}</span>}
                </div>
              </div>
              <div className="grid grid-cols-2 gap-px bg-[var(--color-rule)] [&>*]:bg-[var(--color-paper-2)]">
                <Reading label="Ended with" value={lakhs(s.end_equity)} sub={`from ${lakhs(s.start_equity)}`} />
                <Reading label="Worst fall" value={pct(s.max_drawdown_pct)} cls="is-bad" sub={s.benchmark_max_drawdown_pct != null ? `TRI ${pct(s.benchmark_max_drawdown_pct)}` : undefined} />
                <Reading label="Sharpe" value={num(s.sharpe)} />
                <Reading label="Time invested" value={pct(s.avg_exposure_pct, 0)} />
                <Reading label="Trades" value={String(s.trades)} sub={`${num(s.avg_days_held, 0)} days each`} />
                <Reading label="Won" value={pct(s.win_rate_pct, 0)} sub={`profit factor ${num(s.profit_factor)}`} />
                <Reading label="Average trade" value={pct(s.expectancy_pct, 2, true)} cls={signClass(s.expectancy_pct)} sub={`${pct(s.avg_win_pct, 1, true)} won, ${pct(s.avg_loss_pct, 1)} lost`} />
                <Reading label="Costs paid" value={rupees(s.total_costs)} sub={`dividends ${rupees(s.total_dividends)}`} />
              </div>
            </div>
          </section>

          <div className="grid gap-4 lg:grid-cols-2">
            <Panel title="How trades ended" note={`${s.trades} trades`}>
              {s.exit_reasons ? <ExitReasons reasons={s.exit_reasons} /> : <EmptyState title="No trades in this run" isCompact />}
            </Panel>
            <Panel title="Rules this run used">
              {settings ? <RulesList s={settings} /> : <Skeleton height={220} />}
            </Panel>
          </div>

          <Panel title="Every trade" bodyClassName="p-4">
            <TradesTable trades={data.trades} />
          </Panel>
        </>
      )}
    </div>
  )
}

function ResultsSkeleton() {
  return (
    <div className="space-y-4" aria-busy="true" aria-label="Loading results">
      <div className="panels lg:grid-cols-[minmax(0,1fr)_360px]">
        <div className="p-4"><Skeleton height={420} /></div>
        <div className="p-4 space-y-3"><Skeleton height={80} /><Skeleton height={300} index={1} /></div>
      </div>
      <Skeleton height={240} index={2} />
    </div>
  )
}
