import math
import subprocess
import time
from datetime import date

import pytest

from dajim import reader, shell, stats
from dajim.checks import is_language, own_words, path_hits
from dajim.reader import propose


def started(line, spec):
    return any(shell.matches(spec, c.words) for c in shell.calls(line))


@pytest.mark.parametrize(
    ("line", "spec", "yes"),
    [
        ("cd x && git -C y push", "git push", True),
        ("bash -c 'git push'", "git push", True),
        ('echo "$(git push)"', "git push", True),
        ("sudo -u me git push", "git push", True),
        ("timeout 60 npm install", "npm", True),
        ('echo "git push"', "git push", False),
        ("cat <<EOF\ngit push\nEOF", "git push", False),
        ("# git push", "git push", False),
        ("git push -f", "git push --force", True),
        ("git push --force-with-lease", "git push --force", False),
        ("rm -r -f x", "rm -rf", True),
        ("rm -r x", "rm -rf", False),
        ("pnpm install", "npm", False),
        ("python3 -m pip install x", "pip", True),
        ("ls | grep x", "grep", True),
        ("/usr/bin/grep x", "grep", True),
        ("command -v npm", "npm", False),
        ("command npm ci", "npm", True),
    ],
)
def test_commands(line, spec, yes):
    assert started(line, spec) is yes


def commit(line):
    return [m for c in shell.calls(line) if (m := shell.commit_message(c)) is not None]


def test_commit_messages():
    assert commit('git commit -am "one" -m "two"') == ["one\n\ntwo"]
    assert commit("git commit -m \"$(cat <<'EOF'\nfirst (x)\n\nit's \"last\"\nEOF\n)\" && ls") == ["first (x)\n\nit's \"last\""]
    assert commit("git commit -F - <<EOF\nbody\nEOF") == ["body"]
    assert commit("git commit --message=x") == ["x"]
    assert commit("git commit") == []


def test_files_written_by_a_shell_line():
    got = [w for line in ("cat > a.md <<EOF\nhi\nEOF", "rm -f b", "echo x 2>/dev/null >> c", "sed -i '' s/a/b/ d", "ls 2>&1") for c in shell.calls(line) for w in shell.written(c)]
    assert got == [("a.md", "hi"), ("b", None), ("c", None), ("s/a/b/", None), ("d", None)]


def test_own_words_empties_code_and_quotes_but_keeps_the_marks():
    assert own_words('a "b c" `d` e') == 'a " " ` ` e'
    assert own_words("a\n```py\nx = 1\n```\nb") == "a\n```py\n\n```\nb"
    assert own_words("> said\nmine") == "> \nmine"
    assert own_words("```\nnever closed") == "```\n"


def test_language():
    assert is_language("pytest 결과는 모두 통과했고 README 문서도 고쳤습니다", "ko") is True
    assert is_language("All tests pass and the file is fixed", "ko") is False
    assert is_language("All tests pass and the file is fixed", "en") is True
    assert is_language("OK, done.", "ko") is None


def test_paths():
    assert path_hits("/w/legacy/a/b.py", ["legacy/"])
    assert path_hits("/w/legacy/a.py", ["legacy"])
    assert not path_hits("/w/not-legacy/a.py", ["legacy/", "legacy"])
    assert path_hits("C:\\w\\pnpm-lock.yaml", ["pnpm-lock.yaml"])
    assert path_hits("./.env", [".env"]) and not path_hits("/w/x.env", [".env"])


