import { useCallback, useEffect, useRef, useState } from 'react'
import { Token } from '@astryxdesign/core/Token'
import { Skeleton } from '@astryxdesign/core/Skeleton'
import { Banner } from '@astryxdesign/core/Banner'
import { Button } from '@astryxdesign/core/Button'
import { TextInput } from '@astryxdesign/core/TextInput'
import { TextArea } from '@astryxdesign/core/TextArea'
import { api, type YouTube as YouTubeData, type YtCall, type YtStage, type YtVideo } from '../api'
import { Panel } from '../components/Panel'
import { PageTabs } from '../components/PageTabs'
import { pct, signClass } from '../format'

type Tone = 'blue' | 'gray' | 'yellow' | 'red' | 'green'
type Job = YouTubeData['job']
type Notice = { ok: boolean; text: string }
type SetNotice = (n: Notice | null) => void

const CALL_TONE: Record<string, Tone> = { logged: 'green', unmatched: 'yellow', 'not a call': 'gray', 'not logged': 'red' }

function msg(e: unknown) { return String(e).replace(/^Error: /, '') }

// Stored status of a video, and the live step while a run is reading it.
const VIDEO_STATUS: Record<string, { label: string; tone: Tone }> = {
  new: { label: 'Waiting', tone: 'gray' }, done: { label: 'Read', tone: 'green' },
  failed: { label: 'Failed', tone: 'red' }, skipped: { label: 'Skipped', tone: 'yellow' },
}
const STAGE: Record<YtStage['stage'], { label: string; tone: Tone }> = {
  waiting: { label: 'Up next', tone: 'blue' }, watching: { label: 'Gemini watching', tone: 'yellow' },
  reading: { label: 'Reading answer', tone: 'yellow' }, logging: { label: 'Logging calls', tone: 'yellow' },
  done: { label: 'Read', tone: 'green' }, failed: { label: 'Failed', tone: 'red' }, skipped: { label: 'Skipped', tone: 'yellow' },
  stopped: { label: 'Stopped', tone: 'gray' }, removed: { label: 'Removed', tone: 'gray' },
  requeued: { label: 'Kept for next run', tone: 'yellow' },
}
// Steps where a video can still be stopped or removed: once Gemini has answered, its calls are being locked in.
const STOPPABLE: YtStage['stage'][] = ['waiting', 'watching']
const ACTIVE: YtStage['stage'][] = ['waiting', 'watching', 'reading', 'logging']
const ORDER: Record<string, number> = { new: 1, failed: 2, skipped: 3, done: 4 }

function since(iso: string | null | undefined) {
  if (!iso) return ''
  const s = Math.max(0, Math.round((Date.now() - new Date(iso).getTime()) / 1000))
  return s < 60 ? `${s}s` : `${Math.floor(s / 60)}m ${String(s % 60).padStart(2, '0')}s`
}
const plural = (n: number, w: string) => `${n} ${w}${n === 1 ? '' : 's'}`

type View = 'queue' | 'channels' | 'calls' | 'strategies' | 'news'

