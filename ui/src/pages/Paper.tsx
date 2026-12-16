import { useCallback, useEffect, useMemo, useState } from 'react'
import { Area, AreaChart, CartesianGrid, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { Table, pixel, proportional } from '@astryxdesign/core/Table'
import type { TableColumn } from '@astryxdesign/core/Table'
import { Token } from '@astryxdesign/core/Token'
import { Skeleton } from '@astryxdesign/core/Skeleton'
import { Banner } from '@astryxdesign/core/Banner'
import { Button } from '@astryxdesign/core/Button'
import { TextInput } from '@astryxdesign/core/TextInput'
import { api2, type Desk, type PaperOrder, type PaperPosition } from '../api2'
import { Panel } from '../components/Panel'
import { TimeMachineButton } from '../components/TimeMachine'
import { PaperBuyButton, Reading, Signed, axis, tooltip } from '../components/Bits'
import { EXIT_LABELS, lakhs, pct, rupees, signClass } from '../format'

const STATUS: Record<string, 'green' | 'red' | 'yellow' | 'gray'> = { filled: 'green', rejected: 'red', pending: 'yellow', cancelled: 'gray' }
const EXITS: Record<string, string> = { ...EXIT_LABELS, manual: 'Your sell', time: 'Time exit' }
const price = (v: number | null | undefined) => <span className="measured">{v == null ? '–' : v.toFixed(2)}</span>

export function Paper({ onOpenStock, initialSymbol = '' }: { onOpenStock: (s: string) => void; initialSymbol?: string }) {
  const [d, setD] = useState<Desk | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [sym, setSym] = useState(initialSymbol)
  const load = useCallback(() => api2.desk().then((x) => { setD(x); setError(null) }).catch((e) => setError(String(e))), [])
  useEffect(() => { load() }, [load])

  if (error) return <Banner status="error" title="Could not open the paper desk" description={error} collapsible={false} />
  if (!d) return <Skeleton height={420} />
  const r = d.rules

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-baseline justify-between gap-3">
        <h1 className="text-[length:var(--text-xl)]">Paper desk</h1>
        <span className="measured is-muted">Simulation only · data to {d.as_of} · started {d.started}</span>
      </div>

      <section className="panels lg:grid-cols-[minmax(0,1fr)_360px]" aria-label="Paper equity">
        <div className="p-4">
          <div className="mb-3 flex flex-wrap items-baseline justify-between gap-3">
            <h2 className="panel-title">Paper equity against the Nifty 50</h2>
            <span className="panel-note">
              <span className="legend-swatch" style={{ borderColor: 'var(--color-cool)' }} />Desk
              <span className="legend-swatch ml-3" style={{ borderColor: 'var(--color-muted)', borderTopStyle: 'dashed' }} />Nifty 50, same money
            </span>
          </div>
          {d.equity_curve.length < 2
            ? <p className="text-sm is-muted py-16 text-center">The curve starts after the first session the desk processes.</p>
            : <EquityCurve data={d.equity_curve} />}
        </div>
        <div className="grid grid-cols-2 gap-px bg-[var(--color-rule)] [&>*]:bg-[var(--color-paper-2)]">
          <Reading label="Equity" value={lakhs(d.equity)} sub={`from ${lakhs(d.capital)}`} />
          <Reading label="Return" value={pct(d.total_return_pct, 2, true)} cls={signClass(d.total_return_pct)} sub={`Nifty 50 ${pct(d.benchmark_return_pct, 2, true)}`} />
          <Reading label="Cash" value={lakhs(d.cash)} sub={`${d.positions.length} of ${r.max_positions} slots used`} />
          <Reading label="Worst fall" value={pct(d.max_drawdown_pct)} cls="is-bad" />
          <Reading label="Closed trades" value={String(d.stats.trades)} sub={d.stats.trades ? `won ${pct(d.stats.win_rate_pct, 0)}` : undefined} />
          <Reading label="Average trade" value={pct(d.stats.expectancy_pct ?? null, 2, true)} cls={signClass(d.stats.expectancy_pct)}
                   sub={d.stats.trades ? `realised ${rupees(d.stats.realised_pnl)}` : undefined} />
        </div>
      </section>

      <Panel title="New paper buy" note={`Fills at the next session's open + ${r.slippage_bps} bps. Stop ${pct(r.stop_pct * 100, 0)}, target ${pct(r.target_pct * 100, 0)}, ` +
        `time exit after ${r.time_exit_days} sessions, sector cap ${pct(r.max_sector_weight * 100, 0)}.`}>
        <div className="flex flex-wrap items-end gap-3">
          <TextInput label="NSE symbol" value={sym} onChange={(v) => setSym(v.toUpperCase().trim())} placeholder="e.g. TCS" width={160} size="sm" />
          {sym && <PaperBuyButton key={sym} symbol={sym} source="manual" onDone={load} />}
          {sym && <TimeMachineButton key={`tm-${sym}`} symbol={sym} />}
        </div>
        <p className="mt-2 text-sm is-muted">You can also paper buy from Stock lookup and the Radar. Every order is kept, including ones the rules rejected.</p>
      </Panel>

      <Panel title="Open positions" note={d.sectors.map((s) => `${s.sector} ${pct(s.weight_pct, 0)}`).join(' · ') || 'None open'} bodyClassName="p-2">
        {d.positions.length === 0 ? <p className="px-2 py-3 text-sm is-muted">No open paper positions.</p>
          : <Positions rows={d.positions} onOpenStock={onOpenStock} onSell={async (id) => { await api2.paperSell(id); load() }} />}
      </Panel>

      {d.pending.length > 0 && (
        <Panel title="Waiting for the next open" bodyClassName="p-2">
          <ul className="px-2 py-1 space-y-2 text-sm">
            {d.pending.map((o) => (
              <li key={o.id} className="flex flex-wrap items-center gap-3">
                <Token label={o.side === 'buy' ? 'Buy' : 'Sell'} size="sm" color={o.side === 'buy' ? 'blue' : 'gray'} />
                <span className="font-medium">{o.symbol}</span>
                <span className="is-muted">placed after the close of {o.placed}{o.est_qty ? `, about ${o.est_qty} shares` : ''}</span>
                <Button label="Cancel" size="sm" variant="secondary" onClick={async () => { await api2.paperCancel(o.id); load() }} />
              </li>
            ))}
          </ul>
        </Panel>
      )}

      <div className="grid gap-4 lg:grid-cols-2">
        <Panel title="Closed trades" bodyClassName="p-2">
          {d.closed.length === 0 ? <p className="px-2 py-3 text-sm is-muted">None yet.</p> : <Closed rows={d.closed} />}
        </Panel>
        <Panel title="Order log" note="Newest first, rejected orders with the reason" bodyClassName="p-2">
          {d.orders.length === 0 ? <p className="px-2 py-3 text-sm is-muted">No orders yet.</p> : <Orders rows={d.orders} />}
        </Panel>
      </div>

      <p className="text-sm is-muted max-w-[80ch]">
        The desk uses the backtester's rules on end-of-day NSE data, so paper results and backtests compare like for like. It advances
        with <span className="measured">tradeos daily</span>. It never sends an order anywhere.
      </p>
    </div>
  )
}

