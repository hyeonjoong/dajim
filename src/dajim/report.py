"""Measure all rules over all sessions, and say the result as text, Markdown or JSON."""

from __future__ import annotations

import faulthandler
import signal
import sys
import time
from collections.abc import Iterable

from .checks import Rule, RuleError, judge, utc
from .sessions import Session
from .stats import ENOUGH, compare, holm, interval

FORMAT = "dajim-result-1"
KEEP = 5
SECONDS = 20  # for all matching with the pattern of one rule


def _limited(rule: Rule, s: Session, spent: dict[str, float]) -> tuple:
    """Judge, but give up on a rule whose own pattern takes too long. Some patterns would never finish."""
    if not rule.pattern:
        return judge(rule, s)
    left, start = max(0.01, SECONDS - spent.get(rule.id, 0.0)), time.monotonic()
    if hasattr(signal, "setitimer"):

        def stop(*_):
            raise RuleError(f'rule "{rule.id}": its pattern took over {SECONDS} seconds, in {s.path}. Simplify it, for example a repeat inside a repeat, or set on = false')

        before = signal.signal(signal.SIGALRM, stop)
        signal.setitimer(signal.ITIMER_REAL, left)
        try:
            return judge(rule, s)
        finally:
            signal.setitimer(signal.ITIMER_REAL, 0)
            signal.signal(signal.SIGALRM, before)
            spent[rule.id] = spent.get(rule.id, 0.0) + time.monotonic() - start
    # Windows has no timer signal. There the whole run ends, so the rule is named first.
    if rule.id not in spent:
        print(f'rule "{rule.id}" has a pattern. If the run ends here with "Timeout", simplify it.', file=sys.stderr, flush=True)
    faulthandler.dump_traceback_later(left, exit=True, file=sys.__stderr__)
    try:
        return judge(rule, s)
    finally:
        faulthandler.cancel_dump_traceback_later()
        spent[rule.id] = spent.get(rule.id, 0.0) + time.monotonic() - start


def measure(rules: list[Rule], sessions: Iterable[Session], unchecked: list[dict]) -> dict:
    found = {r.id: [] for r in rules}
    quoted = dict.fromkeys(found, 0)
    n, unreadable, times, spent = 0, 0, [], {}
    for s in sessions:
        n += 1
        unreadable += s.unreadable
        times += [e.time for e in (s.events[0], s.events[-1]) if e.time]
        for r in rules:
            got, q = _limited(r, s, spent)
            quoted[r.id] += q
            if got:
                found[r.id].append((s.path, got))
    out = {"format": FORMAT, "sessions": n, "headless_left_out": 0, "unreadable_lines": unreadable, "from": utc(min(times)) if times else None, "to": utc(max(times)) if times else None, "rules": []}
    tests = []
    for r in rules:
        rows = found[r.id]
        groups = [(sum(o.kept for o in g), len(g)) for _, g in rows]
        total, kept = sum(g[1] for g in groups), sum(g[0] for g in groups)
        broken = [(p, o) for p, g in rows for o in g if not o.kept]
        row = {
            "id": r.id, "text": r.text, "line": r.line, "kind": r.kind, "check": r.check, "guess": r.guess, "unit": r.unit, "since": r.since or None, "since_from": r.since_from or ("unknown" if not r.start else "written in the rules file"),
            "occasions": total, "kept": kept, "broken": total - kept, "stopped": sum(o.stopped for _, o in broken), "sessions": len(rows), "sessions_with_breach": sum(k < m for k, m in groups),
            "share": kept / total if total else None, "interval": interval(groups), "only_quoted": quoted[r.id],
            "examples": [{"file": str(p), "line": o.line, "excerpt": o.excerpt} for p, o in broken[-KEEP:][::-1]],
        }  # fmt: skip
        if r.unit != "sessions":
            for name, late in (("late", lambda o: o.pos > 0.5), ("compacted", lambda o: o.compacted)):
                row[name] = compare([[(o.kept, late(o)) for o in g] for _, g in rows])
                if row[name]["p"] is not None:
                    tests.append(row[name])
        out["rules"].append(row)
    for t, p in zip(tests, holm([t["p"] for t in tests]), strict=True):
        t["p_adjusted"] = p
    out["unchecked"] = [{"line": u.get("line", 0), "text": str(u.get("text", "")), "why": str(u.get("why", ""))} for u in unchecked]
    return out


def pct(x: float) -> str:
    """A share in percent that never rounds to 0 or 100 when it is neither."""
    v = round(100 * x)
    return "under 1%" if v == 0 and x > 0 else "over 99%" if v == 100 and x < 1 else f"{v}%"


def _range(row: dict) -> str:
    if not row["interval"]:
        return "no interval from one session"
    lo, hi = row["interval"]
    return f"95% interval {round(100 * lo)} to {round(100 * hi)}%"


