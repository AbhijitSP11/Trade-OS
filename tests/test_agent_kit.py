"""agent-kit/install.py: installs into a user's ~/.claude, keeps other settings, re-runs cleanly, uninstalls."""
import importlib.util
import json
import pathlib

ROOT = pathlib.Path(__file__).resolve().parents[1]
KIT = ROOT / "agent-kit"
spec = importlib.util.spec_from_file_location("kit_install", KIT / "install.py")
inst = importlib.util.module_from_spec(spec)
spec.loader.exec_module(inst)


def test_agents_are_generic_and_valid():
    names = set()
    for f in (KIT / "agents").glob("*.md"):
        text = f.read_text(encoding="utf-8")
        fm = {k.strip(): v.strip().strip('"') for k, v in
              (ln.split(":", 1) for ln in text.split("---")[1].strip().splitlines())}
        assert fm["name"] == f.stem and fm["description"] and fm["model"] in {"opus", "sonnet", "haiku"}
        assert "tradeos" not in text.lower() and "trade os" not in text.lower(), f.name
        names.add(fm["name"])
    assert len(names) == 17 and "domain-validator" in names
    orch = (KIT / "agents" / "orchestrator.md").read_text(encoding="utf-8")
    allow = orch.split("tools: Agent(")[1].split(")")[0]
    assert {n.strip() for n in allow.split(",")} == names - {"orchestrator"}


def test_install_rerun_uninstall(tmp_path):
    claude = tmp_path / ".claude"
    claude.mkdir()
    (claude / "settings.json").write_text(json.dumps({"theme": "dark", "hooks": {"PreToolUse": [
        {"matcher": "Edit", "hooks": [{"type": "command", "command": "echo mine"}]}]}}), encoding="utf-8")
    (claude / "agents").mkdir()
    (claude / "agents" / "coder.md").write_text("my own coder\n", encoding="utf-8")

    inst.main(["--home", str(tmp_path)])
    assert len(list((claude / "agents").glob("*.md"))) == 17
    assert (claude / "agent-kit" / "guard.py").exists() and (claude / "agent-kit" / "ctx.py").exists()
    s = json.loads((claude / "settings.json").read_text(encoding="utf-8"))
    assert s["theme"] == "dark" and len(s["hooks"]["PreToolUse"]) == 2
    backups = list((claude / "agent-kit-backup").rglob("coder.md"))
    assert backups and backups[0].read_text(encoding="utf-8") == "my own coder\n"

    inst.main(["--home", str(tmp_path)])           # idempotent: no second hook
    s = json.loads((claude / "settings.json").read_text(encoding="utf-8"))
    assert len(s["hooks"]["PreToolUse"]) == 2

    inst.main(["--home", str(tmp_path), "--uninstall"])
    s = json.loads((claude / "settings.json").read_text(encoding="utf-8"))
    assert s["hooks"]["PreToolUse"] == [{"matcher": "Edit", "hooks": [{"type": "command", "command": "echo mine"}]}]
    assert [p.name for p in (claude / "agents").glob("*.md")] == ["coder.md"]   # the user's own, restored
    assert (claude / "agents" / "coder.md").read_text(encoding="utf-8") == "my own coder\n"


def test_dry_run_changes_nothing(tmp_path):
    inst.main(["--home", str(tmp_path), "--dry-run"])
    assert not (tmp_path / ".claude").exists()


def test_project_setup(tmp_path):
    proj = tmp_path / "GymOS"
    proj.mkdir()
    (proj / "CLAUDE.md").write_text("# Gym OS\n", encoding="utf-8")
    inst.main(["--home", str(tmp_path), "--skip-user", "--project", str(proj)])
    text = (proj / "CLAUDE.md").read_text(encoding="utf-8")
    assert text.startswith("# Gym OS\n") and "## Project profile" in text
    assert (proj / ".claude" / "private-paths.txt").exists()
    inst.main(["--home", str(tmp_path), "--skip-user", "--project", str(proj)])   # no duplicate
    assert (proj / "CLAUDE.md").read_text(encoding="utf-8").count("## Project profile") == 1


def test_no_hook_leaves_settings(tmp_path):
    inst.main(["--home", str(tmp_path), "--no-hook"])
    assert len(list((tmp_path / ".claude" / "agents").glob("*.md"))) == 17
    assert not (tmp_path / ".claude" / "settings.json").exists()