function EquityCurve({ data }: { data: Desk['equity_curve'] }) {
  return (
    <>
      <div className="h-64" role="img" aria-label="Paper equity against the Nifty 50">
        <ResponsiveContainer width="100%" height="100%">
          <LineChart data={data} margin={{ top: 8, right: 12, bottom: 0, left: 0 }}>
            <CartesianGrid stroke="var(--color-rule)" vertical={false} />
            <XAxis dataKey="date" {...axis} minTickGap={40} />
            <YAxis {...axis} width={70} tickFormatter={(v: number) => lakhs(v)} domain={['auto', 'auto']} />
            <Tooltip {...tooltip} formatter={(v) => lakhs(Number(v))} />
            <Line dataKey="benchmark" name="Nifty 50" stroke="var(--color-muted)" strokeDasharray="4 3" dot={false} isAnimationActive={false} />
            <Line dataKey="equity" name="Desk" stroke="var(--color-cool)" strokeWidth={2} dot={false} isAnimationActive={false} />
          </LineChart>
        </ResponsiveContainer>
      </div>
      <div className="h-20 mt-2" role="img" aria-label="Drawdown">
        <ResponsiveContainer width="100%" height="100%">
          <AreaChart data={data} margin={{ top: 4, right: 12, bottom: 0, left: 0 }}>
            <XAxis dataKey="date" hide />
            <YAxis {...axis} width={70} tickFormatter={(v: number) => `${v.toFixed(0)}%`} />
            <Tooltip {...tooltip} formatter={(v) => pct(Number(v), 1)} />
            <Area dataKey="drawdown_pct" name="Drawdown" stroke="var(--color-bad)" fill="var(--color-bad-soft)" isAnimationActive={false} />
          </AreaChart>
        </ResponsiveContainer>
      </div>
    </>
  )
}

