# Plan 026: The daily run keeps its main context small

> **Executor instructions**: as in plan 022.
>
> **Drift check (run first)**: `git diff --stat 49ef082..HEAD -- ROUTINE.md tools/setup_check.py tools/playbook.py`

## Status
- **Priority**: P2 · **Effort**: S · **Risk**: LOW · **Depends on**: none (edits ROUTINE.md: merge after 024)
- **Category**: cost · **Planned at**: `49ef082`, 2026-11-23

## Why
Run of 13 Nov 2026 (session 3bd76a97, Sonnet): main context grew 53k → 155k over 30 calls; 3.5M cached tokens.
Every output stays in context for all later calls. Big outputs seen: ROUTINE.md read (24.7k chars),
`setup_check.py` (11.8k), one command printing decisions + tracker/applications.md + sources.md + playbook
(28.5k), `git status` + search output (13.7k), `extract.py pending` (13.4k). The run improvised the
`cat tracker/... | head -60` and `cat sources.md` calls: nothing in ROUTINE.md asks for them.

## Change
1. `setup_check.py --quiet`: print the engine/version line, then only TODO and WARN lines, then READY / NOT READY.
   ROUTINE.md step 0 uses `--quiet`.
2. ROUTINE.md top: "Print only what a step names. Don't cat tracker/, sources.md, companies.md or whole engine
   files; the tools print what you need." For the drafts backlog (step 5) name the tool that prints the count
   (find it in tracker_to_md.py / tracker.py; add `--count` if none exists).
3. Playbook: load E (outreach) only in step 5 when a job scored ≥70 (`python engine/tools/playbook.py E`), not at
   the start. Keep A B F G at the start.
4. Re-check the 2026-11-08 research proposals P1 (deny unused tools) and P3: write their current state into
   docs/research/token-usage-2026-11-08.md ("Status 2026-11-23"). Don't implement P1 here.
5. CHANGELOG: **Changed**.

## Tests
- setup_check `--quiet` prints no ok lines and keeps the exit code.
- tests/test_prompt_commands.py.

## Verify
All tests and ruff. Next scheduled run: main context at the last call < 120k (was 155k).