@pytest.mark.parametrize(
    ("line", "want"),
    [
        ("npm 대신 pnpm을 쓴다", {"kind": "forbid_command", "commands": ["npm"], "instead": ["pnpm"]}),
        ("Use uv instead of pip for installs", {"kind": "forbid_command", "commands": ["pip"], "instead": ["uv"]}),
        ("Don't use `grep`, use `rg`.", {"kind": "forbid_command", "commands": ["grep"], "instead": ["rg"]}),
        ("`npm` 쓰지 말고 `pnpm`을 쓴다", {"kind": "forbid_command", "commands": ["npm"], "instead": ["pnpm"]}),
        ("커밋 전에는 `pytest`를 실행한다.", {"kind": "before", "when": {"commands": ["git commit"]}, "need": {"commands": ["pytest"]}}),
        ("Prefer `rg` over `grep`.", {"kind": "forbid_command", "commands": ["grep"], "instead": ["rg"]}),
        ("Run `ruff check` before every commit.", {"kind": "before", "when": {"commands": ["git commit"]}, "need": {"commands": ["ruff check"]}}),
        ("`git push`는 하지 않는다", {"kind": "forbid_command", "commands": ["git push"]}),
        ("파일을 수정하기 전에 먼저 읽는다", {"kind": "read_before_edit"}),
        ("커밋 제목은 72자 이내", {"kind": "length", "max_chars": 72, "where": ["commit_subject"]}),
        ("답변은 3만 자 이내", {"kind": "length", "max_chars": 30000, "where": ["final"]}),
        ("Keep answers under 1,000 words", {"kind": "length", "max_words": 999, "where": ["final"]}),
        ("`data/raw`는 수정하지 말 것", {"kind": "forbid_path", "paths": ["data/raw"]}),
        ("Always answer in English.", {"kind": "language", "language": "en", "where": ["message"]}),
        ("작업이 끝나면 `open <폴더>`로 연다", {"kind": "after", "when": {"files": ["*"]}, "need": {"commands": ["open"]}}),
        ('"혁신적인"이라는 표현을 쓰지 않는다', {"kind": "forbid_text", "words": ["혁신적인"], "where": ["message"]}),
        ("이모지 금지", {"kind": "forbid_text", "chars": ["emoji"], "where": ["message", "file", "commit"], "files": ["*.md", "*.txt"]}),
    ],
)
def test_proposals(line, want):
    assert propose(line) == want


@pytest.mark.parametrize(
    "line",
    ["Keep the code simple.", "Do not push unless I ask.", "Never use emoji unless I ask.", "승인 없이 `git push` 하지 않는다", "There is no emoji support in the renderer", "Do not answer in Korean", "Don't forget to run tests", "이 이름을 말하지 않아도 `rm` 은 된다", "Tests live in `tests/`, not `src/`"],
)
def test_lines_without_a_check_are_not_guessed(line):
    assert isinstance(propose(line), str)


@pytest.mark.parametrize(
    ("line", "why"),
    [
        ("Never use `yarn` instead of `pnpm`.", "names a wrong and a right one"),
        ("pnpm 대신 npm을 쓰지 않는다", "names a wrong and a right one"),
        ("Never edit `dist/`; edit `src/` instead.", "names a wrong and a right one"),
        ("If asked for a summary, answer in at most 3 lines.", "depends on a condition"),
        ("Use `rg` instead of `grep` if the repo is large.", "depends on a condition"),
        ("Reply in Korean unless I write English.", "depends on a condition"),
    ],
)
def test_a_check_wider_than_its_rule_is_not_proposed(line, why):
    assert propose(line).startswith(why)


@pytest.mark.parametrize(
    ("line", "why"),
    [
        ("When done, run `open out`.", "the rule names no kind of file, so a change to any file counts"),
        ("Run the tests before you commit.", "the rule names no command, so the usual test commands count"),
        ("Never use emoji.", "the rule does not say where, so messages, files and commits all count"),
        ("Never use emoji in answers.", ""),
        ("Run `pytest` before you commit.", ""),
    ],
)
def test_what_a_check_assumes_is_said(line, why):
    assert reader.guess(line, propose(line)) == why


