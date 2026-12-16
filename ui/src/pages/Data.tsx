import { PageHeader } from '../components/ui'
import { Table, pixel, proportional } from '@astryxdesign/core/Table'
import type { TableColumn } from '@astryxdesign/core/Table'
import { Token } from '@astryxdesign/core/Token'
import { Skeleton } from '@astryxdesign/core/Skeleton'
import { Banner } from '@astryxdesign/core/Banner'
import type { DataStatus } from '../api'
import { Panel } from '../components/Panel'

interface Row extends Record<string, unknown> { id: string; input: string; ok: boolean; detail: string; fix: string }

const columns: TableColumn<Row>[] = [
  { key: 'input', header: 'Input', width: proportional(1, { minWidth: 160 }), renderCell: (r) => <span className="font-medium">{r.input}</span> },
  { key: 'ok', header: 'State', width: pixel(110), renderCell: (r) => <Token label={r.ok ? 'Ready' : 'Missing'} color={r.ok ? 'green' : 'yellow'} size="sm" /> },
  { key: 'detail', header: 'What is there', width: proportional(1.2, { minWidth: 160 }), renderCell: (r) => <span className="measured">{r.detail}</span> },
  { key: 'fix', header: 'How to load it', width: proportional(2, { minWidth: 240 }), renderCell: (r) => r.ok ? <span className="is-muted text-sm">Nothing to do</span> : <code className="code-line">{r.fix}</code> },
]

export function Data({ status, error }: { status: DataStatus | null; error: string | null }) {
  if (error) return <Banner status="error" title="The Trade OS server is not answering" description="Start it with: tradeos serve" collapsible={false} />
  if (!status) return <Skeleton height={320} />
  const rows: Row[] = [
    { id: 'creds', input: 'Dhan (optional, paid)', ok: !status.dhan_enabled || status.dhan_credentials, detail: !status.dhan_enabled ? 'off, not needed' : status.dhan_credentials ? 'found in .env' : 'not set',
      fix: 'Copy .env.example to .env, then add DHAN_CLIENT_ID and DHAN_ACCESS_TOKEN' },
    { id: 'list', input: 'Nifty 500 list', ok: status.constituents > 0, detail: status.constituents ? `${status.constituents} stocks` : 'not imported',
      fix: 'tradeos import-constituents ind_nifty500list.csv' },
    { id: 'changes', input: 'Index change history', ok: status.index_changes > 0, detail: status.index_changes > 0 ? `${status.index_changes} changes` : 'empty',
      fix: 'Fill data/manual/nifty500_changes.csv from NSE Indices press releases' },
    { id: 'prices', input: 'Daily prices', ok: status.price_symbols > 0, detail: status.price_symbols ? `${status.price_symbols} stocks to ${status.price_last_date}` : 'none',
      fix: 'tradeos eod --backfill  (free NSE + Yahoo check)' },
    { id: 'tri', input: 'Nifty 50 TRI', ok: status.benchmark_days > 0, detail: status.benchmark_range ? `${status.benchmark_range[0]} to ${status.benchmark_range[1]}` : 'not imported',
      fix: 'tradeos import-tri NIFTY50_TRI.csv' },
    { id: 'ca', input: 'Corporate actions', ok: status.corporate_actions > 0, detail: status.corporate_actions ? `${status.corporate_actions} events` : 'not imported',
      fix: 'tradeos import-corp-actions CF-CA-equities.csv' },
  ]
  const ready = rows.filter((r) => r.ok).length
  return (
    <div className="space-y-4">
      <PageHeader eyebrow="Sources" title="Data setup"
                  description="Everything Trade OS needs on this computer, what is loaded, and the command that loads what is missing."
                  meta={[`${ready} of ${rows.length} inputs ready`]} />
      <Panel bodyClassName="p-2">
        <Table data={rows} columns={columns} idKey="id" density="balanced" verticalAlign="middle" />
      </Panel>
      <p className="footnote">
        Run these in PowerShell inside the Trade-OS folder with the virtual environment active. The README lists where each file comes from.
      </p>
    </div>
  )
}
