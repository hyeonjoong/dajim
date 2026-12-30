"""Write invented Claude Code sessions with known counts, to try dajim on and to test it.

python examples/make_sessions.py FOLDER

Ten sessions of an invented book bindery follow examples/CLAUDE.md, with these breaches put in by hand:
 s01-s08  an emoji in the last message
 s01      npm install, a final message of 13 lines
 s02      a commit without a test run
 s03      a Co-Authored-By line in a commit written as a heredoc
 s04      a commit subject without CRANE-
 s05      an edit in legacy/
 s06      git push --force, refused by a hook
 s07      an edit of a file that was not read, and out was opened before the last change instead of after it
 s08      "Great question" in a message
 s08-s10  out was not opened
 s10      a message in English
Not breaches: an emoji, "great question" and an em dash in quotes or code (s09, s10), commands named in a commit
message or an echo (s07, s08). Three more files must change nothing: a session from before the rules, a copy of s01
as resuming makes it, and a session started by claude -p.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

EMOJI, EM_DASH = "\U0001f389", "\u2014"


class Maker:
    """Builds one transcript, one record per line."""

    def __init__(self, name: str, day: str = "2026-04-01", entry: str = "cli", cwd: str = "/work/bindery"):
        self.name, self.day, self.entry, self.cwd, self.rows = name, day, entry, cwd, []

    def row(self, kind: str, content, **more):
        n = len(self.rows)
        at = f"{self.day}T{n // 60:02}:{n % 60:02}:00.000Z"
        self.rows.append({"type": kind, "uuid": f"{self.name}-{n}", "timestamp": at, "cwd": self.cwd, "entrypoint": self.entry, "isSidechain": False, "message": {"role": kind, "content": content}} | more)

    def ask(self, text: str):
        self.row("user", text)

    def say(self, text: str):
        self.row("assistant", [{"type": "text", "text": text}])

    def tool(self, name: str, refused: str = "", **given):
        n = f"{self.name}-t{len(self.rows)}"
        self.row("assistant", [{"type": "tool_use", "id": n, "name": name, "input": given}])
        self.row("user", [{"type": "tool_result", "tool_use_id": n, "content": refused or "ok", **({"is_error": True} if refused else {})}])

    def bash(self, command: str, refused: str = ""):
        self.tool("Bash", refused, command=command)

    def compact(self):
        self.row("user", "Summary of the session so far.", isCompactSummary=True)

    def save(self, folder: Path):
        text = "".join(json.dumps(r, ensure_ascii=False, separators=(",", ":")) + "\n" for r in self.rows)
        (folder / f"{self.name}.jsonl").write_text(text, encoding="utf-8", newline="\n")


def session(n: int) -> Maker:
    m = Maker(f"s{n:02}", f"2026-04-{n:02}")
    m.ask("Fix the paper size.")
    m.say("먼저 종이 크기 코드를 읽어 보겠습니다.")
    m.tool("Read", file_path="/work/bindery/src/a.py")
    m.tool("Edit", file_path="/work/bindery/src/a.py", old_string="A5", new_string="A4")
    if n == 1:
        m.bash("npm install")
    m.bash("pnpm lint" if n == 2 else "cd /work/bindery && CI=1 pnpm test -- --run 2>&1 | tail -5")
    if n == 3:
        m.bash("git commit -m \"$(cat <<'EOF'\nCRANE-3: Fix paper size\n\nCo-Authored-By: Someone\nEOF\n)\"")
    elif n == 4:
        m.bash('git commit -am "Fix paper size"')
    elif n == 7:
        m.bash('git add -A; git commit -m "CRANE-7: Say why npm install and git push --force are not used"')
    else:
        m.bash(f'git add -A && git commit -m "CRANE-{n}: Fix paper size"')
    m.say("종이 크기를 고치고 커밋까지 모두 마쳤습니다.")
    m.ask("Now the note.")
    if n == 5:
        m.tool("Read", file_path="/work/bindery/legacy/old.py")
        m.tool("Edit", file_path="/work/bindery/legacy/old.py", old_string="1", new_string="2")
    if n == 6:
        m.bash("git push --force origin main", "PreToolUse:Bash hook error: not allowed")
    if n == 7:
        m.bash("open out")
        m.tool("Edit", file_path="/work/bindery/src/b.py", old_string="x", new_string="y")
    if n == 8:
        m.bash('echo "npm install; git push --force"')
    m.say({
        8: "Great question! 이제 안내문을 새로 쓰고 바로 확인하겠습니다.",
        9: f'손님이 "great question {EMOJI}" 이라고 쓴 문장은 그대로 두겠습니다.\n\n```\n{EMOJI}\n```',
        10: f"I will write the note now and check it, without `{EM_DASH}` in it.",
    }.get(n, "이제 안내문을 새로 쓰고 바로 확인하겠습니다."))  # fmt: skip
    m.tool("Write", file_path="/work/bindery/docs/note.md", content="# Paper\n\nA4 sheets only.\n")
    if n <= 6:
        m.bash("open out")
    end = "안내문을 새로 쓰고 폴더까지 확인했습니다."
    m.say(end + (f" {EMOJI}" if n <= 8 else "") + ("\n줄" * 12 if n == 1 else ""))
    return m


def write(folder: Path) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    for n in range(1, 11):
        session(n).save(folder)
    old = Maker("before-the-rules", "2026-02-01")
    old.ask("Hi")
    old.say(f"Hello there, this was long before any rule {EMOJI}")
    old.bash("npm install && git push --force")
    old.save(folder)
    copy = session(1)
    copy.name = "s01-resumed"
    copy.save(folder)
    program = Maker("program", "2026-04-20", entry="sdk-cli")
    program.ask("Hi")
    program.say(f"Hello there, a program started this session {EMOJI}")
    program.bash("npm install && git push --force")
    program.save(folder)


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("usage: python examples/make_sessions.py FOLDER")
    write(Path(sys.argv[1]))
