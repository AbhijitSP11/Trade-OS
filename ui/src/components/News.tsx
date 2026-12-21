import { useEffect, useState } from 'react'
import { Token } from '@astryxdesign/core/Token'
import { Skeleton } from '@astryxdesign/core/Skeleton'
import { api, type NewsData, type NewsLite, type SignalNews } from '../api'
import { Panel } from './Panel'
import { signClass } from '../format'

type Label = 'positive' | 'neutral' | 'negative'
const TONE: Record<Label, 'green' | 'red' | 'gray'> = { positive: 'green', negative: 'red', neutral: 'gray' }

/** '2026-12-17T04:16+00:00' -> '17 Dec, 09:46' in India time. */
export function istTime(iso: string) {
  const d = new Date(iso)
  if (Number.isNaN(d.getTime())) return iso.slice(0, 16)
  return d.toLocaleString('en-IN', { timeZone: 'Asia/Kolkata', day: '2-digit', month: 'short', hour: '2-digit', minute: '2-digit', hour12: false })
}

export function SentimentTag({ label }: { label: Label }) {
  return <Token label={label} size="sm" color={TONE[label]} />
}

export function NewsList({ news, compact = false, onOpenStock, max }: { news: NewsData; compact?: boolean; onOpenStock?: (s: string) => void; max?: number }) {
  if (news.items.length === 0) return <p className="text-sm is-muted">No headlines stored for this period.</p>
  return (
    <ul className="news-list text-sm">
      {news.items.slice(0, max ?? (compact ? 8 : 60)).map((n) => (
        <li key={n.id}>
          <SentimentTag label={n.sentiment_label} />
          <span className="min-w-0">
            <a href={n.url} target="_blank" rel="noreferrer" className="news-title">{n.title}</a>
            <span className="is-muted text-xs measured">
              {' · '}
              {!compact && (onOpenStock
                ? <button type="button" className="link-sym" onClick={() => onOpenStock(n.symbol)}>{n.symbol}</button>
                : n.symbol)}
              {!compact && ' · '}{n.source} · {istTime(n.published)} IST{n.thread_size > 1 && ` · ${n.thread_size} in story`}
            </span>
          </span>
        </li>
      ))}
    </ul>
  )
}

function LiteList({ items, empty }: { items: NewsLite[]; empty: string }) {
  if (items.length === 0) return <p className="text-sm is-muted">{empty}</p>
  return (
    <ul className="news-list text-sm">
      {items.map((n) => (
        <li key={n.url + n.published}>
          <SentimentTag label={n.sentiment_label} />
          <span className="min-w-0">
            <a href={n.url} target="_blank" rel="noreferrer" className="news-title">{n.title}</a>
            <span className="is-muted text-xs measured"> · {n.source} · {istTime(n.published)} IST</span>
          </span>
        </li>
      ))}
    </ul>
  )
}

/** News section for a stock's page: last 30 days with sentiment, plus same-sector stocks in the news. */
export function StockNewsPanel({ symbol, onOpenStock }: { symbol: string; onOpenStock?: (s: string) => void }) {
  const [news, setNews] = useState<NewsData | null>(null)
  const [failed, setFailed] = useState(false)
  useEffect(() => {
    setNews(null); setFailed(false)
    api.news(symbol, 30).then(setNews).catch(() => setFailed(true))
  }, [symbol])
  if (failed) return null
  const pos = news?.items.filter((i) => i.sentiment_label === 'positive').length ?? 0
  const neg = news?.items.filter((i) => i.sentiment_label === 'negative').length ?? 0
  return (
    <Panel title="News, last 30 days"
           note={news ? `${news.items.length} headlines · ${pos} positive · ${neg} negative. Zerodha Pulse, NSE filings, Business Standard, Upstox and GDELT; headline and link only.` : undefined}>
      {news ? (
        <>
          <NewsList news={news} compact max={12} />
          {news.related.length > 0 && (
            <p className="pt-3 text-sm">
              <span className="is-muted">Same sector ({news.sector}) in the news: </span>
              {news.related.map((r, i) => (
                <span key={r.symbol}>{i > 0 && ', '}
                  {onOpenStock ? <button type="button" className="link-sym" onClick={() => onOpenStock(r.symbol)}>{r.symbol}</button> : r.symbol}
                  {' '}<span className={`measured ${signClass(r.avg_sentiment)}`}>({r.headlines})</span>
                </span>
              ))}
            </p>
          )}
        </>
      ) : <Skeleton height={120} />}
    </Panel>
  )
}

/** For reviewing a journal call: the headlines out when it was locked, and what came after. */
export function SignalNewsBlock({ signalId }: { signalId: string }) {
  const [d, setD] = useState<SignalNews | null>(null)
  const [err, setErr] = useState<string | null>(null)
  useEffect(() => { setD(null); setErr(null); api.signalNews(signalId).then(setD).catch((e) => setErr(String(e))) }, [signalId])
  if (err) return <p className="text-sm is-muted">News unavailable: {err}</p>
  if (!d) return <Skeleton height={60} />
  return (
    <div className="grid gap-3 md:grid-cols-2">
      <div>
        <h3 className="font-medium pb-1">News out at the time <span className="is-muted text-xs">({d.frozen ? 'saved when the call was locked' : 'rebuilt from stored headlines'})</span></h3>
        <LiteList items={d.before} empty="No headlines in the 14 days before this call." />
      </div>
      <div>
        <h3 className="font-medium pb-1">News since</h3>
        <LiteList items={d.after} empty="Nothing stored since the call." />
      </div>
    </div>
  )
}
