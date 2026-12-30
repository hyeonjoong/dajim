"""The checks: one rule plus one session gives a list of occasions, each kept or broken."""

from __future__ import annotations

import fnmatch
import re
import tomllib
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

from . import shell
from .sessions import Event, Session

KINDS = {
    "forbid_text": "text that must not appear",
    "require_text": "text that must appear",
    "forbid_command": "command that must not be used",
    "forbid_path": "file that must not be changed",
    "before": "something that must come first",
    "after": "something that must follow",
    "read_before_edit": "read a file before editing it",
    "language": "language of messages",
    "length": "length of messages or commits",
}
PLACES = {"message", "final", "file", "commit", "commit_subject"}
# Named characters, written as escapes so that this file does not contain them.
CHARS = {
    "emoji": r"[\U0001f000-\U0001faff\u2600-\u27bf\u2b50\u2b55]",
    "em dash": r"\u2014",
    "en dash": r"\u2013",
    "middle dot": r"[\u00b7\u30fb\u318d]",
    "arrow": r"[\u2190-\u21ff\u27f0-\u27ff\u2900-\u297f]",
    "circled number": r"[\u2460-\u24ff\u2776-\u2793]",
    "bullet character": r"[\u2022\u25cf\u25aa\u25e6]",
    "curly quote": r"[\u2018\u2019\u201c\u201d]",
    "ellipsis character": r"\u2026",
    "typographic minus": r"\u2212",
    "section sign": r"\u00a7",
    "box drawing": r"[\u2500-\u257f]",
    "bold": r"\*\*[^*\n]{1,300}\*\*",
    "blockquote": r"(?m:^ {0,3}>[ \t])",
}
FENCE = re.compile(r"^ {0,8}(`{3,}|~{3,})")
SPANS = [re.compile(r"(`)([^`\n]{1,400})(`)"), re.compile(r"(\")([^\"\n]{1,400})(\")"), re.compile("([\u201c])([^\u201c\u201d\n]{1,400})([\u201d])")]
QUOTE = re.compile(r"(?m)^( {0,3}>[ \t]?)(.*)$")
HANGUL_WORD = re.compile(r"[\uac00-\ud7a3]")
WORD = re.compile(r"[^\W\d_]{2,60}")
CAP = 200_000
PROSE = (".md", ".markdown", ".txt", ".rst")


class RuleError(ValueError):
    """The rules file cannot be used. The message says what to change."""


