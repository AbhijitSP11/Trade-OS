import { useCallback, useEffect, useRef, useState } from 'react'
import { Token } from '@astryxdesign/core/Token'
import { Skeleton } from '@astryxdesign/core/Skeleton'
import { Banner } from '@astryxdesign/core/Banner'
import { Button } from '@astryxdesign/core/Button'
import { TextInput } from '@astryxdesign/core/TextInput'
import { TextArea } from '@astryxdesign/core/TextArea'
import { SegmentedControl, SegmentedControlItem } from '@astryxdesign/core/SegmentedControl'
import { api, type YouTube as YouTubeData, type YtCall, type YtStage, type YtVideo } from '../api'
import { Panel } from '../components/Panel'
import { pct, signClass } from '../format'

const STATUS_TOKEN: Record<string, 'blue' | 'gray' | 'yellow' | 'red'> = {
  logged: 'blue', unmatched: 'yellow', 'not a call': 'gray', 'not logged': 'red',
}

function msg(e: unknown) { return String(e).replace(/^Error: /, '') }

// Stored status of a video, and the live step while a run is reading it.
const VIDEO_STATUS: Record<string, { label: string; color: 'blue' | 'gray' | 'yellow' | 'red' }> = {
  new: { label: 'Waiting', color: 'gray' }, done: { label: 'Read', color: 'blue' },
  failed: { label: 'Failed', color: 'red' }, skipped: { label: 'Skipped', color: 'yellow' },
}
const STAGE_TEXT: Record<YtStage['stage'], string> = {
  waiting: 'In this run, waiting its turn', watching: 'Gemini is watching the video', reading: 'Reading Gemini\'s answer, matching stocks',
  logging: 'Locking calls into the journal', done: 'Read', failed: 'Failed', skipped: 'Skipped',
  stopped: 'Stopped by you', removed: 'Removed from the queue',
}
const STAGE_COLOR: Record<YtStage['stage'], 'blue' | 'gray' | 'yellow' | 'red'> = {
  waiting: 'gray', watching: 'yellow', reading: 'yellow', logging: 'yellow', done: 'blue', failed: 'red', skipped: 'yellow',
  stopped: 'gray', removed: 'gray',
}
// Steps where a video can still be stopped or removed: once Gemini has answered, its calls are being locked in.
const STOPPABLE: YtStage['stage'][] = ['waiting', 'watching']

/** Stop / Remove for a video that is in the run going now. */
function RunVideoActions({ job, vid, reload, onNotice }: { job: YouTubeData['job']; vid: string; reload: () => void
  onNotice: (n: { ok: boolean; text: string }) => void }) {
  const asked = job.asks?.[vid]
  if (asked) return <span className="text-sm is-muted">{asked === 'remove' ? 'Removing…' : 'Stopping…'}</span>
  const act = async (what: 'stop' | 'remove') => {
    try {
      if (what === 'stop') await api.ytStopVideo(vid); else await api.ytRemoveVideo(vid)
      reload()
    } catch (e) { onNotice({ ok: false, text: msg(e) }) }
  }
  return (
    <span className="whitespace-nowrap">
      <Button label="Stop" size="sm" variant="secondary" tooltip="Stop Gemini on this video; it is marked skipped and can be retried"
              isDisabled={job.stopping} onClick={() => act('stop')} />
      {' '}<Button label="Remove" size="sm" variant="secondary" tooltip="Stop and take it off the queue"
                   isDisabled={job.stopping} onClick={() => act('remove')} />
    </span>
  )
}

function since(iso: string | null | undefined) {
  if (!iso) return ''
  const s = Math.max(0, Math.round((Date.now() - new Date(iso).getTime()) / 1000))
  return s < 60 ? `${s}s` : `${Math.floor(s / 60)}m ${String(s % 60).padStart(2, '0')}s`
}

