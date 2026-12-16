import { fmtDate } from '../format'
import { PageHeader } from '../components/ui'
import { useCallback, useEffect, useState } from 'react'
import { Skeleton } from '@astryxdesign/core/Skeleton'
import { Banner } from '@astryxdesign/core/Banner'
import { Button } from '@astryxdesign/core/Button'
import { TextInput } from '@astryxdesign/core/TextInput'
import { Switch } from '@astryxdesign/core/Switch'
import { Token } from '@astryxdesign/core/Token'
import { api2, type Hand, type ReplayBar, type ReplayScore } from '../api2'
import { Panel } from '../components/Panel'
import { Reading, Signed } from '../components/Bits'
import { EXIT_LABELS, pct } from '../format'

export function Practice({ initialSymbol = '' }: { initialSymbol?: string }) {
  const [score, setScore] = useState<ReplayScore | null>(null)
  const [hand, setHand] = useState<Hand | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [symbol, setSymbol] = useState(initialSymbol)
  const [blind, setBlind] = useState(true)
  const [stop, setStop] = useState('')
  const [target, setTarget] = useState('')
  const [note, setNote] = useState('')

  const refresh = useCallback(async () => {
    const h = await api2.replayHome()
    setScore(h.scorecard)
    return h
  }, [])
  useEffect(() => {
    refresh().then((h) => (h.open_hand ? api2.hand(h.open_hand).then(setHand) : null)).catch((e) => setError(String(e)))
  }, [refresh])

  const act = async (fn: () => Promise<Hand>) => {
    setBusy(true); setError(null)
    try { setHand(await fn()); await refresh() } catch (e) { setError(String(e)) } finally { setBusy(false) }
  }
  const call = (action: 'buy' | 'avoid') => act(() => api2.call(hand!.id, {
    action, note, stop_pct: stop ? Number(stop) : undefined, target_pct: target ? Number(target) : undefined,
  }))

  if (!score && !error) return <Skeleton height={420} />
  const open = hand?.status === 'open'

  return (
    <div className="space-y-4">
      <PageHeader eyebrow="Strategy" title="Practice: bar replay"
                  description="A past chart up to one day. Step forward bar by bar, call Buy or Avoid, then the future is shown and your call is scored against buying every hand."
                  meta={['Kept apart from the journal']} />
      {error && <Banner status="error" title="Replay problem" description={error} collapsible={false} />}

      {score && score.hands > 0 && (
        <section className="panels sm:grid-cols-2 lg:grid-cols-4" aria-label="Practice scorecard">
          <Reading label="Hands played" value={String(score.hands)} sub={`${score.buys} buys, ${score.avoids} avoids`} />
          <Reading label="Buys that made money" value={pct(score.buy_win_pct, 0)} sub={`avoids right ${pct(score.avoid_correct_pct, 0)}`} />
          <Reading label="Your average buy" value={pct(score.your_avg_buy_pct, 2, true)} sub={`buying every hand ${pct(score.baseline_avg_pct, 2, true)}`} />
          <Reading label="Skill" value={pct(score.skill_pct, 2, true)} cls={(score.skill_pct ?? 0) >= 0 ? 'is-ok' : 'is-bad'} sub={score.note?.split('.')[1]?.trim()} />
        </section>
      )}

      <Panel title={hand ? (hand.symbol ? `${hand.symbol}${hand.company ? ` · ${hand.company}` : ''}` : 'Blind hand') : 'Deal a hand'}
             note={hand ? (hand.cursor ? `Decision day ${hand.cursor}` : `${hand.steps} sessions stepped`) : 'Random liquid Nifty 500 stock, random day before the held-back period'}>
        {(!hand || !open) && (
          <div className="flex flex-wrap items-end gap-3 pb-3">
            <TextInput label="Stock (blank = random)" value={symbol} onChange={(v) => setSymbol(v.toUpperCase().trim())} width={180} size="sm" />
            <Switch label="Blind (hide name, dates and prices)" value={blind} onChange={setBlind} />
            <Button label={busy ? 'Dealing…' : hand ? 'Deal the next hand' : 'Deal a hand'} size="sm" variant="primary" isDisabled={busy}
                    onClick={() => act(() => api2.deal(symbol || null, blind))} />
          </div>
        )}
        {hand && <Candles bars={hand.bars} />}
        {hand && open && (
          <div className="mt-3 space-y-3">
            <div className="flex flex-wrap gap-2">
              <Button label="Next session" size="sm" variant="secondary" isDisabled={busy || !hand.can_step} onClick={() => act(() => api2.step(hand.id, 1))} />
              <Button label="Skip 5" size="sm" variant="secondary" isDisabled={busy || !hand.can_step} onClick={() => act(() => api2.step(hand.id, 5))} />
              <Button label="Skip 20" size="sm" variant="secondary" isDisabled={busy || !hand.can_step} onClick={() => act(() => api2.step(hand.id, 20))} />
            </div>
            <div className="flex flex-wrap items-end gap-3">
              <TextInput label={`Stop % (default ${+hand.rules.stop_pct.toFixed(2)})`} value={stop} onChange={setStop} width={150} size="sm" />
              <TextInput label={`Target % (default ${+hand.rules.target_pct.toFixed(2)})`} value={target} onChange={setTarget} width={160} size="sm" />
              <TextInput label="Why (optional)" value={note} onChange={setNote} width={260} size="sm" />
              <Button label="Buy at next open" size="sm" variant="primary" isDisabled={busy} onClick={() => call('buy')} />
              <Button label="Avoid" size="sm" variant="secondary" isDisabled={busy} onClick={() => call('avoid')} />
            </div>
            <p className="text-sm is-muted">Exits follow the desk: stop and target from the fill, gaps fill at the open, time exit after {hand.rules.time_exit} sessions.</p>
          </div>
        )}
        {hand && !open && hand.result && (
          <div className="mt-3 flex flex-wrap items-center gap-3 text-sm">
            <Token label={hand.result.correct ? 'Right call' : 'Wrong call'} size="sm" color={hand.result.correct ? 'green' : 'red'} />
            <span>You said <b>{hand.call?.action}</b> on {hand.call?.date}. Buying at the next open ended with{' '}
              <b>{EXIT_LABELS[hand.result.outcome] ?? hand.result.outcome}</b> after {hand.result.sessions} sessions: <Signed v={hand.result.buy_return_pct} d={2} />.</span>
          </div>
        )}
      </Panel>

      {score && score.recent.length > 0 && (
        <Panel title="Recent hands">
          <ul className="space-y-1 text-sm">
            {score.recent.map((r) => (
              <li key={r.id} className="flex flex-wrap gap-3">
                <span className="measured is-muted w-24">{fmtDate(r.date)}</span><span className="font-medium w-28">{r.symbol}</span>
                <span className="w-14">{r.action}</span><span className="w-36">{EXIT_LABELS[r.outcome] ?? r.outcome}</span>
                <Signed v={r.return_pct} /> <span className={r.correct ? 'is-ok' : 'is-bad'}>{r.correct ? 'right' : 'wrong'}</span>
              </li>
            ))}
          </ul>
        </Panel>
      )}
      <p className="footnote">Practice hands are kept apart from the journal, so they never mix with real forecasts. Days in the held-back research period are never dealt.</p>
    </div>
  )
}

