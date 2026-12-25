import { useState } from 'react'
import { Button } from '@astryxdesign/core/Button'
import { api2, type BuyPreview } from '../api2'
import { pct, signClass } from '../format'

export const axis = {
  stroke: 'var(--color-muted)',
  tick: { fill: 'var(--color-muted)', fontSize: 11, fontFamily: 'var(--font-outlier)' },
  tickLine: false,
  axisLine: false,
}
export const tooltip = {
  contentStyle: {
    background: 'var(--color-paper-2)', border: '1px solid var(--color-rule-2)', borderRadius: 8, fontSize: 12,
    fontFamily: 'var(--font-outlier)', color: 'var(--color-ink)', padding: '8px 10px', fontVariantNumeric: 'tabular-nums',
  },
  labelStyle: { color: 'var(--color-muted)', fontSize: 11, marginBottom: 4 },
  itemStyle: { padding: '1px 0' },
  cursor: { stroke: 'var(--color-rule-2)' },
}

export const Signed = ({ v, d = 1 }: { v: number | null | undefined; d?: number }) =>
  <span className={`measured ${signClass(v)}`}>{pct(v, d, true)}</span>

export function Reading({ label, value, sub, cls = '' }: { label: string; value: string; sub?: string; cls?: string }) {
  return (
    <div className="px-4 py-3">
      <div className="label">{label}</div>
      <div className={`reading-s mt-1 ${cls}`}>{value}</div>
      {sub && <div className="measured is-muted mt-1">{sub}</div>}
    </div>
  )
}

/** Preview a paper buy (every risk gate shown), then queue it for the next open. Simulation only. */
const STALE_CHECK = 'Every held stock is priced and checked'

export function PaperBuyButton({ symbol, source, onDone }: { symbol: string; source: string; onDone?: () => void }) {
  const [pv, setPv] = useState<BuyPreview | null>(null)
  const [msg, setMsg] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const preview = async () => {
    setBusy(true); setMsg(null)
    try { setPv(await api2.previewBuy(symbol)) } catch (e) { setMsg(String(e)) } finally { setBusy(false) }
  }
  const onlyStale = pv != null && !pv.ok && pv.checks.every((c) => c.ok || c.check === STALE_CHECK)
  const place = async () => {
    setBusy(true)
    try {
      const o = await api2.paperBuy(symbol, source, '', onlyStale)
      setMsg(o.status === 'pending' ? `Queued: about ${o.preview.est_qty} shares at the next open (order ${o.id}).` : `Rejected: ${o.reason}`)
      setPv(null)
      onDone?.()
    } catch (e) { setMsg(String(e)) } finally { setBusy(false) }
  }
  if (!pv) {
    return (
      <span className="inline-flex flex-wrap items-center gap-2">
        <Button label="Paper buy…" size="sm" variant="secondary" isDisabled={busy} onClick={preview} />
        {msg && <span className="text-sm is-muted">{msg}</span>}
      </span>
    )
  }
  return (
    <div className="panel p-3 text-sm space-y-2 max-w-[60ch]">
      <div className="font-medium">Paper buy {pv.symbol} at the next open</div>
      <ul className="space-y-1">
        {pv.checks.map((c) => (
          <li key={c.check}><span className={c.ok ? 'is-ok' : 'is-bad'}>{c.ok ? 'OK' : 'No'}</span> {c.check}
            {c.detail && <span className="is-muted"> · {c.detail}</span>}</li>
        ))}
      </ul>
      {pv.est_qty != null && pv.est_qty > 0 && (
        <p className="measured">About {pv.est_qty} shares at ~{pv.est_price?.toFixed(2)} (₹{Math.round(pv.est_value ?? 0).toLocaleString('en-IN')}),
          stop {pv.est_stop?.toFixed(2)}, target {pv.est_target?.toFixed(2)}, time exit after {pv.time_exit_sessions} sessions.
          Levels reset from the actual fill.
          {pv.est_loss_at_stop != null && <> If the stop is hit you lose about ₹{Math.round(pv.est_loss_at_stop).toLocaleString('en-IN')}
            {pv.size_mode === 'risk' ? ` (sized to risk ${((pv.risk_per_trade_pct ?? 0) * 100).toFixed(1)}% of equity)` : ' (equal-weight sizing)'}, more if it gaps down.</>}</p>
      )}
      <div className="flex gap-2">
        <Button label={pv.ok ? 'Queue paper buy' : onlyStale ? 'Buy anyway' : 'Blocked by the rules'} size="sm" variant="primary" isDisabled={(!pv.ok && !onlyStale) || busy} onClick={place} />
        <Button label="Cancel" size="sm" variant="secondary" onClick={() => setPv(null)} />
      </div>
    </div>
  )
}
