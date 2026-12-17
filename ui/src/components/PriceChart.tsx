import { useEffect, useRef } from 'react'
import {
  CandlestickSeries, ColorType, CrosshairMode, HistogramSeries, LineSeries, LineStyle, createChart, createSeriesMarkers,
  type IChartApi, type Time,
} from 'lightweight-charts'

export type Candle = { date: string; open: number | null; high: number | null; low: number | null; close: number | null; volume?: number | null; flagged?: boolean }
export type Level = { price: number; kind: 'entry' | 'stop' | 'target' | 'support' | 'resistance'; title: string }
export type ChartMark = { date: string; text: string; direction: string }
export type ChartOutline = { points: { date: string; price: number }[]; neckline: { date: string; price: number }[]; direction: string }
export type Projection = { date: string; p5: number; p25: number; p50: number; p75: number; p95: number }

/** Resolve a CSS colour (tokens can be var()/color-mix()) to rgb() so the chart library can read it. */
function resolve(el: HTMLElement, value: string): string {
  const probe = document.createElement('span')
  probe.style.color = value
  probe.style.display = 'none'
  el.appendChild(probe)
  const c = getComputedStyle(probe).color
  probe.remove()
  return c
}

function palette(el: HTMLElement) {
  const v = (name: string) => resolve(el, `var(${name})`)
  return {
    bg: v('--color-paper-2'), text: v('--color-muted'), grid: v('--color-rule'), border: v('--color-rule-2'),
    up: v('--color-ok'), down: v('--color-bad'), accent: v('--color-series-1'), ink: v('--color-ink'), amber: v('--color-amber'),
    cool: v('--color-cool'),
  }
}

const withAlpha = (rgb: string, a: number) => rgb.replace(/^rgba?\(([^)]+)\)$/, (_, inner: string) => {
  const parts = inner.split(/[ ,/]+/).filter(Boolean).slice(0, 3)
  return `rgba(${parts.join(', ')}, ${a})`
})

/**
 * Trading-style price chart: candles (or a close line), volume underneath, price scale on the right,
 * crosshair, optional entry/stop/target lines and a projected fan after the last candle.
 */