export function YouTube({ onOpenStock }: { onOpenStock: (s: string) => void }) {
  const [data, setData] = useState<YouTubeData | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [notice, setNotice] = useState<{ ok: boolean; text: string } | null>(null)
  const [view, setView] = useState<'calls' | 'videos' | 'strategies' | 'news'>('calls')
  const timer = useRef<number | null>(null)

  const load = useCallback(async () => {
    try {
      const d = await api.youtube()
      setData(d); setError(null)
      if (d.job.running) { timer.current = window.setTimeout(load, 2000) }
      return d
    } catch (e) { setError(msg(e)); return null }
  }, [])
  useEffect(() => { load(); return () => { if (timer.current) window.clearTimeout(timer.current) } }, [load])

  const stopRun = async () => {
    try { await api.ytStopRun(); await load() } catch (e) { setNotice({ ok: false, text: msg(e) }) }
  }

  const run = async () => {
    setNotice(null)
    setView('videos')
    try { await api.ytRun(); await load() } catch (e) { setNotice({ ok: false, text: msg(e) }) }
  }

  if (error) return <Banner status="error" title="Could not load YouTube calls" description={error} collapsible={false} />
  if (!data) return <Skeleton height={420} />
  const j = data.job
  const cards = new Map<string, { h: string; right: number | null; excess: number | null; graded: number }[]>()
  data.scorecard.forEach((s) => { cards.set(s.author, [...(cards.get(s.author) ?? []), { h: s.horizon, right: s.call_correct_pct, excess: s.avg_excess_pct, graded: s.graded }]) })

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-baseline justify-between gap-3">
        <h1 className="text-[length:var(--text-xl)]">YouTube calls</h1>
        <span className="measured is-muted">{data.channels.filter((c) => c.active).length} channels · {data.calls.filter((c) => c.status === 'logged').length} in the journal</span>
      </div>

      {(!data.keys.youtube || !data.keys.gemini) && (
        <Banner status="info" title="Two free keys go in your .env file"
                description={`${data.keys.gemini ? '' : 'GEMINI_API_KEY (aistudio.google.com, Get API key) lets Gemini watch videos. '}${data.keys.youtube ? '' : 'YOUTUBE_API_KEY (Google Cloud console, enable YouTube Data API v3, create an API key) finds new uploads from channels; without it you can still paste single video links. '}Restart Trade OS after adding them.`}
                collapsible={false} />
      )}
      {notice && <Banner status={notice.ok ? 'success' : 'error'} title={notice.text} collapsible={false} />}
      {j.error && <Banner status="error" title="The last run stopped" description={j.error} collapsible={false} />}
      {j.result?.stopped && !j.running && <Banner status="error" title="The run stopped early" description={j.result.stopped} collapsible={false} />}
      {j.result?.cancelled && !j.running && <Banner status="info" title={j.result.cancelled} collapsible={false} />}
      {j.result && !j.running && (
        <Banner status="info" collapsible={false}
                title={`Last run: ${j.result.new} new videos, ${j.result.processed} read, ${j.result.logged} calls logged, ${j.result.unmatched} names not matched${
                  j.result.stopped_videos ? `, ${j.result.stopped_videos} stopped` : ''}${j.result.removed_videos ? `, ${j.result.removed_videos} removed` : ''}.`}
                description={j.result.errors.filter((e) => !data.videos.some((v) => v.status === 'failed' && e.startsWith(`${v.title || v.video_id}: `))).join(' · ') || undefined} />
      )}

      <div className="grid gap-4 lg:grid-cols-[minmax(0,1fr)_minmax(0,1fr)]">
        <Panel title="Channels you follow" note="Each evening, tradeos daily reads their new videos">
          <AddChannel onAdded={(t, pending) => { setNotice({ ok: true, text: pending ? `Saved ${t}. Its details and videos are fetched on the first run after YOUTUBE_API_KEY is set.` : `Following ${t}.` }); load() }} />
          {data.channels.length === 0
            ? <p className="mt-3 text-sm is-muted">No channels yet. Add one by its @handle or link.</p>
            : <table className="mt-3 w-full text-sm [&_td]:px-2 [&_th]:px-2">
                <thead><tr className="is-muted text-left"><th className="font-normal py-1">Channel</th><th className="font-normal text-right">Read</th>
                  <th className="font-normal text-right">Calls</th><th className="font-normal">Calls right (graded)</th><th /></tr></thead>
                <tbody>{data.channels.map((c) => (
                  <tr key={c.channel_id} className={`border-t border-[var(--color-rule)] ${c.active ? '' : 'is-muted'}`}>
                    <td className="py-1"><span className="font-medium">{c.title}</span> {c.handle !== c.title && <span className="is-muted">{c.handle}</span>}
                      {' '}<Token size="sm" label={c.pending ? 'Waiting for key' : c.active ? 'Active' : 'Paused'} color={c.pending ? 'yellow' : c.active ? 'blue' : 'gray'} /></td>
                    <td className="text-right measured">{c.read}/{c.videos}</td>
                    <td className="text-right measured">{c.logged}{c.unmatched ? <span className="is-muted"> +{c.unmatched}?</span> : null}</td>
                    <td className="measured pl-3">{(cards.get(c.title) ?? []).map((x) => (
                      <span key={x.h} className="mr-3">{x.h} {pct(x.right, 0)} <span className={signClass(x.excess)}>({pct(x.excess, 1, true)})</span> <span className="is-muted">n{x.graded}</span></span>
                    ))}{!cards.get(c.title) && <span className="is-muted">nothing graded yet</span>}</td>
                    <td className="text-right whitespace-nowrap">
                      {c.active
                        ? <Button label="Pause" size="sm" variant="secondary" onClick={async () => { await api.ytPauseChannel(c.channel_id); load() }} />
                        : <Button label="Resume" size="sm" variant="secondary" onClick={async () => { await api.ytResumeChannel(c.channel_id); load() }} />}
                      {' '}<Button label="Remove" size="sm" variant="secondary" onClick={async () => { await api.ytRemoveChannel(c.channel_id); setNotice({ ok: true, text: `Removed ${c.title}. Calls already logged stay in the journal.` }); load() }} />
                    </td>
                  </tr>))}
                </tbody>
              </table>}
        </Panel>
        <Panel title="Read videos now" note={`Up to ${data.settings.max_videos_per_run} per run, ${data.settings.max_minutes_per_day} minutes a day (free tier)`}>
          <div className="space-y-3">
            <AddVideos onAdded={(t) => { setNotice({ ok: true, text: t }); load() }} />
            <div className="flex items-center gap-3">
              <Button label={j.running ? 'Reading…' : 'Find and read new videos'} variant="primary" size="sm" isDisabled={j.running || !data.keys.gemini} onClick={run} />
              {j.running && <Button label={j.stopping ? 'Stopping…' : 'Stop run'} variant="secondary" size="sm" isDisabled={j.stopping} onClick={stopRun}
                                    tooltip="Stop after this moment: the video being watched and the rest stay waiting for the next run" />}
              {j.running && <span className="text-sm measured is-muted" aria-live="polite">{j.message} · {since(j.started_at)}</span>}
            </div>
            {Object.keys(j.stages).length > 0 && <RunSteps job={j} videos={data.videos} reload={load} onNotice={setNotice} />}
            <p className="text-sm is-muted">Gemini watches each public video from its link and lists the stock calls, news and strategies said in it. Calls for stocks it can
              match to an NSE symbol are logged and locked in the journal at the latest close, then graded at 3, 6 and 12 months like every other signal.</p>
          </div>
        </Panel>
      </div>

      <div className="flex flex-wrap items-center justify-between gap-2">
        <SegmentedControl label="Show" size="sm" value={view} onChange={(v) => setView(v as typeof view)}>
          <SegmentedControlItem value="calls" label={`Calls (${data.calls.length})`} />
          <SegmentedControlItem value="videos" label={`Videos (${data.videos.length})`} />
          <SegmentedControlItem value="strategies" label={`Strategies (${data.strategies.length})`} />
          <SegmentedControlItem value="news" label={`News (${data.news.length})`} />
        </SegmentedControl>
      </div>
      {view === 'calls' && <Calls rows={data.calls} onOpenStock={onOpenStock} onAliased={(n, s) => { setNotice({ ok: true, text: `'${n}' now means ${s} for future videos.` }); load() }} />}
      {view === 'videos' && <Videos data={data} reload={load} onNotice={setNotice} />}
      {view === 'strategies' && (
        <Panel title="Strategies described in videos" note="Not tested yet: a rule here can be written into your rulebook and backtested">
          {data.strategies.length === 0 ? <p className="text-sm is-muted">None yet.</p> : (
            <ul className="space-y-3 text-sm">{data.strategies.map((s, i) => (
              <li key={i}><span className="font-medium">{s.name}</span> <span className="is-muted">· {s.timeframe} · {s.channel_title}, {s.published?.slice(0, 10)}</span>
                <div>{s.rules}</div></li>))}
            </ul>)}
        </Panel>
      )}
      {view === 'news' && (
        <Panel title="News mentioned in videos" note="Context only; not scored">
          {data.news.length === 0 ? <p className="text-sm is-muted">None yet.</p> : (
            <ul className="space-y-2 text-sm">{data.news.map((n, i) => (
              <li key={i}>{n.headline} <span className="is-muted">· {[n.sector, ...n.companies].filter(Boolean).join(', ')} · {n.channel_title}, {n.published?.slice(0, 10)}</span></li>))}
            </ul>)}
        </Panel>
      )}
      <p className="text-sm is-muted max-w-[90ch]">Videos are never downloaded; only the extracted text is kept. A call is graded from the close on the day Trade OS logged it,
        not the day the video came out, because that is when you could have acted on it. Calls with no timeline are graded at 3 months.</p>
    </div>
  )
}