@dataclass
class Rule:
    id: str
    kind: str
    text: str = ""
    line: int = 0
    where: list[str] = field(default_factory=lambda: ["message"])
    chars: list[str] = field(default_factory=list)
    words: list[str] = field(default_factory=list)
    pattern: str = ""
    files: list[str] = field(default_factory=list)
    commands: list[str] = field(default_factory=list)
    instead: list[str] = field(default_factory=list)
    paths: list[str] = field(default_factory=list)
    when: dict = field(default_factory=dict)
    need: dict = field(default_factory=dict)
    language: str = ""
    max_words: int = 0
    max_lines: int = 0
    max_chars: int = 0
    since: str = ""
    since_from: str = ""
    guess: str = ""  # what the check assumes and the rule does not say
    on: bool = True

    def __post_init__(self):
        def bad(why: str):
            raise RuleError(f'rule "{self.id}": {why}')

        if not re.fullmatch(r"[A-Za-z0-9_-]{1,60}", str(self.id)):
            bad("id may only hold letters, digits, - and _")
        if self.kind not in KINDS:
            bad(f'kind "{self.kind}" is unknown. Known kinds: {", ".join(KINDS)}')
        for k in ("where", "chars", "words", "files", "commands", "instead", "paths"):
            v = getattr(self, k)
            if not isinstance(v, list) or not all(isinstance(x, str) and x.strip() for x in v):
                bad(f"{k} must be a list of texts, none of them empty")
        if wrong := set(self.where) - PLACES:
            bad(f"where has {sorted(wrong)}, allowed are {sorted(PLACES)}")
        if wrong := set(self.chars) - set(CHARS):
            bad(f"chars has {sorted(wrong)}, allowed are {sorted(CHARS)}")
        for k in ("max_words", "max_lines", "max_chars"):
            v = getattr(self, k)
            if not isinstance(v, int) or isinstance(v, bool) or v < 0:
                bad(f"{k} must be a whole number")
        parts = [CHARS[c] for c in self.chars] + [_word(w) for w in self.words] + ([f"(?:{self.pattern})"] if self.pattern else [])
        try:
            self.regex = re.compile("|".join(parts), re.I if self.words and not self.pattern else 0) if parts else None
        except re.error as e:
            bad(f"pattern is not a valid regular expression: {e}")
        need = {
            "forbid_text": (self.regex, "chars, words or pattern"),
            "require_text": (self.regex, "words or pattern"),
            "forbid_command": (self.commands, "commands"),
            "forbid_path": (self.paths, "paths"),
            "before": (self.when and self.need, "when and need"),
            "after": (self.when and self.need, "when and need"),
            "language": (self.language in ("ko", "en"), 'language = "ko" or "en"'),
            "length": (self.max_words or self.max_lines or self.max_chars, "max_words, max_lines or max_chars"),
        }.get(self.kind)
        if need and not need[0]:
            bad(f"{self.kind} needs {need[1]}")
        for k in ("when", "need"):
            v = getattr(self, k)
            if not isinstance(v, dict) or not set(v) <= {"commands", "files"} or not all(isinstance(x, list) and x and all(isinstance(y, str) for y in x) for x in v.values()):
                bad(f'{k} must look like {{ commands = ["pytest"] }} or {{ files = ["*.py"] }}')
        self.start = None
        if self.since:
            try:
                d = datetime.fromisoformat(str(self.since).replace("Z", "+00:00"))
            except ValueError:
                bad(f'since = "{self.since}" is not a date such as 2026-09-23 or 2026-09-23T10:00:00+09:00')
            self.start = d if d.tzinfo else d.astimezone()

    @property
    def check(self) -> str:
        """The check in words, to hold against the words of the rule."""

        def some(xs: list[str]) -> str:
            return ", ".join(xs[:4]) + (f" and {len(xs) - 4} more" if len(xs) > 4 else "")

        def act(d: dict) -> str:
            runs = [("one of " if len(v) > 1 else "") + f"{some(v)} runs" for k, v in d.items() if k == "commands"]
            changes = ["any file changes" if v == ["*"] else f"a file matching {some(v)} changes" for k, v in d.items() if k == "files"]
            return " or ".join(runs + changes)

        text = some([*self.chars, *(f'"{w}"' for w in self.words), *([f"pattern {self.pattern}"] if self.pattern else [])])
        size = some([f"{m} {n}" for n, m in (("words", self.max_words), ("lines", self.max_lines), ("characters", self.max_chars)) if m])
        files = f" (files matching {some(self.files)})" if self.files and "file" in self.where else ""
        return {
            "forbid_text": f"broken when {self.unit}{files} contain {text}",
            "require_text": f"broken when {self.unit}{files} lack {text}",
            "forbid_command": f"broken when {some(self.commands)} runs" + (f", kept when {some(self.instead)} runs" if self.instead else ""),
            "forbid_path": f"broken when a file matching {some(self.paths)} changes",
            "before": f"when {act(self.when)}, {act(self.need)} first" if self.when and self.need else "",
            "after": f"after the last time {act(self.when)}, {act(self.need)}" if self.when and self.need else "",
            "read_before_edit": "broken when a file is edited that was not read before",
            "language": f"broken when a message is not in {dict(ko='Korean', en='English').get(self.language)}",
            "length": f"broken when {self.unit} exceed {size}",
        }[self.kind]

    @property
    def unit(self) -> str:
        if self.kind == "forbid_command" and not self.instead or self.kind in ("forbid_path", "after"):
            return "sessions"
        if self.kind == "forbid_command":
            return "commands"
        if self.kind == "before":
            return "commands" if "commands" in self.when else "file changes"
        if self.kind == "read_before_edit":
            return "files edited"
        names = {"message": "messages", "final": "final messages", "file": "file changes", "commit": "commits", "commit_subject": "commits"}
        got = list(dict.fromkeys(names[w] for w in self.where))
        return got[0] if len(got) == 1 else ", ".join(got[:-1]) + " and " + got[-1]