export function YouTube({ onOpenStock }: { onOpenStock: (s: string) => void }) {
  const [data, setData] = useState<YouTubeData | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [notice, setNotice] = useState<Notice | null>(null)
  const [view, setView] = useState<View>('queue')
  const timer = useRef<number | null>(null)

  const load = useCallback(async function poll(): Promise<YouTubeData | null> {
    try {
      const d = await api.youtube()
      setData(d); setError(null)
      if (timer.current) window.clearTimeout(timer.current)
      if (d.job.running) timer.current = window.setTimeout(poll, 2000)
      return d
    } catch (e) { setError(msg(e)); return null }
  }, [])
  useEffect(() => { load(); return () => { if (timer.current) window.clearTimeout(timer.current) } }, [load])

  if (error) return <Banner status="error" title="Could not load YouTube calls" description={error} collapsible={false} />
  if (!data) return <Skeleton height={420} />
  const j = data.job
  const waiting = data.videos.filter((v) => v.status === 'new').length
  const failed = data.videos.filter((v) => v.status === 'failed').length
  const unmatched = data.calls.filter((c) => c.status === 'unmatched').length

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1">
        <h1 className="text-[length:var(--text-xl)]">YouTube calls</h1>
        <span className="text-sm is-muted">{plural(data.channels.filter((c) => c.active).length, 'channel')} followed · {data.calls.filter((c) => c.status === 'logged').length} calls in the journal</span>
      </div>

      {(!data.keys.youtube || !data.keys.gemini) && <KeysNote keys={data.keys} />}

      <PageTabs label="YouTube sections" value={view} onChange={(v) => { setView(v); window.scrollTo({ top: 0 }) }} tabs={[
        { id: 'queue', label: 'Videos', count: failed ? failed : waiting || null, tone: failed ? 'bad' : undefined },
        { id: 'channels', label: 'Channels', count: data.channels.length },
        { id: 'calls', label: 'Calls', count: data.calls.length, tone: unmatched ? 'warn' : undefined },
        { id: 'strategies', label: 'Strategies', count: data.strategies.length },
        { id: 'news', label: 'News', count: data.news.length },
      ]} />

      {notice && (
        <Banner status={notice.ok ? 'success' : 'error'} title={notice.text} collapsible={false}
                endContent={<Button label="Dismiss" size="sm" variant="ghost" onClick={() => setNotice(null)} />} />
      )}

      {view === 'queue' && <QueueView data={data} reload={load} onNotice={setNotice} />}
      {view === 'channels' && <ChannelsView data={data} reload={load} onNotice={setNotice} />}
      {view === 'calls' && <Calls rows={data.calls} onOpenStock={onOpenStock} onAliased={(n, s) => { setNotice({ ok: true, text: `'${n}' now means ${s} for future videos.` }); load() }} />}
      {view === 'strategies' && (
        <Panel title="Strategies described in videos" note="Not tested yet: write one into your rulebook to backtest it">
          {data.strategies.length === 0 ? <p className="text-sm is-muted">None yet.</p> : (
            <ul className="divide-y divide-[var(--color-rule)] text-sm leading-relaxed">{data.strategies.map((s, i) => (
              <li key={i} className="py-3 first:pt-0 last:pb-0">
                <p className="font-medium">{s.name}</p>
                <p className="text-xs is-muted mt-0.5">{[s.timeframe, s.channel_title, s.published?.slice(0, 10)].filter(Boolean).join(' · ')}</p>
                <p className="mt-1 max-w-[75ch]">{s.rules}</p></li>))}
            </ul>)}
        </Panel>
      )}
      {view === 'news' && (
        <Panel title="News mentioned in videos" note="Context only; not scored">
          {data.news.length === 0 ? <p className="text-sm is-muted">None yet.</p> : (
            <ul className="divide-y divide-[var(--color-rule)] text-sm leading-relaxed">{data.news.map((n, i) => (
              <li key={i} className="py-3 first:pt-0 last:pb-0">
                <p className="max-w-[75ch]">{n.headline}</p>
                <p className="text-xs is-muted mt-0.5">{[n.sector, ...n.companies, n.channel_title, n.published?.slice(0, 10)].filter(Boolean).join(' · ')}</p></li>))}
            </ul>)}
        </Panel>
      )}
      {j.running && view !== 'queue' && (
        <p className="text-sm is-muted">A run is going: <button type="button" className="link" onClick={() => setView('queue')}>see its progress</button>.</p>
      )}
    </div>
  )
}

function KeysNote({ keys }: { keys: YouTubeData['keys'] }) {
  return (
    <details className="note-box">
      <summary>{!keys.gemini ? 'GEMINI_API_KEY is missing from .env: videos cannot be read' : 'YOUTUBE_API_KEY is not set: only pasted links are read, channels are not checked'}</summary>
      <ul className="mt-2 space-y-1">
        {!keys.gemini && <li>GEMINI_API_KEY: aistudio.google.com, Get API key. Lets Gemini watch videos.</li>}
        {!keys.youtube && <li>YOUTUBE_API_KEY: Google Cloud console, enable YouTube Data API v3, create an API key. Finds new uploads from followed channels.</li>}
        <li>Put them in your .env file, then restart Trade OS.</li>
      </ul>
    </details>
  )
}

