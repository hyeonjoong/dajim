"""The numbers a person sees, on invented sessions whose breaches were placed by hand (see examples/make_sessions.py)."""

import json
import os
import runpy
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path
from unicodedata import normalize

import pytest

from dajim import cli

ROOT = Path(__file__).parents[1]
MAKE = runpy.run_path(str(ROOT / "examples" / "make_sessions.py"))
Maker = MAKE["Maker"]
E = MAKE["EMOJI"]


def run(capsys, *args):
    code = cli.main([str(a) for a in args])
    got = capsys.readouterr()
    return code, got.out, got.err


@pytest.fixture
def here(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    return tmp_path


def example(folder: Path) -> Path:
    """A copy outside the repository, whose git history would date every rule to the first commit."""
    return Path(shutil.copy(ROOT / "examples" / "CLAUDE.md", folder / "CLAUDE.md"))


def measure(capsys, rules: str, *extra):
    Path("dajim.toml").write_text(rules, encoding="utf-8")
    code, _, err = run(capsys, "measure", "--sessions", "sessions", *extra)
    assert code == 0, err
    return {r["id"]: r for r in json.loads(Path("dajim-result.json").read_text(encoding="utf-8"))["rules"]}


def one(m: "Maker"):
    Path("sessions").mkdir(exist_ok=True)
    m.save(Path("sessions"))


def test_example_from_file_to_report(here, capsys):
    MAKE["write"](here / "sessions")
    assert run(capsys, "read", example(here))[1].startswith("dajim.toml: 12 checks proposed, 4 lines without a check.")
    assert run(capsys, "measure", "--sessions", "sessions")[0] == 0
    res = json.loads(run(capsys, "report", "--json")[1])
    got = {r["id"]: (r["kept"], r["occasions"], r["unit"], r["stopped"], r["only_quoted"]) for r in res["rules"]}
    assert got == {
        "line5-1": (42, 50, "messages and file changes", 0, 2),
        "line6-2": (10, 11, "commands", 0, 0),
        "line7-3": (9, 10, "commands", 0, 0),
        "line8-4": (9, 10, "commits", 0, 0),
        "line9-5": (9, 10, "commits", 0, 0),
        "line10-6": (9, 10, "sessions", 0, 0),
        "line11-7": (9, 10, "sessions", 1, 0),
        "line12-8": (11, 12, "files edited", 0, 0),
        "line13-9": (39, 40, "messages", 0, 1),
        "line14-10": (39, 40, "messages", 0, 0),
        "line15-11": (19, 20, "final messages", 0, 0),
        "line16-12": (6, 10, "sessions", 0, 0),
    }
    assert res["sessions"] == 11 and res["headless_left_out"] == 1
    where = {r["id"]: [(Path(x["file"]).name, x["line"]) for x in r["examples"]] for r in res["rules"]}
    assert where["line6-2"] == [("s01.jsonl", 7)]
    assert where["line11-7"] == [("s06.jsonl", 13)]
    text = run(capsys, "report")[1]
    assert "     84%  Never use emoji or em dashes in answers and documents.\n          kept 42 of 50 messages and file changes, 95% interval 71 to 92%  [line5-1]" in text
    assert "broken in the first half of a session 0 of 11, in the second half 8 of 39. No clear difference." in text
    assert "          check: after the last time any file changes, open out runs\n          guess: the rule names no kind of file, so a change to any file counts\n" in text
    assert "          check: when git commit runs, one of pytest, tox, nox, npm test and 12 more runs first\n          guess: the rule names no command" in text
    assert text.count("guess: ") == 4
    assert "1 of 1 breaches stopped before taking effect" in text
    assert "line 17: Do not push unless I ask.  (depends on a condition that the transcript does not show)" in text
    assert "Left out: 1 started by a program" in text
    md = run(capsys, "report", "--md")[1]
    assert "| Use `pnpm`, not `npm`. | 10 of 11 commands | 91% | 62 to 98% | 2026-03-02 |" in md


def test_counts_hides_every_text(here, capsys):
    MAKE["write"](here / "sessions")
    run(capsys, "read", example(here))
    run(capsys, "measure", "--sessions", "sessions")
    for how in ([], ["--md"], ["--json"]):
        out = run(capsys, "report", "--counts", *how)[1]
        assert "42" in out
        for secret in ("s01", "pnpm", "bindery", "legacy", "CRANE", E, "bookbinder", "한국어"):
            assert secret not in out, (how, secret)


def test_rule_counts_only_from_its_date(here, capsys):
    for day in ("2026-05-01", "2026-05-03"):
        m = Maker(day, day)
        m.say(f"hello {E}")
        one(m)
    rule = '[[rule]]\nid = "a"\nkind = "forbid_text"\nchars = ["emoji"]\n'
    assert measure(capsys, rule)["a"]["occasions"] == 2
    assert "it is unknown when the rule was added, so all sessions count" in run(capsys, "report")[1]
    r = measure(capsys, rule + 'since = "2026-05-02"\n')["a"]
    assert (r["kept"], r["occasions"], r["interval"]) == (0, 1, None)
    assert "no interval from one session" in run(capsys, "report")[1]


def test_edit_that_keeps_an_old_breach_is_not_a_new_one(here, capsys):
    m = Maker("a")
    m.tool("Edit", file_path="/w/a.md", old_string=f"{E} old", new_string=f"{E} new")
    m.tool("Edit", file_path="/w/a.md", old_string="x", new_string=f"{E} new")
    m.tool("Write", file_path="/w/a.py", content=E)
    m.bash(f"cat > b.md <<'EOF'\n{E}\nEOF")
    one(m)
    r = measure(capsys, '[[rule]]\nid = "a"\nkind = "forbid_text"\nchars = ["emoji"]\nwhere = ["file"]\nfiles = ["*.md"]\n')["a"]
    assert (r["kept"], r["occasions"]) == (1, 3)


def test_order_rules(here, capsys):
    m = Maker("a")
    m.bash("git commit -m one && pytest")  # too late for this commit, in time for the next
    m.bash("git commit -m two")
    m.bash("uv run pytest -q; git commit -m three")
    m.bash("git commit -m four")
    m.bash("python -m pytest", "The user doesn't want to proceed with this tool use.")
    m.bash("git commit -m five")
    one(m)
    r = measure(capsys, '[[rule]]\nid = "t"\nkind = "before"\nwhen = { commands = ["git commit"] }\nneed = { commands = ["pytest"] }\n')["t"]
    assert (r["kept"], r["occasions"]) == (2, 5)
    assert [x["excerpt"] for x in r["examples"]] == ["git commit -m five", "git commit -m four", "git commit -m one"]


def test_compaction_effect_is_said_when_the_numbers_carry_it(here, capsys):
    for n in range(8):
        m = Maker(f"s{n}")
        for _ in range(4):
            m.say("a clean message")
        m.compact()
        for _ in range(4):
            m.say(f"a message with {E}")
        one(m)
    r = measure(capsys, '[[rule]]\nid = "a"\nkind = "forbid_text"\nchars = ["emoji"]\n')["a"]
    assert r["compacted"] == {"early": [0, 32], "late": [32, 32], "sessions": 8, "p": 2 / 256, "more_late": True, "p_adjusted": 4 / 256}
    assert "broken more often after one: before a compaction 0 of 32, after one 32 of 32 (p = 0.016, adjusted)." in run(capsys, "report")[1]


def test_a_copied_past_is_remembered_but_not_counted_again(here, capsys):
    rules = '[[rule]]\nid = "r"\nkind = "read_before_edit"\n[[rule]]\nid = "t"\nkind = "before"\nwhen = { commands = ["git commit"] }\nneed = { commands = ["pytest"] }\n'
    m = Maker("a")
    m.tool("Read", file_path="/w/a.py")
    m.bash("git commit -m early")
    m.bash("pytest")
    one(m)
    m.tool("Edit", file_path="/w/a.py", old_string="a", new_string="b")
    m.bash("git commit -m x")
    m.save(Path("sessions"))
    fork = Path("sessions/fork.jsonl")
    fork.write_text(Path("sessions/a.jsonl").read_text(encoding="utf-8"), encoding="utf-8")
    m.rows = m.rows[:6]
    m.save(Path("sessions"))
    for age, f in enumerate((Path("sessions/a.jsonl"), fork)):
        os.utime(f, (1_000_000 + age, 1_000_000 + age))
    got = measure(capsys, rules)
    assert (got["r"]["kept"], got["r"]["occasions"]) == (1, 1)
    assert (got["t"]["kept"], got["t"]["occasions"]) == (1, 2)


def test_a_pattern_that_never_ends_is_stopped_and_named(here):
    m = Maker("a")
    m.say("x" * 60 + "!")
    one(m)
    Path("dajim.toml").write_text('[[rule]]\nid = "slow"\nkind = "forbid_text"\npattern = "(x+)+$"\n', encoding="utf-8")
    # The second run takes the way without a timer signal, as on Windows.
    for off in ("", "import signal; vars(signal).pop('setitimer', None); "):
        code = f"{off}from dajim import cli, report; report.SECONDS = 1; raise SystemExit(cli.main(['measure', '--sessions', 'sessions']))"
        p = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, encoding="utf-8", timeout=40)
        assert p.returncode in (1, 2) and 'rule "slow"' in p.stderr and "implify it" in p.stderr
        assert not Path("dajim-result.json").exists()


