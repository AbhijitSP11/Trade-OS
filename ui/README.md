# Trade OS dashboard

React + Vite + Tailwind + Recharts. Reads the local API from `tradeos serve`.

- Use it: `tradeos serve`, then open http://127.0.0.1:8000. The built files in `dist/` are committed,
  so Node is not needed just to use the dashboard.
- Develop it: run `tradeos serve` in one terminal, `npm install && npm run dev` here in another, and open
  http://localhost:5173 (API calls are proxied to port 8000). Run `npm run build` before committing.

Design tokens live in `src/index.css` under `@theme`.
