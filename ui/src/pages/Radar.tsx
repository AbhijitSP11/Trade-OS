import { PageHeader } from '../components/ui'
import { fmtDate } from '../format'
import type { TmLevels } from '../components/TimeMachine'
import { useEffect, useMemo, useState } from 'react'
import { Table, pixel, proportional, useTableSortable, useTableSortableState } from '@astryxdesign/core/Table'
import type { TableColumn } from '@astryxdesign/core/Table'
import { Token } from '@astryxdesign/core/Token'
import { Skeleton } from '@astryxdesign/core/Skeleton'
import { Banner } from '@astryxdesign/core/Banner'
import { EmptyState } from '@astryxdesign/core/EmptyState'
import { Button } from '@astryxdesign/core/Button'
import { api, type Radar as RadarData, type RadarFollowUp, type RadarSetup } from '../api'
import { Panel } from '../components/Panel'
import { pct, signClass } from '../format'
import { useUrlState } from '../useUrlState'

const ALL = 'all'
const TREND_TOKEN: Record<string, 'green' | 'red' | 'gray'> = { Uptrend: 'green', Downtrend: 'red' }
const STATUS_TOKEN: Record<string, 'green' | 'red' | 'blue' | 'gray' | 'yellow'> = {
  'Target hit': 'green', Stopped: 'red', Triggered: 'blue', Waiting: 'yellow', Expired: 'gray',
}
const price = (v: number) => <span className="measured">{v.toFixed(2)}</span>
const signed = (v: number | null | undefined, d = 1) => <span className={`measured ${signClass(v)}`}>{pct(v, d, true)}</span>

type OnTm = (s: string, levels: TmLevels) => void

export function Radar({ onOpenStock, onPaperBuy, onTimeMachine }: { onOpenStock: (s: string) => void; onPaperBuy?: (s: string) => void; onTimeMachine?: OnTm }) {
  const [data, setData] = useState<RadarData | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [kind, setKind] = useUrlState('setup', ALL)

  useEffect(() => { api.radar().then(setData).catch((e) => setError(String(e))) }, [])

  const rows = useMemo(() => (data?.setups ?? []).filter((r) => kind === ALL || r.setup === kind)
    .map((r) => ({ ...r, key: `${r.symbol}-${r.setup}` })), [data, kind])

  if (error) return <Banner status="error" title="Could not load the setup radar" description={error} collapsible={false} />
  if (!data) return <Skeleton height={420} />
  if (!data.date) {
    return <div className="panel py-10"><EmptyState title="No market data yet" description="The radar runs on the NSE data you have fetched. Run tradeos daily (or tradeos eod --backfill) after the close." /></div>
  }

  const count = (id: string) => data.setups.filter((r) => r.setup === id).length
  const type = data.setup_types.find((t) => t.id === kind)

  return (
    <div className="space-y-4">
      <PageHeader eyebrow="Research" title="Setup radar"
                  description="Stocks close to a known setup for the next session, with the trigger, stop and target already worked out."
                  meta={[`${data.setups.length} setups forming`, `close of ${fmtDate(data.date)}`]} />

      <div className="flex flex-wrap gap-2" role="group" aria-label="Setup types">
        <Button label={`All (${data.setups.length})`} size="sm" variant={kind === ALL ? 'primary' : 'secondary'} onClick={() => setKind(ALL)} />
        {data.setup_types.map((t) => (
          <Button key={t.id} label={`${t.label} (${count(t.id)})`} size="sm" variant={kind === t.id ? 'primary' : 'secondary'} onClick={() => setKind(t.id)} />
        ))}
      </div>

      <Panel title={type ? type.label : 'Setups for the next session'}
             note={type ? `${type.description} Trigger: ${type.trigger_rule.toLowerCase()}.` : 'Nifty 500 stocks trading ₹10 cr+/day. Closest to their trigger first.'}
             bodyClassName="p-2">
        {rows.length === 0
          ? <p className="px-2 py-3 text-sm is-muted">No setups of this kind tonight.</p>
          : <SetupTable rows={rows} onOpenStock={onOpenStock} onPaperBuy={onPaperBuy} onTimeMachine={onTimeMachine} />}
      </Panel>

      <FollowUp data={data} onOpenStock={onOpenStock} />

      <p className="footnote">
        Levels to watch, not orders: Trade OS places no trades. The stop is the setup's own low, but never more than the configured
        stop below the trigger; the target is the configured target above it. Each evening's list is saved, and later sessions show
        whether it triggered and which level was reached first (if both in one day, the stop is assumed).
      </p>
    </div>
  )
}