function AddChannel({ onAdded }: { onAdded: (title: string, pending: boolean) => void }) {
  const [h, setH] = useState('')
  const [err, setErr] = useState<string | null>(null)
  const add = async () => {
    try { const c = await api.ytAddChannel(h.trim()); setH(''); setErr(null); onAdded(c.title, c.pending) } catch (e) { setErr(msg(e)) }
  }
  return (
    <div className="flex items-end gap-2">
      <TextInput label="Add a channel" value={h} onChange={setH} placeholder="@handle or channel link" width={260} size="sm"
                 status={err ? { type: 'error', message: err } : undefined} statusVariant="tooltip" />
      <Button label="Follow" size="sm" variant="secondary" isDisabled={!h.trim()} onClick={add} />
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
      onAdded(`Queued ${r.added.length} video${r.added.length === 1 ? '' : 's'}${r.already.length ? `, ${r.already.length} already known` : ''}.`)
    } catch (e) { setErr(msg(e)) }
  }
  return (
    <div className="space-y-2">
      <TextArea label="Add your own videos" description="Paste one or more YouTube links, one per line." value={u} onChange={setU} rows={3} hasSpellCheck={false} />
      <div className="flex flex-wrap items-end gap-2">
        <TextInput label="Channel or person (optional)" value={ch} onChange={setCh} placeholder="for the scorecard" width={220} size="sm" />
        <Button label="Queue" size="sm" variant="secondary" isDisabled={!u.trim()} onClick={add} />
      </div>
      {err && <p className="text-sm is-bad">{err}</p>}
    </div>
  )
}

