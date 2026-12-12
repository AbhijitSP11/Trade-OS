import { useState } from 'react'
import { Button } from '@astryxdesign/core/Button'
import { DateInput } from '@astryxdesign/core/DateInput'
import { SegmentedControl, SegmentedControlItem } from '@astryxdesign/core/SegmentedControl'
import { Switch } from '@astryxdesign/core/Switch'
import { Banner } from '@astryxdesign/core/Banner'
import { api } from '../api'

type ISODate = `${number}${number}${number}${number}-${number}${number}-${number}${number}`
import { Panel } from '../components/Panel'

export function Run({ canRunReal, onDone }: { canRunReal: boolean; onDone: (id: string) => void }) {
  const [start, setStart] = useState<ISODate>('2018-01-01')
  const [end, setEnd] = useState<ISODate>(new Date().toISOString().slice(0, 10) as ISODate)
  const [universe, setUniverse] = useState<'pit' | 'current'>('pit')
  const [demo, setDemo] = useState(!canRunReal)
  const [error, setError] = useState<string | null>(null)

  async function run() {
    setError(null)
    try {
      const { id } = await api.runBacktest({ start, end, universe, demo })
      onDone(id)
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e))
    }
  }

  return (
    <div className="grid gap-4 lg:grid-cols-[minmax(0,560px)_minmax(0,1fr)]">
      <Panel title="Run a backtest" note="Simulation only">
        <form className="space-y-4" onSubmit={(e) => { e.preventDefault(); run() }}>
          <div className="grid gap-3 sm:grid-cols-2">
            <DateInput label="From" value={start} onChange={(v) => v && setStart(v)} format="date" presentation="popover" />
            <DateInput label="To" value={end} onChange={(v) => v && setEnd(v)} format="date" presentation="popover" />
          </div>
          <div>
            <div className="label mb-1.5">Which stocks</div>
            <SegmentedControl label="Universe" value={universe} onChange={(v) => setUniverse(v as 'pit' | 'current')} isDisabled={demo}
                              disabledMessage="The demo has its own made-up stocks">
              <SegmentedControlItem value="pit" label="Nifty 500 as it was" />
              <SegmentedControlItem value="current" label="Today’s list" />
            </SegmentedControl>
            <p className="mt-1.5 text-sm is-muted">
              {universe === 'pit'
                ? 'Each day uses that day’s index members, so stocks that later dropped out still count.'
                : 'Uses today’s members for every past day. Results come out too good.'}
            </p>
          </div>
          <Switch label="Use synthetic demo data" value={demo} onChange={setDemo}
                  description={canRunReal ? 'Off runs on the prices you downloaded.' : 'Real data is not loaded yet, see the Data tab.'} />
          {error && <Banner status="error" title="The backtest did not run" description={error} collapsible={false} />}
          <Button label="Run backtest" variant="primary" type="submit" clickAction={run} />
        </form>
      </Panel>
      <Panel title="What the engine does">
        <ol className="list-decimal space-y-2 pl-5 text-[length:var(--text-sm)] is-muted">
          <li>Screens every member each evening: a 55-day closing high, above its 50-day average, a rising 200-day average, volume 1.5 times normal.</li>
          <li>Buys the strongest at the next morning’s open, up to 5 stocks, 30% per sector at most.</li>
          <li>Sells at +20%, at −7% (at the open if it gaps through), or after 40 trading days.</li>
          <li>Charges Dhan delivery costs and 10 bps slippage each side, and credits dividends.</li>
        </ol>
        <p className="mt-4 text-sm is-muted">A full Nifty 500 run takes a minute or two. No order is ever sent.</p>
      </Panel>
    </div>
  )
}
