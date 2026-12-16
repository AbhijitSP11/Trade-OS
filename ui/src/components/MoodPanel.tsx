import { fmtDate } from '../format'
import { useEffect, useState } from 'react'
import { api2, type Mood } from '../api2'
import { Panel } from './Panel'
import { pct } from '../format'

const TONE: Record<string, string> = { good: 'is-ok', caution: 'is-warn', weak: 'is-bad', unknown: '' }
const WORDS: Record<string, string> = {
  good: 'Good: every check that can be measured passes.',
  caution: 'Caution: one of the two checks fails.',
  weak: 'Weak: every check that can be measured fails.',
  unknown: 'Not enough history yet to judge.',
}
const GATE: Record<string, string> = {
  off: 'The buy gate is off: the mood is shown, nothing is blocked.',
  weak: 'Gate "weak": new buys are blocked on weak days.',
  caution: 'Gate "caution": new buys only on good days.',
}

/** Market mood ("context"): Nifty trend + breadth, the buy gate, and the last on/off backtest. */
export function MoodPanel() {
  const [m, setM] = useState<Mood | null>(null)
  useEffect(() => { api2.regime().then(setM).catch(() => setM(null)) }, [])
  if (!m || !m.date) return null
  const t = m.last_test
  const strip = m.series.slice(-120)
  return (
    <Panel title="Market mood" note={`${fmtDate(m.date)} · read before any new buy`}>
      <div className="grid gap-4 lg:grid-cols-[minmax(0,2fr)_minmax(0,3fr)]">
        <div className="space-y-2 text-sm">
          <div className="flex flex-wrap items-center gap-2">
            <span className={`stat-chip ${TONE[m.mood]}`}><b>{m.mood.charAt(0).toUpperCase() + m.mood.slice(1)}</b></span>
            {m.blocked && <span className="stat-chip is-bad"><b>New buys blocked</b></span>}
          </div>
          <p>{WORDS[m.mood]}</p>
          <ul className="space-y-1">
            <li><span className={m.index_up ? 'is-ok' : m.index_up === false ? 'is-bad' : 'is-muted'}>{m.index_up ? '✓' : m.index_up === false ? '✗' : '–'}</span>{' '}
              {m.index_label ?? 'Nifty 50'} {m.index_close?.toLocaleString('en-IN')} vs its {m.index_sma_days}-day average {m.index_sma?.toLocaleString('en-IN') ?? '–'}</li>
            <li><span className={m.breadth_ok ? 'is-ok' : m.breadth_ok === false ? 'is-bad' : 'is-muted'}>{m.breadth_ok ? '✓' : m.breadth_ok === false ? '✗' : '–'}</span>{' '}
              {m.above_200d_pct == null
                ? `Breadth not measured: needs at least 20 index stocks with a 200-day average (${m.stocks} now)`
                : `${pct(m.above_200d_pct, 0)} of ${m.stocks} stocks above their 200-day average (needs ${m.breadth_min.toFixed(0)}%)`}</li>
          </ul>
          <p className="is-muted">{GATE[m.gate]} Change it in settings.toml [regime].</p>
          <div className="mood-strip" role="img" aria-label="Mood over the last sessions">
            {strip.map((d) => <span key={d.date} className={`mood-${d.mood}`} title={`${fmtDate(d.date)}: ${d.mood}`} />)}
          </div>
          <p className="text-xs is-muted">Last {strip.length} sessions: green good, amber caution, red weak.</p>
        </div>
        <div className="space-y-2">
          <h3 className="text-sm font-semibold">Does the gate help? (backtest, before the held-back period)</h3>
          {!t ? <p className="text-sm is-muted">Not tested yet. Run <code>tradeos regime --test</code> to backtest the gate off, "weak" and "caution" side by side.</p> : (
            <div className="table-scroll">
              <table className="data-table">
                <thead><tr><th>Gate</th><th className="num">Blocked days</th><th className="num">CAGR</th><th className="num">Sharpe</th><th className="num">Worst fall</th><th className="num">Trades</th><th className="num">Won</th></tr></thead>
                <tbody>{t.rows.map((r) => (
                  <tr key={r.gate}><td>{r.gate}</td><td className="num">{r.blocked_evenings}</td><td className="num">{pct(r.cagr_pct, 1)}</td>
                    <td className="num">{r.sharpe?.toFixed(2) ?? '–'}</td><td className="num is-bad">{pct(r.max_drawdown_pct, 1)}</td>
                    <td className="num">{r.trades ?? 0}</td><td className="num">{pct(r.win_rate_pct, 0)}</td></tr>))}
                </tbody>
              </table>
              <p className="text-xs is-muted mt-1">{t.strategy} strategy, {fmtDate(t.start)} to {fmtDate(t.end)}, tested {t.tested_at.slice(0, 10)}
                {t.synthetic ? ' · SYNTHETIC DATA, not real stocks' : ''}. Keep a gate only if it cuts the worst fall without giving up most of the return.</p>
            </div>
          )}
        </div>
      </div>
    </Panel>
  )
}
