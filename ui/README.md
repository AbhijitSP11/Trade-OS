# Trade OS dashboard

React 19 + Vite. Components come from **Astryx** (`@astryxdesign/core`, Meta's open-source design
system). The look follows **Hallmark**'s *Console* theme (graphite surfaces, Host Grotesk for reading,
Atkinson Hyperlegible Mono for measured figures, amber for your actions, cool blue for readings).
Charts use Recharts styled with the same tokens.

- Use it: `tradeos serve`, then open http://127.0.0.1:8000. Built files in `dist/` are committed, so Node
  is not needed just to use the dashboard.
- Develop it: `tradeos dev` from the repo root starts Vite (hot reload) and an auto-restarting API together;
  open http://localhost:5173. Run `npm run build` before committing so `dist/` stays current.

Where things are:

- `src/styles/tokens.css`: the Console tokens (from Hallmark's scaffold).
- `src/index.css`: cascade layers, the mapping from Astryx tokens to Console tokens, page styles.
  `index.css` must stay the first import in `main.tsx` so its layer order wins.
- `src/pages/`: Results, Run, Data. The tab and selected report live in the URL.
- `AGENTS.md`: Astryx's own guide for coding agents (`npx astryx component <Name>` for props).
