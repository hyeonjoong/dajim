"""Propose checks for the lines of a rules file, by patterns. A line that fits no pattern is listed, not guessed."""

from __future__ import annotations

import json
import re
import subprocess
from datetime import date, datetime, timedelta
from pathlib import Path

from .checks import CHARS

NAMES = {
    "emoji": r"emojis?|이모지|이모티콘",
    "em dash": r"em[ -]dash(?:es)?|엠 ?대시",
    "en dash": r"en[ -]dash(?:es)?|엔 ?대시",
    "middle dot": r"middle dots?|interpuncts?|가운뎃점|가운데점",
    "arrow": r"arrows?(?: characters?| symbols?)?|화살표",
    "circled number": r"circled (?:numbers?|digits?)|원문자|동그라미 숫자",
    "bullet character": r"bullet characters?|불릿 문자",
    "curly quote": r"(?:curly|smart) quotes?|굽은 따옴표",
    "ellipsis character": r"ellipsis characters?|줄임표",
    "typographic minus": r"typographic minus|타이포그래피 마이너스",
    "section sign": r"section signs?|절 기호",
    "box drawing": r"box[ -]drawing|괘선|장식용 구분선",
    "bold": r"bold(?: text| type)?|별표 굵게|굵게|볼드",
    "blockquote": r"block ?quotes?|인용 ?블록",
}
NAME_RE = {k: re.compile(r"(?<![A-Za-z])(?:" + v + r")(?![A-Za-z])", re.I) for k, v in NAMES.items()}
NO = re.compile(r"(?:^|\b(?:use|with) |[,;:] )no\b|\b(?:never|do not|don't|must not|mustn't|should not|avoid|forbidden|banned|not allowed)\b|금지|지 ?(?:말|마|않는다|않습니다|않을 것|않기|않음)|말 것|마세요|안 ?된다|안 ?됨", re.I)
# "Only when I ask" and similar: whether the condition held is not visible in the action itself.
IF = re.compile(r"\b(?:unless|until|without|only (?:when|if|after)|if|when asked|except)\b|없이|없으면|전에는|경우|때만|요청(?:이|하)|승인|허락|으면|다면", re.I)
TICK = re.compile(r"`([^`\n]{1,120})`")
SAID = re.compile(r"\"([^\"\n]{2,80})\"|'([^'\n]{2,80})'|[\u201c]([^\u201c\u201d\n]{2,80})[\u201d]|`([^`\n]{2,80})`")
PROGRAMS = set("npm pnpm yarn bun npx pip pip3 uv poetry pipenv conda python python3 node deno git gh grep rg ag find fd cat sed awk ls eza docker podman make just jest vitest mocha pytest tox nox unittest eslint biome prettier black ruff flake8 mypy pyright tsc cargo go rustup rm mv cp curl wget sudo ssh kubectl terraform vercel brew apt open tail head".split())
TOOL = "|".join(sorted((re.escape(p) for p in PROGRAMS), key=len, reverse=True))
CMD = r"(`[^`\n]{1,60}`|(?<![A-Za-z0-9_-])(?:" + TOOL + r")(?![A-Za-z0-9_-]))"
INSTEAD = [
    (re.compile(r"\buse " + CMD + r",? (?:instead of|rather than|and not|not|over|never) " + CMD, re.I), 1, 2),
    (re.compile(r"\bprefer " + CMD + r",? (?:instead of|rather than|to|over) " + CMD, re.I), 1, 2),
    (re.compile(r"\binstead of " + CMD + r",? use " + CMD, re.I), 2, 1),
    (re.compile(r"\b(?:never|do not|don't|avoid) (?:(?:use|run|using|running|call) )?" + CMD + r"[,;:]? (?:and |but )?(?:use|run|prefer) " + CMD, re.I), 2, 1),
    (re.compile(CMD + r"(?:을|를|은|는|이|가)?(?: ?(?:쓰지|사용하지))? ?(?:대신|말고) ?(?:에 )?" + CMD), 2, 1),
    (re.compile(CMD + r"(?:을|를|만) (?:쓰고|사용하고),? " + CMD + r"(?:은|는|을|를)? (?:쓰지|사용하지|금지)"), 1, 2),
]
TESTS = ["pytest", "tox", "nox", "npm test", "npm run test", "pnpm test", "pnpm run test", "yarn test", "bun test", "vitest", "jest", "go test", "cargo test", "make test", "just test", "unittest"]
LINTS = ["ruff", "flake8", "eslint", "biome", "black", "prettier", "npm run lint", "pnpm lint", "pnpm run lint", "yarn lint", "make lint", "cargo clippy", "golangci-lint", "mypy", "tsc"]
THEN = {"commit": (r"commit(?:ting|s)?|커밋", ["git commit"]), "push": (r"push(?:ing)?|푸시", ["git push"]), "pr": (r"(?:opening |creating )?(?:a |the )?(?:pr|pull request)|PR|풀 ?리퀘스트", ["gh pr create"])}
READ_FIRST = re.compile(r"\bread\b.{0,40}\bbefore\b.{0,20}\b(?:edit|chang|modif)|(?:수정|편집|고치)[^\n]{0,8} 전에[^\n]{0,30}읽", re.I)
LANG = {
    "ko": re.compile(r"\b(?:answer|reply|respond|speak|talk|communicate|write)\b.{0,30}\bin korean\b|한국어로 (?:답|대답|응답|말|대화|소통|작성|써|쓴)|(?:답변|응답|대화|사용자와)[은는]? ?한국어", re.I),
    "en": re.compile(r"\b(?:answer|reply|respond|speak|talk|communicate)\b.{0,30}\bin english\b|영어로 (?:답|대답|응답|말|대화|소통)|(?:답변|응답|대화|사용자와)[은는]? ?영어", re.I),
}
NUMBER = r"(\d{1,3}(?:,\d{3})+|\d{1,7})(천|만)?"
LENGTH = [
    re.compile(r"\b(?:at most|no more than|not more than|fewer than|less than|under|below|up to|within|max(?:imum)?(?: of)?|limit(?:ed)? to|not exceed|exceed) " + NUMBER + r"[ -](words?|lines?|characters?|chars?)\b", re.I),
    re.compile(NUMBER + r" ?(단어|줄|행|자|글자)(?:를|을)? ?(?:이내|이하|안으로|안에|미만|넘지|넘기지|까지)"),
]
SIZE = {"w": "max_words", "l": "max_lines", "c": "max_chars", "단": "max_words", "줄": "max_lines", "행": "max_lines", "자": "max_chars", "글": "max_chars"}
# Two things named, one of them the right one. Which is which is not guessed.
CONTRAST = re.compile(r"[,;:.] ?(?:but |and )?(?:use|run|prefer|edit|change|say|write|put|only)\b|\b(?:instead|rather)\b|대신|말고", re.I)
BOTH = "names a wrong and a right one, which is which was not recognised"
STARTS = re.compile(r"commit (?:message|subject|title)s?.{0,30}\b(?:start|begin|prefix)|커밋 ?(?:메시지|제목).{0,20}(?:시작|붙인|붙여)", re.I)
CONVENTIONAL = re.compile(r"\bconventional commits?\b|컨벤셔널 ?커밋", re.I)
ENDING = re.compile(r"\b(?:when (?:done|finished|you finish)|at the end|after (?:creating|writing|making|finishing|editing|changing|every edit|each edit))\b|(?:작업|세션)? ?끝(?:에|나면|내면)|마친 뒤|(?:만든|수정한|고친|편집한) (?:뒤|후)", re.I)
TOUCH = re.compile(r"\b(?:edit|touch|modify|change|delete|overwrite|write to|alter)\b|수정|건드리|고치|편집|변경|삭제|덮어쓰", re.I)
SAY = re.compile(r"\b(?:say|saying|word|words|phrase|phrases|write|writing|start with|open with|mention|include|add|put)\b|표현|단어|문구|라고|라는 말|말로|표기|붙이|넣지", re.I)
RUN = re.compile(r"\b(?:run|use|using|execute|call|commit|push)\b|실행|사용|쓰지|명령|돌리", re.I)
DAY = re.compile(r"(?<!\d)(20\d\d)-(\d\d)-(\d\d)(?!\d)")
TAG = re.compile(r"(?i)co-authored-by")
PATHLIKE = re.compile(r"[\w.*~/-]{0,100}(?:/|\.[A-Za-z*]{1,10}|\*)[\w.*~/-]{0,100}")


