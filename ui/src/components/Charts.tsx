import { Area, AreaChart, CartesianGrid, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import type { EquityPoint } from '../api'
import { lakhs } from '../format'

const axis = {
  stroke: 'var(--color-muted)',
  tick: { fill: 'var(--color-muted)', fontSize: 12, fontFamily: 'var(--font-outlier)' },
  tickLine: false,
  axisLine: false,
}
const tooltip = {
  contentStyle: {
    background: 'var(--color-paper-3)',
    border: '1px solid var(--color-rule)',
    borderRadius: 6,
    fontSize: 13,
    fontFamily: 'var(--font-outlier)',
    color: 'var(--color-ink)',
  },
  labelStyle: { color: 'var(--color-muted)' },
  cursor: { stroke: 'var(--color-rule-2)' },
}
const year = (d: string) => d.slice(0, 4)

export function EquityChart({ data }: { data: EquityPoint[] }) {
  const hasBench = data.some((d) => d.benchmark != null)
  return (
    <div className="h-80" role="img" aria-label="Strategy equity against the Nifty 50 Total Returns Index, log scale">
      <ResponsiveContainer width="100%" height="100%">
        <LineChart data={data} margin={{ top: 8, right: 12, bottom: 0, left: 0 }}>
          <CartesianGrid stroke="var(--color-rule)" vertical={false} />
          <XAxis dataKey="date" {...axis} tickFormatter={year} minTickGap={48} />
          <YAxis {...axis} tickFormatter={(v) => lakhs(v)} width={84} scale="log" domain={['auto', 'auto']} />
          <Tooltip {...tooltip} formatter={(v, name) => [lakhs(Number(v)), name]} />
          {hasBench && (
            <Line type="monotone" dataKey="benchmark" name="Nifty 50 TRI" stroke="var(--color-muted)" dot={false}
                  strokeWidth={1.5} strokeDasharray="4 3" isAnimationActive={false} />
          )}
          <Line type="monotone" dataKey="equity" name="Strategy" stroke="var(--color-cool)" dot={false}
                strokeWidth={2} isAnimationActive={false} />
        </LineChart>
      </ResponsiveContainer>
    </div>
  )
}

export function DrawdownChart({ data }: { data: EquityPoint[] }) {
  return (
    <div className="h-32" role="img" aria-label="Drawdown from the previous equity peak, in percent">
      <ResponsiveContainer width="100%" height="100%">
        <AreaChart data={data} margin={{ top: 4, right: 12, bottom: 0, left: 0 }}>
          <CartesianGrid stroke="var(--color-rule)" vertical={false} />
          <XAxis dataKey="date" {...axis} tickFormatter={year} minTickGap={48} />
          <YAxis {...axis} tickFormatter={(v) => `${v}%`} width={84} />
          <Tooltip {...tooltip} formatter={(v) => [`${Number(v).toFixed(1)}%`, 'Drawdown']} />
          <Area type="monotone" dataKey="drawdown_pct" stroke="var(--color-bad)" fill="var(--color-bad-soft)"
                fillOpacity={1} isAnimationActive={false} />
        </AreaChart>
      </ResponsiveContainer>
    </div>
  )
}
