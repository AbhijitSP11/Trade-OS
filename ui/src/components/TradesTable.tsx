import { fmtDate } from '../format'
import { useMemo, useState } from 'react'
import { Table, pixel, proportional, useTableSortable, useTableSortableState } from '@astryxdesign/core/Table'
import type { TableColumn } from '@astryxdesign/core/Table'
import { TextInput } from '@astryxdesign/core/TextInput'
import { Selector } from '@astryxdesign/core/Selector'
import { EmptyState } from '@astryxdesign/core/EmptyState'
import { Button } from '@astryxdesign/core/Button'
import type { Trade } from '../api'
import { EXIT_LABELS, EXIT_TONE, pct, rupees, signClass } from '../format'

const toneClass = { ok: 'is-ok', bad: 'is-bad', cool: 'is-cool', muted: 'is-muted' }

const columns: TableColumn<Trade>[] = [
  { key: 'symbol', header: 'Symbol', width: proportional(1, { minWidth: 110 }), sortable: true,
    renderCell: (t) => <span className="font-medium">{t.symbol}</span> },
  { key: 'sector', header: 'Sector', width: proportional(1.6, { minWidth: 140 }), sortable: true,
    renderCell: (t) => <span className="is-muted">{t.sector}</span> },
  { key: 'entry_date', header: 'Bought', width: pixel(116), sortable: true,
    renderCell: (t) => <span className="measured">{fmtDate(t.entry_date)}</span> },
  { key: 'exit_date', header: 'Sold', width: pixel(116), sortable: true,
    renderCell: (t) => <span className="measured">{fmtDate(t.exit_date)}</span> },
  { key: 'days_held', header: 'Days', width: pixel(72), align: 'end', sortable: true,
    renderCell: (t) => <span className="measured">{t.days_held}</span> },
  { key: 'entry_price', header: 'Buy', width: pixel(104), align: 'end', sortable: true,
    renderCell: (t) => <span className="measured">{t.entry_price.toFixed(2)}</span> },
  { key: 'exit_price', header: 'Sell', width: pixel(104), align: 'end', sortable: true,
    renderCell: (t) => <span className="measured">{t.exit_price.toFixed(2)}</span> },
  { key: 'exit_reason', header: 'Why it ended', width: proportional(1.4, { minWidth: 150 }), sortable: true,
    renderCell: (t) => <span className={toneClass[EXIT_TONE[t.exit_reason] ?? 'muted']}>{EXIT_LABELS[t.exit_reason] ?? t.exit_reason}</span> },
  { key: 'return_pct', header: 'Return', width: pixel(92), align: 'end', sortable: true,
    renderCell: (t) => <span className={`measured ${signClass(t.return_pct)}`}>{pct(t.return_pct, 1, true)}</span> },
  { key: 'pnl', header: 'P&L', width: pixel(120), align: 'end', sortable: true,
    renderCell: (t) => <span className={`measured ${signClass(t.pnl)}`}>{rupees(t.pnl)}</span> },
]

export function TradesTable({ trades }: { trades: Trade[] }) {
  const [q, setQ] = useState('')
  const [reason, setReason] = useState('all')
  const [limit, setLimit] = useState(60)

  const rows = useMemo(() => trades
    .map((t, i) => ({ ...t, id: `${t.symbol}-${t.entry_date}-${i}` }))
    .filter((t) =>
      (reason === 'all' || t.exit_reason === reason) &&
      (!q || `${t.symbol} ${t.sector}`.toLowerCase().includes(q.toLowerCase()))), [trades, q, reason])

  const { sortedData, sortConfig } = useTableSortableState<Trade>({
    data: rows,
    defaultSort: [{ sortKey: 'exit_date', direction: 'descending' }],
  })
  const sortable = useTableSortable<Trade>(sortConfig)

  const reasonOptions = useMemo(() => [
    { value: 'all', label: 'Every exit' },
    ...[...new Set(trades.map((t) => t.exit_reason))].map((r) => ({ value: r, label: EXIT_LABELS[r] ?? r })),
  ], [trades])

  return (
    <div>
      <div className="mb-3 flex flex-wrap items-end gap-3">
        <TextInput label="Search trades" isLabelHidden value={q} onChange={(v) => setQ(v)} placeholder="Symbol or sector" width={240} size="sm" />
        <Selector label="Exit reason" isLabelHidden options={reasonOptions} value={reason} onChange={(v) => setReason(v ?? 'all')} width={220} size="sm" />
        <span className="label ml-auto measured">{rows.length} trades</span>
      </div>
      <Table
        data={sortedData.slice(0, limit)}
        columns={columns}
        idKey="id"
        density="compact"
        hasHover
        plugins={{ sortable }}
        emptyState={<EmptyState title="No trades match" description="Clear the search or pick every exit." isCompact />}
      />
      {sortedData.length > limit && (
        <div className="mt-3">
          <Button label={`Show ${Math.min(100, sortedData.length - limit)} more`} variant="ghost" size="sm" onClick={() => setLimit((l) => l + 100)} />
        </div>
      )}
    </div>
  )
}
