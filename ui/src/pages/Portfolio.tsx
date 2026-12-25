import { fmtDate } from '../format'
import { PageHeader, EmptyGuide } from '../components/ui'
import { Briefcase } from 'lucide-react'
import { useCallback, useEffect, useMemo, useState } from 'react'
import { Table, pixel, proportional, useTableSortable, useTableSortableState } from '@astryxdesign/core/Table'
import type { TableColumn } from '@astryxdesign/core/Table'
import { FileInput } from '@astryxdesign/core/FileInput'
import { Selector } from '@astryxdesign/core/Selector'
import { Token } from '@astryxdesign/core/Token'
import { Skeleton } from '@astryxdesign/core/Skeleton'
import { Banner } from '@astryxdesign/core/Banner'
import { TextInput } from '@astryxdesign/core/TextInput'
import { api, type Holding, type Portfolio as PortfolioData, type Tracking } from '../api'
import { Button } from '@astryxdesign/core/Button'
import { TrackingPanel } from '../components/TrackingPanel'
import { ActionsPanel } from '../components/ActionsPanel'
import { Panel } from '../components/Panel'
import { pct, rupees, signClass } from '../format'

const TREND_TOKEN: Record<string, 'green' | 'red' | 'gray'> = { Uptrend: 'green', Downtrend: 'red', Mixed: 'gray', 'Not enough history': 'gray' }
const CHANGE_LABEL = { new: 'New', sold: 'Sold', added: 'Added', reduced: 'Reduced', 'new ISIN': 'New ISIN' }
const ACCEPT = '.xlsx,.xls,.csv'

const signedPct = (v: number | null | undefined) => <span className={`measured ${signClass(v)}`}>{pct(v, 1, true)}</span>
const price = (v: number | null | undefined) => (v == null ? '–' : v.toLocaleString('en-IN', { minimumFractionDigits: 2, maximumFractionDigits: 2 }))

function Reading({ label, value, sub, cls = '' }: { label: string; value: string; sub?: string; cls?: string }) {
  return (
    <div className="px-4 py-3">
      <div className="label">{label}</div>
      <div className={`reading-s mt-1 ${cls}`}>{value}</div>
      {sub && <div className="measured is-muted mt-0.5">{sub}</div>}
    </div>
  )
}

function columns(onOpenStock: (s: string) => void, tracked: Set<string>, onTrack: (h: Holding, on: boolean) => void): TableColumn<Holding>[] {
  return [
    { key: 'symbol', header: 'Stock', width: proportional(1.4, { minWidth: 170 }), sortable: true, renderCell: (h) => (
      <div className="min-w-0">
        {h.symbol
          ? <button type="button" className="link-sym" onClick={() => onOpenStock(h.symbol!)}>{h.symbol}</button>
          : <span className="font-medium is-muted">No NSE symbol</span>}
        <div className="text-xs is-muted truncate">{h.name}</div>
      </div>) },
    { key: 'track', header: 'Daily tracking', width: pixel(132), renderCell: (h) => (
      !h.symbol ? <span className="text-sm is-muted">–</span>
        : tracked.has(h.symbol)
          ? <Button label="Tracking ✓" size="sm" variant="ghost" tooltip="Recording its close every trading day. Click to stop." onClick={() => onTrack(h, false)} />
          : <Button label="Track daily" size="sm" variant="secondary" onClick={() => onTrack(h, true)} />) },
    { key: 'qty', header: 'Qty', width: pixel(72), align: 'end', sortable: true, renderCell: (h) => <span className="measured">{h.qty.toLocaleString('en-IN')}</span> },
    { key: 'avg_price', header: 'Avg cost', width: pixel(96), align: 'end', sortable: true, renderCell: (h) => <span className="measured">{h.avg_price == null ? 'unknown' : price(h.avg_price)}</span> },
    { key: 'price', header: 'Price', width: pixel(96), align: 'end', sortable: true, renderCell: (h) => <span className="measured">{price(h.price)}</span> },
    { key: 'value', header: 'Value', width: pixel(112), align: 'end', sortable: true, renderCell: (h) => <span className="measured">{rupees(h.value)}</span> },
    { key: 'weight_pct', header: 'Weight', width: pixel(92), align: 'end', sortable: true, renderCell: (h) => <span className="measured">{pct(h.weight_pct, 1)}</span> },
    { key: 'pnl', header: 'P&L', width: pixel(104), align: 'end', sortable: true, renderCell: (h) => <span className={`measured ${signClass(h.pnl)}`}>{h.pnl == null ? '–' : rupees(h.pnl)}</span> },
    { key: 'pnl_pct', header: 'P&L %', width: pixel(80), align: 'end', sortable: true, renderCell: (h) => signedPct(h.pnl_pct) },
    { key: 'ret_1m', header: '1M', width: pixel(72), align: 'end', sortable: true, renderCell: (h) => signedPct(h.ret_1m) },
    { key: 'ret_1y', header: '1Y', width: pixel(88), align: 'end', sortable: true, renderCell: (h) => signedPct(h.ret_1y) },
    { key: 'cagr_5y', header: '5Y/yr', width: pixel(76), align: 'end', sortable: true, renderCell: (h) => signedPct(h.cagr_5y) },
    { key: 'trend', header: 'Trend', width: pixel(112), sortable: true, renderCell: (h) => <Token label={h.trend === 'Not enough history' ? 'Short history' : h.trend} color={TREND_TOKEN[h.trend] ?? 'gray'} size="sm" /> },
    { key: 'flags', header: 'Flags', width: proportional(2.6, { minWidth: 260 }), renderCell: (h) => (
      h.flags.length ? <ul className="text-sm space-y-0.5">{h.flags.map((f) => <li key={f}>{f}</li>)}</ul> : <span className="text-sm is-muted">None</span>) },
  ]
}