function Calls({ rows, onOpenStock, onAliased }: { rows: YtCall[]; onOpenStock: (s: string) => void; onAliased: (n: string, s: string) => void }) {
  if (rows.length === 0) return <Panel title="Calls"><p className="text-sm is-muted">No calls yet. Follow a channel or queue a video, then read videos.</p></Panel>
  const lv = (v: number | null) => (v == null ? '–' : v.toLocaleString('en-IN'))
  return (
    <Panel title="Calls said in videos" note="Graded results are on the Journal tab" bodyClassName="p-2">
      <div className="overflow-x-auto">
        <table className="w-full text-sm [&_td]:px-2 [&_th]:px-2">
          <thead><tr className="is-muted text-left">
            <th className="font-normal py-1 px-2">Published</th><th className="font-normal">Channel</th><th className="font-normal">Stock</th><th className="font-normal">Call</th>
            <th className="font-normal text-right">Entry</th><th className="font-normal text-right">Target</th><th className="font-normal text-right">Stop</th>
            <th className="font-normal">Timeline</th><th className="font-normal">Status</th><th className="font-normal px-2">Why</th></tr></thead>
          <tbody>{rows.map((c) => (
            <tr key={`${c.video_id}-${c.n}`} className="border-t border-[var(--color-rule)] align-top">
              <td className="py-1 px-2 measured whitespace-nowrap">{c.published?.slice(0, 10) ?? '–'}</td>
              <td className="whitespace-nowrap">{c.channel_title}</td>
              <td className="whitespace-nowrap">{c.symbol
                ? <button type="button" className="link font-medium" onClick={() => onOpenStock(c.symbol as string)}>{c.symbol}</button>
                : <span>{c.company}</span>}</td>
              <td>{c.action}</td>
              <td className="text-right measured">{lv(c.entry)}</td><td className="text-right measured">{lv(c.target)}</td><td className="text-right measured">{lv(c.stop)}</td>
              <td>{c.timeline || <span className="is-muted">none ({c.horizon})</span>}</td>
              <td className="whitespace-nowrap"><Token label={c.status} size="sm" color={STATUS_TOKEN[c.status] ?? 'gray'} />
                {c.status === 'unmatched' && <Alias name={c.company} onDone={onAliased} />}</td>
              <td className="px-2 is-muted">{c.reason}{c.message && c.status !== 'unmatched' ? ` (${c.message})` : ''}</td>
            </tr>))}
          </tbody>
        </table>
      </div>
    </Panel>
  )
}

