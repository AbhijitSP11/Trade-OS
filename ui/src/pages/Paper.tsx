import { PrintButton, PrintCover } from '../components/Print'
import { PageHeader, StatGrid, Stat, Delta, EmptyGuide } from '../components/ui'
import { LineChart as LineIcon, Wallet } from 'lucide-react'
import { fmtDate } from '../format'
import { useCallback, useEffect, useMemo, useState } from 'react'
import { Area, AreaChart, CartesianGrid, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { Table, pixel, proportional } from '@astryxdesign/core/Table'
import type { TableColumn } from '@astryxdesign/core/Table'
import { Token } from '@astryxdesign/core/Token'
import { Skeleton } from '@astryxdesign/core/Skeleton'
import { Banner } from '@astryxdesign/core/Banner'
import { Button } from '@astryxdesign/core/Button'
import { TextInput } from '@astryxdesign/core/TextInput'
import { api2, type Desk, type PaperOrder, type PaperPosition, type DividendDue } from '../api2'
import { Panel } from '../components/Panel'
import { TimeMachineButton } from '../components/TimeMachine'
import { PaperBuyButton, Signed, axis, tooltip } from '../components/Bits'
import { EXIT_LABELS, lakhs, pct, rupees, signClass } from '../format'

const STATUS: Record<string, 'green' | 'red' | 'yellow' | 'gray'> = { filled: 'green', rejected: 'red', pending: 'yellow', cancelled: 'gray' }
const EXITS: Record<string, string> = { ...EXIT_LABELS, manual: 'Your sell', time: 'Time exit', settlement: 'Settled or written off' }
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
      <PageHeader eyebrow="Today" title="Paper desk"
                  description="Simulated money run by the same rules as the backtests: buys fill at the next open, with stop, target and time exit."
                  meta={['Simulation only', `data to ${fmtDate(d.as_of)}`, `started ${fmtDate(d.started)}`]}
                  actions={<PrintButton file={`Paper desk ${d.as_of ?? ''}`} />} />
      <PrintCover kind="Paper desk statement" title={`Paper desk, ${fmtDate(d.as_of)}`} subtitle={`Simulated capital ${lakhs(d.capital)} since ${fmtDate(d.started)}. No real orders.`}
                  facts={[['Equity', lakhs(d.equity)], ['Return', pct(d.total_return_pct, 2, true)], ['Nifty 50, same money', pct(d.benchmark_return_pct, 2, true)],
                          ['Worst fall', pct(d.max_drawdown_pct)], ['Open positions', `${d.positions.length} of ${r.max_positions}`], ['Closed trades', String(d.stats.trades)],
                          ['Win rate', d.stats.trades ? pct(d.stats.win_rate_pct, 0) : '–']]} />

      {d.positions.some((p) => p.hold || p.waiting_for) && (
        <Panel title="Needs your answer" note="These stops and targets are not being checked">
          <div className="space-y-4">
            {d.positions.filter((p) => p.hold || p.waiting_for || p.stopped_since).map((p) => <Attention key={p.id} p={p} onDone={load} />)}
          </div>
        </Panel>
      )}

      <StatGrid label="Paper desk summary">
        <Stat label="Equity" value={lakhs(d.equity)} large sub={`from ${lakhs(d.capital)}`} />
        <Stat label="Return" value={pct(d.total_return_pct, 2, true)} valueClass={signClass(d.total_return_pct)}
              delta={d.benchmark_return_pct != null && d.total_return_pct != null
                ? <Delta v={d.total_return_pct - d.benchmark_return_pct} d={2} suffix=" pts" title="Ahead of (or behind) the Nifty 50 with the same money" /> : undefined}
              sub={`Nifty 50 ${pct(d.benchmark_return_pct, 2, true)}`} tip="Total return since the desk started, against the Nifty 50 bought with the same money on the same day." />
        <Stat label="Cash" value={lakhs(d.cash)} sub={`${d.positions.length} of ${r.max_positions} slots used`} />
        <Stat label="Worst fall" value={pct(d.max_drawdown_pct)} valueClass={d.max_drawdown_pct ? 'is-bad' : ''} tip="Largest drop from a previous equity peak." />
        <Stat label="Closed trades" value={String(d.stats.trades)} sub={d.stats.trades ? `won ${pct(d.stats.win_rate_pct, 0)}` : 'none yet'} />
        <Stat label="Average trade" value={pct(d.stats.expectancy_pct ?? null, 2, true)} valueClass={signClass(d.stats.expectancy_pct)}
              sub={d.stats.trades ? `realised ${rupees(d.stats.realised_pnl)}` : 'after costs'} tip="Average return per closed trade after costs (expectancy)." />
      </StatGrid>

      <Panel title="Paper equity against the Nifty 50" note={<>
        <span className="legend-swatch" style={{ borderColor: 'var(--color-cool)' }} />Desk
        <span className="legend-swatch ml-3" style={{ borderColor: 'var(--color-muted)', borderTopStyle: 'dashed' }} />Nifty 50, same money</>}>
        {d.equity_curve.length < 2
          ? <EmptyGuide icon={LineIcon} title="The curve starts after the first session"
                        text="Queue a paper buy below. It fills at the next session's open when tradeos daily runs, and the equity curve begins from that day." />
          : <EquityCurve data={d.equity_curve} />}
      </Panel>

      <Panel className="no-print" title="New paper buy" note={`Fills at the next session's open + ${r.slippage_bps} bps. Stop ${pct(r.stop_pct * 100, 0)}, target ${pct(r.target_pct * 100, 0)}, ` +
        `time exit after ${r.time_exit_days} sessions, sector cap ${pct(r.max_sector_weight * 100, 0)}.`}>
        <div className="flex flex-wrap items-end gap-3">
          <TextInput label="NSE symbol" value={sym} onChange={(v) => setSym(v.toUpperCase().trim())} placeholder="e.g. TCS" width={160} size="sm" />
          {sym && <PaperBuyButton key={sym} symbol={sym} source="manual" onDone={load} />}
          {sym && <TimeMachineButton key={`tm-${sym}`} symbol={sym} />}
        </div>
        <p className="mt-2 footnote">You can also paper buy from Stock lookup and the Radar. Every order is kept, including ones the rules rejected.</p>
      </Panel>

      <Panel title="Open positions" note={d.sectors.map((s) => `${s.sector} ${pct(s.weight_pct, 0)}`).join(' · ') || 'None open'} bodyClassName="p-2">
        {d.positions.length === 0 ? <EmptyGuide icon={Wallet} title="No open positions"
                                                  steps={['Pick a stock from the Radar, Screener or Watchlist.', 'Press Paper buy: every risk rule is checked before the order is queued.',
                                                          'It fills at the next open; stop, target and time exit are then managed for you.']} />
          : <Positions rows={d.positions} onOpenStock={onOpenStock} onSell={async (id) => { await api2.paperSell(id); load() }} />}
      </Panel>

      {d.accounting && (d.accounting.clean === false || d.accounting.due.length > 0 || !!d.accounting.dividends) && (
        <Panel title="Dividends and the books" note={d.accounting.text}>
          {d.accounting.clean === false && <p className="text-sm is-bad">The two ways of adding up do not agree, so this page shows the older sums, without dividends. Run <code>tradeos reconcile</code> to see each difference.</p>}
          {d.accounting.due.length > 0 && (
            <ul className="space-y-2 text-sm">{d.accounting.due.map((x) => <Due key={x.event} x={x} onDone={load} />)}</ul>
          )}
        </Panel>
      )}

      {d.pending.length > 0 && (
        <Panel title="Waiting for the next open" bodyClassName="p-2">
          <ul className="px-2 py-1 space-y-2 text-sm">
            {d.pending.map((o) => (
              <li key={o.id} className="flex flex-wrap items-center gap-3">
                <Token label={o.side === 'buy' ? 'Buy' : 'Sell'} size="sm" color={o.side === 'buy' ? 'blue' : 'gray'} />
                <span className="font-medium">{o.symbol}</span>
                <span className="is-muted">fills at the open of {fmtDate(o.fills_on ?? o.placed)}{o.est_qty ? `, about ${o.est_qty} shares` : ''}{o.waiting_for ? '. That price has not arrived yet' : ''}{o.reason ? `. It ${o.reason}` : ''}</span>
                <Button label="Cancel" size="sm" variant="secondary" onClick={async () => { await api2.paperCancel(o.id); load() }} />
              </li>
            ))}
          </ul>
        </Panel>
      )}

      <div className="grid gap-4 lg:grid-cols-2">
        <Panel title="Closed trades" bodyClassName="p-2">
          {d.closed.length === 0 ? <p className="px-2 py-3 text-sm is-muted">No closed trades yet. Each exit lands here with its reason and result.</p> : <Closed rows={d.closed} />}
        </Panel>
        <Panel title="Order log" note="Newest first, rejected orders with the reason" bodyClassName="p-2">
          {d.orders.length === 0 ? <p className="px-2 py-3 text-sm is-muted">No orders yet. Rejected orders are kept too, with the rule that blocked them.</p> : <Orders rows={d.orders} />}
        </Panel>
      </div>

      <p className="footnote">
        The desk uses the backtester's rules on Upstox's end-of-day prices, so paper results and backtests compare like for like. It advances
        with <span className="measured">tradeos daily</span>. It never sends an order anywhere.
      </p>
    </div>
  )
}