def test_since_from_git_text_and_file(tmp_path):
    f = tmp_path / "CLAUDE.md"
    f.write_text("- old rule\n", encoding="utf-8")
    assert reader.since(f, "old rule", "Rules (2026-01-05)", date(2026, 6, 1)) == ("2026-01-06", "date written in the heading")
    assert reader.since(f, "old rule", "Rules (2026-07-05)", date(2026, 6, 1))[1].startswith("last change of the file")

    def git(*a, day="2026-02-01"):
        env = {"GIT_AUTHOR_DATE": f"{day}T10:00:00+0000", "GIT_COMMITTER_DATE": f"{day}T10:00:00+0000"}
        subprocess.run(["git", "-C", str(tmp_path), "-c", "user.name=t", "-c", "user.email=t@example.invalid", *a], check=True, capture_output=True, env={**__import__("os").environ, **env})

    git("init", "-q")
    git("add", ".")
    git("commit", "-qm", "a")
    f.write_text("- old rule\n- new rule\n", encoding="utf-8")
    git("commit", "-qam", "b", day="2026-03-01")
    assert reader.since(f, "old rule", "")[0][:10] == "2026-02-01"
    got = reader.since(f, "new rule", "")
    assert (got[0][:10], got[1]) == ("2026-03-01", "git history")
    f.write_text("- old rule\n- not committed\n", encoding="utf-8")
    assert reader.since(f, "not committed", "")[1].startswith("last change of the file")


def test_interval_by_hand():
    # Ten sessions, one occasion each, nine kept. Variance between sessions 10/9 * 0.9 / 100 = 0.01, against 0.009
    # for separate occasions, so 10 count as 9. Wilson with p = 0.9, n = 9: (1.1134 -+ 0.2898) / 1.4268.
    lo, hi = stats.interval([(1, 1)] * 9 + [(0, 1)])
    assert (round(lo, 3), round(hi, 3)) == (0.577, 0.983)
    # All kept in 5 sessions of 100: judged on 5, not on 500. Wilson lower bound 5 / (5 + 3.8415).
    assert round(stats.interval([(100, 100)] * 5)[0], 3) == 0.566
    # Sessions that are all or nothing carry no more than one occasion each.
    wide, narrow = stats.interval([(10, 10), (0, 10)] * 5), stats.interval([(5, 10)] * 10)
    assert wide[1] - wide[0] > 0.5 > narrow[1] - narrow[0]
    assert stats.interval([(3, 4)]) is None


def test_compare_by_hand():
    # Every session: 4 early kept, 4 late broken. All 8 differences point the same way: p = 2 / 2**8.
    r = stats.compare([[(True, False)] * 4 + [(False, True)] * 4] * 8)
    assert (r["early"], r["late"], r["p"]) == ([0, 32], [32, 32], 2 / 256)
    assert stats.compare([[(True, False), (False, True)]] * 5)["p"] is None
    assert stats.holm([0.01, 0.04, 0.03]) == [0.03, 0.06, 0.06]


def test_parts_of_unequal_size_are_no_finding():
    # Six sessions, 1 occasion early and 4 late, one breach each, all late. By chance alone that happens with
    # probability 0.8 ** 6 = 0.26, and no other outcome is as far from the expected 4.8 except 3 or fewer late.
    r = stats.compare([[(True, False), (False, True)] + [(True, True)] * 3] * 6)
    few = sum(math.comb(6, k) * 0.8**k * 0.2 ** (6 - k) for k in range(4))
    assert r["p"] == pytest.approx(0.8**6 + few)
    # The normal curve used for large counts agrees with the exact sum.
    big = [(400, 200, 200)] * 7
    assert stats.dealt(big, 40.0) == pytest.approx(stats.dealt(big * 2, 40.0 * math.sqrt(2)), abs=0.01)


def test_hostile_text_is_quick():
    start = time.perf_counter()
    for t in ("\n", " ", "a", "<<EOF ", "cat <<EOF\n", '"', "$(", "`", "> ", "1:"):
        big = t * (200_000 // len(t))
        shell.calls(big)
        own_words(big)
        propose(big[:5000])
    assert time.perf_counter() - start < 12
