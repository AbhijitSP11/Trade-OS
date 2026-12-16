import { PageHeader } from '../components/ui'
import { useEffect, useRef, useState } from 'react'
import { Button } from '@astryxdesign/core/Button'
import { DateInput } from '@astryxdesign/core/DateInput'
import { SegmentedControl, SegmentedControlItem } from '@astryxdesign/core/SegmentedControl'
import { Selector } from '@astryxdesign/core/Selector'
import { Switch } from '@astryxdesign/core/Switch'
import { Banner } from '@astryxdesign/core/Banner'
import { api, type CompareJob, type Strategies } from '../api'
import { Panel } from '../components/Panel'

type ISODate = `${number}${number}${number}${number}-${number}${number}-${number}${number}`

export function Run({ canRunReal, onDone }: { canRunReal: boolean; onDone: (id: string) => void }) {
  const [start, setStart] = useState<ISODate>('2018-01-01')
  const [end, setEnd] = useState<ISODate>(new Date().toISOString().slice(0, 10) as ISODate)
  const [universe, setUniverse] = useState<'pit' | 'current'>('pit')
  const [demo, setDemo] = useState(!canRunReal)
  const [strategy, setStrategy] = useState('breakout')
  const [holdout, setHoldout] = useState(false)
  const [info, setInfo] = useState<Strategies | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [job, setJob] = useState<CompareJob | null>(null)
  const timer = useRef<number | null>(null)

  useEffect(() => {
    api.strategies().then(setInfo).catch(() => setInfo(null))
    api.compareStatus().then((j) => { if (j.running) { setJob(j); poll() } }).catch(() => {})
    return () => { if (timer.current) window.clearTimeout(timer.current) }
  }, []) // eslint-disable-line react-hooks/exhaustive-deps

  function poll() {
    timer.current = window.setTimeout(async () => {
      try {
        const j = await api.compareStatus()
        setJob(j)
        if (j.running) poll()
        else if (j.id) onDone(j.id)
        else if (j.error) setError(j.error)
      } catch (e) {
        setError(String(e))
      }
    }, 1500)
  }

  async function run() {
    setError(null)
    try {
      const { id } = await api.runBacktest({ start, end, universe, demo, strategy, use_holdout: holdout })
      onDone(id)
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e))
    }
  }

  async function compare() {
    setError(null)
    try {
      setJob(await api.startCompare({ start, end, universe, demo, use_holdout: holdout }))
      poll()
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e))
    }
  }

  const h = info?.research.holdout_start ?? 'the held-back date'
  const chosen = info?.strategies.find((s) => s.id === strategy)
  const busy = !!job?.running

  return (
    <div className="space-y-4">
    <PageHeader eyebrow="Strategy" title="Run a backtest"
                description="Test a strategy on past Nifty 500 data with point-in-time index membership, real costs and the same exits as the paper desk. Results open in Backtest results." />
    <div className="grid gap-4 lg:grid-cols-[minmax(0,560px)_minmax(0,1fr)]">
      <Panel title="Run a backtest" note="Simulation only">
        <form className="space-y-4" onSubmit={(e) => { e.preventDefault(); run() }}>
          <div className="grid gap-3 sm:grid-cols-2">
            <DateInput label="From" value={start} onChange={(v) => v && setStart(v)} format="date" presentation="popover" />
            <DateInput label="To" value={end} onChange={(v) => v && setEnd(v)} format="date" presentation="popover" />
          </div>
          <Selector label="Strategy" value={strategy} onChange={(v) => v && setStrategy(v)}
                    options={(info?.strategies ?? [{ id: 'breakout', label: 'Swing breakout (your rules)', description: '' }])
                      .map((s) => ({ value: s.id, label: s.label, description: s.description }))} />
          {chosen && strategy !== 'breakout' && (
            <p className="-mt-2 text-sm is-muted">Default settings: {Object.entries(chosen.defaults).map(([k, v]) => `${k} ${v}`).join(', ')}. Your exits, sizing and costs stay the same.</p>
          )}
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
                  description={canRunReal ? 'Off runs on the prices you downloaded.' : 'Real data is not loaded yet, see the Setup tab.'} />
          <Switch label={`Open the held-back period (${h} onward)`} value={holdout} onChange={setHoldout}
                  description="Off: runs stop the day before, so that period stays unseen for a final test. Each opening is logged." />
          {error && <Banner status="error" title="That did not run" description={error} collapsible={false} />}
          <div className="flex flex-wrap gap-2">
            <Button label="Run backtest" variant="primary" type="submit" clickAction={run} isDisabled={busy} />
            <Button label="Compare all strategies" variant="secondary" clickAction={compare} isDisabled={busy} />
          </div>
          {busy && <p className="text-sm measured is-muted" aria-live="polite">Comparing: {job?.message}</p>}
        </form>
      </Panel>
      <div className="space-y-4">
        <Panel title="What the engine does">
          <ol className="list-decimal space-y-2 pl-5 text-[length:var(--text-sm)] is-muted">
            <li>Each evening, finds candidates with the chosen strategy, using only data up to that close.</li>
            <li>Buys the strongest at the next morning’s open, up to 5 stocks, 30% per sector at most.</li>
            <li>Sells at +20%, at −7% (at the open if it gaps through), or after 40 trading days.</li>
            <li>Charges Dhan delivery costs and 10 bps slippage each side, and credits dividends.</li>
            <li>Checks the run (next-bar fills, costs, sample size, luck, variants tried) and logs it.</li>
          </ol>
        </Panel>
        <Panel title="Compare all strategies">
          <p className="text-sm is-muted">
            Runs your swing rules, time-series momentum, cross-sectional momentum and low volatility, four settings each, on
            the same stocks with the same exits. Then a walk-forward test: pick the best setting on {info?.research.train_years ?? 2} years,
            test it on the next {info?.research.test_months ?? 6} months it has not seen, and roll forward. Everything stops
            before {h} unless you open the held-back period, which adds one final test of each strategy’s pick.
            A full Nifty 500 comparison takes several minutes.
          </p>
        </Panel>
      </div>
    </div>
    </div>
  )
}