function Candles({ bars }: { bars: ReplayBar[] }) {
  if (!bars.length) return null
  const W = 1000, H = 340, VH = 60, pad = 4
  const lo = Math.min(...bars.map((b) => b.low)), hi = Math.max(...bars.map((b) => b.high))
  const vmax = Math.max(...bars.map((b) => b.volume)) || 1
  const step = W / bars.length
  const y = (p: number) => pad + (hi - p) / (hi - lo || 1) * (H - 2 * pad)
  const line = (key: 'sma50' | 'sma200') => bars.map((b, i) => (b[key] == null ? null : `${(i + 0.5) * step},${y(b[key] as number)}`)).filter(Boolean).join(' ')
  const cut = bars.findIndex((b) => b.future)
  return (
    <svg viewBox={`0 0 ${W} ${H + VH}`} className="w-full h-auto" role="img" aria-label="Candle chart up to the decision day">
      {bars.map((b, i) => {
        const up = b.close >= b.open
        const x = i * step
        const col = up ? 'var(--color-ok)' : 'var(--color-bad)'
        return (
          <g key={i} opacity={b.future ? 0.55 : 1}>
            <line x1={x + step / 2} x2={x + step / 2} y1={y(b.high)} y2={y(b.low)} stroke={col} strokeWidth={1} />
            <rect x={x + step * 0.15} width={Math.max(1, step * 0.7)} y={y(Math.max(b.open, b.close))}
                  height={Math.max(1, Math.abs(y(b.open) - y(b.close)))} fill={col} />
            <rect x={x + step * 0.15} width={Math.max(1, step * 0.7)} y={H + VH - (b.volume / vmax) * (VH - 6)} height={(b.volume / vmax) * (VH - 6)}
                  fill="var(--color-muted)" opacity={0.35} />
          </g>
        )
      })}
      <polyline points={line('sma50')} fill="none" stroke="var(--color-cool)" strokeWidth={1.5} />
      <polyline points={line('sma200')} fill="none" stroke="var(--color-series-2)" strokeWidth={1.5} />
      {cut > 0 && <line x1={cut * step} x2={cut * step} y1={0} y2={H + VH} stroke="var(--color-ink-2)" strokeDasharray="4 4" />}
      <text x={W - 4} y={14} textAnchor="end" fontSize={12} fill="var(--color-muted)">{hi.toFixed(2)}</text>
      <text x={W - 4} y={H - 6} textAnchor="end" fontSize={12} fill="var(--color-muted)">{lo.toFixed(2)}</text>
      <text x={4} y={14} fontSize={12} fill="var(--color-cool)">50-day</text>
      <text x={60} y={14} fontSize={12} fill="var(--color-series-2)">200-day</text>
    </svg>
  )
}
