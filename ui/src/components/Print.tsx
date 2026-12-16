/**
 * Designed PDF reports. Trade OS prints through the browser (Save as PDF), so a report is the screen itself with a
 * print stylesheet (styles/system.css, @media print): light colours whatever the theme, a cover block, page numbers
 * and a disclaimer in the page margins, and no buttons or navigation.
 *
 *   <PrintButton file="SYN014 stock report" />   puts the button in a page header; the file name becomes the PDF name
 *   <PrintCover kind="Stock report" title=... facts=[...] />   the block that opens page one (hidden on screen)
 */
import type { ReactNode } from 'react'
import { FileDown } from 'lucide-react'
import { fmtDate } from '../format'

const stamp = () => {
  const d = new Date()
  return `${fmtDate(d.toISOString().slice(0, 10))}, ${d.toLocaleTimeString('en-IN', { hour: '2-digit', minute: '2-digit' })}`
}

/**
 * Opens the browser's print dialog; choose "Save as PDF". The document title becomes the suggested file name.
 * First the page is laid out at A4 width in the light theme (html.print-prep) and charts get a moment to redraw at
 * that width, because charts size themselves from the screen and would otherwise be cut off on paper.
 */
export function printReport(file: string) {
  const html = document.documentElement
  const before = document.title
  document.title = `Trade OS - ${file} - ${new Date().toISOString().slice(0, 10)}`
  html.classList.add('print-prep')
  window.dispatchEvent(new Event('beforeprint'))
  window.dispatchEvent(new Event('resize'))
  const restore = () => {
    document.title = before
    html.classList.remove('print-prep')
    window.removeEventListener('afterprint', restore)
    window.dispatchEvent(new Event('resize'))
  }
  window.addEventListener('afterprint', restore)
  window.setTimeout(() => window.print(), 700)
}

export function PrintButton({ file, label = 'Download PDF' }: { file: string; label?: string }) {
  return (
    <button type="button" className="pdf-btn no-print" onClick={() => printReport(file)} title="Opens the print dialog: choose Save as PDF">
      <FileDown aria-hidden />{label}
    </button>
  )
}

export function PrintCover({ kind, title, subtitle, facts = [], note }: {
  kind: string
  title: ReactNode
  subtitle?: ReactNode
  facts?: [string, ReactNode][]
  note?: ReactNode
}) {
  return (
    <section className="print-only print-cover" aria-hidden>
      <div className="print-brand">
        <span className="print-mark">T</span>
        <span><b>Trade OS</b> · Swing research desk</span>
        <span className="print-kind">{kind}</span>
      </div>
      <h1 className="print-title">{title}</h1>
      {subtitle && <p className="print-subtitle">{subtitle}</p>}
      {facts.length > 0 && (
        <dl className="print-facts">
          {facts.map(([k, v]) => <div key={k}><dt>{k}</dt><dd>{v}</dd></div>)}
          <div><dt>Prepared</dt><dd>{stamp()}</dd></div>
        </dl>
      )}
      {note && <p className="print-note">{note}</p>}
    </section>
  )
}
