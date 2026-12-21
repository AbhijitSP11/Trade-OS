# Trade OS agent team

Nine Claude Code subagents in `.claude/agents/`. One lead (orchestrator) hands work to eight
specialists, each with only the tools it needs and a model sized to the job.

## Start it

```powershell
claude --agent orchestrator          # the whole session runs as the lead
```

Then describe the task in plain words ("add a dividend-yield filter to the screener"). Inside a
normal session you can also call one agent directly: "use the debugger on the failing
test_screener test", or type `@` and pick it. `/agents` lists them.

## The team

| Agent | Job | Tools | Model |
|---|---|---|---|
| orchestrator | Splits the task, briefs specialists, checks handoffs, reports | Agent (team only), Read, Grep, Glob, TodoWrite | opus |
| feature-planner | Turns an idea into a step plan in docs/plans/ | Read, Grep, Glob, Write | opus |
| researcher | Web, docs and wide code search; cited brief | Read, Grep, Glob, WebSearch, WebFetch | sonnet |
| coder | Implements one plan step + tests (Python, CLI, API) | Read, Edit, Write, Grep, Glob, Bash | sonnet |
| designer | Dashboard UI/UX in ui/ (Astryx, tokens, light/dark, 390-1440px) | + WebFetch | sonnet |
| debugger | Reproduce, root cause, minimal fix, regression test | Read, Edit, Write, Grep, Glob, Bash | opus |
| reviewer | Independent read-only review: leaks, look-ahead, tests | Read, Grep, Glob, Bash | opus |
| deployer | Pre-flight checks, commit, push, PR, Windows run steps | Read, Grep, Glob, Bash | sonnet |
| token-saver | Runs commands / reads big output, returns exact digest | Bash, Read, Grep, Glob | haiku |

Why these models: judgement-heavy roles where a mistake is expensive (planning, review, debugging,
orchestration) get Opus; well-briefed execution gets Sonnet; filtering output gets Haiku, the
cheapest. Change any `model:` line to `inherit` to use whatever the session runs on.

## Handoff flow

```
            you
             │ task
             ▼
       ┌─────────────┐   question only    ┌────────────┐
       │ orchestrator │──────────────────►│ researcher │
       └─────┬───────┘                    └────────────┘
   new feature│        bug │
             ▼            ▼
   ┌────────────────┐  ┌──────────┐
   │ feature-planner│  │ debugger │──┐
   └───────┬────────┘  └──────────┘  │
           │ plan steps (parallel when independent, 2-4 at a time)
           ▼                          │
   ┌───────┐  ┌──────────┐            │
   │ coder │  │ designer │            │
   └───┬───┘  └────┬─────┘            │
       └─────┬─────┘◄─────────────────┘
             ▼
       ┌──────────┐  changes needed (max 2 rounds) → back to coder/designer
       │ reviewer │
       └────┬─────┘
            │ pass
            ▼
       ┌──────────┐
       │ deployer │──► PR + Windows run steps ──► orchestrator ──► you
       └──────────┘

  token-saver: any agent's command output passes through it (or scripts/ctx.py) when it is long.
```

Every delegation is a self-contained brief (GOAL, CONTEXT, DO/DON'T, DONE WHEN, RETURN), because a
subagent starts with none of the conversation. Every agent answers with the same five-line
Handoff block (STATUS, CHANGED, EVIDENCE, OPEN, NEXT), defined in CLAUDE.md, so the orchestrator
can check results without reading transcripts.

## Saving tokens without losing quality

- **Subagents keep noise out of the lead's context.** Searches, logs and file dumps stay in the
  specialist; the lead sees a summary and the Handoff block.
- **`scripts/ctx.py`** runs any command and prints a digest: exit code, every error/failure/warning
  line with context, the first and last lines, repeated lines folded. The full output is saved to a
  log in your temp folder and the digest prints its path, so nothing is lost. A passing run of the full
  suite (289 tests) comes back as two lines; a failing one shows only the failures and their tracebacks.

  ```powershell
  python scripts/ctx.py -- python -m pytest -q
  python scripts/ctx.py --keep "FAILED|ERROR" -- python -m pytest -q -x
  python scripts/ctx.py --shell "git log --oneline -n 200"
  python scripts/ctx.py --file reports\latest\summary.md
  ```
- **token-saver on Haiku** reads big outputs and quotes errors, paths and numbers exactly.
- **Plans on disk** (docs/plans/) and the shared CLAUDE.md mean agents read a file instead of the
  lead re-explaining the project in every brief.
- **Small waves, no polling:** the lead runs 2-4 agents at a time and never pulls a full transcript
  back to check on one.

## Use it in another repo

Copy `.claude/agents/` and `scripts/ctx.py`, then edit the Trade OS specifics: the hard rules in
CLAUDE.md (paper-only, private data, `ui/dist`), the test and build commands, and designer's UI rules.
For all your projects at once, put the agents in `~/.claude/agents/` instead (personal scope);
a project's own `.claude/agents/` wins when names clash.

## Sources (read 2026-12-21)

- Claude Code docs, [Subagents](https://code.claude.com/docs/en/sub-agents): frontmatter fields
  (`tools`, `model`, `effort`, `color`), `Agent(type, ...)` allowlist for an agent run with
  `--agent`, nesting depth, keep descriptions short, restrict tools, route simple work to Haiku.
- Anthropic, [How and when to use subagents in Claude Code](https://claude.com/blog/subagents-in-claude-code):
  delegate research-heavy, independent or review work; keep sequential, same-file work in one agent.
- Martin Fowler, [The Orchestrator's Tax](https://martinfowler.com/articles/orchestrator-tax.html):
  subagents protect the orchestrator's context; split by shared knowledge; 2-4 agents per wave;
  don't poll transcripts; pass skills explicitly.
- The New Stack, [Building token-efficient agents](https://thenewstack.io/building-token-efficient-agents/):
  route by model size, set context budgets, share retrieved context once, structured outputs.
