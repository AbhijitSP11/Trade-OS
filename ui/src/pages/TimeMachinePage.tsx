import { useState } from 'react'
import { Button } from '@astryxdesign/core/Button'
import { TextInput } from '@astryxdesign/core/TextInput'
import { Panel } from '../components/Panel'
import { TimeMachinePanel, type TmLevels } from '../components/TimeMachine'

/** Time Machine page: pick a stock, replay its trade 10,000 times with its own past daily moves. */
export function TimeMachinePage({ initialSymbol = '', levels, onOpenStock }: { initialSymbol?: string; levels?: TmLevels; onOpenStock: (s: string) => void }) {
  const [input, setInput] = useState(initialSymbol)
  const [symbol, setSymbol] = useState(initialSymbol)
  return (
    <div className="space-y-4">
      <div className="space-y-1">
        <h1 className="text-[length:var(--text-xl)]">Time Machine</h1>
        <p className="text-sm is-muted max-w-[75ch]">
          Before you take a trade, replay it 10,000 times with the stock's own past daily moves, using the same stop, target and
          time exit as the paper desk. You see how often the target comes first, how often the stop does, and whether that beats the
          win rate this risk and reward need to break even. A history check then tries the same rule from every real past close.
        </p>
      </div>
      <form className="flex flex-wrap items-end gap-3" onSubmit={(e) => { e.preventDefault(); setSymbol(input.trim().toUpperCase()) }}>
        <TextInput label="Stock" value={input} onChange={(v) => setInput(v.toUpperCase())} placeholder="e.g. TCS" width={160} size="sm" />
        <Button label="Open" size="sm" variant="secondary" type="submit" onClick={() => setSymbol(input.trim().toUpperCase())} />
        {symbol && <button type="button" className="link text-sm" onClick={() => onOpenStock(symbol)}>See {symbol} in Stock lookup</button>}
      </form>
      {symbol
        ? <Panel title={`${symbol}: replay this trade`} note="10,000 replays · fixed seed · daily bars">
            <TimeMachinePanel key={symbol} symbol={symbol} levels={symbol === initialSymbol ? levels : undefined} />
          </Panel>
        : <p className="text-sm is-muted">Pick a stock to start. You can also open the Time Machine from Radar, Stock lookup, the paper desk and the YouTube strategy lab.</p>}
    </div>
  )
}
