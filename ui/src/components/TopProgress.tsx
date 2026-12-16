import { useEffect, useState } from 'react'
import { onNetwork } from '../net'

/** A thin line under the top bar while anything is loading. Waits 250 ms so quick requests don't flash it. */
export function TopProgress() {
  const [busy, setBusy] = useState(false)
  useEffect(() => {
    let timer: number | undefined
    const off = onNetwork((n) => {
      window.clearTimeout(timer)
      if (n > 0) timer = window.setTimeout(() => setBusy(true), 250)
      else setBusy(false)
    })
    return () => { off(); window.clearTimeout(timer) }
  }, [])
  return (
    <div className={`top-progress ${busy ? 'is-active' : ''}`} role="progressbar" aria-hidden={!busy} aria-label="Loading">
      <span />
    </div>
  )
}
