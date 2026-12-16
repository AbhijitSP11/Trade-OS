import { useCallback, useEffect, useRef, useState } from 'react'
import { flushSync } from 'react-dom'

export type ColorMode = 'light' | 'dark'
const KEY = 'tradeos-theme'

function initial(): ColorMode {
  const saved = localStorage.getItem(KEY)
  if (saved === 'light' || saved === 'dark') return saved
  return window.matchMedia?.('(prefers-color-scheme: light)').matches ? 'light' : 'dark'
}

/** Light or dark, remembered in this browser; first visit follows the system setting. */
export function useColorMode() {
  const [mode, setMode] = useState<ColorMode>(initial)
  useEffect(() => {
    document.documentElement.dataset.theme = mode
    localStorage.setItem(KEY, mode)
  }, [mode])
  // PDF reports always print light, whatever the screen theme; the screen theme comes back after printing.
  const before = useRef<ColorMode | null>(null)
  const current = useRef(mode)
  useEffect(() => { current.current = mode }, [mode])
  useEffect(() => {
    const onBefore = () => {
      if (current.current === 'light') return
      before.current = current.current
      document.documentElement.dataset.theme = 'light'
      flushSync(() => setMode('light'))
    }
    const onAfter = () => { if (before.current) { const m = before.current; before.current = null; setMode(m) } }
    // printReport fires beforeprint itself ahead of the dialog; the browser fires it again, which is then a no-op.
    window.addEventListener('beforeprint', onBefore)
    window.addEventListener('afterprint', onAfter)
    return () => { window.removeEventListener('beforeprint', onBefore); window.removeEventListener('afterprint', onAfter) }
  }, [])
  const toggle = useCallback(() => setMode((m) => (m === 'dark' ? 'light' : 'dark')), [])
  return { mode, toggle }
}
