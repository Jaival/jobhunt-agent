# Plan 024: The brief asks about unknown skills; a `skills` skill records the answer

> **Executor instructions**: as in plan 022.
>
> **Drift check (run first)**: `git diff --stat 49ef082..HEAD -- tools/decisions.py ROUTINE.md`

## Status
- **Priority**: P1 · **Effort**: M · **Risk**: LOW · **Depends on**: 023
- **Category**: feature · **Planned at**: `49ef082`, 2026-11-23

## Why
Plan 023 finds terms nobody knows the answer to (`confirm`). The candidate should answer each one once, in the
brief or in a short chat, and every later tailor should use the answer.

## Change
1. `tools/decisions.py`: a new decision `skill <term> yes|learning|no [<note>]`, parsed like the other `DO`
   lines. Validate: term max 40 chars, status in the enum; `yes` without a note is reported as an error line
   ("say where you used it").
2. ROUTINE.md:
   - Step 1: for each `DO skill` line run `python engine/tools/keywords.py fact ...` and list it under
     "Done from your decisions".
   - Step 8: after the tailors, run `python engine/tools/keywords.py ask` and add each term to the brief's
     checklist: `` - [ ] Do you know <term>? (asked by <companies>) `skill <term> yes <where>|learning|no` ``.
     Max 5. No questions on weekends (no tailoring).
3. New skill `templates/workspace/.claude/skills/skills/SKILL.md` (name `skills`): "I know Agile from Maven",
   "add pytest as learning", "what skills did you ask me about". It runs `keywords.py fact` / `ask`, shows the
   row it wrote, and changes nothing else. It never adds a `yes` without the user's own words for the note.
4. CHANGELOG: **Added** (skills skill, brief question).

## Tests
- decisions.py parses `skill` lines, rejects bad status, reports `yes` without a note.
- tests/test_prompt_commands.py covers the new ROUTINE and skill commands.

## Verify
`python -m pytest tests/test_decisions.py -q` (or the file that tests decisions), then all tests and ruff.