/* ---------------------------------------------------------------- queue */

function QueueView({ data, reload, onNotice }: { data: YouTubeData; reload: () => void; onNotice: SetNotice }) {
  const j = data.job
  const run = async () => {
    onNotice(null)
    try { await api.ytRun(); await reload() } catch (e) { onNotice({ ok: false, text: msg(e) }) }
  }
  const stopRun = async () => {
    try { await api.ytStopRun(); await reload() } catch (e) { onNotice({ ok: false, text: msg(e) }) }
  }
  const inRun = Object.values(j.stages).length
  const doneInRun = Object.values(j.stages).filter((s) => !ACTIVE.includes(s.stage)).length
  const cur = j.current ? data.videos.find((v) => v.video_id === j.current) : undefined

  return (
    <div className="grid gap-5 xl:grid-cols-[minmax(0,1fr)_22rem]">
      <div className="space-y-5 min-w-0">
        <section className="panel panel-body space-y-3" aria-live="polite">
          {j.running ? (
            <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
              <span className="spinner" aria-hidden />
              <div className="min-w-0 flex-1">
                <p className="font-medium">{j.stopping ? 'Stopping the run…' : `Reading videos: ${doneInRun} of ${inRun} finished`}</p>
                <p className="text-sm is-muted truncate">{cur ? `Gemini is watching “${cur.title || cur.video_id}” · ${since(j.stages[cur.video_id]?.since)}` : j.message}</p>
              </div>
              <Button label={j.stopping ? 'Stopping…' : 'Stop run'} variant="secondary" size="sm" isDisabled={j.stopping} onClick={stopRun}
                      tooltip="Videos not read yet stay waiting for the next run" />
            </div>
          ) : (
            <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
              <Button label="Find and read new videos" variant="primary" isDisabled={!data.keys.gemini} onClick={run} />
              <span className="text-sm is-muted">Up to {data.settings.max_videos_per_run} videos a run, {data.settings.max_minutes_per_day} minutes a day (Gemini free tier)</span>
            </div>
          )}
          {j.running && cur && j.stages[cur.video_id]?.stage === 'watching' && (
            <p className="text-sm is-muted">Gemini watches the whole video before answering: about 1 to 3 minutes for a 30-minute video.
              {j.stages[cur.video_id]?.detail.includes('trying again') && <> <span className="is-warn">{j.stages[cur.video_id].detail}.</span></>}</p>
          )}
          {!j.running && <LastRun data={data} />}
        </section>

        <VideoList data={data} reload={reload} onNotice={onNotice} />
      </div>

      <aside className="space-y-5 min-w-0">
        <Panel title="Add videos">
          <AddVideos onAdded={(t) => { onNotice({ ok: true, text: t }); reload() }} />
        </Panel>
        <section className="text-sm is-muted leading-relaxed space-y-2 px-1">
          <p>Gemini watches each public video from its link and lists the stock calls, news and strategies said in it.</p>
          <p>Calls it can match to an NSE symbol are locked in the journal at the latest close, then graded at 3, 6 and 12 months like every other signal.</p>
          <p>Videos are never downloaded; only the extracted text is kept.</p>
        </section>
      </aside>
    </div>
  )
}

