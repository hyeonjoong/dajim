"""Read a shell line well enough to know which programs it starts, what it commits and which files it writes."""

from __future__ import annotations

import re
from dataclasses import dataclass, field

HEREDOC = re.compile(r"<<-?[ \t]{0,9}(['\"]?)([A-Za-z_]\w{0,60})\1")
MARK = re.compile("\x00(\\d{1,6})\x00")
ASSIGN = re.compile(r"[A-Za-z_]\w{0,100}=")
LIMIT = 200_000
# Programs that start another program, with the options of theirs that take a value.
WRAPPERS = {"sudo": {"-u", "-g"}, "env": {"-u"}, "xargs": {"-n", "-I", "-P", "-L"}, "nice": {"-n"}, "timeout": {"-s", "-k"}}
WRAPPERS |= {w: set() for w in ("time", "nohup", "command", "exec", "npx", "bunx")}
RUNNERS = {("uv", "run"), ("poetry", "run"), ("pipenv", "run"), ("pnpm", "exec"), ("npm", "exec"), ("yarn", "exec"), ("bundle", "exec"), ("python", "-m"), ("python3", "-m")}
GIT_VALUE = {"-C", "-c", "--git-dir", "--work-tree"}


@dataclass
class Call:
    """One program start: its words, and the files its output goes to."""

    words: list[str]
    outputs: list[str] = field(default_factory=list)
    bodies: list[str] = field(default_factory=list)


def _mark(line: str, number: int) -> str:
    return HEREDOC.sub(lambda m: f"\x00{number}\x00", line, count=1)


def _lift_heredocs(text: str) -> tuple[str, list[str]]:
    """Take heredoc bodies out, so that text in them is never read as a command."""
    if "<<" not in text:
        return text, []
    out, bodies, lines, i = [], [], text.split("\n"), 0
    while i < len(lines):
        line = lines[i]
        i += 1
        ends = [m.group(2) for m in HEREDOC.finditer(line)] if "<<<" not in line else []
        for end in ends[:20]:
            body = []
            while i < len(lines) and lines[i].strip() != end:
                body.append(lines[i])
                i += 1
            i += 1
            line = _mark(line, len(bodies))
            bodies.append("\n".join(body))
        out.append(line)
    return "\n".join(out), bodies


def _inside(text: str, i: int) -> int:
    """Index of the parenthesis that closes the one before i."""
    depth = 1
    while i < len(text):
        c = text[i]
        if c == "\\":
            i += 1
        elif c == "(":
            depth += 1
        elif c == ")":
            depth -= 1
            if not depth:
                return i
        i += 1
    return len(text)


def calls(text: str, _depth: int = 0) -> list[Call]:
    """Every program start in the order it is written, with those inside $(...) and bash -c before the outer one."""
    text, bodies = _lift_heredocs(text[:LIMIT].replace("\x00", ""))
    return _calls(text, bodies, _depth)


def _calls(text: str, bodies: list[str], depth: int) -> list[Call]:
    out: list[Call] = []
    call, word, started, target = Call([]), [], False, False

    def end_word():
        nonlocal word, started, target
        if started:
            w = "".join(word)
            marks = [int(n) for n in MARK.findall(w)]
            if target:
                call.outputs.append(w)
            elif marks and MARK.fullmatch(w):
                call.bodies += [bodies[n] for n in marks if n < len(bodies)]
            else:
                call.words.append(MARK.sub(lambda m: "\x00" + m.group(1) + "\x00", w))
            target = False
        word, started = [], False

    def end_call():
        nonlocal call, target
        end_word()
        target = False
        if call.words or call.outputs:
            out.append(call)
        call = Call([])

    def nested(inner: str):
        if depth < 4:
            out.extend(_calls(inner, bodies, depth + 1))

    i, n = 0, len(text)
    while i < n:
        c = text[i]
        if c == "'":
            j = text.find("'", i + 1)
            j = n if j < 0 else j
            word.append(text[i + 1 : j])
            started, i = True, j + 1
        elif c == '"':
            started, i = True, i + 1
            while i < n and text[i] != '"':
                if text[i] == "\\" and i + 1 < n:
                    word.append(text[i + 1] if text[i + 1] in '"\\$`\n' else text[i : i + 2])
                    i += 2
                elif text.startswith("$(", i):
                    j = _inside(text, i + 2)
                    nested(text[i + 2 : j])
                    word.append(text[i : j + 1])
                    i = j + 1
                else:
                    word.append(text[i])
                    i += 1
            i += 1
        elif c == "\\":
            if i + 1 < n and text[i + 1] != "\n":
                word.append(text[i + 1])
                started = True
            i += 2
        elif text.startswith("$(", i):
            j = _inside(text, i + 2)
            nested(text[i + 2 : j])
            word.append(text[i : j + 1])
            started, i = True, j + 1
        elif c == "\x00":
            j = text.find("\x00", i + 1)
            end_word()
            word.append(text[i : j + 1])
            started, i = True, j + 1
            end_word()
        elif c == "#" and not started:
            j = text.find("\n", i)
            i = n if j < 0 else j
        elif c == ">":
            if started and "".join(word).isdigit():
                word, started = [], False
            end_word()
            i += 1
            if i < n and text[i] in ">|":
                i += 1
            if i < n and text[i] == "&":
                i += 1
                while i < n and (text[i].isdigit() or text[i] == "-"):
                    i += 1
            else:
                target = True
        elif c == "&" and text.startswith("&>", i):
            end_word()
            i += 2
            target = True
        elif c in ";|&\n()":
            end_call()
            i += 1
        elif c in " \t":
            end_word()
            i += 1
        else:
            word.append(c)
            started = True
            i += 1
    end_call()
    final = []
    for x in out:
        w = x.words
        if len(w) > 2 and w[0].rsplit("/", 1)[-1] in ("bash", "sh", "zsh") and w[1] in ("-c", "-lc") and depth < 4:
            final.extend(_calls(w[2], bodies, depth + 1))
        final.append(x)
    for x in final:
        x.words = [MARK.sub(lambda m: bodies[int(m.group(1))] if int(m.group(1)) < len(bodies) else "", w) for w in x.words] if depth == 0 else x.words
    return final


