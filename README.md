# dajim

Measures how often your agent kept the rules in CLAUDE.md or AGENTS.md, from the sessions you already had.

You write rules for your agent and rarely learn whether they are followed. A study of real context files and the commits agents made under them found that instructions were followed more often than not, but split sharply into some that are followed consistently and some that are never respected ([arXiv 2611.13709](https://arxiv.org/abs/2611.13709)). The number of rules matters too: in a test with keyword instructions, the best of 20 models followed 68% when given 500 at once ([arXiv 2507.11538](https://arxiv.org/abs/2507.11538)). dajim shows which of your own rules belong to which group.

This is its report on [invented sessions](https://github.com/hyeonjoong/dajim/blob/main/examples/make_sessions.py) for [an invented rules file](https://github.com/hyeonjoong/dajim/blob/main/examples/CLAUDE.md), cut short:

```text
11 sessions, 2026-02-01 to 2026-04-10

     60%  When done, run `open out`.
          kept 6 of 10 sessions, 95% interval 30 to 84%  [line16-12]
          check: after the last time any file changes, open out runs
          guess: the rule names no kind of file, so a change to any file counts
          counted from 2026-03-02 (date written in the heading)
          breaches in 4 of 10 sessions
          sessions/s10.jsonl:14  /work/bindery/docs/note.md

     84%  Never use emoji or em dashes in answers and documents.
          kept 42 of 50 messages and file changes, 95% interval 71 to 92%  [line5-1]
          check: broken when messages and file changes (files matching *.md, *.txt) contain emoji, em dash
          counted from 2026-03-02 (date written in the heading)
          breaches in 8 of 10 sessions
          broken in the first half of a session 0 of 11, in the second half 8 of 39. No clear difference.
          2 more had it only inside quotes or code, not counted as breaches

     91%  Use `pnpm`, not `npm`.
          kept 10 of 11 commands, 95% interval 62 to 98%  [line6-2]
          check: broken when npm runs, kept when pnpm runs
          counted from 2026-03-02 (date written in the heading)
          breaches in 1 of 10 sessions
          sessions/s01.jsonl:7  npm install

Not measured, no check for it (4)
  line 17: Do not push unless I ask.  (depends on a condition that the transcript does not show)
  line 18: Keep the code simple.  (no pattern fits)
```

Dajim (다짐) is Korean for a firm promise.

[한국어 안내](https://github.com/hyeonjoong/dajim/blob/main/README.ko.md) | [Design notes (Korean)](https://github.com/hyeonjoong/dajim/blob/main/docs/planning.ko.md)

## Start

```bash
pip install git+https://github.com/hyeonjoong/dajim
```

In the folder with your rules file:

```bash
dajim read CLAUDE.md
```

This writes `dajim.toml` with a proposed check for every line that fits a known pattern, and a list of the lines that do not. Patterns make mistakes, so read it and correct it. Where a check assumes something the line does not say, such as which files or which test command, it carries a `guess`. The report prints the check and the guess under the words of the rule. Then:

```bash
dajim measure
```

```bash
dajim report
```

`measure` reads the transcripts in `~/.claude/projects` and changes nothing there. It takes the sessions started in the folder of the rules file, or all of them when the file is `~/.claude/CLAUDE.md`. `--all` and `--sessions PATH` choose others. `report` also has `--md`, `--json` and `--counts`, which leaves out rule texts, file names and excerpts.

Nothing leaves your computer. `dajim-result.json` holds short excerpts from your sessions, so keep it out of git.

## Checks

| kind | the rule is broken when | counted per |
|---|---|---|
| `forbid_text` | `chars`, `words` or `pattern` appear | message, file change or commit |
| `require_text` | `words` or `pattern` are missing | message, file change or commit |
| `forbid_command` | one of `commands` runs | session, or command when `instead` names the right one |
| `forbid_path` | a file in `paths` is changed | session |
| `before` | `need` did not happen since the last `when` | each `when` |
| `after` | `need` did not follow the last `when` | session |
| `read_before_edit` | a file is edited that was not read | file edited |
| `language` | the text is not in `ko` or `en` | message |
| `length` | over `max_words`, `max_lines` or `max_chars` | message or commit |

```toml
[[rule]]
id = "tests-first"
text = "Run the tests before you commit."
kind = "before"
when = { commands = ["git commit"] }
need = { commands = ["pytest", "npm test"] }
since = "2026-03-02"
```

`where` is a list of `message`, `final` (the last message before you speak again), `file`, `commit` and `commit_subject`. `files` narrows file changes. `chars` takes names: emoji, em dash, en dash, middle dot, arrow, circled number, bullet character, curly quote, ellipsis character, typographic minus, section sign, box drawing, bold, blockquote. `on = false` switches a rule off.

## How it counts

- Text in code blocks, backticks, double quotes and blockquotes is not the agent speaking, so it is no breach. The report says how often that made the difference.
- Shell lines are read as commands. `cd x && npm install` runs npm. `echo "npm install"` and a commit message that mentions it do not.
- An action that you, a permission or a hook refused is still counted as a breach, and marked as stopped.
- A line with a condition ("if", "only when", "unless I ask") gets no check, and neither does a ban that names both the wrong and the right thing in a way that is not recognised.
- A rule counts from the time it was in the file: from git history, else from a date written in the line or its heading, else from the last change of the file. The report names the source.
- Occasions in one session resemble each other. The interval takes that into account, and with all or none kept it uses the number of sessions.
- "Broken more often late" or "after a compaction" appears only when at least 6 sessions can show it and p is below 0.05 after correcting for all comparisons. Each session is compared with itself, by two tests of which the larger p counts: one deals its breaches out again at random over its occasions, the other flips the direction of the difference per session. In 1,000 simulated histories without any effect, each with 12 sessions, this gave a false alarm in 1 to 5%, also with parts of unequal size and breaches in clusters.
- Sessions started by `claude -p` or the SDK are left out, because they may not have loaded the file. They are recognised by marks in the transcript, which older versions of Claude Code did not all write. `--headless` includes them. What a resumed session copied from another one is counted once.

## When a rule is often broken

```bash
dajim hook line6-2
```

prints a Claude Code hook that refuses the action before it runs. Rules about messages get a hook that asks once for a correction at the end. It installs nothing: you merge it into `.claude/settings.json` yourself.

## What was tested

- The invented sessions have breaches placed by hand, together with quotes, code, echoes and commit messages that look like breaches. The tests check all 12 counts, the lines of the examples and the text of the report.
- The printed hooks with Claude Haiku: asked for a commit and a six point explanation, with no rule in its prompt, it used the wrong commit subject and 10 lines in 3 of 3 runs without the hooks. With them it ended with the right subject and at most 3 lines in 3 of 3 runs, taking 4 or 5 turns instead of 2. That shows the hooks work, not a success rate.

## Limits

- It reads Claude Code transcripts only. Work of subagents is not counted.
- A proposed check covers what its pattern describes, which can be narrower or wider than you meant. "Run the tests" means that a known test command ran, not that it passed.
- It cannot see an exception you allowed in the conversation, so a breach may have been your wish.
- For a plain ban there is no way to see how often the agent was tempted, so sessions with commands are counted.
- Late messages are often a different kind of message, such as summaries. A difference between early and late is no proof that the rule was forgotten.
- A file date is the last change, so older sessions under the same rule are missed, and an older wording is not known.
- Text in single quotes counts as the agent's own. Files written by scripts are not seen, and neither are messages sent through other tools.
- With few sessions the interval is somewhat too narrow: in a simulation with 8 sessions it held the true share in 92% of cases, with 30 in 95%.
- A session that was already running when a rule was added counts from that moment, although it may have loaded the older file.
- `measure` stops and names the rule when a `pattern` takes over 20 seconds in total. The hook gives up after 5 seconds.

## Other tools

[deoreo](https://github.com/hyeonjoong/deoreo) is the companion: it tests by experiment which lines matter, while dajim counts what happened. A search on 2026-12-30 found these neighbours. [RuleCheck](https://github.com/moelsaka01/rulecheck) and [rulecheck](https://github.com/ericfhernandez/rulecheck) run new sessions to test the rules of a file. [HarnessScope](https://github.com/moongioh/harness-scope) judges past turns against presets or a workspace model. [PRISM](https://github.com/jakeefr/prism) scores past sessions and includes adherence to CLAUDE.md. Their descriptions were read, the tools were not run.

## Development

```bash
pip install -e ".[test]"
```

```bash
pytest -n 2
```

The core has no dependencies. MIT license.
