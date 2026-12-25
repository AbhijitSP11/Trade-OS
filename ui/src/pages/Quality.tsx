import { PageHeader } from '../components/ui'
import { fmtDate } from '../format'
import { useEffect, useState } from 'react'
import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { Table, pixel, proportional } from '@astryxdesign/core/Table'
import type { TableColumn } from '@astryxdesign/core/Table'
import { Token } from '@astryxdesign/core/Token'
import { Skeleton } from '@astryxdesign/core/Skeleton'
import { Banner } from '@astryxdesign/core/Banner'
import { EmptyState } from '@astryxdesign/core/EmptyState'
import { TextInput } from '@astryxdesign/core/TextInput'
import { Selector } from '@astryxdesign/core/Selector'
import { Button } from '@astryxdesign/core/Button'
import { api, type Provider, type Providers, type Quality as QualityData, type QualityRow, type QualityStatus } from '../api'
import { Panel } from '../components/Panel'
import { num, pct } from '../format'
import { axis } from '../components/Bits'
import { api2, type SystemStatus } from '../api2'
import { HealthPanel, PriceChanges } from '../components/HealthPanel'
import { SetupPanel } from '../components/SetupPanel'

const FILL: Record<QualityStatus, string> = {
  VERIFIED: 'var(--color-ok)',
  UNVERIFIED: 'var(--color-rule-2)',
  INVALID: 'var(--color-bad)',
}
const TOKEN: Record<QualityStatus, 'green' | 'gray' | 'red'> = { VERIFIED: 'green', UNVERIFIED: 'gray', INVALID: 'red' }
const LABEL: Record<QualityStatus, string> = { VERIFIED: 'Verified', UNVERIFIED: 'Unverified', INVALID: 'Invalid' }
const MEANING: Record<QualityStatus, string> = {
  VERIFIED: 'Sane, and Yahoo agrees',
  UNVERIFIED: 'Sane, but not confirmed',
  INVALID: 'Broken, never used',
}
const STATUSES: QualityStatus[] = ['VERIFIED', 'UNVERIFIED', 'INVALID']


const providerColumns: TableColumn<Provider & Record<string, unknown>>[] = [
  { key: 'label', header: 'Source', width: proportional(1.2, { minWidth: 170 }), renderCell: (p) => <span className="font-medium">{p.label}</span> },
  { key: 'role', header: 'Role', width: pixel(96), renderCell: (p) => <span className="capitalize">{p.role}</span> },
  { key: 'enabled', header: 'State', width: pixel(84), renderCell: (p) => <Token label={p.enabled ? 'On' : 'Off'} color={p.enabled ? 'green' : 'gray'} size="sm" /> },
  { key: 'official', header: 'Official', width: pixel(80), renderCell: (p) => <span className={p.official ? '' : 'is-muted'}>{p.official ? 'Yes' : 'No'}</span> },
  { key: 'cost', header: 'Cost', width: pixel(120), renderCell: (p) => <span className="measured">{p.cost}</span> },
  { key: 'note', header: 'Note', width: proportional(2.4, { minWidth: 200 }), renderCell: (p) => <span className="text-sm is-muted">{p.note}</span> },
]

const rowColumns: TableColumn<QualityRow>[] = [
  { key: 'date', header: 'Date', width: pixel(116), renderCell: (r) => <span className="measured">{fmtDate(r.date)}</span> },
  { key: 'symbol', header: 'Symbol', width: pixel(130), renderCell: (r) => <span className="font-medium">{r.symbol}</span> },
  { key: 'status', header: 'Status', width: pixel(120), renderCell: (r) => <Token label={LABEL[r.status]} color={TOKEN[r.status]} size="sm" /> },
  { key: 'close', header: 'Close', width: pixel(104), align: 'end', renderCell: (r) => <span className="measured">{num(r.close)}</span> },
  { key: 'yahoo_close', header: 'Yahoo', width: pixel(104), align: 'end', renderCell: (r) => <span className="measured">{num(r.yahoo_close)}</span> },
  { key: 'diff_pct', header: 'Diff', width: pixel(80), align: 'end', renderCell: (r) => <span className="measured">{r.diff_pct == null ? '–' : pct(r.diff_pct, 2)}</span> },
  { key: 'reasons', header: 'Why', width: proportional(3, { minWidth: 260 }), renderCell: (r) => <span className="text-sm">{r.reasons}</span> },
]

