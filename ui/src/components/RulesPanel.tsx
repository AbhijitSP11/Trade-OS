import type { Settings } from '../api'
import { lakhs } from '../format'

export function RulesPanel({ s }: { s: Settings }) {
  const p = s.portfolio, e = s.exits, x = s.execution, u = s.universe
  const rows: [string, string][] = [
    ['Paper capital', lakhs(Number(p.starting_capital))],
    ['Max positions', String(p.max_positions)],
    ['Per position', `${(100 / Number(p.max_positions)).toFixed(0)}% of equity`],
    ['Sector cap', `${Math.round(Number(p.max_sector_weight) * 100)}%`],
    ['Target / stop', `+${Math.round(Number(e.target_pct) * 100)}% / −${Math.round(Number(e.stop_pct) * 100)}%`],
    ['Time exit', `${e.time_exit_trading_days} trading days`],
    ['Liquidity floor', `₹${u.min_avg_traded_value_cr} Cr/day`],
    ['Entry', 'Next day open'],
    ['Slippage', `${x.slippage_bps} bps per side`],
  ]
  return (
    <dl className="grid grid-cols-2 gap-x-4 gap-y-2 text-sm">
      {rows.map(([k, v]) => (
        <div key={k} className="contents">
          <dt className="text-muted">{k}</dt>
          <dd className="num text-right text-ink">{v}</dd>
        </div>
      ))}
    </dl>
  )
}