def forms(words: list[str]) -> list[list[str]]:
    """The command as written, and what is left after sudo, env, timeout, uv run and the like."""
    out, w = [], list(words)
    while w:
        if ASSIGN.match(w[0]) or w[0] in ("then", "do", "else", "if", "while", "!", "{"):
            w = w[1:]
            continue
        w[0] = w[0].rsplit("/", 1)[-1]
        if w[0] == "git":
            i = 1
            while i < len(w) and w[i].startswith("-"):
                i += 2 if w[i] in GIT_VALUE else 1
            w = ["git", *w[i:]]
        out.append(w)
        if w[0] == "command" and len(w) > 1 and w[1] in ("-v", "-V"):
            break  # only asks whether the program exists
        if w[0] in WRAPPERS:
            takes, i = WRAPPERS[w[0]], 1
            while i < len(w) and w[i].startswith("-"):
                i += 2 if w[i] in takes else 1
            w = w[i + 1 :] if w[0] == "timeout" else w[i:]
        elif tuple(w[:2]) in RUNNERS:
            w = w[2:]
        else:
            break
    return out


def _has_flag(flag: str, args: list[str]) -> bool:
    if flag.startswith("--"):
        return any(a == flag or a.startswith(flag + "=") for a in args)
    short = {c for a in args if len(a) > 1 and a[0] == "-" and a[1] != "-" for c in a[1:]}
    return set(flag[1:]) <= short


def matches(spec: str, words: list[str]) -> bool:
    """Whether a command is an instance of a spec such as "git push --force" or "rm -rf"."""
    want = spec.split()
    if not want:
        return False
    for w in forms(words):
        if w[0] != want[0]:
            continue
        plain = [a for a in w[1:] if not a.startswith("-")]
        need = [a for a in want[1:] if not a.startswith("-")]
        flags = [a for a in want[1:] if a.startswith("-")]
        if plain[: len(need)] != need:
            continue
        push = w[:2] == ["git", "push"]
        if all(_has_flag(f, w) or (push and f in ("--force", "-f") and (_has_flag("-f", w) or _has_flag("--force", w))) for f in flags):
            return True
    return False


def commit_message(call: Call) -> str | None:
    """The message of a git commit given with -m or on standard input, or None."""
    for w in forms(call.words):
        if w[:2] != ["git", "commit"]:
            continue
        parts, i = [], 2
        while i < len(w):
            a = w[i]
            if a == "--message" or (re.fullmatch(r"-[a-zA-Z]*m", a) and not a.startswith("--")):
                parts.append(w[i + 1] if i + 1 < len(w) else "")
                i += 1
            elif a.startswith("--message="):
                parts.append(a[10:])
            i += 1
        if parts:
            # "$(cat <<EOF ... EOF)" has been filled in as "$(cat BODY\n)".
            clean = [m.group(1) if (m := re.fullmatch(r"\$\(cat (.*)\)", p.strip(), re.S)) else p for p in parts]
            return "\n\n".join(p.strip() for p in clean)
        return "\n".join(call.bodies).strip() or None
    return None


def written(call: Call) -> list[tuple[str, str | None]]:
    """Files this command plainly writes or removes, with the new text when it is in the line."""
    body = "\n".join(call.bodies) if call.bodies else None
    out = [(p, body) for p in call.outputs if p and not p.startswith("/dev/")]
    for w in forms(call.words):
        args = [a for a in w[1:] if not a.startswith("-")]
        if w[0] in ("rm", "touch", "truncate"):
            out += [(a, None) for a in args]
        elif w[0] == "tee":
            out += [(a, body) for a in args]
        elif w[0] == "mv":
            out += [(a, None) for a in args]
        elif w[0] == "cp" and args:
            out.append((args[-1], None))
        elif w[0] == "sed" and any(a.startswith("-i") or a == "--in-place" for a in w[1:]):
            out += [(a, None) for a in args[1:]]
    return out
