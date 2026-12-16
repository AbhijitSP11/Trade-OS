import { PageHeader, EmptyGuide } from '../components/ui'
import { History } from 'lucide-react'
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
      <PageHeader eyebrow="Research" title="Time Machine"
                  description="Before you take a trade, replay it 10,000 times with the stock's own past daily moves and the paper desk's stop, target and time exit. See how often the target comes first and whether that beats break-even." />
      <form className="flex flex-wrap items-end gap-3" onSubmit={(e) => { e.preventDefault(); setSymbol(input.trim().toUpperCase()) }}>
        <TextInput label="Stock" value={input} onChange={(v) => setInput(v.toUpperCase())} placeholder="e.g. TCS" width={160} size="sm" />
        <Button label="Open" size="sm" variant="secondary" type="submit" onClick={() => setSymbol(input.trim().toUpperCase())} />
        {symbol && <button type="button" className="link text-sm" onClick={() => onOpenStock(symbol)}>See {symbol} in Stock lookup</button>}
      </form>
      {symbol
        ? <Panel title={`${symbol}: replay this trade`} note="10,000 replays · fixed seed · daily bars">
            <TimeMachinePanel key={symbol} symbol={symbol} levels={symbol === initialSymbol ? levels : undefined} />
          </Panel>
        : <Panel><EmptyGuide icon={History} title="Pick a stock to replay a trade"
                             text="Type a symbol above. Stop, target and time exit come from your paper desk settings unless you arrive from a Radar setup."
                             steps={['Enter an NSE symbol and press Open.', 'Read the odds bar: target first, stop first, or neither by the time exit.',
                                     'Compare the target-first rate with the break-even rate for this risk and reward.',
                                     'Check the history re-run: the same rule from every real past close.']} /></Panel>}
    </div>
  )
}