function LastRun({ data }: { data: YouTubeData }) {
  const r = data.job.result
  const err = data.job.error
  if (!r && !err) return null
  if (err) return <p className="callout is-bad"><b>The last run broke off.</b> {err}</p>
  if (!r) return null
  // The keys note already covers a missing key; failed videos show their own reason in the list.
  const errors = r.errors.filter((e) => !e.startsWith('YOUTUBE_API_KEY not set'))
  const parts: { n: number; text: string; cls: string }[] = [
    { n: r.new, text: 'new found', cls: '' },
    { n: r.processed, text: 'read', cls: 'is-ok' },
    { n: r.logged, text: 'calls logged', cls: '' },
    { n: r.requeued ?? 0, text: 'kept for next run', cls: 'is-warn' },
    { n: r.failed ?? 0, text: 'failed', cls: 'is-bad' },
    { n: r.stopped_videos ?? 0, text: 'stopped', cls: '' },
    { n: r.removed_videos ?? 0, text: 'removed', cls: '' },
    { n: r.unmatched, text: 'names not matched', cls: 'is-warn' },
  ].filter((p, i) => i < 3 || p.n > 0)
  const busy = !!r.stopped && /busy|unreachable/.test(r.stopped)
  return (
    <div className="space-y-2 border-t border-[var(--color-rule)] pt-3">
      <p className="text-sm"><span className="font-medium">Last run</span>
        <span className="is-muted"> · {data.job.started_at ? new Date(data.job.started_at).toLocaleString('en-IN', { dateStyle: 'medium', timeStyle: 'short' }) : ''}</span></p>
      <ul className="flex flex-wrap gap-2">{parts.map((p) => (
        <li key={p.text} className={`stat-chip ${p.n ? p.cls : ''}`}><b>{p.n}</b> {p.text}</li>))}
      </ul>
      {r.stopped && <p className={`callout ${busy ? 'is-warn' : 'is-bad'}`}>{r.stopped}</p>}
      {r.cancelled && <p className="callout">{r.cancelled}</p>}
      {errors.length > 0 && (
        <details className="text-sm">
          <summary className="cursor-pointer is-muted">Show {plural(errors.length, 'problem')} in detail</summary>
          <ul className="mt-2 space-y-1.5 list-disc pl-5 leading-relaxed">{errors.map((e, i) => <li key={i} className="break-words">{e}</li>)}</ul>
        </details>
      )}
    </div>
  )
}

/** Stop / Remove for a video that is in the run going now. */
function RunVideoActions({ job, vid, reload, onNotice }: { job: Job; vid: string; reload: () => void; onNotice: SetNotice }) {
  const asked = job.asks?.[vid]
  if (asked) return <span className="text-sm is-muted">{asked === 'remove' ? 'Removing…' : 'Stopping…'}</span>
  const act = async (what: 'stop' | 'remove') => {
    try {
      if (what === 'stop') await api.ytStopVideo(vid); else await api.ytRemoveVideo(vid)
      reload()
    } catch (e) { onNotice({ ok: false, text: msg(e) }) }
  }
  return (
    <>
      <Button label="Stop" size="sm" variant="secondary" tooltip="Stop Gemini on this video; it is marked skipped and can be retried"
              isDisabled={job.stopping} onClick={() => act('stop')} />
      <Button label="Remove" size="sm" variant="secondary" tooltip="Stop and take it off the queue"
              isDisabled={job.stopping} onClick={() => act('remove')} />
    </>
  )
}

type Filter = 'all' | 'new' | 'failed' | 'skipped' | 'done'

