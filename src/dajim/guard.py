"""The hook that `dajim hook` prints: it stops an action that would break one rule."""

from __future__ import annotations

import json
import os
import re
import signal
import subprocess
import sys
from pathlib import Path

from .checks import Rule, RuleError, judge, load_rules
from .sessions import Event, Session, read, tool_events

SECONDS = 5
CHILD = "DAJIM_GUARD_CHILD"
MESSAGE = {"message", "final"}
LONE = re.compile("[\ud800-\udfff]")


def events_of(rule: Rule) -> list[str]:
    """Which hook events can enforce this rule."""
    if rule.kind == "after":
        return ["Stop"]
    if rule.kind in ("forbid_text", "require_text", "language", "length"):
        return (["PreToolUse"] if set(rule.where) - MESSAGE else []) + (["Stop"] if set(rule.where) & MESSAGE else [])
    return ["PreToolUse"]


def settings(rule: Rule, file: Path) -> dict:
    """The settings to add to .claude/settings.json by hand."""
    paths = [Path(sys.executable).as_posix(), file.resolve().as_posix()]
    if any(re.search(r'["$`\\!\n]', p) for p in paths):
        raise RuleError("the path of Python or of the rules file holds a character that is not safe in a shell line. Move the file")
    # -P keeps Python from importing files of the project it runs in, such as a planted json.py.
    command = f'"{paths[0]}" -P -m dajim guard "{paths[1]}" {rule.id}'
    out = {}
    for e in events_of(rule):
        entry = {"hooks": [{"type": "command", "command": command, "timeout": SECONDS + 5}]}
        out[e] = [{"matcher": "Bash|Write|Edit|MultiEdit|NotebookEdit", **entry} if e == "PreToolUse" else entry]
    return {"hooks": out}


def answer(rule: Rule, d: dict) -> dict:
    """What to tell Claude Code about one hook event. Empty when the rule is kept."""
    event = d.get("hook_event_name")
    rule.start = None  # the rule holds now
    name = (rule.text or rule.id).rstrip(".")
    if event not in events_of(rule):
        return {}
    past = Path(str(d.get("transcript_path") or ""))
    if event == "PreToolUse":
        given = d.get("tool_input") if isinstance(d.get("tool_input"), dict) else {}
        s = read(past) if rule.kind in ("before", "read_before_edit") and past.is_file() else Session(past)
        if rule.kind in ("before", "read_before_edit") and not past.is_file():
            return {}  # without the past there is no way to tell
        s.events += tool_events(str(d.get("tool_name") or ""), given, -1, None)
        s.events = [e for e in s.events if e.kind != "message"]
        bad = [o for o in judge(rule, s)[0] if not o.kept and o.line == -1]
        why = f"Rule: {name}. This would break it: {bad[0].excerpt}" if bad else ""
        return {"hookSpecificOutput": {"hookEventName": event, "permissionDecision": "deny", "permissionDecisionReason": why}} if bad else {}
    if d.get("stop_hook_active"):
        return {}  # one reminder, never a loop
    if rule.kind == "after":
        if not past.is_file():
            return {}
        s = read(past)
    else:
        said = d.get("last_assistant_message")
        if not isinstance(said, str):
            said = next((e.text for e in reversed(read(past).events) if e.kind == "message"), "") if past.is_file() else ""
        s = Session(past, [Event("message", -1, text=said, final=True)])
    bad = [o for o in judge(rule, s)[0] if not o.kept]
    return {"decision": "block", "reason": f"Rule: {name}. It was not kept: {bad[-1].excerpt}. Correct this once, then stop."} if bad else {}


def check(file: str, rule_id: str, data: bytes) -> int:
    try:
        d = json.loads(data.decode("utf-8"))
        # Half of a surrogate pair cannot be part of a path or of the answer.
        text = json.dumps(d, ensure_ascii=False)
        if LONE.search(text):
            d = json.loads(LONE.sub("\ufffd", text))
    except ValueError:
        return 0  # no event, so nothing to check
    try:
        rule = next((r for r in load_rules(Path(file))[0] if r.id == rule_id), None)
        if rule is None:
            return 0  # the rule was removed or switched off
        out = answer(rule, d) if isinstance(d, dict) else {}
    except Exception as e:  # say it, but do not stop the work
        print(f"dajim guard did not check anything: {type(e).__name__}: {e}", file=sys.stderr)
        return 1
    if out:
        sys.stdout.buffer.write((json.dumps(out, ensure_ascii=False) + "\n").encode("utf-8", "replace"))
        sys.stdout.buffer.flush()
    return 0


def in_child(file: str, rule_id: str, data: bytes, seconds: float) -> int:
    """The same check in a second process that can be ended from outside, for systems without a timer signal."""
    try:
        r = subprocess.run([sys.executable, "-P", "-m", "dajim", "guard", file, rule_id], input=data, capture_output=True, timeout=seconds, env={**os.environ, CHILD: "1"})
    except subprocess.TimeoutExpired:
        return 0
    sys.stdout.buffer.write(r.stdout)
    sys.stdout.buffer.flush()
    sys.stderr.buffer.write(r.stderr)
    return r.returncode


def run(file: str, rule_id: str) -> int:
    """Check one hook event from standard input. Ends silently when it takes too long, for example on a slow pattern."""
    if hasattr(signal, "setitimer"):
        signal.signal(signal.SIGALRM, lambda *_: os._exit(0))
        signal.setitimer(signal.ITIMER_REAL, SECONDS)
    data = sys.stdin.buffer.read()
    if hasattr(signal, "setitimer") or os.environ.get(CHILD):
        return check(file, rule_id, data)
    return in_child(file, rule_id, data, SECONDS)
