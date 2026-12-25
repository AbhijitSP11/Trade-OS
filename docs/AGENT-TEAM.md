# Trade OS agent team

Eighteen Claude Code subagents in `.claude/agents/`. One lead (orchestrator) hands work to seventeen
specialists, grouped by stage: decide, plan, build, verify, ship, learn. Each has only the tools it
needs and a model sized to the job. Guardrails (a hook and CI) back up the rules the agents follow.

## Start it

```powershell
claude --agent orchestrator          # the whole session runs as the lead
```

Then say what you want: "what should we improve next?", "add a dividend-yield filter to the
screener", "the Radar tab is blank". Inside a normal session you can also call one agent
directly ("use the quant-validator on the last backtest") or type `@` and pick it. `/agents` lists them.

## The team

| Stage | Agent | Job | Writes code? | Model |
|---|---|---|---|---|
| Lead | orchestrator | Splits the task, briefs specialists, enforces gates, reports | no | opus |
| Decide | product-manager | Uses the app like a trader, ranks what to build next in docs/backlog.md | backlog only | opus |
| Plan | feature-planner | Turns one item into a step plan in docs/plans/ | plan only | opus |
| Plan | researcher | Web, docs and wide code search; cited brief | no | sonnet |
| Build | coder | One plan step: Python engine, CLI, API, tests | yes | sonnet |
| Build | designer | Dashboard UI/UX in ui/ (Astryx, tokens, light/dark, 390-1440px) | yes | sonnet |
| Build | performance-engineer | Measured speed-ups (profile, change, same results) | yes | sonnet |
| Build | platform-engineer | CI, hooks, Windows install, schedules, logging | yes | sonnet |
| Fix | debugger | Reproduce, root cause, minimal fix, regression test | yes | opus |
| Verify | qa-tester | Missing tests, edge cases, API contracts, Playwright UI smoke | tests | sonnet |
| Verify | reviewer | Independent review of the diff | no | opus |
| Verify | quant-validator | Data quality and backtest bias: look-ahead, holdout, survivorship, costs, stats | no | opus |
| Verify | security-auditor | Secrets, private holdings, API exposure, dependency CVEs, paper-only | no | opus |
| Ship | docs-writer | README, ARCHITECTURE status, CHANGELOG, in-app help | docs | sonnet |
| Ship | deployer | Pre-flight, commit, push, PR, CI result, Windows run steps | git only | sonnet |
| Learn | retro | Proposes small fixes to the team after a task (owner approves) | proposals only | sonnet |
| Learn | agent-critic | Reviews the agents' prompts and way of working; returns exact rewrites | no (read-only) | opus |
| Any | token-saver | Runs commands, returns exact short digests | no | haiku |

Models: judgement-heavy roles where a miss is expensive (deciding, planning, reviewing, validating
numbers, security, debugging) get Opus; well-briefed execution gets Sonnet; filtering output gets
Haiku. Change any `model:` line to `inherit` to use whatever your session runs on.

### Why these roles (beyond the first nine)

- **product-manager**: someone has to decide what to improve, from evidence, before anyone plans.
  Separating "what and why" from "how" (feature-planner) is the common split in 2026 agent teams.
- **qa-tester**: production playbooks treat "tests + a real browser check, with pasted evidence" as
  the gate; a writer agent shouldn't be the only one testing its own work.
- **quant-validator**: for a trading tool, a biased backtest or a bad price bar is the most
  expensive bug, and it doesn't crash. This role is specific to Trade OS.
- **security-auditor**: the repo is public and the app holds API keys and the owner's holdings.
- **platform-engineer**: hooks and CI turn rules into checks that run every time, instead of hoping
  each agent remembers them. Also owns logging, so silent failures in daily jobs become visible.
- **performance-engineer**: screening 500 stocks over years of bars gets slow; speed-ups must be
  measured and must not change results.
- **docs-writer**: the owner operates the app; docs that drift from the code cost him the most.
- **retro**: the team improves itself, but only through small proposals a human approves.
- **agent-critic**: retro looks back at one task; agent-critic reviews the agents themselves, before or
  after they run, and also works on one-off briefs. It can't edit files, so the owner decides.

## Handoff flow

```
                               you
                                │
                         ┌──────▼──────┐
                         │ orchestrator │◄──────────── token-saver (digests for anyone)
                         └──────┬──────┘
         "what next?"           │ feature                 bug              slow / infra
   ┌─────────────────┐   ┌──────▼─────────┐        ┌──────────┐   ┌──────────────────────┐
   │ product-manager │──►│ feature-planner │        │ debugger │   │ performance-engineer │
   └─────────────────┘   └──────┬─────────┘        └────┬─────┘   │ platform-engineer    │
        researcher ◄── questions │ plan steps            │         └──────────┬───────────┘
                         ┌──────▼─────┐ ┌──────────┐     │                    │
                         │   coder    │ │ designer │     │                    │
                         └──────┬─────┘ └────┬─────┘     │                    │
                                └─────┬──────┘◄──────────┘◄───────────────────┘
                               ┌──────▼─────┐
                               │ qa-tester  │
                               └──────┬─────┘
             ┌────────────────────────┼─────────────────────────┐
       ┌─────▼────┐        ┌──────────▼──────┐         ┌─────────▼────────┐
       │ reviewer │        │ quant-validator │         │ security-auditor │   findings go back to
       └─────┬────┘        │ (numbers only)  │         └─────────┬────────┘   the builder, max 2 rounds
             └─────────────┴────────┬────────┴───────────────────┘
                             ┌──────▼──────┐
                             │ docs-writer │
                             └──────┬──────┘
                             ┌──────▼──────┐
                             │  deployer   │──► PR + CI result + Windows steps ──► you
                             └──────┬──────┘
                             ┌──────▼──────┐
                             │    retro    │──► proposals for CLAUDE.md / agents / hooks
                             └─────────────┘
```

