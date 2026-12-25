#!/usr/bin/env python3
"""Install the shared agent team for every project on this PC (Claude Code user scope).

    python agent-kit/install.py                 # install or update
    python agent-kit/install.py --dry-run       # show what would change
    python agent-kit/install.py --uninstall     # remove what this installer added
    python agent-kit/install.py --project D:\\GymOS   # also add a profile stub to one project

What it does:
  ~/.claude/agents/*.md           the 18 agents (a project's own .claude/agents/ still wins there)
  ~/.claude/agent-kit/            ctx.py, guard.py, HANDOFF.md, PROJECT-TEMPLATE.md, PROJECTS.md
  ~/.claude/settings.json         adds one PreToolUse hook that runs guard.py (other settings kept)
Anything it would overwrite that differs is first copied to ~/.claude/agent-kit-backup/<time>/.
Standard library only; works the same in PowerShell, cmd and bash.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sys
import time
from pathlib import Path

KIT = Path(__file__).resolve().parent
KIT_FILES = {  # source in the kit -> name in ~/.claude/agent-kit/
    "tools/ctx.py": "ctx.py",
    "hooks/guard.py": "guard.py",
    "HANDOFF.md": "HANDOFF.md",
    "PROJECT-TEMPLATE.md": "PROJECT-TEMPLATE.md",
    "PROJECTS.md": "PROJECTS.md",
    "README.md": "README.md",
}
HOOK_MARK = "agent-kit/guard.py"


def sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def python_for_hook() -> str:
    """The base interpreter (not a venv that may be deleted later), with forward slashes."""
    exe = getattr(sys, "_base_executable", None) or sys.executable
    return str(Path(exe)).replace("\\", "/")


class Installer:
    def __init__(self, home: Path, dry: bool):
        self.claude = home / ".claude"
        self.dry = dry
        self.stamp = time.strftime("%Y%m%d-%H%M%S")
        self.backup_dir = self.claude / "agent-kit-backup" / self.stamp
        self.log: list[str] = []
        self.replaced: dict[str, str] = {}  # rel path -> backup of the user's own file

    def say(self, msg: str) -> None:
        self.log.append(msg)
        print(("[dry-run] " if self.dry else "") + msg)

    def backup(self, target: Path) -> None:
        rel = target.relative_to(self.claude)
        dest = self.backup_dir / rel
        self.say(f"backup  {target} -> {dest}")
        if not self.dry:
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(target, dest)

    def copy(self, src: Path, dest: Path) -> str:
        if dest.exists() and sha(dest) == sha(src):
            return "same"
        if dest.exists():
            self.backup(dest)
            rel = str(dest.relative_to(self.claude))
            if rel not in self.previous_installed():
                orig = self.claude / "agent-kit-backup" / "originals" / rel
                if not self.dry:
                    orig.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(dest, orig)
                self.replaced[rel] = str(orig)
        self.say(f"{'update' if dest.exists() else 'add':7} {dest}")
        if not self.dry:
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dest)
        return "copied"

    # ---- settings.json ------------------------------------------------------------------------
    def load_settings(self) -> dict | None:
        path = self.claude / "settings.json"
        if not path.exists():
            return {}
        try:
            return json.loads(path.read_text(encoding="utf-8") or "{}")
        except json.JSONDecodeError as exc:
            self.say(f"SKIP settings: {path} is not valid JSON ({exc}); add the hook by hand (README).")
            return None

    def save_settings(self, data: dict) -> None:
        path = self.claude / "settings.json"
        if path.exists():
            self.backup(path)
        if not self.dry:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")

    @staticmethod
    def is_kit_hook(h: dict) -> bool:
        text = " ".join([str(h.get("command", ""))] + [str(a) for a in h.get("args", [])])
        return HOOK_MARK in text.replace("\\", "/")

    def add_hook(self) -> None:
        data = self.load_settings()
        if data is None:
            return
        guard = str(self.claude / "agent-kit" / "guard.py").replace("\\", "/")
        hook = {"type": "command", "command": python_for_hook(), "args": [guard], "timeout": 30}
        groups = data.setdefault("hooks", {}).setdefault("PreToolUse", [])
        for g in groups:
            for h in g.get("hooks", []):
                if self.is_kit_hook(h):
                    if h == hook:
                        self.say("same    settings.json guard hook")
                        return
                    h.clear()
                    h.update(hook)
                    self.say("update  settings.json guard hook")
                    self.save_settings(data)
                    return
        groups.append({"matcher": "Bash|PowerShell", "hooks": [hook]})
        self.say("add     settings.json PreToolUse guard hook")
        self.save_settings(data)

    def remove_hook(self) -> None:
        data = self.load_settings()
        if not data:
            return
        groups = data.get("hooks", {}).get("PreToolUse", [])
        changed = False
        for g in groups:
            keep = [h for h in g.get("hooks", []) if not self.is_kit_hook(h)]
            if len(keep) != len(g.get("hooks", [])):
                g["hooks"], changed = keep, True
        data.get("hooks", {})["PreToolUse"] = [g for g in groups if g.get("hooks")] if groups else []
        if changed:
            if not data["hooks"]["PreToolUse"]:
                del data["hooks"]["PreToolUse"]
            if not data["hooks"]:
                del data["hooks"]
            self.say("remove  settings.json guard hook")
            self.save_settings(data)

    # ---- install / uninstall --------------------------------------------------------------------
    def manifest_path(self) -> Path:
        return self.claude / "agent-kit" / "manifest.json"

    def manifest(self) -> dict:
        mp = self.manifest_path()
        try:
            return json.loads(mp.read_text(encoding="utf-8")) if mp.exists() else {}
        except json.JSONDecodeError:
            return {}

    def previous_installed(self) -> set[str]:
        return set(self.manifest().get("installed", []))

    def install(self, hook: bool = True) -> None:
        installed: list[str] = []
        for src in sorted((KIT / "agents").glob("*.md")):
            dest = self.claude / "agents" / src.name
            self.copy(src, dest)
            installed.append(str(dest.relative_to(self.claude)))
        for rel, name in KIT_FILES.items():
            src = KIT / rel
            if src.exists():
                dest = self.claude / "agent-kit" / name
                self.copy(src, dest)
                installed.append(str(dest.relative_to(self.claude)))
        if hook:
            self.add_hook()
        else:
            self.say("skip    settings.json guard hook (--no-hook)")
        if not self.dry:
            replaced = {**self.manifest().get("replaced", {}), **self.replaced}
            self.manifest_path().write_text(json.dumps(
                {"installed": installed, "replaced": replaced, "at": self.stamp, "from": str(KIT)},
                indent=2) + "\n", encoding="utf-8")
        n = len(list((KIT / "agents").glob("*.md")))
        print(f"\nDone: {n} agents in {self.claude / 'agents'}, tools in {self.claude / 'agent-kit'}.")
        print("Next: restart Claude Code, run /agents in any project, then `claude --agent orchestrator`.")
        print(f"Per-project setup: {self.claude / 'agent-kit' / 'PROJECTS.md'}")

    def uninstall(self) -> None:
        mp = self.manifest_path()
        man = self.manifest()
        files = man.get("installed", [])
        if not files:  # no manifest: fall back to the kit's own file names
            files = [f"agents/{p.name}" for p in (KIT / "agents").glob("*.md")]
            files += [f"agent-kit/{n}" for n in KIT_FILES.values()]
        for rel in files:
            p = self.claude / rel
            if p.exists():
                self.backup(p)
                self.say(f"remove  {p}")
                if not self.dry:
                    p.unlink()
        for rel, bak in man.get("replaced", {}).items():
            if Path(bak).exists():
                self.say(f"restore {self.claude / rel} (your file from before the install)")
                if not self.dry:
                    shutil.copy2(bak, self.claude / rel)
        self.remove_hook()
        if mp.exists() and not self.dry:
            mp.unlink()
        print(f"\nRemoved. Backups of everything removed: {self.backup_dir}")

    # ---- one project --------------------------------------------------------------------------
    def setup_project(self, root: Path) -> None:
        if not root.is_dir():
            self.say(f"SKIP project: {root} is not a folder")
            return
        claude_md = root / "CLAUDE.md"
        text = claude_md.read_text(encoding="utf-8") if claude_md.exists() else ""
        if "## Project profile" in text:
            self.say(f"same    {claude_md} already has a Project profile")
        else:
            stub = (KIT / "PROJECT-TEMPLATE.md").read_text(encoding="utf-8")
            self.say(f"{'update' if text else 'add':7} {claude_md} (Project profile to fill in)")
            if not self.dry:
                if text:
                    self.backup_outside(claude_md)
                sep = "\n\n" if text and not text.endswith("\n\n") else ""
                claude_md.write_text(text + sep + stub, encoding="utf-8")
        priv = root / ".claude" / "private-paths.txt"
        if priv.exists():
            self.say(f"same    {priv} exists")
        else:
            self.say(f"add     {priv}")
            if not self.dry:
                priv.parent.mkdir(parents=True, exist_ok=True)
                priv.write_text(
                    "# Private files for this project: one regex per line, matched against the\n"
                    "# repo-relative path. The guard hook blocks commits that include them.\n"
                    "# Examples:\n# ^exports/\n# customers?[^/]*\\.(csv|xlsx?)$\n", encoding="utf-8")
        print(f"Now fill in the Project profile in {claude_md}.")

    def backup_outside(self, target: Path) -> None:
        dest = self.backup_dir / "projects" / target.parent.name / target.name
        self.say(f"backup  {target} -> {dest}")
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(target, dest)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dry-run", action="store_true", help="show what would change, change nothing")
    ap.add_argument("--uninstall", action="store_true", help="remove what this installer added")
    ap.add_argument("--project", action="append", default=[], help="project folder to add a profile stub to")
    ap.add_argument("--no-hook", action="store_true", help="install agents and tools, leave settings.json alone")
    ap.add_argument("--skip-user", action="store_true", help="only set up --project folders")
    ap.add_argument("--home", help=argparse.SUPPRESS)  # tests
    a = ap.parse_args(argv)
    inst = Installer(Path(a.home) if a.home else Path.home(), a.dry_run)
    if a.uninstall:
        inst.uninstall()
        return 0
    if not a.skip_user:
        inst.install(hook=not a.no_hook)
    for p in a.project:
        inst.setup_project(Path(p).expanduser().resolve())
    return 0


if __name__ == "__main__":
    sys.exit(main())