export function PriceChart({ candles, levels = [], projection, height = 360, style = 'candles', label, marks, outlines }: {
  candles: Candle[]; levels?: Level[]; projection?: Projection[]; height?: number; style?: 'candles' | 'line'; label: string
  marks?: ChartMark[]; outlines?: ChartOutline[]
}) {
  const box = useRef<HTMLDivElement>(null)
  const chartRef = useRef<IChartApi | null>(null)

  useEffect(() => {
    const el = box.current
    if (!el) return
    let chart: IChartApi | null = null
    const draw = () => {
      chart?.remove()
      const c = palette(el)
      chart = createChart(el, {
        height, autoSize: true,
        layout: { background: { type: ColorType.Solid, color: 'transparent' }, textColor: c.text, fontFamily: 'Inter Variable, Inter, system-ui, sans-serif', fontSize: 12,
                  attributionLogo: false },   // credit is in the footer (App.tsx), as the licence allows
        grid: { vertLines: { color: withAlpha(c.grid, 0.6) }, horzLines: { color: withAlpha(c.grid, 0.6) } },
        rightPriceScale: { borderColor: c.border, scaleMargins: { top: 0.08, bottom: 0.24 } },
        timeScale: { borderColor: c.border, rightOffset: 4, barSpacing: 7, fixLeftEdge: true },
        crosshair: { mode: CrosshairMode.Normal, vertLine: { color: c.text, labelBackgroundColor: c.ink }, horzLine: { color: c.text, labelBackgroundColor: c.ink } },
        localization: { priceFormatter: (p: number) => p.toLocaleString('en-IN', { maximumFractionDigits: 2, minimumFractionDigits: 2 }) },
      })
      chartRef.current = chart
      const rows = candles.filter((b) => b.close != null)
      const main = style === 'candles'
        ? chart.addSeries(CandlestickSeries, { upColor: c.up, downColor: c.down, borderUpColor: c.up, borderDownColor: c.down,
                                               wickUpColor: c.up, wickDownColor: c.down, priceLineColor: c.text })
        : chart.addSeries(LineSeries, { color: c.accent, lineWidth: 2, priceLineColor: c.text })
      if (style === 'candles') {
        main.setData(rows.map((b) => ({ time: b.date as Time, open: b.open ?? b.close!, high: b.high ?? b.close!, low: b.low ?? b.close!, close: b.close! })))
      } else {
        main.setData(rows.map((b) => ({ time: b.date as Time, value: b.close! })))
      }
      const flagged = rows.filter((b) => b.flagged)
      const have = new Set(rows.map((b) => b.date))
      const dirColor = (d: string) => (d === 'bullish' ? c.up : d === 'bearish' ? c.down : c.text)
      const allMarks = [
        ...flagged.map((b) => ({ time: b.date as Time, position: 'aboveBar' as const, color: c.amber, shape: 'circle' as const, size: 0.6 })),
        ...(marks ?? []).filter((m) => have.has(m.date)).map((m) => ({
          time: m.date as Time, position: m.direction === 'bearish' ? 'aboveBar' as const : 'belowBar' as const, color: dirColor(m.direction),
          shape: m.direction === 'bullish' ? 'arrowUp' as const : m.direction === 'bearish' ? 'arrowDown' as const : 'square' as const,
          text: m.text, size: 0.8,
        })),
      ].sort((a, b) => String(a.time).localeCompare(String(b.time)))
      if (allMarks.length) createSeriesMarkers(main, allMarks)
      for (const o of outlines ?? []) {
        const pts = o.points.filter((p) => have.has(p.date))
        if (pts.length >= 2) {
          const s = chart.addSeries(LineSeries, { color: withAlpha(dirColor(o.direction), 0.8), lineWidth: 1, lastValueVisible: false,
                                                  priceLineVisible: false, crosshairMarkerVisible: false })
          s.setData(pts.map((p) => ({ time: p.date as Time, value: p.price })))
        }
        const nk = o.neckline.filter((p) => have.has(p.date))
        if (nk.length === 2 && nk[0].date < nk[1].date) {
          const s = chart.addSeries(LineSeries, { color: withAlpha(dirColor(o.direction), 0.9), lineWidth: 1, lineStyle: LineStyle.Dashed,
                                                  lastValueVisible: false, priceLineVisible: false, crosshairMarkerVisible: false })
          s.setData(nk.map((p) => ({ time: p.date as Time, value: p.price })))
        }
      }
      if (rows.some((b) => b.volume != null)) {
        const vol = chart.addSeries(HistogramSeries, { priceScaleId: 'vol', priceFormat: { type: 'volume' }, lastValueVisible: false, priceLineVisible: false })
        chart.priceScale('vol').applyOptions({ scaleMargins: { top: 0.86, bottom: 0 } })
        vol.setData(rows.filter((b) => b.volume != null).map((b) => ({
          time: b.date as Time, value: b.volume!, color: withAlpha((b.close ?? 0) >= (b.open ?? 0) ? c.up : c.down, 0.35),
        })))
      }
      const lineColor = { entry: c.text, stop: c.down, target: c.up, support: withAlpha(c.cool, 0.85), resistance: withAlpha(c.amber, 0.9) }
      const lineStyle = { entry: LineStyle.Dotted, stop: LineStyle.Dashed, target: LineStyle.Dashed, support: LineStyle.Solid, resistance: LineStyle.Solid }
      for (const l of levels) {
        main.createPriceLine({ price: l.price, color: lineColor[l.kind], lineWidth: 1, lineStyle: lineStyle[l.kind],
                               axisLabelVisible: true, title: l.title })
      }
      if (projection?.length && rows.length) {
        const last = rows[rows.length - 1]
        const start = (v: number) => [{ time: last.date as Time, value: v }]
        const band = (key: 'p5' | 'p25' | 'p50' | 'p75' | 'p95', color: string, width: 1 | 2, dash: LineStyle) => {
          const s = chart!.addSeries(LineSeries, { color, lineWidth: width, lineStyle: dash, lastValueVisible: false, priceLineVisible: false,
                                                   crosshairMarkerVisible: key === 'p50' })
          s.setData([...start(last.close!), ...projection.map((p) => ({ time: p.date as Time, value: p[key] }))])
        }
        band('p95', withAlpha(c.accent, 0.45), 1, LineStyle.Dashed)
        band('p75', withAlpha(c.accent, 0.75), 1, LineStyle.Solid)
        band('p50', c.accent, 2, LineStyle.Solid)
        band('p25', withAlpha(c.accent, 0.75), 1, LineStyle.Solid)
        band('p5', withAlpha(c.accent, 0.45), 1, LineStyle.Dashed)
      }
      chart.timeScale().fitContent()
    }
    draw()
    // redraw when the light/dark theme changes
    const mo = new MutationObserver(draw)
    mo.observe(document.documentElement, { attributes: true, attributeFilter: ['data-theme'] })
    return () => { mo.disconnect(); chart?.remove(); chartRef.current = null }
  }, [candles, levels, projection, height, style, marks, outlines])

  return <div ref={box} className="price-chart" style={{ height }} role="img" aria-label={label} />
}