def lines(text: str) -> list[tuple[int, str, str]]:
    """Rule candidates: line number, text, heading. Bullets and sentences outside code blocks."""
    out, fence, head = [], False, ""
    for n, raw in enumerate(text.split("\n"), 1):
        s = raw.strip()
        if s.startswith(("```", "~~~")):
            fence = not fence
            continue
        if fence or not s or set(s) <= set("-=*_| :"):
            continue
        if s.startswith("#"):
            head = s.lstrip("# ")
            continue
        s = re.sub(r"^(?:[-*+]|\d{1,3}[.)])[ \t]{1,9}(?:\[[ xX]\] )?", "", s)
        for part in re.split(r"(?<=[a-z가-힣)`\"][.!]) (?=\S)", s):
            if len(part.strip()) > 3:
                out.append((n, part.strip(), head))
    return out


def _named(s: str) -> list[str]:
    got = []
    if re.search(r"\b(?:message|answer|repl|respon|chat)|답변|메시지|채팅|대화", re.sub(r"(?i)commit messages?|커밋 ?메시지", "", s), re.I):
        got.append("message")
    if re.search(r"\b(?:file|document|docs?|readme|markdown|comment)|문서|파일|주석", s, re.I):
        got.append("file")
    if re.search(r"\b(?:commit)|커밋", s, re.I):
        got.append("commit")
    return got


