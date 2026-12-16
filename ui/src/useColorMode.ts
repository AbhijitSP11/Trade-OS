import { useCallback, useEffect, useState } from 'react'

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
  const toggle = useCallback(() => setMode((m) => (m === 'dark' ? 'light' : 'dark')), [])
  return { mode, toggle }
}