function Alias({ name, onDone }: { name: string; onDone: (n: string, s: string) => void }) {
  const [s, setS] = useState('')
  return (
    <span className="ml-2 inline-flex items-end gap-1">
      <TextInput label={`NSE symbol for ${name}`} isLabelHidden value={s} onChange={(v) => setS(v.toUpperCase())} placeholder="Symbol" width={100} size="sm" />
      <Button label="Set" size="sm" variant="secondary" isDisabled={!s} onClick={async () => { await api.ytAlias(name, s); onDone(name, s) }} />
    </span>
  )
}

function RunSteps({ job, videos, reload, onNotice }: { job: YouTubeData['job']; videos: YtVideo[]; reload: () => void
  onNotice: (n: { ok: boolean; text: string }) => void }) {
  const title = new Map(videos.map((v) => [v.video_id, v.title || v.video_id]))
  return (
    <div className="rounded border border-[var(--color-rule)] p-2" aria-live="polite">
      <p className="text-sm font-medium mb-1">{job.running ? 'This run' : 'Last run'}</p>
      <ul className="space-y-1 text-sm">{Object.entries(job.stages).map(([vid, s]) => (
        <li key={vid} className="flex flex-wrap items-baseline gap-2">
          <Token size="sm" label={!job.running && s.stage === 'waiting' ? 'Not sent, still waiting' : STAGE_TEXT[s.stage]} color={STAGE_COLOR[s.stage]} />
          <span className="truncate max-w-[40ch]">{title.get(vid) ?? vid}</span>
          {s.detail && <span className="is-muted">{s.detail}</span>}
          {job.running && job.current === vid && <span className="measured is-muted">{since(s.since)}</span>}
          {job.running && STOPPABLE.includes(s.stage) && <RunVideoActions job={job} vid={vid} reload={reload} onNotice={onNotice} />}
        </li>))}
      </ul>
      {job.running && job.current && job.stages[job.current]?.stage === 'watching' &&
        <p className="mt-1 text-sm is-muted">Gemini watches the whole video before it answers: about 1 to 3 minutes for a 30-minute video.</p>}
    </div>
  )
}

