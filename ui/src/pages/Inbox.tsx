import { EmptyGuide } from '../components/ui'
import { BellRing } from 'lucide-react'
import { fmtDate } from '../format'
import { PageHeader } from '../components/ui'
import { useCallback, useEffect, useState } from 'react'
import { Token } from '@astryxdesign/core/Token'
import { Skeleton } from '@astryxdesign/core/Skeleton'
import { Banner } from '@astryxdesign/core/Banner'
import { Button } from '@astryxdesign/core/Button'
import { TextInput } from '@astryxdesign/core/TextInput'
import { Selector } from '@astryxdesign/core/Selector'
import { Switch } from '@astryxdesign/core/Switch'
import { api2, type AlertsData, type InboxItem } from '../api2'
import { Panel } from '../components/Panel'

const SOURCE: Record<string, 'blue' | 'green' | 'yellow' | 'gray' | 'red' | 'purple'> = {
  alert: 'blue', paper: 'green', watchlist: 'yellow', radar: 'gray', journal: 'red', ripple: 'purple', news: 'red',
}
const NEEDS: Record<string, { key: string; label: string } | null> = {
  price_above: { key: 'level', label: 'Price (₹)' }, price_below: { key: 'level', label: 'Price (₹)' },
  move: { key: 'pct', label: 'Move (%)' }, volume: { key: 'ratio', label: 'Times average volume' },
  screen_enter: null, screen_exit: null,
}

export function Inbox({ onOpenStock, onChange, initialSymbol = '' }: { onOpenStock: (s: string) => void; onChange?: () => void; initialSymbol?: string }) {
  const [items, setItems] = useState<InboxItem[] | null>(null)
  const [alerts, setAlerts] = useState<AlertsData | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [showRead, setShowRead] = useState(false)
  const [busy, setBusy] = useState(false)
  const load = useCallback(async () => {
    try {
      const [i, a] = await Promise.all([api2.inbox(), api2.alerts()])
      setItems(i.items); setAlerts(a); setError(null)
    } catch (e) { setError(String(e)) }
    onChange?.()
  }, [onChange])
  useEffect(() => { load() }, [load])

  if (error) return <Banner status="error" title="Could not load the inbox" description={error} collapsible={false} />
  if (!items || !alerts) return <Skeleton height={420} />
  const unread = items.filter((i) => !i.read)
  const shown = showRead ? items : unread

  return (
    <div className="space-y-4">
      <PageHeader eyebrow="Today" title="Inbox"
                  description="Your alerts in one place: price levels you set, paper desk fills and exits, watchlist verdict changes, new radar setups, journal grades and backtested sector ripple alerts."
                  meta={[`${unread.length} unread`, 'checked after each tradeos daily']} />

      <Panel title={showRead ? 'All alerts' : 'Unread alerts'} note="Newest first">
        <div className="flex flex-wrap gap-2 pb-3">
          <Button label="Check now" size="sm" variant="secondary" isDisabled={busy}
                  onClick={async () => { setBusy(true); try { await api2.checkInbox(); await load() } finally { setBusy(false) } }} />
          <Button label="Mark all read" size="sm" variant="secondary" isDisabled={!unread.length}
                  onClick={async () => { await api2.markRead(null); load() }} />
          <Button label={showRead ? 'Show unread only' : 'Show read too'} size="sm" variant="secondary" onClick={() => setShowRead(!showRead)} />
        </div>
        {shown.length === 0
          ? <EmptyGuide icon={BellRing} title="You're all caught up"
                        text="Alerts you set below, paper desk fills and exits, watchlist verdict changes, new radar setups, journal grades and sector ripple alerts land here after each tradeos daily." />
          : (
            <ul className="divide-y divide-[var(--color-rule)]">
              {shown.map((i) => (
                <li key={i.id} className={`flex flex-wrap items-start gap-3 py-2 ${i.read ? 'opacity-60' : ''}`}>
                  <span className="measured is-muted w-24 shrink-0">{fmtDate(i.date)}</span>
                  <Token label={i.source} size="sm" color={SOURCE[i.source] ?? 'gray'} />
                  <span className="min-w-0 flex-1">
                    {i.symbol ? <button type="button" className="text-left hover:underline" onClick={() => onOpenStock(i.symbol as string)}>{i.title}</button> : i.title}
                    {i.detail && <span className="block text-sm is-muted">{i.detail}</span>}
                  </span>
                  {!i.read && <Button label="Read" size="sm" variant="secondary" onClick={async () => { await api2.markRead([i.id]); load() }} />}
                </li>
              ))}
            </ul>
          )}
      </Panel>

      <div className="grid gap-4 lg:grid-cols-[minmax(0,3fr)_minmax(0,2fr)]">
        <Panel title="Your alerts" note={`${alerts.rules.length} set`}>
          {alerts.rules.length === 0 ? <p className="text-sm is-muted">None yet. Add one on the right.</p> : (
            <ul className="space-y-2">
              {alerts.rules.map((r) => (
                <li key={r.id} className="flex flex-wrap items-center gap-3">
                  <Switch label={r.text} isLabelHidden value={r.active} onChange={async (v: boolean) => { await api2.toggleAlert(r.id, v); load() }} />
                  <span className={`min-w-0 flex-1 ${r.active ? '' : 'is-muted'}`}>{r.text}{r.note && <span className="is-muted"> · {r.note}</span>}</span>
                  <Button label="Remove" size="sm" variant="secondary" onClick={async () => { await api2.dropAlert(r.id); load() }} />
                </li>
              ))}
            </ul>
          )}
          <p className="mt-3 text-sm is-muted">
            Automatic: {Object.entries(alerts.settings).filter(([k]) => k !== 'telegram').map(([k, v]) => `${k} ${v ? 'on' : 'off'}`).join(', ')}.
            Telegram {alerts.settings.telegram ? 'on' : 'off'} (set TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID in .env and telegram = true under [alerts]).
          </p>
        </Panel>
        <NewAlert data={alerts} onAdded={load} initialSymbol={initialSymbol} />
      </div>
    </div>
  )
}