function StatusReading({ status, n, total }: { status: QualityStatus; n: number; total: number }) {
  return (
    <div className="px-4 py-3">
      <div className="label flex items-center gap-2">
        <span className="inline-block size-2 rounded-full" style={{ background: FILL[status] }} aria-hidden />
        {LABEL[status]}
      </div>
      <div className="reading-s mt-1">{n.toLocaleString('en-IN')}</div>
      <div className="measured is-muted mt-0.5">{total ? pct((n / total) * 100, 1) : '–'} · {MEANING[status]}</div>
    </div>
  )
}

function stepLine(s: Record<string, unknown>): string {
  if (s.skipped) return `skipped: ${s.skipped}`
  const parts: string[] = []
  if (s.rows != null) parts.push(`${Number(s.rows).toLocaleString('en-IN')} rows`)
  if (s.days != null) parts.push(`${s.days} days`)
  if (s.published_symbols != null) parts.push(`${s.published_symbols} symbols published`)
  const f = s.failures as unknown[] | undefined
  if (f && f.length) parts.push(`${f.length} problems`)
  return parts.join(', ') || 'done'
}

const STEP_LABEL: Record<string, string> = { nse_fetch: 'NSE bhavcopy', upstox_fetch: 'Upstox prices', upstox_today: 'Today, provisional', yahoo_fetch: 'Yahoo cross-check', validate: 'Validate' }

