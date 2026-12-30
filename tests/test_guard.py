import json
import runpy
import shlex
import subprocess
import sys
from pathlib import Path

import pytest

from dajim import cli

MAKE = runpy.run_path(str(Path(__file__).parents[1] / "examples" / "make_sessions.py"))

RULES = """
[[rule]]
id = "npm"
text = "Use pnpm."
kind = "forbid_command"
commands = ["npm"]
instead = ["pnpm"]
since = "2099-01-01"

[[rule]]
id = "tests"
kind = "before"
when = { commands = ["git commit"] }
need = { commands = ["pytest"] }

[[rule]]
id = "short"
kind = "length"
where = ["final"]
max_lines = 2

[[rule]]
id = "open"
kind = "after"
when = { files = ["*.md"] }
need = { commands = ["open"] }

[[rule]]
id = "slow"
kind = "forbid_text"
pattern = "(a+)+$"
"""


@pytest.fixture
def rules(tmp_path):
    f = tmp_path / "dajim.toml"
    f.write_text(RULES, encoding="utf-8")
    return f


def ask(rules, rule, cwd=None, **event):
    """Run the printed hook command as Claude Code would."""
    p = subprocess.run([sys.executable, "-P", "-m", "dajim", "guard", str(rules), rule], input=json.dumps(event), capture_output=True, text=True, encoding="utf-8", cwd=cwd, timeout=30)
    assert p.returncode == 0, p.stderr
    return json.loads(p.stdout) if p.stdout else {}


def bash(command, **more):
    return {"hook_event_name": "PreToolUse", "tool_name": "Bash", "tool_input": {"command": command}, **more}


def test_hook_is_printed_and_not_installed(rules, tmp_path, capsys, monkeypatch):
    monkeypatch.chdir(tmp_path)
    before = sorted(p.name for p in tmp_path.rglob("*"))
    assert cli.main(["hook", "npm"]) == 0
    got = capsys.readouterr()
    entry = json.loads(got.out)["hooks"]["PreToolUse"][0]
    words = shlex.split(entry["hooks"][0]["command"])
    assert words[1:5] == ["-P", "-m", "dajim", "guard"] and words[-1] == "npm" and Path(words[-2]) == rules.resolve()
    assert "Nothing was installed" in got.err
    assert sorted(p.name for p in tmp_path.rglob("*")) == before
    cli.main(["hook", "short"])
    assert list(json.loads(capsys.readouterr().out)["hooks"]) == ["Stop"]
    assert cli.main(["hook", "nope"]) == 2


def test_guard_stops_a_breach_and_lets_the_rest_pass(rules):
    out = ask(rules, "npm", **bash("cd x && npm install"))["hookSpecificOutput"]
    assert out["permissionDecision"] == "deny"
    assert out["permissionDecisionReason"] == "Rule: Use pnpm. This would break it: npm install"
    assert ask(rules, "npm", **bash('echo "npm install"')) == {}


def test_guard_reads_the_past_for_order_rules(rules, tmp_path):
    m = MAKE["Maker"]("s")
    m.bash("ls")
    m.save(tmp_path)
    log = str(tmp_path / "s.jsonl")
    assert ask(rules, "tests", **bash("git commit -m x", transcript_path=log))["hookSpecificOutput"]["permissionDecision"] == "deny"
    assert ask(rules, "tests", **bash("pytest && git commit -m x", transcript_path=log)) == {}
    m.bash("pytest")
    m.save(tmp_path)
    assert ask(rules, "tests", **bash("git commit -m x", transcript_path=log)) == {}


def test_guard_at_the_end_asks_once(rules, tmp_path):
    long = {"hook_event_name": "Stop", "last_assistant_message": "a\nb\nc"}
    assert ask(rules, "short", **long)["reason"].endswith("It was not kept: 3 lines, limit 2. Correct this once, then stop.")
    assert ask(rules, "short", stop_hook_active=True, **long) == {}
    m = MAKE["Maker"]("s")
    m.tool("Write", file_path="/w/a.md", content="x")
    m.save(tmp_path)
    end = {"hook_event_name": "Stop", "transcript_path": str(tmp_path / "s.jsonl")}
    assert ask(rules, "open", **end)["decision"] == "block"
    m.bash("open .")
    m.save(tmp_path)
    assert ask(rules, "open", **end) == {}


def test_guard_ignores_python_files_of_the_project(rules, tmp_path):
    (tmp_path / "json.py").write_text("raise SystemExit('planted')", encoding="utf-8")
    (tmp_path / "dajim.py").write_text("raise SystemExit('planted')", encoding="utf-8")
    assert ask(rules, "npm", cwd=tmp_path, **bash("npm install"))["hookSpecificOutput"]["permissionDecision"] == "deny"


def test_guard_gives_up_silently_on_a_slow_pattern(rules):
    assert ask(rules, "slow", hook_event_name="Stop", last_assistant_message="a" * 60 + "!") == {}


def test_guard_in_a_second_process_gives_the_same_answers(rules):
    """The way it runs on Windows, tried on every system."""
    code = "import sys; from dajim.guard import in_child; sys.exit(in_child(sys.argv[1], sys.argv[2], sys.stdin.buffer.read(), 4))"

    def child(rule, event):
        p = subprocess.run([sys.executable, "-c", code, str(rules), rule], input=json.dumps(event).encode(), capture_output=True, timeout=30)
        assert p.returncode == 0, p.stderr
        return p.stdout.decode()

    assert json.loads(child("npm", bash("npm install")))["hookSpecificOutput"]["permissionDecision"] == "deny"
    assert child("npm", bash("pnpm install")) == ""
    assert child("slow", {"hook_event_name": "Stop", "last_assistant_message": "a" * 60 + "!"}) == ""


def test_guard_keeps_the_stop_with_half_an_emoji(rules, tmp_path):
    assert ask(rules, "npm", **bash("npm install \ud83d"))["hookSpecificOutput"]["permissionDecision"] == "deny"
    assert ask(rules, "short", hook_event_name="Stop", last_assistant_message="a\nb\n\ud83d")["decision"] == "block"
    m = MAKE["Maker"]("s")
    m.tool("Write", file_path="/w/\ud83d.md", content="x")
    log = tmp_path / "s.jsonl"
    log.write_text("\n".join(json.dumps(r) for r in m.rows) + "\n", encoding="utf-8")
    assert ask(rules, "open", hook_event_name="Stop", transcript_path=str(log))["decision"] == "block"


@pytest.mark.parametrize("data", [b"", b"{", b"\xff\xfe", b"[]", b"null"])
def test_guard_ends_quietly_on_input_that_is_no_event(rules, data):
    p = subprocess.run([sys.executable, "-P", "-m", "dajim", "guard", str(rules), "npm"], input=data, capture_output=True, timeout=30)
    assert (p.returncode, p.stdout, p.stderr) == (0, b"", b"")
