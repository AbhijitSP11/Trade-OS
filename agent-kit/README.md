# Agent kit: one Claude Code team for every project

A project-agnostic copy of the Trade OS agent team: 18 subagents, a guard hook, and a tool that
shrinks command output. Install it once and every project on the PC gets the team. Each project
then adds a short **Project profile** to its CLAUDE.md so the agents know its stack, commands,
private data and business rules.

## Install (Windows, PowerShell)

```powershell
cd D:\Trade                      # wherever this repo is checked out
git pull
.\agent-kit\install.ps1 --dry-run   # see what will change
.\agent-kit\install.ps1             # install or update (safe to re-run)
```

Then restart Claude Code, open any project, and run `/agents`: the 18 agents are listed under
user agents. Start work with `claude --agent orchestrator`.

What lands where:

| Path | What |
|---|---|
| `~/.claude/agents/*.md` | orchestrator, product-manager, feature-planner, researcher, coder, designer, performance-engineer, platform-engineer, debugger, qa-tester, reviewer, domain-validator, security-auditor, docs-writer, deployer, retro, agent-critic, token-saver |
| `~/.claude/agent-kit/ctx.py` | command output digests: `python "$HOME/.claude/agent-kit/ctx.py" -- npm test` |
| `~/.claude/agent-kit/guard.py` | hook: blocks pushes to main/master/production/release, force-pushes, `git add --force`, and commits of `.env`, keys, credentials or any path in the project's `.claude/private-paths.txt` |
| `~/.claude/settings.json` | one PreToolUse hook entry added; your other settings are kept |
| `~/.claude/agent-kit/*.md` | HANDOFF.md, PROJECT-TEMPLATE.md, PROJECTS.md |

Anything it replaces is backed up to `~/.claude/agent-kit-backup/<time>/` first.
`.\agent-kit\install.ps1 --uninstall` removes exactly what it added. Add `--no-hook` to install the
agents and tools without touching settings.json; re-run without it later to add the hook.

## Set up each project

```powershell
.\agent-kit\install.ps1 --skip-user --project D:\GymOS --project D:\CafeOrderOS
```

That adds a Project profile template to each project's CLAUDE.md and a `.claude/private-paths.txt`.
Fill them in (or ask the orchestrator to draft them). PROJECTS.md has starting points for each of
your projects.

A project can still have its own `.claude/agents/`: an agent there with the same name replaces the
shared one in that project. Trade OS does this, with a quant-validator for backtests in place of
the generic domain-validator.

## The team and the flow

See ../docs/AGENT-TEAM.md in the Trade OS repo for the flow diagram, why each role exists, and
sources. In short: orchestrator -> (product-manager) -> feature-planner -> coder/designer ->
qa-tester -> reviewer + domain-validator + security-auditor -> docs-writer -> deployer -> retro,
with debugger for bugs, agent-critic to review the agents themselves, and token-saver for any long output. Every agent ends with the Handoff block.