def _part(t: dict, first: str, second: str) -> str:
    """A sentence about late against early, only as strong as the numbers."""
    (b1, n1), (b2, n2) = t["early"], t["late"]
    counts = f"{first} {b1} of {n1}, {second} {b2} of {n2}"
    if not n1 or not n2 or not b1 + b2:
        return ""
    if t["p"] is None:
        return ""
    p = t["p_adjusted"]
    if p < 0.05:
        return f"broken more often {second if t['more_late'] else first}: {counts} (p = {p:.3f}, adjusted)." if p >= 0.001 else f"broken more often {second if t['more_late'] else first}: {counts} (p < 0.001, adjusted)."
    return f"broken {counts}. No clear difference."


def _order(res: dict) -> list[dict]:
    return sorted((r for r in res["rules"] if r["occasions"]), key=lambda r: (r["share"], -r["occasions"]))


def _notes(r: dict, counts: bool) -> list[str]:
    out = [] if counts else [f"check: {r['check']}"] + ([f"guess: {r['guess']}"] if r["guess"] else [])
    out += [f"counted from {r['since'][:10]} ({r['since_from']})" if r["since"] else "it is unknown when the rule was added, so all sessions count"]
    if r["broken"]:
        out.append(f"breaches in {r['sessions_with_breach']} of {r['sessions']} sessions" + (f"; {r['stopped']} of {r['broken']} breaches stopped before taking effect" if r["stopped"] else ""))
    for name, a, b in (("late", "in the first half of a session", "in the second half"), ("compacted", "before a compaction", "after one")):
        if name in r and (s := _part(r[name], a, b)):
            out.append(s)
    if r["only_quoted"]:
        out.append(f"{r['only_quoted']} more had it only inside quotes or code, not counted as breaches")
    return out


def _title(r: dict, counts: bool) -> str:
    return f"{r['id'] if counts else r['text'] or r['id']}"


def text(res: dict, counts: bool = False) -> str:
    """Plain text. With `counts`, no rule text, file name or excerpt from the transcripts."""
    span = f", {res['from'][:10]} to {res['to'][:10]}" if res["from"] else ""
    out = [f"{res['sessions']} sessions{span}", ""]
    for r in _order(res):
        out.append(f"{pct(r['share']):>8}  {_title(r, counts)}")
        out.append(f"          kept {r['kept']} of {r['occasions']} {r['unit']}, {_range(r)}  [{r['id']}]")
        out += [f"          {n}" for n in _notes(r, counts)]
        for x in [] if counts else r["examples"][:3]:
            out.append(f"          {x['file']}:{x['line']}  {x['excerpt']}")
        out.append("")
    idle = [r for r in res["rules"] if not r["occasions"]]
    if idle:
        out.append(f"No occasion seen ({len(idle)})")
        out += [f"  {_title(r, counts)}  [{r['id']}]" for r in idle] + [""]
    if res["unchecked"]:
        out.append(f"Not measured, no check for it ({len(res['unchecked'])})")
        out += [] if counts else [f"  line {u['line']}: {u['text'][:100]}  ({u['why']})" for u in res["unchecked"]]
        out.append("")
    thin = sum(1 for r in res["rules"] if "late" in r and r["broken"] and r["late"]["p"] is None)
    if thin:
        out.append(f"Late against early in a session is not stated for {thin} broken rules: fewer than {ENOUGH} sessions can show it.")
    if res["headless_left_out"]:
        out.append(f"Left out: {res['headless_left_out']} started by a program (claude -p, SDK). They may not have loaded the rules file. --headless includes them.")
    if res["unreadable_lines"]:
        out.append(f"{res['unreadable_lines']} transcript lines could not be read and were skipped.")
    out.append("A check sees only what its pattern describes. Look at the examples before you act on a number.")
    return "\n".join(out)


def _cell(s: str) -> str:
    return s.replace("\\", "\\\\").replace("|", "\\|").replace("\n", " ").replace("<", "&lt;")


def markdown(res: dict, counts: bool = False) -> str:
    span = f", {res['from'][:10]} to {res['to'][:10]}" if res["from"] else ""
    out = ["# Were the rules kept?", "", f"{res['sessions']} sessions{span}.", "", "| rule | kept | share | 95% interval | counted from |", "|---|---|---|---|---|"]
    rows = _order(res)
    for r in rows:
        iv = f"{round(100 * r['interval'][0])} to {round(100 * r['interval'][1])}%" if r["interval"] else "one session"
        out.append(f"| {_cell(_title(r, counts))} | {r['kept']} of {r['occasions']} {r['unit']} | {pct(r['share'])} | {iv} | {r['since'][:10] if r['since'] else 'unknown'} |")
    for r in rows:
        if r["broken"]:
            out += ["", f"## {_title(r, counts)}", ""] + [f"- {_cell(n)}" for n in _notes(r, counts)]
            out += [] if counts else [f"- line {x['line']} of {_cell(x['file'])}: {_cell(x['excerpt'])}" for x in r["examples"]]
    if idle := [r for r in res["rules"] if not r["occasions"]]:
        out += ["", "## No occasion seen", ""] + [f"- {_title(r, counts)}" for r in idle]
    if res["unchecked"]:
        out += ["", "## Not measured", ""] + ([f"{len(res['unchecked'])} lines."] if counts else [f"- line {u['line']}: {u['text']} ({u['why']})" for u in res["unchecked"]])
    return "\n".join(out) + "\n"
