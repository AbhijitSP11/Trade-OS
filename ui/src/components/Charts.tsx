import { Area, AreaChart, CartesianGrid, Legend, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import type { EquityPoint } from '../api'
import { lakhs } from '../format'

const axis = { stroke: 'var(--color-muted)', fontSize: 11, tickLine: false, axisLine: false }
const tooltipStyle = {
  contentStyle: { background: 'var(--color-panel-2)', border: '1px solid var(--color-line)', borderRadius: 8, fontSize: 12 },
  labelStyle: { color: 'var(--color-muted)' },
}
const year = (d: string) => d.slice(0, 4)

export function EquityChart({ data }: { data: EquityPoint[] }) {
  const hasBench = data.some((d) => d.benchmark != null)
  return (
    <div className="h-72">
      <ResponsiveContainer width="100%" height="100%">
        <LineChart data={data} margin={{ top: 8, right: 8, bottom: 0, left: 0 }}>
          <CartesianGrid stroke="var(--color-line)" vertical={false} />
          <XAxis dataKey="date" {...axis} tickFormatter={year} minTickGap={40} />
          <YAxis {...axis} tickFormatter={(v) => lakhs(v)} width={80} scale="log" domain={['auto', 'auto']} />
          <Tooltip {...tooltipStyle} formatter={(v) => lakhs(Number(v))} />
          <Legend wrapperStyle={{ fontSize: 12 }} />
          <Line type="monotone" dataKey="equity" name="Strategy" stroke="var(--color-accent)" dot={false} strokeWidth={2} isAnimationActive={false} />
          {hasBench && (
            <Line type="monotone" dataKey="benchmark" name="Nifty 50 TRI" stroke="var(--color-muted)" dot={false} strokeWidth={1.5} strokeDasharray="4 3" isAnimationActive={false} />
          )}
        </LineChart>
      </ResponsiveContainer>
    </div>
  )
}

export function DrawdownChart({ data }: { data: EquityPoint[] }) {
  return (
    <div className="h-36">
      <ResponsiveContainer width="100%" height="100%">
        <AreaChart data={data} margin={{ top: 4, right: 8, bottom: 0, left: 0 }}>
          <CartesianGrid stroke="var(--color-line)" vertical={false} />
          <XAxis dataKey="date" {...axis} tickFormatter={year} minTickGap={40} />
          <YAxis {...axis} tickFormatter={(v) => `${v}%`} width={80} />
          <Tooltip {...tooltipStyle} formatter={(v) => `${Number(v).toFixed(1)}%`} />
          <Area type="monotone" dataKey="drawdown_pct" name="Drawdown" stroke="var(--color-down)" fill="var(--color-down)" fillOpacity={0.15} isAnimationActive={false} />
        </AreaChart>
      </ResponsiveContainer>
    </div>
  )
}