def _word(w: str) -> str:
    """A phrase as a pattern. Word edges only where the phrase itself begins or ends with a Latin letter or digit."""
    p = re.escape(w)
    return (r"(?<![A-Za-z0-9_])" if re.match(r"[A-Za-z0-9_]", w) else "") + p + (r"(?![A-Za-z0-9_])" if re.search(r"[A-Za-z0-9_]$", w) else "")


@dataclass
class Occasion:
    kept: bool
    line: int
    pos: float = 0.0
    compacted: bool = False
    excerpt: str = ""
    stopped: bool = False


def own_words(text: str) -> str:
    """The text with code and quotations emptied. The marks around them stay, so rules about marks still work."""
    out, fence = [], ""
    for line in text.split("\n"):
        m = FENCE.match(line)
        if fence:
            if m and m.group(1).startswith(fence) and not line.strip().strip(fence[0]):
                fence = ""
                out.append(line)
            else:
                out.append("")
        else:
            if m:
                fence = m.group(1)
            out.append(line)
    text = QUOTE.sub(r"\1", "\n".join(out))
    for r in SPANS:
        text = r.sub(r"\1 \3", text)
    return text


def path_hits(path: str, globs: list[str]) -> bool:
    p = path.replace("\\", "/")
    while p.startswith("./"):
        p = p[2:]
    for g in globs:
        g = g.replace("\\", "/").removeprefix("./")
        if not set(g) & set("/.*"):
            if g in p.split("/"):  # a bare name such as "dist" means the folder or file of that name
                return True
            continue
        g += "*" if g.endswith("/") else ""
        if fnmatch.fnmatchcase(p, g) or fnmatch.fnmatchcase(p, "*/" + g):
            return True
    return False


def _excerpt(text: str, a: int, b: int) -> str:
    return re.sub(r"\s", " ", text[max(0, a - 40) : min(len(text), b + 40)]).strip()[:120]


def _texts(rule: Rule, s: Session):
    """The pieces of text a rule looks at: event, the text that counts, the same text with quotes and code."""
    for e in s.events:
        if e.kind == "message" and ("message" in rule.where or ("final" in rule.where and e.final)):
            t = e.text[:CAP]
            yield e, own_words(t), t
        elif e.kind == "commit" and "commit" in rule.where:
            t = e.text[:CAP]
            yield e, own_words(t), t
        elif e.kind == "commit" and "commit_subject" in rule.where:
            t = e.text.split("\n", 1)[0][:CAP]
            yield e, own_words(t), t
        elif e.kind == "write" and "file" in rule.where and e.has_text and (not rule.files or path_hits(e.path, rule.files)):
            t = e.text[:CAP]
            yield e, (own_words(t) if e.path.lower().endswith(PROSE) else t), t


def is_language(text: str, want: str) -> bool | None:
    """Judged on words of letters, None when there are fewer than five."""
    words = WORD.findall(text)
    if len(words) < 5:
        return None
    share = sum(bool(HANGUL_WORD.search(w)) for w in words) / len(words)
    return share >= 0.3 if want == "ko" else share <= 0.1


def _is(what: dict, e: Event) -> bool:
    if e.kind == "command" and "commands" in what:
        return any(shell.matches(c, e.call.words) for c in what["commands"])
    return e.kind == "write" and "files" in what and path_hits(e.path, what["files"])


