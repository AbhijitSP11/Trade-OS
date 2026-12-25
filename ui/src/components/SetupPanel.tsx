import { useEffect, useState } from 'react'
import { Banner } from '@astryxdesign/core/Banner'
import { FileInput } from '@astryxdesign/core/FileInput'
import { Skeleton } from '@astryxdesign/core/Skeleton'
import { api2, type SetupFile, type SetupItem } from '../api2'
import { Panel } from './Panel'

const TONE: Record<SetupItem['state'], string> = { have: 'is-ok', partial: 'is-warn', missing: 'is-bad' }
const WORD: Record<SetupItem['state'], string> = { have: 'Here', partial: 'Partly', missing: 'Missing' }

/** Every kind of data: what is here, what does not work without it, and where to get it. Downloaded files are dropped in one place. */
export function SetupPanel() {
  const [items, setItems] = useState<SetupItem[] | null>(null)
  const [files, setFiles] = useState<File[]>([])
  const [done, setDone] = useState<SetupFile[]>([])
  const [error, setError] = useState<string | null>(null)
  const load = () => api2.setup().then((r) => setItems(r.items)).catch((e) => setError(String(e)))
  useEffect(() => { load() }, [])

  const onFiles = async (f: File | File[] | null) => {
    const all = Array.isArray(f) ? f : f ? [f] : []
    if (!all.length) return
    setError(null)
    try { setDone((await api2.setupFiles(all)).files); setFiles([]); load() } catch (e) { setError(String(e).replace(/^Error: /, '')) }
  }

  const open = items?.filter((i) => i.state !== 'have').length ?? 0
  return (
    <Panel title="What data is here" note={items ? (open ? `${open} of ${items.length} still to get` : 'everything is here') : ''} bodyClassName="p-0">
      <div className="space-y-3 p-4">
        <FileInput label="Add downloaded files" mode="dropzone" accept=".csv" isMultiple value={files} width="100%" maxSize={20_000_000}
                   onChange={(f) => setFiles(Array.isArray(f) ? f : f ? [f] : [])} changeAction={onFiles}
                   description="CSV files from niftyindices.com and nseindia.com, several at once. Each is recognised and checked first; a wrong file changes nothing." />
        {error && <Banner status="error" title="Could not add the files" description={error} onDismiss={() => setError(null)} />}
        {done.map((d) => (
          <Banner key={d.file} status={d.ok ? 'success' : 'error'} title={`${d.file}: ${d.label}`} description={`${d.text}.`} collapsible={false} />
        ))}
      </div>
      {!items ? <Skeleton height={220} /> : (
        <ul className="divide-y divide-[var(--color-rule)] border-t border-[var(--color-rule)]">
          {items.map((i) => (
            <li key={i.key} className="grid gap-x-4 gap-y-1 px-4 py-2.5 text-sm sm:grid-cols-[220px_90px_1fr]">
              <span className="font-medium">{i.label}</span>
              <span><span className={`status-dot ${TONE[i.state]}`} aria-hidden />{WORD[i.state]}</span>
              <span className="min-w-0 break-words">{i.detail}{i.without && ` ${i.without}`}{i.how && <span className="is-muted"> Get it: {i.how}</span>}</span>
            </li>
          ))}
        </ul>
      )}
    </Panel>
  )
}
