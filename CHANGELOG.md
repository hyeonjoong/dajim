# Changelog

## 0.1.1 (2026-12-30)

- `dajim guard` crashed when the command or the last answer held half of an emoji (a lone surrogate), and the stop was lost. It now stops the action as it should.
- Empty, broken or non-UTF-8 input made `dajim guard` fail with exit code 1. It now ends quietly with 0.

## 0.1.0 (2026-12-30)

First release. `dajim read` proposes checks for a rules file in English or Korean, `dajim measure` counts how often each was kept in past Claude Code sessions, `dajim report` shows it as text, Markdown or JSON, and `dajim hook` prints a hook that would enforce one rule.
