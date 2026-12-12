import { MetadataList, MetadataListItem } from '@astryxdesign/core/MetadataList'
import type { Settings } from '../api'
import { lakhs } from '../format'

export function RulesList({ s }: { s: Settings }) {
  const p = s.portfolio, e = s.exits, x = s.execution, u = s.universe
  const rows: [string, string][] = [
    ['Paper capital', lakhs(Number(p.starting_capital))],
    ['Positions', `${p.max_positions} at most, ${Math.round(100 / Number(p.max_positions))}% each`],
    ['Sector cap', `${Math.round(Number(p.max_sector_weight) * 100)}% of equity`],
    ['Target', `+${Math.round(Number(e.target_pct) * 100)}%`],
    ['Stop', `−${Math.round(Number(e.stop_pct) * 100)}%, filled at the open on a gap`],
    ['Time exit', `${e.time_exit_trading_days} trading days`],
    ['Liquidity', `₹${u.min_avg_traded_value_cr} Cr a day, 20-day average`],
    ['Entry', 'Next day’s open'],
    ['Slippage', `${x.slippage_bps} bps each side`],
  ]
  return (
    <MetadataList label={{ position: 'start', width: 110 }}>
      {rows.map(([k, v]) => <MetadataListItem key={k} label={k}>{v}</MetadataListItem>)}
    </MetadataList>
  )
}