function VideoList({ data, reload, onNotice }: { data: YouTubeData; reload: () => void; onNotice: SetNotice }) {
  const j = data.job
  const [filter, setFilter] = useState<Filter>('all')
  const count = (s: string) => data.videos.filter((v) => v.status === s).length
  const live = (v: YtVideo) => (j.running ? j.stages[v.video_id] : undefined)
  const rank = (v: YtVideo) => {
    const s = live(v)
    if (s && ACTIVE.includes(s.stage)) return v.video_id === j.current ? -2 : -1
    return ORDER[v.status] ?? 5
  }
  const rows = data.videos.filter((v) => filter === 'all' || v.status === filter || (filter === 'new' && live(v)))
    .map((v, i) => ({ v, i })).sort((a, b) => rank(a.v) - rank(b.v) || a.i - b.i).map((x) => x.v)
  const filters: { id: Filter; label: string; n: number }[] = [
    { id: 'all', label: 'All', n: data.videos.length }, { id: 'new', label: 'Waiting', n: count('new') },
    { id: 'failed', label: 'Failed', n: count('failed') }, { id: 'skipped', label: 'Skipped', n: count('skipped') },
    { id: 'done', label: 'Read', n: count('done') },
  ]
  const failed = count('failed')

  return (
    <Panel title="Videos" note={failed > 0 && (
      <Button label={`Retry ${plural(failed, 'failed video')}`} size="sm" variant="secondary" isDisabled={j.running}
              onClick={async () => { const r = await api.ytRetryFailed(); onNotice({ ok: true, text: `${r.requeued} back in the queue. Press "Find and read new videos" to read them.` }); reload() }} />
    )} bodyClassName="p-0">
      <div className="filter-row" role="group" aria-label="Show videos">
        {filters.filter((f) => f.id === 'all' || f.n > 0).map((f) => (
          <button key={f.id} type="button" className={`filter-chip ${filter === f.id ? 'is-active' : ''}`} aria-pressed={filter === f.id}
                  onClick={() => setFilter(f.id)}>{f.label} <span className="is-muted">{f.n}</span></button>))}
      </div>
      {rows.length === 0 ? <p className="px-4 py-6 text-sm is-muted">{data.videos.length ? 'No videos with this status.' : 'No videos yet. Paste links under Add videos, or follow a channel.'}</p> : (
        <ul className="video-list">{rows.map((v) => <VideoRow key={v.video_id} v={v} job={j} live={live(v)} reload={reload} onNotice={onNotice} />)}</ul>
      )}
      <details className="px-4 py-3 text-sm is-muted border-t border-[var(--color-rule)]">
        <summary className="cursor-pointer">What the statuses mean</summary>
        <ul className="mt-2 space-y-1 leading-relaxed">
          {Object.entries(data.status_text ?? {}).map(([k, t]) => <li key={k}><span className="font-medium text-[var(--color-ink-2)]">{VIDEO_STATUS[k]?.label ?? k}</span>: {t.replace(/^[A-Za-z]+: /, '')}</li>)}
          <li>“In journal” counts calls matched to an NSE symbol and locked for grading; the rest are mentions, or names to map on the Calls tab.</li>
        </ul>
      </details>
    </Panel>
  )
}