function Videos({ data, reload, onNotice }: { data: YouTubeData; reload: () => void; onNotice: (n: { ok: boolean; text: string }) => void }) {
  const j = data.job
  const failed = data.videos.filter((v) => v.status === 'failed').length
  const n = (x: number | null) => (x == null ? 0 : x)
  return (
    <Panel title="Videos" note="Newest found first" bodyClassName="p-2">
      {failed > 0 && (
        <div className="flex items-center gap-2 px-2 pb-2">
          <span className="text-sm">{failed} video{failed === 1 ? '' : 's'} failed.</span>
          <Button label="Retry all failed" size="sm" variant="secondary" isDisabled={j.running}
                  onClick={async () => { const r = await api.ytRetryFailed(); onNotice({ ok: true, text: `${r.requeued} back in the queue. Press "Find and read new videos" to read them.` }); reload() }} />
        </div>)}
      {data.videos.length === 0 ? <p className="px-2 py-3 text-sm is-muted">No videos yet.</p> : (
        <div className="overflow-x-auto">
          <table className="w-full text-sm [&_td]:px-2 [&_th]:px-2">
            <thead><tr className="is-muted text-left"><th className="font-normal py-1 px-2">Published</th><th className="font-normal">Channel</th><th className="font-normal">Video</th>
              <th className="font-normal text-right">Min</th><th className="font-normal">Status</th><th className="font-normal">What Gemini found</th><th /></tr></thead>
            <tbody>{data.videos.map((v) => {
              const live = j.running ? j.stages[v.video_id] : undefined
              const st = VIDEO_STATUS[v.status] ?? { label: v.status, color: 'gray' as const }
              return (
                <tr key={v.video_id} className="border-t border-[var(--color-rule)] align-top">
                  <td className="py-1 px-2 measured whitespace-nowrap">{v.published?.slice(0, 10) ?? '–'}</td><td className="whitespace-nowrap">{v.channel_title ?? '–'}</td>
                  <td><a className="link" href={v.url} target="_blank" rel="noreferrer">{v.title || v.video_id}</a>
                    {v.summary && <div className="is-muted max-w-[60ch]">{v.summary}</div>}</td>
                  <td className="text-right measured">{v.minutes == null ? '–' : v.minutes.toFixed(0)}</td>
                  <td className="max-w-[48ch]">
                    {live && !['done', 'failed', 'skipped', 'stopped', 'removed'].includes(live.stage)
                      ? <><Token size="sm" label={STAGE_TEXT[live.stage]} color={STAGE_COLOR[live.stage]} />{j.current === v.video_id && <span className="ml-1 measured is-muted">{since(live.since)}</span>}</>
                      : <Token size="sm" label={st.label} color={st.color} />}
                    {v.status === 'new' && !live && <div className="is-muted">Read on the next run</div>}
                    {v.error && <div className={v.status === 'failed' ? 'is-bad' : 'is-muted'}>{v.error}</div>}
                    {v.error_detail && <details className="is-muted"><summary className="cursor-pointer">Gemini's message</summary><span className="break-words">{v.error_detail}</span></details>}
                  </td>
                  <td className="measured whitespace-nowrap">{v.status === 'done'
                    ? (n(v.calls_found) === 0 && n(v.news_found) === 0 && n(v.strategies_found) === 0
                      ? <span className="is-muted">no stock calls, news or strategies said</span>
                      : <>{n(v.calls_found)} call{n(v.calls_found) === 1 ? '' : 's'} ({n(v.calls_logged)} in journal)
                          {v.news_found != null && <span className="is-muted"> · {n(v.news_found)} news · {n(v.strategies_found)} strategies</span>}</>)
                    : <span className="is-muted">not read yet</span>}</td>
                  <td className="text-right whitespace-nowrap">
                    {live && STOPPABLE.includes(live.stage) ? <RunVideoActions job={j} vid={v.video_id} reload={reload} onNotice={onNotice} /> : <>
                    {(v.status === 'failed' || v.status === 'skipped') && <Button label="Retry" size="sm" variant="secondary" isDisabled={j.running} onClick={async () => { await api.ytRetryVideo(v.video_id); reload() }} />}
                    {' '}{v.status !== 'done' && <Button label="Remove" size="sm" variant="secondary"
                      onClick={async () => { try { await api.ytRemoveVideo(v.video_id); reload() } catch (e) { onNotice({ ok: false, text: msg(e) }) } }} />}
                    </>}
                  </td>
                </tr>)
            })}
            </tbody>
          </table>
        </div>)}
      <ul className="px-2 pt-3 text-sm is-muted space-y-0.5">
        {Object.entries(data.status_text ?? {}).map(([k, t]) => <li key={k}><span className="font-medium">{VIDEO_STATUS[k]?.label ?? k}</span>: {t.replace(/^[A-Za-z]+: /, '')}</li>)}
        <li>"In journal" counts the calls matched to an NSE symbol and locked for grading; the rest are mentions or names to map on the Calls view.</li>
      </ul>
    </Panel>
  )
}