function SetupTable({ rows, onOpenStock, onPaperBuy, onTimeMachine }: { rows: RadarSetup[]; onOpenStock: (s: string) => void; onPaperBuy?: (s: string) => void; onTimeMachine?: OnTm }) {
  const { sortedData, sortConfig } = useTableSortableState<RadarSetup>({ data: rows, defaultSort: [{ sortKey: 'to_trigger_pct', direction: 'ascending' }] })
  const sortable = useTableSortable<RadarSetup>(sortConfig)
  const cols = useMemo<TableColumn<RadarSetup>[]>(() => [
    { key: 'symbol', header: 'Stock', width: proportional(1.5, { minWidth: 180 }), sortable: true, renderCell: (r) => (
      <div className="min-w-0">
        <button type="button" className="link-sym" onClick={() => onOpenStock(r.symbol)}>{r.symbol}</button>
        {r.in_portfolio && <span className="ml-2"><Token label="Held" size="sm" color="blue" /></span>}
        <div className="text-xs is-muted truncate">{r.company || r.sector || ''}</div>
      </div>) },
    { key: 'paper', header: '', width: pixel(212), renderCell: (r) => (
      <div className="flex gap-2">
        <Button label="Replay" size="sm" variant="secondary" tooltip="Replay this trade 10,000 times in the Time Machine"
                onClick={() => onTimeMachine?.(r.symbol, { entry: r.trigger, stopPct: (r.trigger - r.stop) / r.trigger, targetPct: r.target / r.trigger - 1 })} />
        <Button label="Paper buy" size="sm" variant="secondary" onClick={() => onPaperBuy?.(r.symbol)} />
      </div>) },
    { key: 'setup_label', header: 'Setup', width: proportional(1, { minWidth: 160 }), sortable: true, renderCell: (r) => <span className="text-sm">{r.setup_label}</span> },
    { key: 'close', header: 'Close', width: pixel(90), align: 'end', sortable: true, renderCell: (r) => price(r.close) },
    { key: 'trigger', header: 'Trigger', width: pixel(90), align: 'end', sortable: true, renderCell: (r) => <span className="measured font-semibold">{r.trigger.toFixed(2)}</span> },
    { key: 'to_trigger_pct', header: 'To trigger', width: pixel(92), align: 'end', sortable: true, renderCell: (r) => <span className="measured is-muted">{pct(r.to_trigger_pct, 1, true)}</span> },
    { key: 'stop', header: 'Stop', width: pixel(90), align: 'end', sortable: true, renderCell: (r) => <span className="measured is-bad">{r.stop.toFixed(2)}</span> },
    { key: 'target', header: 'Target', width: pixel(90), align: 'end', sortable: true, renderCell: (r) => <span className="measured is-ok">{r.target.toFixed(2)}</span> },
    { key: 'risk_pct', header: 'Risk', width: pixel(70), align: 'end', sortable: true, renderCell: (r) => <span className="measured">{pct(r.risk_pct, 1)}</span> },
    { key: 'reward_risk', header: 'Reward : risk', width: pixel(104), align: 'end', sortable: true, renderCell: (r) => <span className="measured">{r.reward_risk.toFixed(1)}</span> },
    { key: 'rsi14', header: 'RSI', width: pixel(60), align: 'end', sortable: true, renderCell: (r) => <span className="measured">{r.rsi14 == null ? '–' : r.rsi14.toFixed(0)}</span> },
    { key: 'trend', header: 'Trend', width: pixel(110), sortable: true, renderCell: (r) => <Token label={r.trend ?? '–'} size="sm" color={TREND_TOKEN[r.trend ?? ''] ?? 'gray'} /> },
  ], [onOpenStock, onPaperBuy, onTimeMachine])
  return <Table data={sortedData} columns={cols} idKey="key" density="compact" verticalAlign="middle" hasHover plugins={{ sortable }} />
}

function FollowUp({ data, onOpenStock }: { data: RadarData; onOpenStock: (s: string) => void }) {
  const [limit, setLimit] = useState(30)
  const rows = useMemo(() => data.history.map((r) => ({ ...r, key: `${r.date}-${r.symbol}-${r.setup}` })), [data])
  const cols = useMemo<TableColumn<RadarFollowUp>[]>(() => [
    { key: 'date', header: 'Radar date', width: pixel(110), renderCell: (r) => <span className="measured">{fmtDate(r.date)}</span> },
    { key: 'symbol', header: 'Stock', width: proportional(1, { minWidth: 120 }), renderCell: (r) => (
      <button type="button" className="link-sym" onClick={() => onOpenStock(r.symbol)}>{r.symbol}</button>) },
    { key: 'setup_label', header: 'Setup', width: proportional(1, { minWidth: 160 }), renderCell: (r) => <span className="text-sm">{r.setup_label}</span> },
    { key: 'trigger', header: 'Trigger', width: pixel(90), align: 'end', renderCell: (r) => price(r.trigger) },
    { key: 'status', header: 'Outcome', width: pixel(120), renderCell: (r) => <Token label={r.status} size="sm" color={STATUS_TOKEN[r.status] ?? 'gray'} /> },
    { key: 'sessions', header: 'Sessions', width: pixel(84), align: 'end', renderCell: (r) => <span className="measured">{r.sessions}</span> },
    { key: 'result_pct', header: 'Result', width: pixel(84), align: 'end', renderCell: (r) => signed(r.result_pct) },
  ], [onOpenStock])

  if (data.history.length === 0) {
    return (
      <Panel title="How earlier setups played out">
        <p className="text-sm is-muted">Nothing to follow up yet. Each evening's list is saved when you run tradeos daily or open this tab; from the next session on, this shows what each setup did.</p>
      </Panel>
    )
  }
  return (
    <Panel title="How earlier setups played out" note="Setups from recent evenings, followed on the bars since. Result is from the trigger price." bodyClassName="p-2">
      <div className="flex flex-wrap gap-x-8 gap-y-2 px-2 pb-3 pt-1 text-sm">
        {data.history_summary.map((s) => (
          <span key={s.setup}>
            <span className="font-medium">{s.label}: </span>
            <span className="measured">{s.total} setups, {s.triggered} triggered, {s.target_hit} hit target, {s.stopped} stopped</span>
            {s.avg_closed_pct != null && <span> · avg closed {signed(s.avg_closed_pct)}</span>}
          </span>
        ))}
      </div>
      <Table data={rows.slice(0, limit)} columns={cols} idKey="key" density="compact" verticalAlign="middle" hasHover />
      {rows.length > limit && (
        <div className="flex justify-center p-3">
          <Button label={`Show ${Math.min(60, rows.length - limit)} more`} size="sm" variant="secondary" onClick={() => setLimit(limit + 60)} />
        </div>
      )}
    </Panel>
  )
}