function VideoRow({ v, job, live, reload, onNotice }: { v: YtVideo; job: Job; live?: YtStage; reload: () => void; onNotice: SetNotice }) {
  const n = (x: number | null) => (x == null ? 0 : x)
  const running = !!live && ACTIVE.includes(live.stage)
  const chip = running ? STAGE[live.stage] : VIDEO_STATUS[v.status] ?? { label: v.status, tone: 'gray' as Tone }
  const meta = [v.channel_title, v.published?.slice(0, 10), v.minutes == null ? null : `${v.minutes.toFixed(0)} min`].filter(Boolean).join(' · ')
  const found = v.status === 'done' && (n(v.calls_found) === 0 && n(v.news_found) === 0 && n(v.strategies_found) === 0
    ? 'No stock calls, news or strategies said'
    : `${plural(n(v.calls_found), 'call')} (${n(v.calls_logged)} in journal) · ${n(v.news_found)} news · ${n(v.strategies_found)} strategies`)
  const remove = async () => { try { await api.ytRemoveVideo(v.video_id); reload() } catch (e) { onNotice({ ok: false, text: msg(e) }) } }
  return (
    <li className={`video-row ${running && job.current === v.video_id ? 'is-current' : ''}`}>
      <div className="video-main">
        <a className="video-title" href={v.url} target="_blank" rel="noreferrer">{v.title || v.video_id}</a>
        {meta && <p className="video-meta">{meta}</p>}
        {running && live.detail && <p className="video-note">{live.detail}{job.current === v.video_id && ` · ${since(live.since)}`}</p>}
        {!running && v.error && <p className={`video-note ${v.status === 'failed' ? 'is-bad' : v.status === 'new' ? 'is-warn' : ''}`}>{v.error}</p>}
        {!running && v.error_detail && (
          <details className="video-note"><summary className="cursor-pointer is-muted">Gemini's exact message</summary><span className="break-words">{v.error_detail}</span></details>)}
        {found && <p className="video-note">{found}</p>}
        {v.summary && <p className="video-summary">{v.summary}</p>}
      </div>
      <div className="video-side">
        <Token size="md" label={chip.label} color={chip.tone} />
        <div className="video-actions">
          {running && STOPPABLE.includes(live.stage)
            ? <RunVideoActions job={job} vid={v.video_id} reload={reload} onNotice={onNotice} />
            : <>
                {(v.status === 'failed' || v.status === 'skipped') &&
                  <Button label="Retry" size="sm" variant="secondary" isDisabled={job.running} onClick={async () => { await api.ytRetryVideo(v.video_id); reload() }} />}
                {v.status !== 'done' && !running && <Button label="Remove" size="sm" variant="secondary" onClick={remove} />}
              </>}
        </div>
      </div>
    </li>
  )
}

/* ---------------------------------------------------------------- channels */

function ChannelsView({ data, reload, onNotice }: { data: YouTubeData; reload: () => void; onNotice: SetNotice }) {
  const cards = new Map<string, { h: string; right: number | null; excess: number | null; graded: number }[]>()
  data.scorecard.forEach((s) => { cards.set(s.author, [...(cards.get(s.author) ?? []), { h: s.horizon, right: s.call_correct_pct, excess: s.avg_excess_pct, graded: s.graded }]) })
  return (
    <Panel title="Channels you follow" note="Each evening, tradeos daily reads their new videos" bodyClassName="p-0">
      <div className="px-4 py-4 border-b border-[var(--color-rule)]">
        <AddChannel onAdded={(t, pending) => { onNotice({ ok: true, text: pending ? `Saved ${t}. Its details and videos are fetched on the first run after YOUTUBE_API_KEY is set.` : `Following ${t}.` }); reload() }} />
      </div>
      {data.channels.length === 0 ? <p className="px-4 py-6 text-sm is-muted">No channels yet. Add one by its @handle or link.</p> : (
        <ul className="video-list">{data.channels.map((c) => {
          const sc = cards.get(c.title) ?? []
          return (
            <li key={c.channel_id} className={`video-row ${c.active ? '' : 'is-dim'}`}>
              <div className="video-main">
                <p className="video-title">{c.title} {c.handle !== c.title && <span className="font-normal is-muted">{c.handle}</span>}</p>
                <p className="video-meta">{c.read} of {plural(c.videos, 'video')} read · {plural(c.logged, 'call')} in journal{c.unmatched ? ` · ${c.unmatched} names to map` : ''}</p>
                <p className="video-note">{sc.length === 0 ? <span className="is-muted">Nothing graded yet</span> : sc.map((x) => (
                  <span key={x.h} className="mr-4 whitespace-nowrap">{x.h}: {pct(x.right, 0)} right <span className={signClass(x.excess)}>({pct(x.excess, 1, true)} vs Nifty)</span> <span className="is-muted">· {x.graded} graded</span></span>))}</p>
              </div>
              <div className="video-side">
                <Token size="md" label={c.pending ? 'Waiting for key' : c.active ? 'Active' : 'Paused'} color={c.pending ? 'yellow' : c.active ? 'green' : 'gray'} />
                <div className="video-actions">
                  {c.active
                    ? <Button label="Pause" size="sm" variant="secondary" onClick={async () => { await api.ytPauseChannel(c.channel_id); reload() }} />
                    : <Button label="Resume" size="sm" variant="secondary" onClick={async () => { await api.ytResumeChannel(c.channel_id); reload() }} />}
                  <Button label="Remove" size="sm" variant="secondary" onClick={async () => { await api.ytRemoveChannel(c.channel_id); onNotice({ ok: true, text: `Removed ${c.title}. Calls already logged stay in the journal.` }); reload() }} />
                </div>
              </div>
            </li>)
        })}
        </ul>)}
    </Panel>
  )
}

function AddChannel({ onAdded }: { onAdded: (title: string, pending: boolean) => void }) {
  const [h, setH] = useState('')
  const [err, setErr] = useState<string | null>(null)
  const add = async () => {
    try { const c = await api.ytAddChannel(h.trim()); setH(''); setErr(null); onAdded(c.title, c.pending) } catch (e) { setErr(msg(e)) }
  }
  return (
    <div className="flex flex-wrap items-end gap-2">
      <div className="min-w-0 flex-1 max-w-sm">
        <TextInput label="Add a channel" value={h} onChange={setH} placeholder="@handle or channel link" size="sm"
                   status={err ? { type: 'error', message: err } : undefined} />
      </div>
      <Button label="Follow" size="sm" variant="primary" isDisabled={!h.trim()} onClick={add} />
    </div>
  )
}

function AddVideos({ onAdded }: { onAdded: (text: string) => void }) {
  const [u, setU] = useState('')
  const [ch, setCh] = useState('')
  const [err, setErr] = useState<string | null>(null)
  const add = async () => {
    try {
      const r = await api.ytAddVideos(u.trim(), ch.trim())
      setU(''); setErr(r.errors.length ? r.errors.join('; ') : null)
      onAdded(`Queued ${plural(r.added.length, 'video')}${r.already.length ? `, ${r.already.length} already known` : ''}.`)
    } catch (e) { setErr(msg(e)) }
  }
  return (
    <div className="space-y-3">
      <TextArea label="YouTube links" description="One per line, or separated by spaces." value={u} onChange={setU} rows={3} hasSpellCheck={false} />
      <TextInput label="Channel or person (optional)" value={ch} onChange={setCh} placeholder="for the scorecard" size="sm" />
      <Button label="Queue videos" size="sm" variant="primary" isDisabled={!u.trim()} onClick={add} />
      {err && <p className="text-sm is-bad">{err}</p>}
    </div>
  )
}

/* ---------------------------------------------------------------- calls */

function Calls({ rows, onOpenStock, onAliased }: { rows: YtCall[]; onOpenStock: (s: string) => void; onAliased: (n: string, s: string) => void }) {
  if (rows.length === 0) return <Panel title="Calls"><p className="text-sm is-muted">No calls yet. Follow a channel or queue a video, then read videos.</p></Panel>
  const lv = (v: number | null) => (v == null ? '–' : v.toLocaleString('en-IN'))
  return (
    <div className="space-y-3">
      <Panel title="Calls said in videos" note="Graded results are on the Journal tab" bodyClassName="p-0">
        <div className="table-scroll">
          <table className="data-table min-w-[960px]">
            <thead><tr>
              <th>Published</th><th>Channel</th><th>Stock</th><th>Call</th>
              <th className="text-right">Entry</th><th className="text-right">Target</th><th className="text-right">Stop</th>
              <th>Timeline</th><th>Status</th><th>Why</th></tr></thead>
            <tbody>{rows.map((c) => (
              <tr key={`${c.video_id}-${c.n}`}>
                <td className="measured whitespace-nowrap">{c.published?.slice(0, 10) ?? '–'}</td>
                <td className="whitespace-nowrap">{c.channel_title}</td>
                <td className="whitespace-nowrap">{c.symbol
                  ? <button type="button" className="link font-medium" onClick={() => onOpenStock(c.symbol as string)}>{c.symbol}</button>
                  : <span>{c.company}</span>}</td>
                <td>{c.action}</td>
                <td className="text-right measured">{lv(c.entry)}</td><td className="text-right measured">{lv(c.target)}</td><td className="text-right measured">{lv(c.stop)}</td>
                <td>{c.timeline || <span className="is-muted">none ({c.horizon})</span>}</td>
                <td className="whitespace-nowrap"><Token label={c.status} size="sm" color={CALL_TONE[c.status] ?? 'gray'} />
                  {c.status === 'unmatched' && <Alias name={c.company} onDone={onAliased} />}</td>
                <td className="is-muted min-w-[16rem]">{c.reason}{c.message && c.status !== 'unmatched' ? ` (${c.message})` : ''}</td>
              </tr>))}
            </tbody>
          </table>
        </div>
      </Panel>
      <p className="text-sm is-muted max-w-[80ch] leading-relaxed">A call is graded from the close on the day Trade OS logged it, not the day the video came out,
        because that is when you could have acted on it. Calls with no timeline are graded at 3 months.</p>
    </div>
  )
}

function Alias({ name, onDone }: { name: string; onDone: (n: string, s: string) => void }) {
  const [s, setS] = useState('')
  return (
    <span className="ml-2 inline-flex items-end gap-1 align-middle">
      <TextInput label={`NSE symbol for ${name}`} isLabelHidden value={s} onChange={(v) => setS(v.toUpperCase())} placeholder="Symbol" width={100} size="sm" />
      <Button label="Set" size="sm" variant="secondary" isDisabled={!s} onClick={async () => { await api.ytAlias(name, s); onDone(name, s) }} />
    </span>
  )
}