def _places(s: str) -> list[str]:
    return _named(s) or ["message", "file", "commit"]


def _commands(items: list[str]) -> list[str]:
    out = []
    for t in items:
        w = [x for x in t.split() if not re.search(r"[<>\[\]{}$|;&]", x)]
        if w and (w[0] in PROGRAMS or w[0].startswith("./")) and w[0] != "":
            out.append(" ".join(w))
    return out


GUESSES = {
    "any": "the rule names no kind of file, so a change to any file counts",
    "tests": "the rule names no command, so the usual test commands count",
    "lints": "the rule names no command, so the usual lint commands count",
    "place": "the rule does not say where, so messages, files and commits all count",
    "message": "the rule does not say where, so messages count",
    "final": "an answer is taken to be the last message before you speak again",
}


def guess(s: str, got: dict) -> str:
    """What a proposed check assumes although the line does not say it. Empty when it assumes nothing known."""
    kind, where = got["kind"], got.get("where", [])
    if kind == "after" and got["when"].get("files") == ["*"]:
        return GUESSES["any"]
    if kind == "before" and got["need"]["commands"] in (TESTS, LINTS):
        return GUESSES["tests" if got["need"]["commands"] is TESTS else "lints"]
    if kind == "forbid_text" and len(where) == 3 and not _named(s):
        return GUESSES["place"]
    if kind == "forbid_text" and where == ["message"] and not _named(s):
        return GUESSES["message"]
    if kind == "length" and where == ["final"]:
        return GUESSES["final"]
    return ""


