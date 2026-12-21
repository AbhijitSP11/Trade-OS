#!/usr/bin/env python3
"""Claude Code PreToolUse guard (Bash and PowerShell tool calls), shared by every project.

Blocks, with a reason Claude can read:
  - pushes to main/master/production/release and force-pushes (merging needs the owner's OK)
  - `git add -f` / `git add --force` (would bypass .gitignore)
  - commits whose staged files are private (.env, keys, credentials, plus the regexes in the
    repo's .claude/private-paths.txt) or whose added lines look like API keys or tokens

Exit code 2 blocks the call; anything else lets it run. Standard library only, so it runs on
Windows and Linux with whatever `python` is on PATH.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys

# Private in every project. Each project adds its own in .claude/private-paths.txt (one regex per
# line, matched against the repo-relative path; # starts a comment).
BASE_PRIVATE = [
    r"(^|/)\.env$", r"(^|/)\.env\.(?!example$|sample$|template$)[^/]+$",
    r"(^|/)(id_rsa|id_ed25519)[^/]*$", r"\.(pem|p12|pfx|key|keystore|jks)$",
    r"(^|/)(credentials|service[-_]account|secrets?)[^/]*\.(json|ya?ml|toml)$",
]
PROTECTED_BRANCHES = {"main", "master", "production", "prod", "release"}


def private_patterns() -> re.Pattern[str]:
    pats = list(BASE_PRIVATE)
    root = git("rev-parse", "--show-toplevel").strip()
    extra = os.path.join(root, ".claude", "private-paths.txt") if root else ""
    if extra and os.path.isfile(extra):
        with open(extra, encoding="utf-8") as fh:
            for line in fh:
                line = line.split(" #")[0].strip()
                if line and not line.startswith("#"):
                    try:
                        re.compile(line)
                        pats.append(line)
                    except re.error:
                        pass
    return re.compile("|".join(f"(?:{p})" for p in pats), re.IGNORECASE)


SECRET_LINE = re.compile(
    r"(api[_-]?key|access[_-]?token|secret|password|client[_-]?secret|bearer)\s*[\"']?\s*[:=]\s*"
    r"[\"']?[A-Za-z0-9_\-./+=]{20,}",
    re.IGNORECASE,
)
SAFE_SECRET = re.compile(r"(example|placeholder|your[_-]|<|\$\{|os\.environ|getenv|xxxx)", re.IGNORECASE)


def git(*args: str) -> str:
    try:
        return subprocess.run(["git", *args], capture_output=True, text=True, encoding="utf-8",
                              errors="replace", timeout=20).stdout
    except Exception:
        return ""


def check_push(cmd: str) -> str | None:
    for part in re.split(r"&&|\|\||;|\|", cmd):
        tokens = part.split()
        if len(tokens) < 2 or tokens[0] != "git" or "push" not in tokens[1:3]:
            continue
        args = tokens[tokens.index("push") + 1:]
        if any(a in ("-f", "--force") or a.startswith("--force") or a.startswith("+") for a in args) \
                or any(re.search(r":\+|^\+", a) for a in args):
            return "Force-push is blocked. Push a new commit instead, or ask the owner."
        refs = [a for a in args if not a.startswith("-")]
        targets = [r.split(":")[-1] for r in refs[1:]]
        if not targets:  # `git push` or `git push origin`: pushes the current branch
            targets = [git("rev-parse", "--abbrev-ref", "HEAD").strip()]
        if any(t.removeprefix("refs/heads/") in PROTECTED_BRANCHES for t in targets):
            return "Pushing to " + "/".join(sorted(PROTECTED_BRANCHES & set(t.removeprefix("refs/heads/") for t in targets))) + " is blocked. Push the feature branch and open a PR; merging needs the owner's OK."
    return None


def check_add(cmd: str) -> str | None:
    if re.search(r"\bgit\s+add\b[^&|;]*\s(-f|--force)\b", cmd):
        return "`git add --force` is blocked: it bypasses .gitignore, which keeps private files out of git."
    return None


def check_commit(cmd: str) -> str | None:
    if not re.search(r"\bgit\s+commit\b", cmd):
        return None
    if re.search(r"\s(-a|--all)\b|\s-[A-Za-z]*a[A-Za-z]*\b", cmd.split("commit", 1)[1]):
        names = git("diff", "--name-only", "HEAD").splitlines()
    else:
        names = []
    names += git("diff", "--cached", "--name-only").splitlines()
    private = private_patterns()
    bad = sorted({n for n in names if private.search(n.strip())})
    if bad:
        return ("Commit blocked: private files are staged: " + ", ".join(bad[:10]) +
                ". Unstage them (git restore --staged <file>); add them to .gitignore.")
    diff = git("diff", "--cached", "-U0")
    for line in diff.splitlines():
        if line.startswith("+") and not line.startswith("+++") and SECRET_LINE.search(line) \
                and not SAFE_SECRET.search(line):
            return ("Commit blocked: a staged line looks like an API key or token: " + line[:120] +
                    ". Move it to .env and read it from the environment.")
    return None


def main() -> int:
    try:
        event = json.load(sys.stdin)
    except Exception:
        return 0
    cmd = str((event.get("tool_input") or {}).get("command") or "")
    if not cmd:
        return 0
    for check in (check_push, check_add, check_commit):
        reason = check(cmd)
        if reason:
            print(reason, file=sys.stderr)
            return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
