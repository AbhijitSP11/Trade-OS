<!-- Paste this into the project's CLAUDE.md (create it at the repo root if missing) and fill it in.
     The agent team reads it before working. Delete lines that don't apply. -->

## Project profile
- **What:** <one line: what the product does and for whom>
- **Users:** <who uses it, their language, phone or desktop>
- **Stack:** <e.g. Next.js + Supabase / FastAPI + React / Flutter / no code (docs only)>
- **Repo is:** <public | private>

### Commands (run from the repo root, must work in PowerShell)
- Install: `<npm ci | pip install -e ".[dev]">`
- Run locally: `<npm run dev>`
- Test: `<npm test | python -m pytest -q>`
- Lint / type-check: `<npm run lint && npx tsc --noEmit>`
- Build: `<npm run build>`

### Deploy
- Where: <none (PR only) | Vercel preview + production | VPS | Play Store>
- How: <command or "merge to main deploys">
- Needs the owner's OK every time: merge to main, production deploy, migrations on real data,
  anything that emails, messages or charges real people.

### Private data (never commit; also list path regexes in .claude/private-paths.txt)
- <e.g. customer exports, client PAN/GST files, guest lists with phone numbers, .env, service keys>

### Correctness checks (the domain-validator checks these on every relevant change)
- <e.g. money in paise as integers; GST 5%/18% on the right items; IST display; order states
  NEW -> PREPARING -> SERVED -> PAID only>

### UI rules
- <design system / component library, tokens file, light+dark?, languages>

### Agent notes
- Agents that don't apply here: <e.g. designer, performance-engineer for a docs-only project>
- Short output for commands: `python "$HOME/.claude/agent-kit/ctx.py" -- <command>`
