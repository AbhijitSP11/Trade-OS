"""agent-kit/hooks/guard.py blocks pushes to main, force-pushes, forced adds and private-data commits."""
import json
import pathlib
import subprocess
import sys

GUARD = pathlib.Path(__file__).resolve().parents[1] / "agent-kit" / "hooks" / "guard.py"


def run(cmd: str, cwd: pathlib.Path) -> subprocess.CompletedProcess:
    event = {"tool_name": "Bash", "tool_input": {"command": cmd}}
    return subprocess.run([sys.executable, str(GUARD)], input=json.dumps(event), capture_output=True,
                          text=True, cwd=cwd)


def repo(tmp_path: pathlib.Path, branch: str = "feature") -> pathlib.Path:
    def g(*a):
        subprocess.run(["git", *a], cwd=tmp_path, check=True, capture_output=True)
    g("init", "-q", "-b", branch)
    g("config", "user.email", "t@example.com")
    g("config", "user.name", "t")
    (tmp_path / "a.py").write_text("x = 1\n", encoding="utf-8")
    g("add", "a.py")
    g("commit", "-q", "-m", "init")
    return tmp_path


def test_push_rules(tmp_path):
    r = repo(tmp_path)
    assert run("git push -u origin claude/x", r).returncode == 0
    assert run("git push origin main", r).returncode == 2
    assert run("git push origin release", r).returncode == 2
    assert run("git push origin HEAD:main", r).returncode == 2
    assert run("git push --force origin claude/x", r).returncode == 2
    assert run("git push --force-with-lease origin claude/x", r).returncode == 2
    assert run("git push origin +claude/x", r).returncode == 2
    assert run("git push", r).returncode == 0          # current branch is "feature"


def test_bare_push_on_main_blocked(tmp_path):
    r = repo(tmp_path, branch="main")
    assert run("git push", r).returncode == 2
    assert run("cd x && git push origin", r).returncode == 2


def test_forced_add_blocked(tmp_path):
    r = repo(tmp_path)
    assert run("git add -f data/x.csv", r).returncode == 2
    assert run("git add src/a.py", r).returncode == 0


def test_commit_blocks_private_files_and_keys(tmp_path):
    r = repo(tmp_path)
    (r / ".env").write_text("X=1\n", encoding="utf-8")
    subprocess.run(["git", "add", ".env"], cwd=r, check=True)
    assert run('git commit -m "x"', r).returncode == 2          # private everywhere
    subprocess.run(["git", "restore", "--staged", ".env"], cwd=r, check=True)

    (r / "holdings_2026.csv").write_text("isin,qty\n", encoding="utf-8")
    subprocess.run(["git", "add", "holdings_2026.csv"], cwd=r, check=True)
    assert run('git commit -m "x"', r).returncode == 0          # not private until the project says so
    (r / ".claude").mkdir()
    (r / ".claude" / "private-paths.txt").write_text(
        "# project rules\nholdings?[^/]*\\.(csv|xlsx?)$   # statements\n^data/\n", encoding="utf-8")
    (r / "holdings_2026.csv").write_text("isin,qty\n", encoding="utf-8")
    subprocess.run(["git", "add", "holdings_2026.csv"], cwd=r, check=True)
    res = run('git commit -m "x"', r)
    assert res.returncode == 2 and "holdings_2026.csv" in res.stderr
    subprocess.run(["git", "restore", "--staged", "holdings_2026.csv"], cwd=r, check=True)

    fake = "sk_live_" + "abcdefghijklmnopqrstuvwx"  # split so this file itself passes the guard
    (r / "b.py").write_text(f'API_KEY = "{fake}"\n', encoding="utf-8")
    subprocess.run(["git", "add", "b.py"], cwd=r, check=True)
    assert run('git commit -m "x"', r).returncode == 2

    (r / "b.py").write_text('API_KEY = os.environ.get("UPSTOX_ACCESS_TOKEN_VALUE_X")\n', encoding="utf-8")
    subprocess.run(["git", "add", "b.py"], cwd=r, check=True)
    assert run('git commit -m "x"', r).returncode == 0


def test_bad_input_never_blocks(tmp_path):
    res = subprocess.run([sys.executable, str(GUARD)], input="not json", capture_output=True, text=True)
    assert res.returncode == 0
