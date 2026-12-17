import { useMemo } from 'react'
import { Table, pixel, proportional } from '@astryxdesign/core/Table'
import type { TableColumn } from '@astryxdesign/core/Table'
import { Token } from '@astryxdesign/core/Token'
import { Button } from '@astryxdesign/core/Button'
import type { PatternTrack, StockPatterns } from '../api'
import { Panel } from './Panel'
import { InfoTip } from './ui'
import { fmtDate, pct, signClass } from '../format'

const DIR_TOKEN: Record<string, 'green' | 'red' | 'gray'> = { bullish: 'green', bearish: 'red', neutral: 'gray' }

type Row = PatternTrack & { key: string }

/** Day after an ISO date, so a range "up to today" includes today's bar. */
export const dayAfter = (d: string) => {
  const t = new Date(`${d}T00:00:00Z`)
  t.setUTCDate(t.getUTCDate() + 1)
  return t.toISOString().slice(0, 10)
}

/**
 * Patterns on one stock: what showed up recently, chart-pattern outlines, and each pattern's
 * track record in this stock next to its record across all stocks.
 */
export function StockPatternsPanel({ data, lastDate, startDate, onSetup }: {
  data: StockPatterns; lastDate: string; startDate?: string
  onSetup?: (symbol: string, start: string, end: string) => void
}) {
  const recent = useMemo(() => {
    const cut = data.marks.length ? data.marks[data.marks.length - 1].date : ''
    const from = new Date(`${cut || lastDate}T00:00:00Z`)
    from.setUTCDate(from.getUTCDate() - 30)
    const f = from.toISOString().slice(0, 10)
    return data.marks.filter((m) => m.date >= f).slice(-12).reverse()
  }, [data, lastDate])
  const rows = useMemo<Row[]>(() => data.track.map((t) => ({ ...t, key: t.pattern })), [data])
  const cols = useMemo<TableColumn<Row>[]>(() => [
    { key: 'label', header: 'Pattern', width: proportional(1.4),
      renderCell: (r) => <span title={r.description}>{r.label}{r.recent && <span className="is-muted"> · last 20 sessions</span>}</span> },
    { key: 'kind', header: 'Kind', width: pixel(80), renderCell: (r) => <span className="is-muted">{r.kind}</span> },
    { key: 'direction', header: 'Points', width: pixel(96), renderCell: (r) => <Token label={r.direction} size="sm" color={DIR_TOKEN[r.direction] ?? 'gray'} /> },
    { key: 'n', header: 'Here', width: pixel(70), align: 'end', renderCell: (r) => <span className="measured">{r.n}</span> },
    { key: 'up_pct', header: 'Up after, here', width: pixel(130), align: 'end',
      renderCell: (r) => <span className="measured">{pct(r.up_pct, 0)} <span className="is-muted">vs {pct(r.base_up_pct, 0)}</span></span> },
    { key: 'edge_10', header: 'Edge, here', width: pixel(96), align: 'end',
      renderCell: (r) => <span className={`measured ${signClass(r.edge_10)}`}>{r.n >= 5 ? pct(r.edge_10, 2, true) : '–'}</span> },
    { key: 'all_edge_10', header: 'Edge, all stocks', width: pixel(130), align: 'end',
      renderCell: (r) => <span className={`measured ${signClass(r.all_edge_10)}`}>{pct(r.all_edge_10, 2, true)}</span> },
    { key: 'holds_up', header: 'Track record', width: pixel(116),
      renderCell: (r) => r.holds_up == null ? <span className="is-muted">no direction</span>
        : <Token label={r.holds_up ? 'Holds up' : 'Not proven'} size="sm" color={r.holds_up ? 'blue' : 'gray'} /> },
  ], [])

  return (
    <Panel title={<span className="inline-flex items-center gap-2">Patterns on this stock
      <InfoTip text={`Every pattern is judged on the close 10 sessions later, using outcomes before ${fmtDate(data.cutoff)} only. Edge is that move minus the move after any day. "Here" counts this stock only, so small numbers are noisy; "all stocks" is the track record across everything you store.`} /></span>}
           note={onSetup && startDate
             ? <Button label="Find stocks with the same setup" size="sm" variant="secondary"
                       tooltip="Take what changed in this stock over the last 20 sessions and scan every stock for the same changes"
                       onClick={() => onSetup(data.symbol, startDate, dayAfter(lastDate))} />
             : undefined}
           bodyClassName="p-2">
      <div className="px-2 pb-3 space-y-2">
        {recent.length === 0
          ? <p className="text-sm is-muted">No candle or chart pattern in the last month.</p>
          : (
            <div className="flex flex-wrap gap-2" aria-label="Recent patterns">
              {recent.map((m) => (
                <Token key={`${m.date}-${m.pattern}`} size="sm" color={DIR_TOKEN[m.direction] ?? 'gray'} label={`${fmtDate(m.date, true)} · ${m.label}`} />
              ))}
            </div>)}
        {data.shapes.length > 0 && (
          <p className="text-sm">
            Chart patterns drawn on the chart: {data.shapes.map((s) => `${s.label} (${fmtDate(s.date, true)})`).join(', ')}.
            <span className="is-muted"> Solid line joins the swings, dashed line is the neckline the close broke.</span>
          </p>)}
      </div>
      {rows.length > 0
        ? <Table data={rows} columns={cols} idKey="key" density="compact" verticalAlign="middle" />
        : <p className="px-2 py-3 text-sm is-muted">Not enough history before {fmtDate(data.cutoff)} for a track record.</p>}
    </Panel>
  )
}
