import { useCallback, useEffect, useState } from 'react'

// Tab and selected report live in the URL so a view can be bookmarked or reloaded.
export function useUrlState(key: string, fallback: string): [string, (v: string) => void] {
  const read = () => new URLSearchParams(window.location.search).get(key) ?? fallback
  const [value, setValue] = useState(read)
  useEffect(() => {
    const onPop = () => setValue(read())
    window.addEventListener('popstate', onPop)
    return () => window.removeEventListener('popstate', onPop)
  })
  const set = useCallback((v: string) => {
    const params = new URLSearchParams(window.location.search)
    params.set(key, v)
    window.history.pushState(null, '', `?${params.toString()}`)
    setValue(v)
  }, [key])
  return [value, set]
}
