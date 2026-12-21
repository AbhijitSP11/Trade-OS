# Trade OS: rules for every Claude session and agent

Personal research, backtesting and paper-trading system for NSE stocks: Python engine in
`src/tradeos` (CLI `tradeos`), FastAPI, React dashboard in `ui/`. Architecture: docs/ARCHITECTURE.md.
Agent team and handoff flow: docs/AGENT-TEAM.md (agents live in .claude/agents/).

## Hard rules
- **Paper trading only.** No code path may place a real order or call a broker's order API.
- **This repo is public. Never commit private data:** nothing under `data/`, no holdings files
  (Groww statements, *.xlsx, holdings_*.csv), no `.env`, no API keys or tokens, no
  `config/settings.toml` / `config/rules.toml`. Tests use `tradeos.synthetic` data only.
  New files under `src/tradeos/data/` must pass `git check-ignore -v <file>` (prints nothing).
- Backtests respect the held-back period (`research.holdout_start`); signals use data up to the
  signal day and fill at the next open. Claude's signals stay in the journal, never in the rule score.
- `ui/dist` is committed: after any change in `ui/src`, run `cd ui && npm run build` and commit it.
  UI rules: ui/AGENTS.md (Astryx), tokens in ui/src/styles/tokens.css.
- The owner runs it on Windows (PowerShell): give run steps that work there; open files with
  `encoding="utf-8"`.
- Work on a feature branch, never push to main; merging needs the owner's explicit OK.
  `agent-kit/hooks/guard.py` enforces this and blocks private files or keys at commit time.
- Quality gates before a PR: tests pass (CI runs them on Linux and Windows), reviewer pass,
  quant-validator pass when numbers change, no security-auditor FAIL, docs updated.

## Commands
- Tests: `python -m pytest -q` (one file: `python -m pytest -q tests/test_x.py`)
- UI build: `cd ui && npm run build` · Dev app: `tradeos dev` · Served app: `tradeos serve`
- Short output for agents: `python agent-kit/tools/ctx.py -- <command>` (keeps errors/head/tail, saves full log)

## Handoff block (every agent ends its reply with this)
```
STATUS: done | blocked | needs-review
CHANGED: <files, or "none">
EVIDENCE: <command -> result, e.g. "pytest -q -> 412 passed">
OPEN: <questions or risks, or "none">
NEXT: <suggested next agent and why, or "none">
```