function NewAlert({ data, onAdded, initialSymbol }: { data: AlertsData; onAdded: () => void; initialSymbol: string }) {
  const [kind, setKind] = useState('price_above')
  const [symbol, setSymbol] = useState(initialSymbol)
  const [value, setValue] = useState('')
  const [screen, setScreen] = useState(data.screens[0]?.id ?? '')
  const [note, setNote] = useState('')
  const [msg, setMsg] = useState<string | null>(null)
  const need = NEEDS[kind]
  const add = async () => {
    setMsg(null)
    try {
      const body: Record<string, unknown> = { kind, note }
      if (need) { body.symbol = symbol; body[need.key] = Number(value) } else body.screen = screen
      const r = await api2.addAlert(body)
      setMsg(`Added: ${r.text}`); setValue(''); setNote('')
      onAdded()
    } catch (e) { setMsg(String(e)) }
  }
  return (
    <Panel title="Add an alert" note="Checked on end-of-day prices">
      <div className="flex flex-wrap items-end gap-3">
        <Selector label="When" size="sm" width={230} value={kind} onChange={(v) => setKind(v ?? 'price_above')}
                  options={data.kinds.map((k) => ({ value: k.id, label: k.label }))} />
        {need ? (
          <>
            <TextInput label="Stock" value={symbol} onChange={(v) => setSymbol(v.toUpperCase().trim())} placeholder="TCS" width={130} size="sm" />
            <TextInput label={need.label} value={value} onChange={setValue} placeholder="0" width={150} size="sm" />
          </>
        ) : (
          <Selector label="Screen" size="sm" width={230} value={screen} onChange={(v) => setScreen(v ?? '')}
                    options={data.screens.map((s) => ({ value: s.id, label: s.label }))} />
        )}
        <TextInput label="Note (optional)" value={note} onChange={setNote} width={220} size="sm" />
        <Button label="Add alert" size="sm" variant="primary" onClick={add} />
      </div>
      {msg && <p className="mt-2 text-sm">{msg}</p>}
    </Panel>
  )
}