function Due({ x, onDone }: { x: DividendDue; onDone: () => void }) {
  const [amount, setAmount] = useState(x.amount.toFixed(2))
  const [date, setDate] = useState('')
  const [msg, setMsg] = useState<string | null>(null)
  const save = async () => {
    setMsg(null)
    try { await api2.paperDividendPaid(x.event, { amount: Number(amount), date: date.trim() }); onDone() } catch (e) { setMsg(String(e).replace(/^Error: /, '')) }
  }
  return (
    <li className="flex flex-wrap items-end gap-3">
      <span><span className="font-medium">{x.symbol}</span> {rupees(x.amount)} due, ex-date {fmtDate(x.ex_date)}</span>
      <TextInput label="Received, after tax" value={amount} onChange={setAmount} width={150} size="sm" />
      <TextInput label="Paid on" value={date} onChange={setDate} placeholder="YYYY-MM-DD" width={130} size="sm" />
      <Button label="Mark as paid" size="sm" variant="secondary" isDisabled={!(Number(amount) > 0) || !date} onClick={save} />
      {msg && <span className="is-bad">{msg}</span>}
    </li>
  )
}

function Attention({ p, onDone }: { p: PaperPosition; onDone: () => void }) {
  const [shares, setShares] = useState('')
  const [exDate, setExDate] = useState('')
  const [msg, setMsg] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const run = async (fn: () => Promise<unknown>) => {
    setBusy(true); setMsg(null)
    try { await fn(); onDone() } catch (e) { setMsg(String(e)) } finally { setBusy(false) }
  }
  const [paid, setPaid] = useState('')
  const [why, setWhy] = useState('')
  const h = p.hold
  if (p.stopped_since && !h) return (
    <div className="space-y-2 text-sm">
      <div className="font-medium">{p.symbol} stopped trading</div>
      <p>There is no price since {fmtDate(p.stopped_since)}. It is still counted at that price and takes up no slot. If you got half of it you would
        lose {rupees(-(p.if_half ?? 0))}, if nothing {rupees(-(p.if_nothing ?? 0))}. Enter what was really paid once you know it.</p>
      <div className="flex flex-wrap items-end gap-3">
        <TextInput label="Paid per share, 0 for nothing" value={paid} onChange={setPaid} width={200} size="sm" />
        <TextInput label="Date" value={exDate} onChange={setExDate} placeholder="YYYY-MM-DD" width={140} size="sm" />
        <TextInput label="Where you know it from" value={why} onChange={setWhy} placeholder="e.g. delisting offer letter" width={240} size="sm" />
        <Button label="Close it at this price" size="sm" variant="primary" isDisabled={busy || paid === '' || !(Number(paid) >= 0) || !exDate || why.trim().length < 3}
                onClick={() => run(() => api2.paperSettle(p.id, { price: Number(paid), date: exDate.trim(), why: why.trim() }))} />
      </div>
      {msg && <p className="is-bad">{msg}</p>}
    </div>
  )
  return (
    <div className="space-y-2 text-sm">
      <div className="font-medium">{p.symbol} {h ? 'is on hold' : `has no price for ${fmtDate(p.waiting_for)}`}</div>
      {h ? (
        <>
          <p>{h.kind === 'jump'
            ? `It opened at ${h.stored_close.toFixed(2)} on ${fmtDate(h.date)}, after a close of ${h.recorded_close.toFixed(2)}. A split, bonus or demerger does this, and so does a real move. A demerger or rights issue is entered on the Portfolio page.`
            : `The stored close for ${fmtDate(h.price_date)} changed from ${h.recorded_close.toFixed(2)} to ${h.stored_close.toFixed(2)}.`}
            {' '}With nothing adjusted you are at {pct(h.unadjusted_pct, 1, true)}. Say what happened, and the missed days are then checked.</p>
          <div className="flex flex-wrap items-end gap-3">
            <TextInput label="New shares per old share" value={shares} onChange={setShares} placeholder="2 for a 1:1 bonus" width={200} size="sm" />
            <TextInput label="Ex-date" value={exDate} onChange={setExDate} placeholder="YYYY-MM-DD" width={140} size="sm" />
            <Button label="Confirm split or bonus" size="sm" variant="primary" isDisabled={busy || !(Number(shares) > 0) || !exDate}
                    onClick={() => run(() => api2.paperResolve(p.id, { action: 'split', shares_per_share: Number(shares), ex_date: exDate.trim() }))} />
            <Button label={h.kind === 'jump' ? 'It was a real move' : 'It was a price correction'} size="sm" variant="secondary" isDisabled={busy}
                    onClick={() => run(() => api2.paperResolve(p.id, { action: h.kind === 'jump' ? 'real' : 'correction' }))} />
          </div>
        </>
      ) : (
        <>
          <p>{p.waiting_note ?? 'Fetch prices again.'} If the stock did not trade that day, say so and the checks continue.</p>
          <Button label="It did not trade" size="sm" variant="secondary" isDisabled={busy} onClick={() => run(() => api2.paperNoTrade(p.id))} />
        </>
      )}
      {msg && <p className="is-bad">{msg}</p>}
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
            <XAxis dataKey="date" {...axis} minTickGap={40} tickFormatter={(v: string) => fmtDate(v, true)} />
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
        <span className="font-medium">{p.symbol}</span> <span className="is-muted text-sm">{p.renamed_to ? `now ${p.renamed_to}, ` : ''}{p.sector}</span></button>) },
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
    { key: 'entry_date', header: 'Held', width: pixel(230), renderCell: (p) => <span className="measured">{fmtDate(p.entry_date)} → {fmtDate(p.exit_date)}</span> },
    { key: 'exit_reason', header: 'Exit', width: pixel(130), renderCell: (p) => <span className="text-sm">{EXITS[p.exit_reason ?? ''] ?? p.exit_reason}</span> },
    { key: 'pnl_pct', header: 'Result', width: pixel(140), align: 'end', renderCell: (p) => <span><Signed v={p.pnl_pct} /> <span className="measured is-muted">{rupees(p.pnl)}</span></span> },
  ], [])
  return <Table data={rows} columns={cols} idKey="id" density="compact" verticalAlign="middle" />
}

function Orders({ rows }: { rows: PaperOrder[] }) {
  const cols = useMemo<TableColumn<PaperOrder>[]>(() => [
    { key: 'placed', header: 'Placed', width: pixel(120), renderCell: (o) => <span className="measured">{fmtDate(o.placed)}</span> },
    { key: 'symbol', header: 'Order', width: proportional(1, { minWidth: 120 }), renderCell: (o) => <span>{o.side} <span className="font-medium">{o.symbol}</span> <span className="is-muted text-sm">{o.source}</span></span> },
    { key: 'status', header: 'Status', width: pixel(100), renderCell: (o) => <Token label={o.status} size="sm" color={STATUS[o.status]} /> },
    { key: 'reason', header: 'Detail', width: proportional(1.5, { minWidth: 160 }), renderCell: (o) => (
      <span className="text-sm">{o.status === 'filled' ? `${o.qty} at ${o.fill_price?.toFixed(2)} on ${o.fill_date}` : o.reason}</span>) },
  ], [])
  return <Table data={rows} columns={cols} idKey="id" density="compact" verticalAlign="middle" />
}