def test_control_characters_never_reach_the_screen(here, capsys):
    m = Maker("a")
    m.bash("npm install 'a\n\x1b[31mb'")
    one(m)
    r = measure(capsys, '[[rule]]\nid = "a"\nkind = "forbid_command"\ncommands = ["npm"]\n')["a"]
    assert r["examples"][0]["excerpt"] == "npm install a [31mb"


def test_one_folder_name_spelled_in_two_ways(here, capsys):
    from dajim.sessions import load

    name = "/w/\uc571"
    m = Maker("a", cwd=normalize("NFD", name))
    m.say("hello")
    one(m)
    assert len(list(load([Path("sessions")], name))) == 1


def test_scope_is_the_folder_of_the_rules_file(here, capsys, monkeypatch):
    home = here / "home"
    logs = home / ".claude" / "projects" / "p"
    logs.mkdir(parents=True)
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: home))
    for name, cwd in (("in", "/w/shop/sub"), ("out", "/w/shop-two")):
        m = Maker(name, cwd=cwd)
        m.say("hello")
        m.save(logs)
    rule = '\n[[rule]]\nid = "a"\nkind = "forbid_text"\nwords = ["x"]\n'
    for source, args, n in (("/w/shop/CLAUDE.md", [], 1), ("/w/shop/CLAUDE.md", ["--all"], 2), ((home / ".claude" / "CLAUDE.md").as_posix(), [], 2)):
        Path("dajim.toml").write_text(f'source = "{source}"\n' + rule, encoding="utf-8")
        assert run(capsys, "measure", *args)[1].startswith(f"{n} sessions, ")


