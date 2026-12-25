"""agent-kit/tools/ctx.py: output digests for agents keep errors, the head and tail, and never lose the log."""
import importlib.util
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("ctx", ROOT / "agent-kit" / "tools" / "ctx.py")
ctx = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ctx)


def test_short_output_is_unchanged():
    lines = ["a", "b", "c"]
    assert ctx.digest(lines, 8, 15, 2, 80, None) == lines


def test_repeats_fold_and_ansi_strips():
    lines = ctx.clean("\x1b[31mred\x1b[0m\nsame\nsame\nsame\n")
    assert ctx.fold_repeats(lines) == ["red", "same  [x3]"]


def test_long_output_keeps_errors_head_tail():
    lines = [f"line {i}" for i in range(500)]
    lines[250] = "FAILED tests/test_x.py::test_y - AssertionError: 1 != 2"
    out = ctx.digest(lines, 5, 5, 1, 40, None)
    text = "\n".join(out)
    assert "line 0" in text and "line 499" in text
    assert "FAILED tests/test_x.py::test_y" in text and "line 249" in text and "line 251" in text
    assert "omitted]" in text and len(out) <= 40 + 4


def test_keep_regex_and_cap():
    lines = [f"error {i}" for i in range(300)] + ["KEEPME"]
    out = ctx.digest(lines, 3, 3, 0, 30, re.compile("KEEPME"))
    assert out[-1] == "KEEPME" and len([x for x in out if not x.startswith("...")]) <= 30


def test_runs_command_and_saves_full_log(capsys):
    code = ctx.main(["--max-lines", "10", "--", sys.executable, "-c",
                     "import sys\nfor i in range(200): print('row', i)\nprint('Traceback boom'); sys.exit(3)"])
    out = capsys.readouterr().out
    assert code == 3
    assert "exit 3, 201 lines" in out and "Traceback boom" in out
    log = re.search(r"full log: (.+\.log)", out).group(1)
    assert "row 100" in pathlib.Path(log).read_text(encoding="utf-8")
