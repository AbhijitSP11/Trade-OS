# Handoff block

Every agent in the team ends its reply with these five lines, so the orchestrator can check work
without reading transcripts:

```
STATUS: done | blocked | needs-review
CHANGED: <files, or "none">
EVIDENCE: <command -> result, e.g. "pytest -q -> 120 passed", "npm run build -> ok">
OPEN: <questions or risks, or "none">
NEXT: <suggested next agent and why, or "none">
```