export function Quality() {
  const [q, setQ] = useState<QualityData | null>(null)
  const [prov, setProv] = useState<Providers | null>(null)
  const [rows, setRows] = useState<QualityRow[] | null>(null)
  const [status, setStatus] = useState('open')
  const [symbol, setSymbol] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [shown, setShown] = useState(50)
  const [system, setSystem] = useState<SystemStatus | null>(null)
  const [systemError, setSystemError] = useState<string | null>(null)

  useEffect(() => { api2.system().then(setSystem).catch((e) => setSystemError(String(e))) }, [])

  useEffect(() => {
    Promise.all([api.quality(), api.providers()])
      .then(([a, b]) => { setQ(a); setProv(b) })
      .catch((e) => setError(String(e)))
  }, [])

  useEffect(() => {
    const t = setTimeout(() => {
      api.qualityRows(status === 'open' ? '' : status, symbol).then(setRows).catch((e) => setError(String(e)))
      setShown(50)
    }, 200)
    return () => clearTimeout(t)
  }, [status, symbol])

  if (error) return <Banner status="error" title="Could not load data quality" description={error} collapsible={false} />
  if (!q || !prov) return <Skeleton height={420} />

  const run = q.last_run
  const sources = (
      <div className="grid gap-4 lg:grid-cols-[2fr_1fr]">
        <Panel title="Data sources" note="free end-of-day first" bodyClassName="p-2">
          <Table data={prov.providers.map((p) => ({ ...p, id: p.name }))} columns={providerColumns} idKey="id" density="balanced" verticalAlign="middle" />
        </Panel>
        <Panel title="Last run" note={run ? run.started.replace('T', ' ') : 'never'}>
          {run ? (
            <ul className="space-y-2 text-sm">
              {run.steps.map((s, i) => (
                <li key={i} className="flex justify-between gap-3">
                  <span>{STEP_LABEL[s.step] ?? s.step}</span>
                  <span className="measured is-muted text-right">{stepLine(s)}</span>
                </li>
              ))}
            </ul>
          ) : <p className="text-sm is-muted">Run <code>tradeos eod</code> to fetch data.</p>}
        </Panel>
      </div>
  )
  return (
    <div className="space-y-4">
      <PageHeader eyebrow="Sources" title="Data quality"
                  description="Every daily price is cross-checked against a second source. Backtests use the rows named below; screens and the paper desk also use prices no second source has confirmed yet, never invalid ones."
                  meta={[q.rows ? `${q.symbols} stocks` : 'no end-of-day data yet', q.rows ? `${fmtDate(q.first_date)} to ${fmtDate(q.last_date)}` : null]} />

      {prov.config_error && <Banner status="error" title="Data settings conflict" description={prov.config_error} collapsible={false} />}

      <HealthPanel system={system} error={systemError} />
      <SetupPanel />

      {q.rows === 0 ? (
        <div className="panel py-10">
          <EmptyState
            title="No end-of-day data yet"
            description="Fetch prices and the Yahoo cross-check, then come back. First run: tradeos eod --backfill. An interrupted run continues where it stopped."
          />
        </div>
      ) : null}
      {q.rows === 0 && sources}
      {q.rows > 0 && (
        <>
          <div className="panels grid-cols-1 sm:grid-cols-3">
            {STATUSES.map((s) => <StatusReading key={s} status={s} n={q.counts[s]} total={q.rows} />)}
          </div>

          <div className="grid gap-4 lg:grid-cols-[2fr_1fr]">
            <Panel title="Last 30 trading days" note="rows per day by status">
              <div className="h-64" role="img" aria-label="Rows per trading day, stacked by quality status">
                <ResponsiveContainer width="100%" height="100%">
                  <BarChart data={q.by_date} margin={{ top: 8, right: 8, bottom: 0, left: 0 }}>
                    <CartesianGrid stroke="var(--color-rule)" vertical={false} />
                    <XAxis dataKey="date" {...axis} tickFormatter={(d: string) => d.slice(5)} minTickGap={24} />
                    <YAxis {...axis} width={48} />
                    <Tooltip
                      cursor={{ fill: 'var(--color-paper-3)' }}
                      contentStyle={{ background: 'var(--color-paper-3)', border: '1px solid var(--color-rule)', borderRadius: 6,
                                      fontSize: 13, fontFamily: 'var(--font-outlier)', color: 'var(--color-ink)' }}
                      labelStyle={{ color: 'var(--color-muted)' }}
                    />
                    {STATUSES.map((s) => (
                      <Bar key={s} dataKey={s} name={LABEL[s]} stackId="q" fill={FILL[s]} isAnimationActive={false} />
                    ))}
                  </BarChart>
                </ResponsiveContainer>
              </div>
            </Panel>
            <Panel title="Most common reasons" note="rows not verified">
              {q.top_reasons.length === 0 ? (
                <p className="text-sm is-muted">Every row is verified.</p>
              ) : (
                <ul className="space-y-3">
                  {q.top_reasons.map((r) => (
                    <li key={r.reason}>
                      <div className="mb-1 flex justify-between gap-3 text-sm">
                        <span>{r.reason.replace(/\bN\b/g, 'x')}</span>
                        <span className="measured is-muted">{r.rows.toLocaleString('en-IN')}</span>
                      </div>
                      <div className="bar-track">
                        <div className="bar-fill" style={{ width: `${(r.rows / q.top_reasons[0].rows) * 100}%`, background: 'var(--color-rule-2)' }} />
                      </div>
                    </li>
                  ))}
                </ul>
              )}
            </Panel>
          </div>

          {sources}
          {system && <PriceChanges system={system} />}

          <Panel title="Rows to review" note={`Backtests use ${q.usable_statuses.map((s) => LABEL[s].toLowerCase()).join(' and ')} rows only · Yahoo tolerance ${q.tolerance_pct}%`} bodyClassName="p-2">
            <div className="flex flex-wrap items-center gap-3 px-2 pb-3 pt-1">
              <TextInput label="Search symbol" isLabelHidden value={symbol} onChange={(v) => setSymbol(v)} placeholder="Symbol" width={200} size="sm" />
              <Selector label="Status" isLabelHidden value={status} onChange={(v) => setStatus(v ?? 'open')} width={200} size="sm"
                        options={[{ value: 'open', label: 'Not verified' }, ...STATUSES.map((s) => ({ value: s, label: LABEL[s] }))]} />
              <span className="label ml-auto measured">{rows ? `${rows.length} rows${rows.length >= 500 ? ' (latest 500)' : ''}` : ''}</span>
            </div>
            {rows === null ? <Skeleton height={200} /> : rows.length === 0 ? (
              <p className="px-2 pb-2 text-sm is-muted">No rows match.</p>
            ) : (
              <>
                <Table data={rows.slice(0, shown)} columns={rowColumns} idKey="id" density="compact" verticalAlign="middle" />
                {rows.length > shown && (
                  <div className="flex justify-center p-3">
                    <Button label={`Show ${Math.min(100, rows.length - shown)} more`} variant="secondary" size="sm" onClick={() => setShown(shown + 100)} />
                  </div>
                )}
              </>
            )}
          </Panel>
        </>
      )}

    </div>
  )
}
