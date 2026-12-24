import { PrintButton, PrintCover } from '../components/Print'
import { fmtDate } from '../format'
import { PageHeader } from '../components/ui'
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
import { Checklist, checklistNote } from '../components/Checklist'
import { MonteCarloPanel } from '../components/MonteCarloPanel'
import { Compare } from './Compare'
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

  const current = reports?.find((r) => r.id === selected)
  const isCompare = current?.kind === 'compare'

  useEffect(() => {
    if (!selected || !current || isCompare) return
    let live = true
    setLoading(true); setError(null)
    Promise.all([api.report(selected), api.equity(selected), api.trades(selected)])
      .then(([summary, equity, trades]) => { if (live) setData({ summary, equity, trades }) })
      .catch((e) => { if (live) setError(String(e)) })
      .finally(() => { if (live) setLoading(false) })
    return () => { live = false }
  }, [selected, isCompare, current]) // eslint-disable-line react-hooks/exhaustive-deps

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

  const s = data?.summary
  const options = reports.map((r) => ({
    value: r.id,
    label: `${r.kind === 'compare' ? 'Strategy comparison' : STRATEGY_NAMES[r.strategy] ?? r.strategy}${r.synthetic ? ' (synthetic)' : ''}`,
    description: r.kind === 'compare' ? `${r.id}, ${r.start} to ${r.end}` : `${r.id}, ${r.start} to ${r.end}, ${pct(r.cagr_pct)} a year`,
  }))

  return (
    <div className="space-y-4">
      <PageHeader eyebrow="Strategy" title="Backtest results"
                  description="How a strategy would have done on past Nifty 500 data, after costs, against the Nifty 50 Total Returns Index, with the checks that catch luck and overfitting."
                  actions={<>
              {selected && <PrintButton file={`${options.find((o) => o.value === selected)?.label ?? 'Backtest'} report`} />}
              <Selector label="Report" isLabelHidden options={options} value={selected ?? undefined} onChange={(v) => v && onSelect(v)} width={360} size="sm" />
            </>} />
      {current && (
        <PrintCover kind={isCompare ? 'Strategy comparison' : 'Backtest report'}
                    title={options.find((o) => o.value === selected)?.label ?? 'Backtest'}
                    subtitle={`${fmtDate(current.start)} to ${fmtDate(current.end)} · Nifty 500, point-in-time membership, after costs${current.used_holdout ? ' · includes the held-back period' : ''}`}
                    facts={!isCompare && s ? [['Return a year', pct(s.cagr_pct)], ['Nifty 50 TRI', pct(s.benchmark_cagr_pct)], ['Worst fall', pct(s.max_drawdown_pct)],
                      ['Sharpe', num(s.sharpe)], ['Trades', String(s.trades)], ['Won', pct(s.win_rate_pct, 0)], ['Ended with', lakhs(s.end_equity)]] : [['Report', current.id]]}
                    note={current.synthetic ? 'SYNTHETIC DEMO DATA: random walks, not real stocks. Figures only show the engine works.' : 'Past results on stored data. They do not promise future returns.'} />
      )}

      {isCompare && selected ? <Compare id={selected} /> : <>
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
                  <span className="ml-3 measured">{fmtDate(s.start)} to {fmtDate(s.end)}</span>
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

          <div className="grid gap-4 lg:grid-cols-[minmax(0,3fr)_minmax(0,2fr)]">
            {s.checklist && (
              <Panel title="Backtest checklist" note={checklistNote(s.checklist)}>
                <Checklist items={s.checklist} />
              </Panel>
            )}
            <Panel title="Risk and reliability">
              <RiskTable s={s} maxWeight={Number(settings?.portfolio?.max_position_weight ?? 0.2)} />
            </Panel>
          </div>

          <div className="grid gap-4 lg:grid-cols-2">
            <Panel title="How trades ended" note={`${s.trades} trades`}>
              {s.exit_reasons ? <ExitReasons reasons={s.exit_reasons} /> : <EmptyState title="No trades in this run" isCompact />}
            </Panel>
            <Panel title="Rules this run used">
              {settings ? <RulesList s={settings} /> : <Skeleton height={220} />}
            </Panel>
          </div>

          <MonteCarloPanel reportId={s.id} />

          <Panel title="Every trade" bodyClassName="p-4">
            <TradesTable trades={data.trades} />
          </Panel>
        </>
      )}
      </>}
    </div>
  )
}

const STRATEGY_NAMES: Record<string, string> = {
  breakout: 'Swing breakout', ts_momentum: 'Time-series momentum', xs_momentum: 'Cross-sectional momentum', low_vol: 'Low volatility',
}

function RiskTable({ s, maxWeight }: { s: Summary; maxWeight: number }) {
  const rows: [string, string, string?][] = [
    ['Sharpe / Sortino', `${num(s.sharpe)} / ${num(s.sortino ?? null)}`, 'Return per unit of risk, a year'],
    ['t-stat vs Nifty', num(s.excess_t_stat ?? null), 'Daily returns minus the Nifty. Below 2: could easily be luck'],
    ['t-stat (daily returns)', num(s.t_stat ?? null), 'Tests against zero, so a rising market helps it'],
    ['t-stat (trades)', num(s.trade_t_stat ?? null)],
    ['Volatility', pct(s.annual_vol_pct ?? null), 'A year'],
    ['Longest drawdown', s.max_dd_sessions == null ? '–' : `${s.max_dd_sessions} sessions (${Math.round((s.max_dd_days ?? 0) / 30.4)} months)`,
      s.dd_ongoing ? 'Still below the peak at the end' : 'Peak to recovery'],
    ['Calmar', num(s.calmar ?? null), 'Return a year over the worst fall'],
    ['Net vs before costs', `${pct(s.total_return_pct, 0, true)} vs ${pct(s.gross_total_return_pct ?? null, 0, true)}`,
      s.cost_drag_pct != null ? `Costs and slippage: ${pct(s.cost_drag_pct, 0)} of starting capital` : undefined],
    ['Kelly fraction', s.kelly_fraction == null ? '–' : `${pct(s.kelly_fraction * 100, 0)} (half: ${pct((s.half_kelly_fraction ?? 0) * 100, 0)})`,
      `Information only. Your setting puts ${pct(maxWeight * 100, 0)} in each position.`],
  ]
  return (
    <dl className="divide-y divide-[var(--color-rule)]">
      {rows.map(([k, v, note]) => (
        <div key={k} className="grid grid-cols-[minmax(0,1fr)_auto] gap-x-3 py-2">
          <dt className="text-sm">{k}{note && <div className="text-xs is-muted">{note}</div>}</dt>
          <dd className="measured text-right">{v}</dd>
        </div>
      ))}
    </dl>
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
