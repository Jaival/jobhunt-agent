# Plan 025: A `revise` skill changes a draft in a fresh tailor context; subagents pin their model

> **Executor instructions**: as in plan 022.
>
> **Drift check (run first)**: `git diff --stat 49ef082..HEAD -- templates/workspace/.claude/agents/ templates/workspace/.claude/skills/`

## Status
- **Priority**: P1 · **Effort**: M · **Risk**: LOW-MEDIUM (model pin) · **Depends on**: 023 (keywords in revise)
- **Category**: feature / cost · **Planned at**: `49ef082`, 2026-11-23

## Why
Measured (docs/research/token-usage-2026-11-08.md and the 19 Nov 2026 session): the costliest tokens are the
chat after a draft exists. Edits ("add Agile", "drop cost", rebuild) run in the main session at 60–155k context,
often on Opus, and every turn re-reads all of it. A tailor subagent does the same edit at ~0.3M per job on Sonnet.

## Change
1. `tailor.md`: a second task form
   `revise applications/<folder> | <the user's instructions>`.
   Steps: read CLAUDE.md, skills.md, projects.md, the folder's job.md and application.md (not ad.txt); run
   `keywords.py check`; apply the instructions within the same rules (surgical CV edits, grounding, no new facts
   outside skills.md / variants with `approved: false`); rebuild; update job.md's keyword table and add a
   "Revisions" line (date, what changed). Same reply block. An instruction that breaks a rule: don't do it, say
   why in `actions`.
2. New skill `templates/workspace/.claude/skills/revise/SKILL.md` (name `revise`): "revise <folder>: ...",
   "add Agile to the Checkmk CV", "make the letter shorter".
   - Find the folder (name or company words); ask if more than one matches.
   - If the user states a new fact about themselves ("we did sprints at Maven"), record it first with
     `keywords.py fact` (show the row) — the tailor may not edit CLAUDE.md.
   - Call the tailor subagent (`run_in_background: false`) with the revise line. Don't open the folder's
     files yourself; show the reply block.
   - End with: "For more changes, say `revise` again; start a new session for other work."
3. Model pins in agent frontmatter: `model: sonnet` in tailor.md, ad-reader.md, mail-reader.md. (Measured: all
   three already ran Sonnet; the pin keeps them there when the user's session runs Opus.)
4. `tailor` skill (on-request tailoring) step 8: mention `revise <folder>` for changes.
5. CHANGELOG: **Added** (revise skill), **Behaviour changes** (subagents pinned to Sonnet).

## Tests
- tests/test_prompt_commands.py covers the new skill.
- If a test checks agent frontmatter (permissions / setup_check `--init`), extend it to accept `model`.

## Verify
All tests and ruff. Manual: in a workspace, `revise <folder>: <small change>`; transcript shows one tailor call,
main context under 60k.

## STOP conditions
- `permissions.py` / `setup_check.py --init` rewrites agent frontmatter and drops unknown keys.
