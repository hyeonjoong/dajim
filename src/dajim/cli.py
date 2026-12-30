"""Command line."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import __version__, guard, reader, report
from .checks import RuleError, load_rules
from .sessions import load

RULES, RESULT = "dajim.toml", "dajim-result.json"


def _history() -> Path:
    return Path.home() / ".claude" / "projects"


def _under(data: dict) -> str:
    """The folder a rules file speaks for. A file in ~/.claude speaks for every session."""
    src = data.get("source")
    if not isinstance(src, str) or not src:
        return ""
    folder = Path(src).parent
    if folder.name == ".claude":
        folder = folder.parent
    return "" if folder == Path.home() else str(folder)


def _read(a) -> int:
    src, out = Path(a.file), Path(a.out)
    if not src.is_file():
        raise RuleError(f"{src} does not exist")
    if out.exists():
        raise RuleError(f"{out} exists already and was not changed. Give another name with --out")
    text, checks, rest = reader.draft(src)
    with out.open("x", encoding="utf-8", newline="\n") as f:
        f.write(text)
    print(f"{out}: {checks} checks proposed, {rest} lines without a check. Read it, correct it, then run: dajim measure")
    return 0


def _is_result(p: Path) -> bool:
    try:
        d = json.loads(p.read_text(encoding="utf-8"))
        return isinstance(d, dict) and d.get("format") == report.FORMAT
    except (OSError, ValueError):
        return False


def _measure(a) -> int:
    rules, data = load_rules(Path(a.rules))
    if not rules:
        raise RuleError(f"{a.rules} has no rule that is switched on")
    out = Path(a.out)
    if out.exists() and not _is_result(out):
        raise RuleError(f"{out} exists and is not a dajim result, so it was not changed. Give another name with --out")
    places = [Path(p) for p in a.sessions] or [_history()]
    under = "" if a.sessions or a.all else _under(data)
    unchecked = data.get("unchecked", [])
    left: list[Path] = []
    res = report.measure(rules, load(places, under, a.headless, left), [u for u in unchecked if isinstance(u, dict)] if isinstance(unchecked, list) else [])
    res["headless_left_out"] = len(left)
    if not res["sessions"]:
        extra = f". {len(left)} started by a program were left out, --headless includes them" if left else ""
        raise RuleError("no session found" + extra + (f" that was started in {under}. Use --all for every project, or --sessions" if under else ""))
    out.write_text(json.dumps(res, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    seen = sum(1 for r in res["rules"] if r["occasions"])
    print(f"{res['sessions']} sessions, {seen} of {len(rules)} rules had an occasion. Written to {out}. Now: dajim report")
    return 0


def _report(a) -> int:
    p = Path(a.result)
    if not _is_result(p):
        raise RuleError(f"{p} is not a dajim result. Make one with: dajim measure")
    res = json.loads(p.read_text(encoding="utf-8"))
    if a.json:
        if a.counts:
            for r in res["rules"]:
                del r["text"], r["examples"], r["check"], r["guess"]
            res["unchecked"] = len(res["unchecked"])
        print(json.dumps(res, ensure_ascii=False, indent=1))
    else:
        print((report.markdown if a.md else report.text)(res, a.counts))
    return 0


def _hook(a) -> int:
    file = Path(a.rules)
    rules, _ = load_rules(file)
    rule = next((r for r in rules if r.id == a.rule), None)
    if rule is None:
        raise RuleError(f'no rule "{a.rule}" is switched on in {file}. There are: {", ".join(r.id for r in rules)}')
    print(json.dumps(guard.settings(rule, file), indent=2, ensure_ascii=False))
    print("Nothing was installed. To use it, merge this into .claude/settings.json yourself.", file=sys.stderr)
    return 0


def main(argv: list[str] | None = None) -> int:
    for s in (sys.stdout, sys.stderr):
        if hasattr(s, "reconfigure"):
            s.reconfigure(encoding="utf-8", errors="replace")
    argv = sys.argv[1:] if argv is None else argv
    if argv[:1] == ["guard"] and len(argv) == 3:
        return guard.run(argv[1], argv[2])
    p = argparse.ArgumentParser(prog="dajim", description="Were the rules in CLAUDE.md kept? Measured from past Claude Code sessions.")
    p.add_argument("--version", action="version", version=__version__)
    sub = p.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("read", help="propose checks for a rules file")
    c.add_argument("file")
    c.add_argument("--out", default=RULES)
    c.set_defaults(go=_read)
    c = sub.add_parser("measure", help="measure the checks over past sessions")
    c.add_argument("--rules", default=RULES)
    c.add_argument("--sessions", nargs="+", default=[], metavar="PATH", help="transcripts or folders of them, instead of ~/.claude/projects")
    c.add_argument("--all", action="store_true", help="sessions of every project, not only those in the folder of the rules file")
    c.add_argument("--headless", action="store_true", help="also sessions started by claude -p or the SDK, which may not have loaded the rules file")
    c.add_argument("--out", default=RESULT)
    c.set_defaults(go=_measure)
    c = sub.add_parser("report", help="show the last measurement")
    c.add_argument("result", nargs="?", default=RESULT)
    how = c.add_mutually_exclusive_group()
    how.add_argument("--json", action="store_true")
    how.add_argument("--md", action="store_true", help="Markdown")
    c.add_argument("--counts", action="store_true", help="numbers only: no rule text, file names or excerpts")
    c.set_defaults(go=_report)
    c = sub.add_parser("hook", help="print a hook that would enforce a rule")
    c.add_argument("rule", metavar="RULE")
    c.add_argument("--rules", default=RULES)
    c.set_defaults(go=_hook)
    a = p.parse_args(argv)
    try:
        return a.go(a)
    except (RuleError, OSError, UnicodeDecodeError) as e:
        print(f"dajim: {e}", file=sys.stderr)
        return 2