def test_program_started_inside_the_desktop_app_is_recognised(here, capsys):
    for name, more in (("person", {"promptSource": "sdk", "origin": {"kind": "human"}}), ("program", {"promptSource": "sdk"}), ("older", {})):
        m = Maker(name, entry="claude-desktop")
        m.row("user", "Hi", **more)
        m.say("hello")
        one(m)
    rule = '[[rule]]\nid = "a"\nkind = "forbid_text"\nwords = ["x"]\n'
    assert measure(capsys, rule)["a"]["occasions"] == 2
    assert "Left out: 1 started by a program" in run(capsys, "report")[1]
    assert measure(capsys, rule, "--headless")["a"]["occasions"] == 3


def test_damaged_lines_are_skipped_and_said(here, capsys):
    m = Maker("a")
    m.say("hello")
    one(m)
    with Path("sessions/a.jsonl").open("a", encoding="utf-8") as f:
        f.write('{"type":"assistant","mess\n[]\nnull\n{"type":"assistant","message":{"content":[1,{"type":"tool_use","name":"Bash","input":7}]}}\n')
    measure(capsys, '[[rule]]\nid = "a"\nkind = "forbid_text"\nwords = ["x"]\n')
    assert "1 transcript lines could not be read" in run(capsys, "report")[1]


def test_files_of_the_person_are_never_replaced(here, capsys):
    Path("dajim.toml").write_text("mine", encoding="utf-8")
    code, _, err = run(capsys, "read", ROOT / "examples" / "CLAUDE.md")
    assert code == 2 and "exists already and was not changed" in err
    assert Path("dajim.toml").read_text(encoding="utf-8") == "mine"
    Path("dajim-result.json").write_text("{}", encoding="utf-8")
    Path("r.toml").write_text('[[rule]]\nid = "a"\nkind = "forbid_text"\nwords = ["x"]\n', encoding="utf-8")
    code, _, err = run(capsys, "measure", "--rules", "r.toml", "--sessions", ".")
    assert code == 2 and "is not a dajim result" in err


@pytest.mark.parametrize(
    ("body", "said"),
    [
        ('id = "a"\nkind = "wish"', 'kind "wish" is unknown'),
        ('id = "a"\nkind = "forbid_text"', "forbid_text needs chars, words or pattern"),
        ('id = "a"\nkind = "forbid_text"\npattern = "("', "not a valid regular expression"),
        ('id = "a b"\nkind = "forbid_text"\nwords = ["x"]', "id may only hold"),
        ('id = "a"\nkind = "length"\nmax_words = "3"', "must be a whole number"),
        ('id = "a"\nkind = "before"\nwhen = { commands = "x" }\nneed = { commands = ["y"] }', "when must look like"),
        ('id = "a"\nkind = "forbid_text"\nwords = ["x"]\nsince = "soon"', "is not a date"),
        ('id = "a"\nkind = "forbid_text"\nwrods = ["x"]', "unknown entries ['wrods']"),
        ("id = ", "not valid TOML"),
    ],
)
def test_wrong_rules_are_explained(here, capsys, body, said):
    Path("dajim.toml").write_text("[[rule]]\n" + body + "\n", encoding="utf-8")
    code, _, err = run(capsys, "measure", "--sessions", ".")
    assert code == 2 and said in err


def test_example_settings_are_valid_toml_with_awkward_text(here, capsys):
    Path("R.md").write_text('- Never say "a\\b" or \u201cc d\u201d.\n- tab\there \x7f and "quotes"\n', encoding="utf-8")
    assert run(capsys, "read", "R.md")[0] == 0
    d = tomllib.loads(Path("dajim.toml").read_text(encoding="utf-8"))
    assert d["rule"][0]["words"] == ["a\\b", "c d"]
    assert d["unchecked"][0]["text"] == 'tab\there \x7f and "quotes"'
