#!/usr/bin/env python3
"""Run a command and print a short digest of its output, so an AI agent reads fewer tokens.

Nothing is lost: the full output is saved to a log file outside the repo, and the digest names it.
The digest keeps the exit code, every line that looks like an error, failure or warning (with a few
lines around it), the first and last lines, and folds repeated lines and blank runs.

Usage (works the same in bash and PowerShell):
    python agent-kit/tools/ctx.py -- pytest -q
    python agent-kit/tools/ctx.py --keep 'FAILED|ERROR' -- pytest -q -x
    python agent-kit/tools/ctx.py --shell "git log --oneline | head -50"
    python agent-kit/tools/ctx.py --file path/to/big.log          # digest a file instead of a command

Standard library only.
"""
from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
import tempfile
import time

ANSI = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]|\r")
SIGNAL = re.compile(
    r"(error|exception|traceback|failed|failure|fail\b|assert|panic|fatal|warning|warn\b|"
    r"not found|cannot|can't|denied|refused|timeout|timed out|\bE\s{2,}|^E\s|^>\s)",
    re.IGNORECASE,
)
# Progress noise that carries no information once the run is over.
NOISE = re.compile(r"^\s*(\.+|[.sxFE]+\s*\[\s*\d+%\]|\d+%\s*\|.*\||(downloading|collecting)\b.*)$", re.I)


def clean(text: str) -> list[str]:
    return [ANSI.sub("", ln).rstrip() for ln in text.splitlines()]


def fold_repeats(lines: list[str]) -> list[str]:
    """Collapse runs of identical lines into one line with a count."""
    out: list[str] = []
    i = 0
    while i < len(lines):
        j = i
        while j + 1 < len(lines) and lines[j + 1] == lines[i]:
            j += 1
        run = j - i + 1
        if lines[i] == "":
            out.append("")
        else:
            out.append(lines[i] if run == 1 else f"{lines[i]}  [x{run}]")
        i = j + 1
    return out


def digest(lines: list[str], head: int, tail: int, context: int, max_lines: int,
           keep: re.Pattern[str] | None) -> list[str]:
    lines = fold_repeats([ln for ln in lines if not NOISE.match(ln)])
    n = len(lines)
    if n <= max_lines:
        return lines
    wanted: set[int] = set(range(min(head, n))) | set(range(max(0, n - tail), n))
    for i, ln in enumerate(lines):
        if SIGNAL.search(ln) or (keep and keep.search(ln)):
            wanted.update(range(max(0, i - context), min(n, i + context + 1)))
    kept = sorted(wanted)
    if len(kept) > max_lines:
        # Too many signal lines: keep the head, the tail, and the earliest signal lines (first errors
        # usually cause the rest).
        edge = set(range(min(head, n))) | set(range(max(0, n - tail), n))
        middle = [i for i in kept if i not in edge][: max(0, max_lines - len(edge))]
        kept = sorted(edge | set(middle))
    out: list[str] = []
    prev = -1
    for i in kept:
        if i != prev + 1:
            out.append(f"... [{i - prev - 1} lines omitted]")
        out.append(lines[i])
        prev = i
    if prev != n - 1:
        out.append(f"... [{n - 1 - prev} lines omitted]")
    return out


def save_log(text: str, label: str) -> str:
    folder = os.path.join(tempfile.gettempdir(), "agent-ctx")
    os.makedirs(folder, exist_ok=True)
    slug = re.sub(r"[^A-Za-z0-9]+", "-", label)[:40].strip("-") or "run"
    path = os.path.join(folder, f"{time.strftime('%Y%m%d-%H%M%S')}-{slug}.log")
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text)
    return path


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    src = ap.add_mutually_exclusive_group()
    src.add_argument("--shell", help="run this string through the shell (pipes, globs)")
    src.add_argument("--file", help="digest an existing file instead of running a command")
    ap.add_argument("--max-lines", type=int, default=80, help="most lines to print (default 80)")
    ap.add_argument("--head", type=int, default=8, help="first lines always kept (default 8)")
    ap.add_argument("--tail", type=int, default=15, help="last lines always kept (default 15)")
    ap.add_argument("--context", type=int, default=2, help="lines kept around each signal line")
    ap.add_argument("--keep", help="extra regex: lines matching it are always kept")
    ap.add_argument("--timeout", type=int, default=900, help="seconds before the command is stopped")
    ap.add_argument("cmd", nargs=argparse.REMAINDER, help="command after --")
    a = ap.parse_args(argv)

    cmd = a.cmd[1:] if a.cmd[:1] == ["--"] else a.cmd
    started = time.time()
    if a.file:
        with open(a.file, encoding="utf-8", errors="replace") as fh:
            text, code, label = fh.read(), 0, os.path.basename(a.file)
    elif a.shell or cmd:
        label = a.shell or " ".join(cmd)
        try:
            proc = subprocess.run(a.shell if a.shell else cmd, shell=bool(a.shell), capture_output=True,
                                  text=True, encoding="utf-8", errors="replace", timeout=a.timeout)
            text, code = (proc.stdout or "") + (proc.stderr or ""), proc.returncode
        except FileNotFoundError as exc:
            print(f"$ {label}\n-> command not found: {exc.filename}")
            return 127
        except subprocess.TimeoutExpired as exc:
            out = exc.stdout or ""
            text = (out.decode(errors="replace") if isinstance(out, bytes) else out) + "\n[timed out]"
            code = 124
    else:
        ap.error("give a command after --, or --shell, or --file")
        return 2

    lines = clean(text)
    keep = re.compile(a.keep) if a.keep else None
    shown = digest(lines, a.head, a.tail, a.context, a.max_lines, keep)
    took = time.time() - started
    note = f"exit {code}, {len(lines)} lines, {took:.1f}s"
    if len(shown) < len(lines):
        note += f", showing {len(shown)}; full log: {save_log(text, label)}"
    print(f"$ {label}\n-> {note}")
    if shown:
        print("\n".join(shown))
    return code


if __name__ == "__main__":
    sys.exit(main())
