# Plan 022: The ad reader returns the ad's ATS keywords

> **Executor instructions**: Follow this plan step by step. Run every verification command and confirm the
> expected result before moving to the next step. If anything in "STOP conditions" occurs, stop and report.
> When done, update this plan's row in `plans/README.md`.
>
> **Drift check (run first)**: `git diff --stat 49ef082..HEAD -- tools/extract.py templates/workspace/.claude/agents/ad-reader.md`
> If either file changed, re-read the parts named below before editing.

## Status
- **Priority**: P1 · **Effort**: M · **Risk**: MEDIUM (extract format change) · **Depends on**: none
- **Category**: feature · **Planned at**: `49ef082` (`origin/next`), 2026-11-23

## Why
Keyword coverage is today a judgment the tailor makes in job.md (playbook D) after the build. The candidate then
asks for missing keywords by hand, in a long chat on the most expensive model (19 Nov 2026 Checkmk session: 2.6M
tokens on Opus). The terms should be found once, when the ad is read, by the only agent allowed to read ad text.
Plan 023 matches them against the CV with a tool.

Decision (maintainer, 2026-11-23): the reader extracts the terms (option 2A), not the tailor.

## Change
1. Extract format: add `keywords`, a list of up to 20 objects `{"term", "importance", "where"}`:
   - `term`: the ad's own wording of one tool, method, domain or role word ("Python", "CI/CD", "Agile",
     "Kubernetes", "Werkstudent"), max 40 chars, one line, no sentences.
   - `importance`: the same enum as `requirements[].importance` (critical / high / meaningful / preferred).
   - `where`: `title` | `tasks` | `requirements`.
   - No soft-skill filler ("team player", "motivated") unless the ad lists it as a requirement.
2. `tools/extract.py`: validate the field at the boundary like the other fields (type, enum, length, count,
   strip control chars, drop duplicates case-insensitively). An extract without `keywords` stays valid and reads
   as `[]` (old extracts and older readers keep working). Bump the extract format version (find the constant
   that sets `ad_extract_version`) and keep reading the old version.
3. The reader's instructions and the `claude -p` JSON schema used by `extract.py read` (both live in or next to
   `tools/extract.py` / `templates/workspace/.claude/agents/ad-reader.md`): describe the field with the rules above.
4. `tools/upgrade.py`: no migration (a missing field means `[]`). If the format version is tracked by the
   upgrade, record the bump there.
5. CHANGELOG `## [Unreleased]` → **Behaviour changes**: "The ad reader now lists the ad's key terms
   (`keywords` in the extract)."

## Tests (`tests/test_extract.py` or the file that tests `save`)
- A reply with valid keywords saves them.
- Bad entries are dropped, not fatal: unknown importance, term over 40 chars, more than 20 items, a newline.
- A reply without `keywords` saves with `keywords: []`.

## Verify
`python -m pytest tests/test_extract.py -q`, then `python -m pytest tests -q`, `python -m ruff check tools tests examples`.

## STOP conditions
- The format version is checked somewhere that would reject old extracts after the bump.
- The eval baseline (`tools/eval_run.py`) compares extracts field by field and the new field breaks it.