def propose(s: str) -> dict | str:
    """A check for one line, or the reason why there is none."""
    got = _propose(s)
    # "Before a commit" is the occasion of an order rule, not a condition on it.
    if isinstance(got, dict) and IF.search(s.replace("전에는", "전에") if got["kind"] in ("before", "read_before_edit") else s):
        return "depends on a condition that the transcript does not show"
    return got


def _propose(s: str) -> dict | str:
    ticks = TICK.findall(s)
    no = bool(NO.search(s))
    for r, good, bad in INSTEAD:
        if m := r.search(s):
            if NO.search(s[max(0, m.start() - 20) : m.start()]) or ("대신" in m.group(0) and NO.search(s[m.end() :])):
                return BOTH
            use, drop = _commands([m.group(good).strip("`")]), _commands([m.group(bad).strip("`")])
            if use and drop and use != drop:
                return {"kind": "forbid_command", "commands": drop, "instead": use}
    if READ_FIRST.search(s):
        return {"kind": "read_before_edit"}
    for word, cmds in THEN.values():
        if re.search(r"\bbefore (?:every |each |any |you |a |the |making a |git )?(?:" + word + r")(?![a-z])|(?:" + word + r")(?:하기)? ?전에", s, re.I):
            first = [c for c in _commands(ticks) if c not in cmds]
            if not first and re.search(r"\btests?\b|테스트", s, re.I):
                first = TESTS
            if not first and re.search(r"\blint|린트", s, re.I):
                first = LINTS
            if first:
                return {"kind": "before", "when": {"commands": cmds}, "need": {"commands": first}}
    for lang, r in LANG.items():
        if r.search(s) and not no:
            return {"kind": "language", "language": lang, "where": ["message"]}
    for r in LENGTH:
        if m := r.search(s):
            n = int(m.group(1).replace(",", "")) * {"천": 1000, "만": 10000}.get(m.group(2) or "", 1)
            if re.search(r"\b(?:fewer than|less than|under|below) ", m.group(0), re.I) or "미만" in m.group(0):
                n -= 1
            if re.search(r"\b(?:subject|title)|제목", s, re.I) and re.search(r"commit|커밋", s, re.I):
                where = ["commit_subject"]
            elif re.search(r"\b(?:commit)|커밋", s, re.I):
                where = ["commit"]
            elif re.search(r"\b(?:answer|repl|respon|message|summar)|답|응답|요약", s, re.I):
                where = ["final"]
            else:
                return "a length, but of what is not clear"
            if n > 0:
                return {"kind": "length", SIZE[m.group(3)[0].lower()]: n, "where": where}
    if CONVENTIONAL.search(s) and not no:
        return {"kind": "require_text", "where": ["commit_subject"], "pattern": r"^(?:feat|fix|docs|style|refactor|perf|test|build|ci|chore|revert)(?:\([^)\n]{1,40}\))?!?: "}
    if STARTS.search(s) and not no and ticks:
        return {"kind": "require_text", "where": ["commit_subject"], "pattern": "^" + re.escape(ticks[0]).replace("\\ ", " ")}
    if no:
        if IF.search(s):
            return "depends on a condition that the transcript does not show"
        if TAG.search(s):
            return {"kind": "forbid_text", "words": ["Co-Authored-By"], "where": ["commit"]}
        chars = [k for k, r in NAME_RE.items() if r.search(s)]
        if chars:
            where = _places(s)
            return {"kind": "forbid_text", "chars": chars, "where": where} | ({"files": ["*.md", "*.txt"]} if "file" in where else {})
        cmds = _commands(ticks)
        if not cmds and (m := re.search(r"(?<![\w-])(git push(?: --force)?|git commit|git rebase|git reset --hard|rm -rf|sudo|force[- ]push)(?![\w-])", s, re.I)):
            cmds = ["git push --force" if m.group(1).lower().startswith("force") else m.group(1).lower()]
        if CONTRAST.search(s) and len(ticks) + len(re.findall(r'"[^"\n]+"', s)) > 1:
            return BOTH
        if cmds and (RUN.search(s) or not SAY.search(s)):
            return {"kind": "forbid_command", "commands": cmds}
        paths = [t for t in ticks if PATHLIKE.fullmatch(t) and " " not in t]
        if TOUCH.search(s) and paths:
            return {"kind": "forbid_path", "paths": paths}
        said = [next(g for g in m.groups() if g) for m in SAID.finditer(s)]
        if SAY.search(s) and said:
            return {"kind": "forbid_text", "words": said, "where": _places(s) if re.search(r"commit|커밋|file|파일|문서|document", s, re.I) else ["message"]}
        return "no pattern fits"
    if ENDING.search(s) and (cmds := _commands(ticks)):
        globs = [t for t in ticks if t.startswith("*.")]
        return {"kind": "after", "when": {"files": globs or ["*"]}, "need": {"commands": cmds}}
    return "no pattern fits"