export function Portfolio({ onOpenStock }: { onOpenStock: (symbol: string) => void }) {
  const [data, setData] = useState<PortfolioData | null>(null)
  const [asOf, setAsOf] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [file, setFile] = useState<File | null>(null)
  const [upload, setUpload] = useState<{ status: 'success' | 'error'; text: string } | null>(null)
  const [q, setQ] = useState('')
  const [only, setOnly] = useState('all')
  const [tracking, setTracking] = useState<Tracking | null>(null)
  const [trackErr, setTrackErr] = useState<string | null>(null)
  useEffect(() => { api.tracking().then(setTracking).catch((e) => setTrackErr(String(e))) }, [])
  const tracked = useMemo(() => new Set((tracking?.stocks ?? []).map((s) => s.symbol)), [tracking])
  const onTrack = useCallback(async (h: Holding, on: boolean) => {
    setTrackErr(null)
    try { setTracking(await api.setTracking(h.symbol!, on, h.isin, h.name)) } catch (e) { setTrackErr(String(e).replace(/^Error: /, '')) }
  }, [])

  const load = useCallback((date = asOf) => {
    api.portfolio(date).then(setData).catch((e) => setError(String(e)))
  }, [asOf])
  useEffect(() => { load() }, [load])

  const onUpload = async (f: File | File[] | null) => {
    const one = Array.isArray(f) ? f[0] : f
    if (!one) return
    try {
      const r = await api.uploadPortfolio(one)
      const extra = r.unmatched.length ? ` ${r.unmatched.length} not matched to NSE: ${r.unmatched.join(', ')}.` : ''
      setUpload({ status: 'success', text: `${r.replaced ? 'Replaced' : 'Added'} the statement as on ${r.as_of}: ${r.holdings} holdings.${extra}` })
      setAsOf(''); setFile(null); load('')
    } catch (e) {
      setUpload({ status: 'error', text: String(e).replace(/^Error: /, '') })
    }
  }

  const held = useMemo(() => (data?.holdings ?? []).map((h) => h.symbol).filter((s): s is string => !!s).sort(), [data])
  const rows = useMemo(() => (data?.holdings ?? []).filter((h) =>
    (only === 'all' || (only === 'flagged' && h.flags.length > 0) || (only === 'loss' && (h.pnl ?? 0) < 0)) &&
    (!q || `${h.symbol ?? ''} ${h.name}`.toLowerCase().includes(q.toLowerCase()))), [data, q, only])
  const { sortedData, sortConfig } = useTableSortableState<Holding>({ data: rows, defaultSort: [{ sortKey: 'value', direction: 'descending' }] })
  const sortable = useTableSortable<Holding>(sortConfig)
  const cols = useMemo(() => columns(onOpenStock, tracked, onTrack), [onOpenStock, tracked, onTrack])

  const uploader = (mode: 'dropzone' | 'input') => (
    <FileInput label="Upload holdings statement" isLabelHidden={mode === 'input'} mode={mode} accept={ACCEPT} value={file}
               onChange={(f) => setFile(Array.isArray(f) ? f[0] ?? null : f)} changeAction={onUpload} maxSize={5_000_000}
               placeholder={mode === 'input' ? 'Upload new statement' : undefined}
               description={mode === 'dropzone' ? 'The Groww "Holdings statement for stocks" export, as .xlsx or .csv. Upload a newer one any time; the same date replaces the old copy.' : undefined}
               width={mode === 'input' ? 260 : '100%'} />
  )

  if (error) return <Banner status="error" title="Could not load the portfolio" description={error} collapsible={false} />
  if (!data) return <Skeleton height={420} />

  const t = data.totals
  return (
    <div className="space-y-4">
      <PageHeader eyebrow="Today" title="Portfolio"
                  description="Your real holdings from the broker statement, valued at the latest close and checked every day for trend breaks, big falls and concentration."
                  meta={data.as_of && t ? [`Statement ${fmtDate(data.as_of)}`, `prices to ${t.market_date ? fmtDate(t.market_date) : 'statement date'}`, 'stays on this computer'] : ['stays on this computer']}
                  actions={data.as_of ? (
                    <>
                      {data.snapshots.length > 1 && (
                        <Selector label="Statement date" isLabelHidden size="sm" width={180} value={asOf || data.as_of}
                                  onChange={(v) => setAsOf(v ?? '')}
                                  options={[...data.snapshots].reverse().map((s) => ({ value: s, label: `Statement ${fmtDate(s)}` }))} />
                      )}
                      {uploader('input')}
                    </>
                  ) : undefined} />

      {upload && <Banner status={upload.status} title={upload.status === 'success' ? 'Statement imported' : 'Could not read that file'} description={upload.text} onDismiss={() => setUpload(null)} />}

      {!data.as_of || !t ? (
        <div className="panel p-6 space-y-4">
          <EmptyGuide icon={Briefcase} title="No holdings yet"
                      steps={['In Groww, download your "Holdings statement for stocks" as .xlsx or .csv.',
                              'Drop it below. Each stock is matched to NSE by ISIN; nothing leaves this computer.',
                              'Every evening tradeos daily values it at the latest close and flags trend breaks, big falls and concentration.']} />
          {uploader('dropzone')}
        </div>
      ) : (
        <>
          <div className="panels grid-cols-2 md:grid-cols-5">
            <Reading label="Value today" value={rupees(t.value)} cls="is-cool" sub={t.statement_value != null ? `statement ${rupees(t.statement_value)}` : undefined} />
            <Reading label="Unrealised P&L" value={rupees(t.pnl)} cls={signClass(t.pnl)} sub={`${pct(t.pnl_pct, 1, true)} on ${rupees(t.cost)} cost${t.dividends_since > 0 ? `, plus ${rupees(t.dividends_since)} dividends since the statement` : ''}`} />
            <Reading label="Today" value={rupees(t.day_change)} cls={signClass(t.day_change)} sub={t.market_date ?? undefined} />
            <Reading label="Unknown buy price" value={rupees(t.unknown_cost_value)} sub="left out of P&L" />
            <Reading label="Holdings with flags" value={`${t.flagged} of ${t.holdings}`} sub="see Flags column" />
          </div>

          {trackErr && <Banner status="error" title="Tracking" description={trackErr} onDismiss={() => setTrackErr(null)} />}
          {tracking && <TrackingPanel data={tracking} onChange={setTracking} onOpenStock={onOpenStock} />}

          <Panel title="Holdings" note="Measurements from NSE data, not advice" bodyClassName="p-2">
            <div className="flex flex-wrap items-center gap-3 px-2 pb-3 pt-1">
              <TextInput label="Search holdings" isLabelHidden value={q} onChange={(v) => setQ(v)} placeholder="Symbol or name" width={220} size="sm" />
              <Selector label="Show" isLabelHidden size="sm" width={180} value={only} onChange={(v) => setOnly(v ?? 'all')}
                        options={[{ value: 'all', label: 'All holdings' }, { value: 'flagged', label: 'With flags' }, { value: 'loss', label: 'In loss' }]} />
              <span className="label ml-auto measured">{rows.length} holdings</span>
            </div>
            <Table data={sortedData} columns={cols} idKey="id" density="compact" verticalAlign="middle" hasHover plugins={{ sortable }} />
          </Panel>

          <ActionsPanel symbols={held} onChange={load} />

          <div className="grid gap-4 lg:grid-cols-2">
            <Panel title="Where the money is" note="by Nifty 500 industry">
              <ul className="space-y-3">
                {(data.sectors ?? []).map((s) => (
                  <li key={s.sector}>
                    <div className="mb-1 flex justify-between gap-3 text-sm">
                      <span>{s.sector}</span>
                      <span className="measured is-muted">{pct(s.weight_pct, 1)}</span>
                    </div>
                    <div className="bar-track"><div className="bar-fill" style={{ width: `${s.weight_pct}%`, background: 'var(--color-cool)' }} /></div>
                  </li>
                ))}
              </ul>
            </Panel>
            <Panel title="Changes" note={data.previous ? `since statement ${data.previous}` : 'upload a newer statement to see changes'}>
              {data.changes && data.changes.length > 0 ? (
                <ul className="space-y-2 text-sm">
                  {data.changes.map((c) => (
                    <li key={c.isin} className="flex justify-between gap-3">
                      <span><Token label={CHANGE_LABEL[c.kind]} size="sm" color={c.kind === 'sold' || c.kind === 'reduced' ? 'red' : 'green'} /> <span className="ml-2">{c.name}</span></span>
                      <span className="measured is-muted">{c.qty_before} → {c.qty_after}</span>
                    </li>
                  ))}
                </ul>
              ) : <p className="text-sm is-muted">{data.previous ? 'No quantity changes.' : 'This is your first statement.'}</p>}
              {(data.meta?.warnings?.length ?? 0) > 0 && (
                <ul className="mt-4 space-y-1 text-sm is-muted">{data.meta!.warnings!.map((w) => <li key={w}>{w}</li>)}</ul>
              )}
              <p className="mt-4 text-sm is-muted">
                A stock with no NSE symbol? Run <code>tradeos nse-masters</code>, or add an <code>isin,symbol</code> row to <code>data/manual/portfolio_symbols.csv</code>.
              </p>
            </Panel>
          </div>
        </>
      )}
    </div>
  )
}
