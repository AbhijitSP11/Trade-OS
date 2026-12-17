import { useCallback, useEffect, useMemo, useState } from 'react'
import { Newspaper } from 'lucide-react'
import { Skeleton } from '@astryxdesign/core/Skeleton'
import { Banner } from '@astryxdesign/core/Banner'
import { Button } from '@astryxdesign/core/Button'
import { Selector } from '@astryxdesign/core/Selector'
import { SegmentedControl, SegmentedControlItem } from '@astryxdesign/core/SegmentedControl'
import { Table, pixel, proportional } from '@astryxdesign/core/Table'
import type { TableColumn } from '@astryxdesign/core/Table'
import { api, type NewsData, type NewsPoll } from '../api'
import { Panel } from '../components/Panel'
import { PageHeader, StatGrid, Stat, EmptyGuide, InfoTip } from '../components/ui'
import { NewsList, istTime } from '../components/News'
import { signClass } from '../format'

const ALL = '__all'
type StockRow = NewsData['stocks'][number] & { id: string }

export function News({ onOpenStock, initialSymbol = '' }: { onOpenStock: (s: string) => void; initialSymbol?: string }) {
  const [scope, setScope] = useState<'tracked' | 'all'>('tracked')
  const [days, setDays] = useState('7')
  const [sector, setSector] = useState(ALL)
  const [symbol, setSymbol] = useState(initialSymbol || ALL)
  const [sentiment, setSentiment] = useState(ALL)
  const [data, setData] = useState<NewsData | null>(null)
  const [poll, setPoll] = useState<NewsPoll | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [msg, setMsg] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  const load = useCallback(() => {
    api.news(symbol === ALL ? '' : symbol, Number(days), {
      scope, sector: sector === ALL ? '' : sector, sentiment: sentiment === ALL ? '' : sentiment, limit: 300,
    }).then((d) => { setData(d); setError(null) }).catch((e) => setError(String(e)))
    api.newsPoll().then(setPoll).catch(() => setPoll(null))
  }, [scope, days, sector, symbol, sentiment])
  useEffect(() => { load() }, [load])

  const fetchNow = async (mode: 'full' | 'quick') => {
    setBusy(true); setMsg(null)
    try {
      const r = await api.fetchNews(mode)
      setMsg(`Read ${r.fetched} headlines, ${r.new} new.${r.errors.length ? ` Problems: ${r.errors.join('; ')}` : ''}`)
      load()
    } catch (e) { setMsg(String(e)) } finally { setBusy(false) }
  }

  const stockCols = useMemo<TableColumn<StockRow>[]>(() => [
    { key: 'symbol', header: 'Stock', width: proportional(1, { minWidth: 110 }), renderCell: (r) => (
      <button type="button" className="link-sym" onClick={() => setSymbol(r.symbol)} title="Show only this stock">{r.symbol}</button>) },
    { key: 'headlines', header: 'News', width: pixel(64), align: 'end', renderCell: (r) => <span className="measured">{r.headlines}</span> },
    { key: 'positive', header: 'Pos / neg', width: pixel(84), align: 'end', renderCell: (r) => (
      <span className="measured"><span className="is-ok">{r.positive}</span> / <span className="is-bad">{r.negative}</span></span>) },
    { key: 'avg_sentiment', header: 'Mood', width: pixel(64), align: 'end', renderCell: (r) => (
      <span className={`measured ${signClass(r.avg_sentiment)}`}>{r.avg_sentiment >= 0 ? '+' : ''}{r.avg_sentiment.toFixed(2)}</span>) },
  ], [])

  if (error) return <Banner status="error" title="Could not load news" description={error} collapsible={false} />

  const neg = data?.items.filter((i) => i.sentiment_label === 'negative').length ?? 0
  const pos = data?.items.filter((i) => i.sentiment_label === 'positive').length ?? 0
  const filtersOn = sector !== ALL || symbol !== ALL || sentiment !== ALL
  const pollText = poll
    ? poll.market_open
      ? `Checking feeds every ${poll.every_minutes} min${poll.last.at ? `, last ${istTime(poll.last.at)} IST` : ''}`
      : `Feed polling paused: ${poll.reason}`
    : null

  return (
    <div className="space-y-4">
      <PageHeader eyebrow="Research" title="News"
                  description="Headlines on your watchlist and portfolio stocks, matched by company name, with a sentiment tag. Click a headline to read it on the publisher's site."
                  meta={[pollText, data ? `${data.tracked?.length ?? 0} tracked stocks` : null]}
                  actions={<>
                    <Button label={busy ? 'Fetching…' : 'Check feeds'} size="sm" variant="secondary" isDisabled={busy} onClick={() => fetchNow('quick')} />
                    <Button label="Full fetch" size="sm" variant="primary" isDisabled={busy} onClick={() => fetchNow('full')} />
                  </>} />
      {msg && <Banner status="info" title={msg} collapsible={false} />}

      <Panel>
        <div className="flex flex-wrap items-end gap-3">
          <SegmentedControl label="Stocks" size="sm" value={scope} onChange={(v) => { setScope(v as 'tracked' | 'all'); setSymbol(ALL) }}>
            <SegmentedControlItem value="tracked" label="Watchlist + portfolio" />
            <SegmentedControlItem value="all" label="All Nifty 500" />
          </SegmentedControl>
          <SegmentedControl label="Period" size="sm" value={days} onChange={setDays}>
            <SegmentedControlItem value="1" label="Today" />
            <SegmentedControlItem value="7" label="7 days" />
            <SegmentedControlItem value="30" label="30 days" />
          </SegmentedControl>
          <Selector label="Sector" size="sm" width={220} value={sector} onChange={(v) => setSector(v ?? ALL)}
                    options={[{ value: ALL, label: 'All sectors' }, ...(data?.filters?.sectors ?? []).map((s) => ({ value: s, label: s }))]} />
          <Selector label="Stock" size="sm" width={170} value={symbol} onChange={(v) => setSymbol(v ?? ALL)}
                    options={[{ value: ALL, label: 'All stocks' }, ...Array.from(new Set([...(data?.filters?.symbols ?? []), ...(symbol !== ALL ? [symbol] : [])])).map((s) => ({ value: s, label: s }))]} />
          <Selector label="Sentiment" size="sm" width={150} value={sentiment} onChange={(v) => setSentiment(v ?? ALL)}
                    options={[{ value: ALL, label: 'Any' }, { value: 'negative', label: 'Negative' }, { value: 'positive', label: 'Positive' }, { value: 'neutral', label: 'Neutral' }]} />
          {symbol !== ALL && <Button label={`Open ${symbol}`} size="sm" variant="secondary" onClick={() => onOpenStock(symbol)} />}
          {filtersOn && <Button label="Clear filters" size="sm" variant="secondary" onClick={() => { setSector(ALL); setSymbol(ALL); setSentiment(ALL) }} />}
        </div>
      </Panel>

      {!data ? <Skeleton height={320} /> : data.items.length === 0 && !filtersOn ? (
        <Panel>
          <EmptyGuide icon={Newspaper} title="No headlines yet"
                      text="News is matched to the Nifty 500 and to the stocks on your watchlist and portfolio."
                      steps={['Press Check feeds (Zerodha Pulse, NSE filings, Business Standard) or Full fetch (also Upstox and GDELT).',
                              'While Trade OS is open, the feeds are checked every 15 minutes from 09:15 to 15:30 IST on weekdays.',
                              <>From a terminal: <code>tradeos news --fetch</code>, or <code>tradeos news-watch</code> during market hours.</>]} />
        </Panel>
      ) : (
        <>
          <StatGrid>
            <Stat label="Headlines" value={String(data.total ?? data.items.length)} sub={`${data.stocks.length} stocks`} />
            <Stat label="Positive" value={String(pos)} tone="ok" />
            <Stat label="Negative" value={String(neg)} tone="bad"
                  tip="Negative headlines on watchlist and portfolio stocks also go to the Inbox, as do days with far more headlines than usual." />
            <Stat label="Sectors in the news" value={String(data.filters?.sectors.length ?? 0)} />
          </StatGrid>
          <div className="grid gap-4 xl:grid-cols-3">
            <div className="xl:col-span-2">
              <Panel title="Latest headlines" note="Newest first. Times in IST. Sentiment comes from a finance word list (or FinBERT if you switch it on).">
                <NewsList news={data} onOpenStock={onOpenStock} max={300} />
              </Panel>
            </div>
            <div className="space-y-4">
              <Panel title="By stock" note="Click a stock to see only its news" bodyClassName="p-2">
                {data.stocks.length ? <Table data={data.stocks.map((s) => ({ ...s, id: s.symbol }))} columns={stockCols} idKey="id" density="compact" verticalAlign="middle" />
                  : <p className="p-2 text-sm is-muted">No stocks match these filters.</p>}
              </Panel>
              {data.sectors.length > 0 && (
                <Panel title={<>Sector mood <InfoTip text="Average headline sentiment per sector over the period, across every matched stock: -1 all negative, +1 all positive." /></>}>
                  <ul className="news-list text-sm">
                    {data.sectors.map((s) => (
                      <li key={s.sector}>
                        <button type="button" className="link-sym" onClick={() => setSector(s.sector)}>{s.sector}</button>
                        <span className={`measured ${signClass(s.avg_sentiment)}`}>{s.avg_sentiment >= 0 ? '+' : ''}{s.avg_sentiment.toFixed(2)}</span>
                        <span className="is-muted text-xs">{s.headlines} {s.headlines === 1 ? 'headline' : 'headlines'}, {s.stocks} {s.stocks === 1 ? 'stock' : 'stocks'}</span>
                      </li>
                    ))}
                  </ul>
                </Panel>
              )}
            </div>
          </div>
        </>
      )}
    </div>
  )
}