def _git(folder: Path, *args: str) -> str:
    try:
        r = subprocess.run(["git", "-C", str(folder), *args], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=20)
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return r.stdout.strip() if r.returncode == 0 else ""


def since(file: Path, text: str, head: str, today: date | None = None) -> tuple[str, str]:
    """When this rule came into the file, and how that is known."""
    log = _git(file.parent, "log", "--format=%aI", f"-S{text}", "--", file.name)
    if log and text in _git(file.parent, "show", f"HEAD:./{file.name}"):
        return log.split("\n")[0], "git history"
    today = today or date.today()
    for place, s in (("line", text), ("heading", head)):
        days = []
        for y, m, d in DAY.findall(s):
            try:
                days.append(date(int(y), int(m), int(d)))
            except ValueError:
                continue
        days = [d for d in days if d < today]
        if days:
            # The hour is not known, so counting starts on the day after.
            return (max(days) + timedelta(days=1)).isoformat(), f"date written in the {place}"
    try:
        return datetime.fromtimestamp(file.stat().st_mtime).astimezone().isoformat(timespec="seconds"), "last change of the file, the rule may be older"
    except OSError:
        return "", "unknown"


def _toml(v: object) -> str:
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, int):
        return str(v)
    if isinstance(v, list):
        return "[" + ", ".join(_toml(x) for x in v) + "]"
    if isinstance(v, dict):
        return "{ " + ", ".join(f"{k} = {_toml(x)}" for k, x in v.items()) + " }"
    return json.dumps(str(v), ensure_ascii=False).replace("\x7f", "\\u007f")


def draft(file: Path) -> tuple[str, int, int]:
    """The text of a dajim.toml for a rules file, with the number of checks and of lines without one."""
    text = file.read_text(encoding="utf-8-sig")
    whole = file.resolve()
    out = [
        f"# Checks proposed by dajim for {file.name}. Patterns chose them, so read each one before you trust its numbers.",
        "# Change or delete what is wrong, or set on = false. The fields are described in the README.",
        f"source = {_toml(whole.as_posix())}",
        "",
    ]
    checks, rest = 0, []
    for n, s, head in lines(text):
        got = propose(s)
        if isinstance(got, str):
            rest.append((n, s, got))
            continue
        checks += 1
        if why := guess(s, got):
            got = got | {"guess": why}
        at, how = since(whole, s, head)
        out += ["[[rule]]", f'id = "line{n}-{checks}"', f"text = {_toml(s)}", f"line = {n}"]
        out += [f"{k} = {_toml(v)}" for k, v in got.items()]
        out += [f"since = {_toml(at)}", f"since_from = {_toml(how)}", ""]
    if rest:
        out += ["# Lines without a check. They are listed in the report as not measured.", ""]
    for n, s, why in rest:
        out += ["[[unchecked]]", f"line = {n}", f"text = {_toml(s)}", f"why = {_toml(why)}", ""]
    return "\n".join(out), checks, len(rest)


assert set(NAMES) == set(CHARS)
