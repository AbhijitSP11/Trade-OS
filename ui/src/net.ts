// Counts API requests in flight so the top progress line can show that something is loading.
// Every fetch to /api goes through here (installed once in main.tsx).
type Listener = (busy: number) => void
let inFlight = 0
const listeners = new Set<Listener>()
const emit = () => listeners.forEach((l) => l(inFlight))

export function onNetwork(l: Listener): () => void {
  listeners.add(l)
  l(inFlight)
  return () => { listeners.delete(l) }
}

export function installNetworkTracking(): void {
  const original = window.fetch.bind(window)
  window.fetch = async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = typeof input === 'string' ? input : input instanceof URL ? input.href : input.url
    const tracked = url.includes('/api/')
    if (tracked) { inFlight += 1; emit() }
    try {
      return await original(input, init)
    } finally {
      if (tracked) { inFlight -= 1; emit() }
    }
  }
}