function Positions({ rows, onOpenStock, onSell }: { rows: PaperPosition[]; onOpenStock: (s: string) => void; onSell: (id: string) => void }) {
  const cols = useMemo<TableColumn<PaperPosition>[]>(() => [
    { key: 'symbol', header: 'Stock', width: proportional(1.4, { minWidth: 160 }), renderCell: (p) => (
      <button type="button" className="text-left hover:underline" onClick={() => onOpenStock(p.symbol)}>
        <span className="font-medium">{p.symbol}</span> <span className="is-muted text-sm">{p.sector}</span></button>) },
    { key: 'qty', header: 'Qty', width: pixel(70), align: 'end', renderCell: (p) => <span className="measured">{p.qty}</span> },
    { key: 'entry_price', header: 'Entry', width: pixel(90), align: 'end', renderCell: (p) => price(p.entry_price) },
    { key: 'last_close', header: 'Last', width: pixel(90), align: 'end', renderCell: (p) => price(p.last_close) },
    { key: 'unrealised_pct', header: 'P&L', width: pixel(110), align: 'end', renderCell: (p) => (
      <span><Signed v={p.unrealised_pct} /> <span className="measured is-muted">{rupees(p.unrealised)}</span></span>) },
    { key: 'stop', header: 'Stop', width: pixel(110), align: 'end', renderCell: (p) => <span>{price(p.stop)} <span className="measured is-muted">{pct(p.to_stop_pct, 1)}</span></span> },
    { key: 'target', header: 'Target', width: pixel(120), align: 'end', renderCell: (p) => <span>{price(p.target)} <span className="measured is-muted">{pct(p.to_target_pct, 1, true)}</span></span> },
    { key: 'sessions_left', header: 'Sessions left', width: pixel(110), align: 'end', renderCell: (p) => <span className="measured">{p.sessions_left}</span> },
    { key: 'sell', header: '', width: pixel(170), renderCell: (p) => <Button label="Sell at next open" size="sm" variant="secondary" onClick={() => onSell(p.id)} /> },
  ], [onOpenStock, onSell])
  return <Table data={rows} columns={cols} idKey="id" density="compact" verticalAlign="middle" hasHover />
}

function Closed({ rows }: { rows: PaperPosition[] }) {
  const cols = useMemo<TableColumn<PaperPosition>[]>(() => [
    { key: 'symbol', header: 'Stock', width: proportional(1, { minWidth: 100 }), renderCell: (p) => <span className="font-medium">{p.symbol}</span> },
    { key: 'entry_date', header: 'Held', width: pixel(230), renderCell: (p) => <span className="measured">{p.entry_date} → {p.exit_date}</span> },
    { key: 'exit_reason', header: 'Exit', width: pixel(130), renderCell: (p) => <span className="text-sm">{EXITS[p.exit_reason ?? ''] ?? p.exit_reason}</span> },
    { key: 'pnl_pct', header: 'Result', width: pixel(140), align: 'end', renderCell: (p) => <span><Signed v={p.pnl_pct} /> <span className="measured is-muted">{rupees(p.pnl)}</span></span> },
  ], [])
  return <Table data={rows} columns={cols} idKey="id" density="compact" verticalAlign="middle" />
}

function Orders({ rows }: { rows: PaperOrder[] }) {
  const cols = useMemo<TableColumn<PaperOrder>[]>(() => [
    { key: 'placed', header: 'Placed', width: pixel(120), renderCell: (o) => <span className="measured">{o.placed}</span> },
    { key: 'symbol', header: 'Order', width: proportional(1, { minWidth: 120 }), renderCell: (o) => <span>{o.side} <span className="font-medium">{o.symbol}</span> <span className="is-muted text-sm">{o.source}</span></span> },
    { key: 'status', header: 'Status', width: pixel(100), renderCell: (o) => <Token label={o.status} size="sm" color={STATUS[o.status]} /> },
    { key: 'reason', header: 'Detail', width: proportional(1.5, { minWidth: 160 }), renderCell: (o) => (
      <span className="text-sm">{o.status === 'filled' ? `${o.qty} at ${o.fill_price?.toFixed(2)} on ${o.fill_date}` : o.reason}</span>) },
  ], [])
  return <Table data={rows} columns={cols} idKey="id" density="compact" verticalAlign="middle" />
}