Every delegation is a self-contained brief (GOAL, CONTEXT, DO/DON'T, DONE WHEN, RETURN), because a
subagent starts with none of the conversation. Every agent answers with the same five-line Handoff
block (STATUS, CHANGED, EVIDENCE, OPEN, NEXT), defined in CLAUDE.md, so the orchestrator checks
results without reading transcripts. Quality gates before deployer: tests pass, reviewer pass,
quant-validator pass when numbers changed, no security FAIL, docs updated.

## Guardrails that run without anyone remembering them

- **`agent-kit/hooks/guard.py`** (PreToolUse hook in `.claude/settings.json`, Bash and PowerShell):
  blocks pushes to main, force-pushes, `git add --force`, and commits that stage `.env`, keys, or
  any path in `.claude/private-paths.txt` (here: `data/`, holdings and xlsx files, local configs),
  or lines that look like API keys. Tests: tests/test_guard.py.
- **`.claude/settings.json`** also denies reading `.env`, so keys never enter a prompt.
- **`.github/workflows/ci.yml`**: on every PR, tests on Linux and Windows (Python 3.12) and the UI
  build. Uses synthetic data only; no secrets.

## Saving tokens without losing quality

- **Subagents keep noise out of the lead's context.** Searches, logs and file dumps stay in the
  specialist; the lead sees a summary and the Handoff block.
- **`agent-kit/tools/ctx.py`** runs any command and prints a digest: exit code, every error/failure/warning
  line with context, the first and last lines, repeated lines folded. The full output is saved to a
  log in your temp folder and the digest prints its path, so nothing is lost. A passing run of the
  full suite comes back as two lines; a failing one shows only the failures and their tracebacks.

  ```powershell
  python agent-kit/tools/ctx.py -- python -m pytest -q
  python agent-kit/tools/ctx.py --keep "FAILED|ERROR" -- python -m pytest -q -x
  python agent-kit/tools/ctx.py --shell "git log --oneline -n 200"
  python agent-kit/tools/ctx.py --file reports\latest\summary.md
  ```
- **token-saver on Haiku** reads big outputs and quotes errors, paths and numbers exactly.
- **Files instead of re-explaining:** CLAUDE.md, docs/backlog.md, docs/plans/ and docs/retro/ carry
  context between agents and sessions.
- **Small waves, no polling:** the lead runs 2-4 agents at a time and never pulls a transcript back.
- **Verifiers are read-only and run in parallel**, so review, quant and security checks cost one
  wave, not three.

## Use it in your other projects

`agent-kit/` is a project-agnostic copy of the team (domain-validator in place of quant-validator,
no Trade OS rules). Install it once and every project on the PC gets it:

```powershell
.\agent-kit\install.ps1                      # agents to ~/.claude/agents, hook + tools to ~/.claude/agent-kit
.\agent-kit\install.ps1 --skip-user --project D:\GymOS   # add a Project profile stub to a project
```

Each project then fills in a **Project profile** in its CLAUDE.md (stack, commands, deploy, private
data, correctness checks, UI rules) and lists private paths in `.claude/private-paths.txt`. Details
and per-project starting points: agent-kit/README.md and agent-kit/PROJECTS.md. Trade OS keeps its
own tailored copies in `.claude/agents/`, which win over the shared ones inside this repo.

## Sources (read 2026-12-21)

- Claude Code docs, [Subagents](https://code.claude.com/docs/en/sub-agents): frontmatter (`tools`,
  `model`, `effort`, `color`), `Agent(type, ...)` allowlist for `--agent`, nesting depth, short
  descriptions, minimal tools, route simple work to Haiku.
- Claude Code docs, [Hooks](https://code.claude.com/docs/en/hooks): PreToolUse, exit code 2 blocks,
  exec form with `args`, `Bash|PowerShell` matcher for Windows.
- Anthropic, [How and when to use subagents](https://claude.com/blog/subagents-in-claude-code):
  delegate research, independent and review work; keep sequential same-file work together.
- Anthropic, [Eight trends defining how software gets built in 2026](https://claude.com/blog/eight-trends-defining-how-software-gets-built-in-2026):
  engineers coordinate agents; full delegation is still rare, so supervision and AI-automated review
  scale oversight; security from the start.
- Martin Fowler, [The Orchestrator's Tax](https://martinfowler.com/articles/orchestrator-tax.html):
  subagents protect the lead's context; split by shared knowledge; 2-4 agents per wave; no
  transcript polling; humans pick which lessons become rules (basis for retro).
- Thoughtworks Technology Radar, [Team of coding agents](https://www.thoughtworks.com/en-gb/radar/techniques/team-of-coding-agents):
  orchestrator plus role agents (architect, implementers, tester, reviewers); small teams, not swarms.
- [Building production-grade full-stack products with AI coding agents](https://dev.to/truongpx396/building-production-grade-fullstack-products-with-ai-coding-agents-a-practical-playbook-2idd):
  build the harness first, writer + fresh-context reviewer, evidence or it isn't done, hooks that
  block destructive commands and secrets, restart after ~3 failed fixes.
- The New Stack, [Building token-efficient agents](https://thenewstack.io/building-token-efficient-agents/):
  route by model size, context budgets, share retrieved context once, structured outputs.
