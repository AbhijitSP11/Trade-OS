import type { ReactNode } from 'react'

export function Panel({ title, note, children, className = '', bodyClassName = 'panel-body' }: {
  title?: ReactNode
  note?: ReactNode
  children: ReactNode
  className?: string
  bodyClassName?: string
}) {
  return (
    <section className={`panel ${className}`}>
      {(title || note) && (
        <header className="panel-head">
          {title && <h2 className="panel-title">{title}</h2>}
          {note && <span className="panel-note">{note}</span>}
        </header>
      )}
      <div className={bodyClassName}>{children}</div>
    </section>
  )
}
