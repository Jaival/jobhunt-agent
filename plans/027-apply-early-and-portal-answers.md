# Plan 027: New ads go first; each draft gets ready answers for portal questions

> **Executor instructions**: as in plan 022.
>
> **Drift check (run first)**: `git diff --stat 49ef082..HEAD -- ROUTINE.md ONBOARDING.md templates/workspace/CLAUDE.md templates/workspace/.claude/agents/tailor.md tools/setup_check.py`

## Status
- **Priority**: P2 · **Effort**: M · **Risk**: LOW · **Depends on**: 025 (same tailor.md), 026 (same ROUTINE.md)
- **Category**: feature · **Planned at**: `49ef082`, 2026-11-23

## Why
- Early applicants are read first; many postings close or fill within days. `search_jobs.py` already records
  `posted` for each job, but the routine does not use it.
- Portal forms ask the same knock-out questions (start date, hours, work permit, salary, languages). A wrong or
  slow answer loses the application after the CV was good.

## Change
### A. Apply early
1. ROUTINE.md step 5 selection: by score; within 5 points, the newer `posted` first. Step 8: each tailored and
   "worth a look" job shows `posted N days ago` (or `posted ?`).
2. If `posted` is not in candidates.json for every source, show `?`; don't add a source change here.

### B. Portal answers
1. Template `templates/workspace/CLAUDE.md`: a section "Portal answers" with these lines: start date, hours per
   week, work permit / visa status, salary expectation (range, per hour for student roles), German level,
   English level, notice period, willing to relocate, driving licence. Empty values allowed.
2. ONBOARDING.md: one short round asks for them (all optional). `setup_check.py`: WARN (not TODO) when the
   section is missing.
3. tailor.md: write `portal-answers.md` in the folder: each line from "Portal answers", adjusted to the ad only
   where the ad states a fact (e.g. hours asked = hours offered in the letter); an empty value becomes
   "ask the candidate". Never invent a value. No build check needed.
4. CHANGELOG: **Added**; **Migration** if upgrade.py must add the CLAUDE.md section (prefer: setup_check WARN
   tells the user, no automatic edit of their CLAUDE.md).

## Tests
- setup_check WARN when the section is missing.
- tests/test_prompt_commands.py.

## Verify
All tests and ruff.
