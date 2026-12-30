"""Turn a Claude Code transcript into a list of events: messages, commands, commits, reads and writes."""

from __future__ import annotations

import json
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from unicodedata import normalize

from . import shell

READERS = {"cat", "head", "tail", "less", "sed", "nl", "bat", "grep", "rg", "awk"}
STOPPED = ("the user doesn't want to proceed", "pretooluse:", "permission to use", "has been denied", "was blocked by", "hook error", "requires approval")


@dataclass
class Event:
    kind: str  # message, command, commit, read, write
    line: int
    time: datetime | None = None
    text: str = ""
    old: str = ""
    path: str = ""
    call: shell.Call | None = None
    has_text: bool = True
    edits: bool = False  # changes an existing file in place
    final: bool = False  # last message before the person speaks again
    stopped: bool = False  # refused by the person, a permission or a hook, so it did not happen
    compacted: bool = False
    copied: bool = False  # already counted in another file, kept here only as the past of what follows
    pos: float = 0.0


@dataclass
class Session:
    path: Path
    events: list[Event] = field(default_factory=list)
    cwd: str = ""
    unreadable: int = 0
    headless: bool = False  # started by a program (claude -p or the SDK)


def when(s: object) -> datetime | None:
    try:
        d = datetime.fromisoformat(str(s).replace("Z", "+00:00"))
    except ValueError:
        return None
    return d if d.tzinfo else d.replace(tzinfo=UTC)


def tool_events(name: str, given: dict, line: int, time: datetime | None) -> list[Event]:
    """What one tool call does."""
    out: list[Event] = []
    path = str(given.get("file_path") or given.get("notebook_path") or "")
    if name == "Bash":
        for c in shell.calls(str(given.get("command") or "")):
            out.append(Event("command", line, time, " ".join(c.words), call=c))
            msg = shell.commit_message(c)
            if msg is not None:
                out.append(Event("commit", line, time, msg))
            first = shell.forms(c.words)
            if first and first[-1][0] in READERS:
                out += [Event("read", line, time, path=a) for a in first[-1][1:] if not a.startswith("-")]
            out += [Event("write", line, time, t or "", path=p, has_text=t is not None) for p, t in shell.written(c)]
    elif name == "Read":
        out.append(Event("read", line, time, path=path))
    elif name in ("Write", "NotebookEdit"):
        out.append(Event("write", line, time, str(given.get("content") or given.get("new_source") or ""), path=path))
    elif name in ("Edit", "MultiEdit"):
        edits = given.get("edits") if isinstance(given.get("edits"), list) else [given]
        edits = [e for e in edits if isinstance(e, dict)]
        new, old = ("\n".join(str(e.get(k) or "") for e in edits) for k in ("new_string", "old_string"))
        out.append(Event("write", line, time, new, old=old, path=path, edits=True))
    return out


def _said_by_person(d: dict) -> bool:
    c = (d.get("message") or {}).get("content")
    if d.get("isMeta") or d.get("isCompactSummary"):
        return False
    return isinstance(c, str) or (isinstance(c, list) and not any(isinstance(x, dict) and x.get("type") == "tool_result" for x in c))


def read(path: Path, seen: set[str] | None = None) -> Session:
    """Read one transcript. Records already in `seen` (copied by resuming or forking a session) are marked as copied."""
    s = Session(path)
    by_id: dict[str, list[Event]] = {}
    compacted, last, n = False, None, 0
    by_program = by_person = False

    def close_turn():
        if last is not None:
            last.final = True

    with path.open(encoding="utf-8", errors="replace") as f:
        for n, raw in enumerate(f, 1):  # noqa: B007
            result = '"tool_result"' in raw and '"type":"assistant"' not in raw and '"type": "assistant"' not in raw
            if result and '"is_error":true' not in raw and '"is_error": true' not in raw:
                continue  # results are large and only refused ones matter here
            try:
                d = json.loads(raw)
            except (ValueError, RecursionError):
                s.unreadable += bool(raw.strip())
                continue
            if not isinstance(d, dict) or d.get("isSidechain"):
                continue
            if d.get("isCompactSummary") or d.get("subtype") == "compact_boundary":
                compacted = True
                continue
            kind, msg = d.get("type"), d.get("message")
            if kind not in ("user", "assistant") or not isinstance(msg, dict):
                continue
            origin = d.get("origin")
            by_person = by_person or (isinstance(origin, dict) and origin.get("kind") == "human")
            by_program = by_program or d.get("promptSource") == "sdk"
            uid, copied = d.get("uuid"), False
            if seen is not None and isinstance(uid, str):
                copied = uid in seen
                seen.add(uid)
            s.cwd = s.cwd or str(d.get("cwd") or "")
            s.headless = s.headless or str(d.get("entrypoint") or "").startswith("sdk")
            content = msg.get("content")
            if kind == "user":
                if _said_by_person(d):
                    close_turn()
                    last = None
                for b in content if isinstance(content, list) else []:
                    if isinstance(b, dict) and b.get("type") == "tool_result" and b.get("is_error"):
                        t = json.dumps(b.get("content"), ensure_ascii=False)[:400].lower()
                        if any(w in t for w in STOPPED):
                            for e in by_id.get(str(b.get("tool_use_id")), []):
                                e.stopped = True
                continue
            if msg.get("model") == "<synthetic>" or d.get("isApiErrorMessage"):
                continue
            at = when(d.get("timestamp"))
            for b in content if isinstance(content, list) else []:
                if not isinstance(b, dict):
                    continue
                if b.get("type") == "text" and str(b.get("text") or "").strip():
                    last = Event("message", n, at, str(b["text"]), compacted=compacted, copied=copied)
                    s.events.append(last)
                elif b.get("type") == "tool_use":
                    last = None
                    made = tool_events(str(b.get("name")), b.get("input") if isinstance(b.get("input"), dict) else {}, n, at)
                    for e in made:
                        e.compacted, e.copied = compacted, copied
                    by_id[str(b.get("id"))] = made
                    s.events += made
    close_turn()
    # claude -p started from inside the desktop app carries the app's entrypoint. What gives it away is that its
    # prompts came through the SDK and none is marked as written by a person.
    s.headless = s.headless or (by_program and not by_person)
    for e in s.events:
        e.pos = e.line / n
    return s


def find(places: list[Path]) -> list[Path]:
    """Transcripts in the given files and folders. Agent side files in subfolders of a session are left out."""
    out: list[Path] = []
    for p in places:
        if p.is_file():
            out.append(p)
        elif p.is_dir():
            out += [*p.glob("*.jsonl"), *p.glob("*/*.jsonl")]
        else:
            raise FileNotFoundError(f"{p} does not exist")

    def age(p: Path) -> float:
        try:
            return p.stat().st_mtime
        except OSError:
            return 0.0

    return sorted(set(out), key=lambda p: (age(p), str(p)))


def load(places: list[Path], under: str = "", headless: bool = True, left_out: list[Path] | None = None) -> Iterator[Session]:
    """Sessions, oldest file first. With `under`, only those started in that folder or below it.

    Without `headless`, sessions started by a program are skipped and their files noted in `left_out`.
    """
    seen: set[str] = set()
    for p in find(places):
        try:
            s = read(p, seen)
        except OSError:
            continue
        if all(e.copied for e in s.events):
            continue
        if under:
            # macOS may spell one Korean folder name in two ways.
            here, top = (normalize("NFC", x).replace("\\", "/").rstrip("/") for x in (s.cwd, under))
            if here != top and not here.startswith(top + "/"):
                continue
        if s.headless and not headless:
            if left_out is not None:
                left_out.append(p)
            continue
        yield s