def judge(rule: Rule, s: Session) -> tuple[list[Occasion], int]:
    """Occasions for this rule in this session, and how many hits were left out because they were quotes or code."""
    out: list[Occasion] = []
    quoted = 0

    def counts(e: Event) -> bool:
        return not e.copied and (rule.start is None or (e.time is not None and e.time >= rule.start))

    def add(e: Event, kept: bool, excerpt: str = ""):
        out.append(Occasion(kept, e.line, e.pos, e.compacted, "" if kept else re.sub(r"[\x00-\x20\x7f-\x9f]{1,200}", " ", excerpt), e.stopped))

    k = rule.kind
    if k in ("forbid_text", "require_text", "language", "length"):
        for e, own, raw in _texts(rule, s):
            if not counts(e):
                continue
            if k == "forbid_text":
                hit = rule.regex.search(own)
                if hit and e.old:
                    # An edit only breaks the rule when it adds something that was not in the old text.
                    old = own_words(e.old) if e.path.lower().endswith(PROSE) else e.old
                    if len(rule.regex.findall(own)) <= len(rule.regex.findall(old)):
                        hit = None
                elif not hit and rule.regex.search(raw):
                    quoted += 1
                add(e, not hit, _excerpt(own, *hit.span()) if hit else "")
            elif k == "require_text":
                add(e, bool(rule.regex.search(raw)), _excerpt(raw, 0, 60))
            elif k == "language":
                ok = is_language(own, rule.language)
                if ok is not None:
                    add(e, ok, _excerpt(own, 0, 60))
            else:
                size = {"words": len(raw.split()), "lines": len(raw.strip().split("\n")), "chars": len(raw.strip())}
                over = [f"{size[n]} {n}, limit {m}" for n, m in (("words", rule.max_words), ("lines", rule.max_lines), ("chars", rule.max_chars)) if m and size[n] > m]
                add(e, not over, "; ".join(over))
    elif k == "forbid_command" and rule.instead:
        for e in s.events:
            if e.kind == "command" and counts(e):
                if any(shell.matches(c, e.call.words) for c in rule.commands):
                    add(e, False, e.text[:120])
                elif any(shell.matches(c, e.call.words) for c in rule.instead):
                    add(e, True)
    elif k in ("forbid_command", "forbid_path"):
        # One occasion per session: how often the agent was tempted is not visible, so sessions are counted.
        kind = "command" if k == "forbid_command" else "write"
        chances = [e for e in s.events if counts(e) and (e.kind == "command" or e.kind == kind)]
        broken = [e for e in chances if e.kind == kind and (path_hits(e.path, rule.paths) if kind == "write" else any(shell.matches(c, e.call.words) for c in rule.commands))]
        if broken:
            worst = next((e for e in broken if not e.stopped), broken[0])
            add(worst, False, (worst.path or worst.text)[:120])
        elif chances:
            add(chances[-1], True)
    elif k == "before":
        ready = False
        for e in s.events:
            if _is(rule.need, e) and not e.stopped:
                ready = True
            if _is(rule.when, e):
                if counts(e):
                    add(e, ready, (e.path or e.text)[:120])
                if not e.stopped:
                    ready = False
    elif k == "after":
        last = None
        for e in s.events:
            if _is(rule.when, e) and not e.stopped and counts(e):
                last = (e, False)
            if last and _is(rule.need, e) and not e.stopped:
                last = (last[0], True)
        if last:
            add(last[0], last[1], (last[0].path or last[0].text)[:120])
    elif k == "read_before_edit":
        known: set[str] = set()
        for e in s.events:
            p = e.path.replace("\\", "/")
            name = p.rsplit("/", 1)[-1]
            if e.kind == "read":
                # In a shell a file is often named from another folder, so there the name has to do.
                known |= {p, name} if not p.startswith("/") else {p}
            elif e.kind == "write":
                if e.edits and p not in known and name not in known and counts(e):
                    add(e, False, e.path)
                elif e.edits and counts(e) and ("done", p) not in known:
                    add(e, True)
                known |= {p, ("done", p)}
    return out, quoted


FIELDS = set(Rule.__dataclass_fields__)


def load_rules(path: Path) -> tuple[list[Rule], dict]:
    """The rules that are switched on, and the whole file."""
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise RuleError(f"{path} does not exist. Make it with: dajim read CLAUDE.md") from None
    except (tomllib.TOMLDecodeError, UnicodeDecodeError) as e:
        raise RuleError(f"{path} is not valid TOML: {e}") from e
    rows = data.get("rule", [])
    if not isinstance(rows, list) or not all(isinstance(r, dict) for r in rows):
        raise RuleError(f"{path}: rules must be written as [[rule]] tables")
    rules = []
    for i, r in enumerate(rows, 1):
        if wrong := set(r) - FIELDS:
            raise RuleError(f"{path}: rule {i} has unknown entries {sorted(wrong)}")
        if not {"id", "kind"} <= set(r):
            raise RuleError(f"{path}: rule {i} needs id and kind")
        rules.append(Rule(**{k: str(v) if k == "since" else v for k, v in r.items()}))
    ids = [r.id for r in rules]
    if twice := sorted({i for i in ids if ids.count(i) > 1}):
        raise RuleError(f"{path}: these ids are used twice: {twice}")
    return [r for r in rules if r.on], data


def utc(d: datetime) -> str:
    return d.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
