# Prompt audit - jobhunt-agent engine (2026-12-10)

Run as `/claude-api prompt-audit` (guide: claude-api skill `shared/prompt-audit.md`), together with
`/claude-api harness-audit` (`audit/harness-audit-2026-12-10.md`); where the two guides overlap, the harness guide's
rules on paths, searches, git and settings files applied. No project file was edited; nothing was committed; no
project code, test or eval was run.

## Assumptions

- **Project root:** `D:/0. CLAUDE THINGS/JobHunt_local_routine/jobhunt-agent` (the working directory). Scope: the
  whole prompt surface (inventory below). Skipped: `plans/` (untracked development plans, not loaded by any agent),
  `.claude/worktrees/` (checkout copies), `CHANGELOG.md`, `docs/` other than the research note (human docs, not
  loaded by the routine), `tests/evals/ads/*.md` (eval data: ad text, untrusted).
- **Target models.** No model is named in the request. Per the guide: the instruction files Claude Code loads for
  the main session (ROUTINE.md, RULES.md, ONBOARDING.md, the playbook, rubric, workspace CLAUDE.md, the skills) are
  audited against **Claude Opus 5.5** (the model running this audit); the three subagent files pin
  `model: sonnet` and are audited against **Claude Sonnet 5.5**; the eval system prompt built in
  `tools/eval_run.py:81` is application code whose recorded model is **Claude Opus 5.5**. The measured scheduled
  runs used Claude Sonnet 5.5 for the main session too (`docs/research/token-usage-2026-11-08.md:17`); every finding
  below holds on both models.
- **Other providers:** none found.
- **Git history:** available (git 2.56.1; repository safety checks passed).
- **Global setup:** `~/.claude` was audited on 2026-12-10 (`D:\Projects\harness\audit\`); referenced only.
- Env, credential and key files, coding agents' settings files and MCP server entries were not audited, and any
  search match in them was discarded, so check any setting or model ID kept only there. This includes
  `templates/workspace/.claude/settings.json`. There is no root `.mcp.json`.
- The shell's `grep` was used for the signal searches; on some builds it skips files the `.gitignore` lists.

## Summary

The prompt surface is in good shape for current models. It is written in plain, reasoned sentences with no
pressure language (zero all-caps `MUST|NEVER|ALWAYS|CRITICAL|IMPORTANT`), no reasoning scaffolds, no "double-check"
rituals, no anti-narration rules, and no identity stubs. Rules carry their reasons, and the engine moved the parts
a model gets wrong into code: score arithmetic (`score.py`), extract validation (`extract.py`), grounding and
placeholder checks (`build_application.py`), and tool-command existence (`tests/test_prompt_commands.py`).

Highest-impact findings:

1. **Two ROUTINE.md lines disagree on what goes into the "Apply today" table** (line 63: every `build: OK` job;
   line 97: the top 3). With up to 6 tailored jobs per run, jobs 4-6 have no stated place in the brief.
2. **A numeric output ceiling in the `job-status` skill** ("Reply in at most 15 lines").
3. **A migration-relative heading in the playbook** ("replaces the single 14-day follow-up").

The CLAUDE.md re-read (ROUTINE.md:1,16; tailor.md:27) is reported once, in the harness report (H-2).

Counts per group: Group 1 2 (1d 1, 1f 1) · Group 2 1 (+1 low flag) · Group 3 0 · Group 4 2 (in the harness report:
H-1 eval model, H-5 token accounting; H-6 low flag).

This audit did not run your code or prompts, so it has not measured what any change does on your project. Test
each change before you rely on it.

## Inventory

| Surface | Files | Loaded |
|---|---|---|
| Routine prompt | `ROUTINE.md` | read by the main session each scheduled run |
| Rules | `RULES.md` | imported by the workspace CLAUDE.md (every session) |
| Instruction file template | `templates/workspace/CLAUDE.md`; samples `examples/sample-workspace*/CLAUDE.md` | every workspace session; the sample is part of the eval prompt |
| Reference text read on demand | `career-ops-playbook.md` (via `tools/playbook.py`), `rubric.md`, `ats-checklist.md`, `ONBOARDING.md`, `UPGRADING.md` "Steps for Claude" | by step |
| Subagents | `templates/workspace/.claude/agents/ad-reader.md`, `mail-reader.md`, `tailor.md` | per call |
| Skills | `templates/workspace/.claude/skills/{ats-review,job-status,onboarding,remap-cv,revise,sent,skills,tailor,update-engine,why}/SKILL.md` | descriptions every session; bodies on trigger |
| Schema with field descriptions | `templates/ad_extract.schema.json` | read by the ad reader; inlined in the fallback prompt |
| Templates the model fills | `templates/application_template.md`, `templates/workspace/{companies,sources,skills,projects,custom}.md` | by step |
| Prompt-building code | `tools/extract.py:495` `reader_prompt()` (ad-reader body + schema), `tools/eval_run.py:81` `system_prompt()` (ROUTINE steps 3-4 + rubric + sample CLAUDE.md) | `claude -p` calls |
| Request code | `tools/extract.py:473` `claude_json()`: `--tools ""`, `--strict-mcp-config`, `--json-schema`, `--system-prompt-file`, optional `--model` | fallback reader, eval |
| Guard and hook messages the model reads | `tools/hooks/guard.py` (block reasons), `tools/hooks/reader_reply.py` | per tool call |

## Findings

### P-1 - ROUTINE.md: "Apply today" holds every built job (line 63) or the top 3 (line 97)

- **Location:** `ROUTINE.md:63` and `ROUTINE.md:97`
- **Evidence:** line 63: "`build: OK` -> the "Apply today" table, with `personalise` as its sentence and the
  `keywords` line's ATS match." Line 97: ""Apply today" table, top 3: role type, role, company, score, ...". Line 56
  allows up to 6 tailored jobs per run.
- **Pattern:** Group 2, "Instructions that contradict each other".
- **Why obsolete:** the model must reconcile the two; on a day with 4-6 built jobs it either breaks the "top 3"
  table or leaves built jobs out of the top half. `git blame`: line 63 from `4e6272e7` (2026-11-24 00:42), line
  97 from `7eec902c` (2026-11-24 00:48), so line 97 is newer.
- **Confidence:** Medium (two lines rule differently; which reading is meant is an assumption).
- **Action:** `rewrite` the older line 63 to match line 97, assuming the top 3 stay the table and the other built
  jobs go to "Drafts waiting to be sent" (step 8 Details), which already lists drafts of the last 14 days. If
  instead every built job belongs in the table, change line 97 instead. Proposed only: a Group 2 conflict edit is
  never applied on a blanket request.

### P-2 - job-status skill: numeric reply ceiling

- **Location:** `templates/workspace/.claude/skills/job-status/SKILL.md:12`
- **Evidence:** "4. Reply in at most 15 lines:"
- **Pattern:** Group 1f / 1b, "hard word caps" (output-shaping choreography).
- **Why obsolete:** current models size a status summary to its content; a numeric clamp makes the model cut items
  on a busy day (more drafts, interviews and actions than fit) instead of keeping the ones the candidate needs.
  The goal ("at a glance") survives without the number.
- **Confidence:** Medium.
- **Action:** `rewrite` to "Reply with a short summary the candidate can read at a glance:". The list of what the
  summary holds stays.

### P-3 - Playbook heading written as a diff against an older version

- **Location:** `career-ops-playbook.md:69`
- **Evidence:** "## F. Follow-up cadence (replaces the single 14-day follow-up)"
- **Pattern:** Group 1d, "Migration-relative phrasing".
- **Why obsolete:** the model never saw the single 14-day follow-up; the parenthesis implies an alternative rule
  that does not exist. `tools/playbook.py` prints this heading line in every run that prints section F (main,
  daily), so it is read every weekday.
- **Confidence:** Medium.
- **Action:** `rewrite` to "## F. Follow-up cadence". `tools/playbook.py:21` splits on `## <letter>. `, so the
  section letter and parsing are unchanged.

### P-4 - Skill descriptions enumerate trigger phrases (flag)

- **Location:** every `templates/workspace/.claude/skills/*/SKILL.md:3`, for example `job-status/SKILL.md:3`
  ("Use when the user says "status", "job status", "where am I", "what's open" or "show my pipeline".")
- **Pattern:** Group 2, "Trigger-case enumeration".
- **Why:** descriptions ride in every session; lists of near-synonyms generalize worse than an intent category.
  But this is routing text (keep list 6), several phrases are the engine's documented command words (RULES.md
  "Commands"), and the candidate may not be technical.
- **Confidence:** Low - `flag`, no edit. If a skill misses triggers, name the intent ("asks for an overview of
  the job hunt") and keep the command word, rather than adding phrases.

### Cross-references (reported in the harness report)

- **H-2** CLAUDE.md read again although loaded at session start (`ROUTINE.md:1,16`, `tailor.md:27`) - Group 2
  "Volatile specifics" claim about the harness, Medium, with hunks there.
- **H-1** the eval prompt is measured on Claude Opus 5.5 while the routine runs on Claude Sonnet 5.5 - Group 4.
- **H-5** the fallback reader discards model and cost - Group 4 "No token accounting".
- **H-6** reader JSON-only reply with a resend loop - Group 1b JSON-forcing stack; `flag` only, because Claude Code
  subagents have no output-schema field and the fallback path already uses `--json-schema`.

## Checked and clean

- **Group 1a pressure language:** none. Emphasis is limited to bold step labels, each with a reason.
- **Group 1b scaffolds:** none. No think-step-by-step, scratchpad, prefill or sampling parameters; JSON on the
  `claude -p` path goes through `--json-schema`. The eval judgment's `reasons` field asks for "two sentences" of
  explanation of the answer, which is allowed (not a reproduction of internal reasoning).
- **Group 1c:** ROUTINE.md is a numbered procedure, but order matters there (each step reads the files and ledger
  state the previous step wrote, and `decisions.py` parses the brief): keep list 3. The judgment steps inside it
  (filter, score, tailor) state outcomes and anchors, not choreography.
- **Group 1d:** no retired model names, no verification rituals (tailor.md:67-69 "re-read the letter against the
  master CV, CLAUDE.md and projects.md. Every number and tool must come from them" names a specific check and
  saves one-minute PDF rebuilds: context, keep), no update suppressors, no tool-use discouragement, no delegation
  mandate (one tailor per job is a context and permission split the guard enforces).
- **Group 1e prohibitions:** each carries its reason or a business rule (never send, never claim gaps, no
  placeholders, untrusted ads); banned phrases in letters are also enforced by the builder.
- **Group 2 approval gates:** ONBOARDING.md:39 (ask before `pip install`) and `update-engine/SKILL.md:9` (no commit,
  push or delete without asking) name specific outward-facing or destructive actions: keep.
- **Group 2 volatile specifics:** the engine paths named in prompts exist (`templates/ad_extract.schema.json`,
  `templates/application_template.md`, `ats-checklist.md`, `UPGRADING.md`, `ONBOARDING.md`, `rubric.md`,
  `career-ops-playbook.md`, `tools/hooks/guard.py`); tool commands and flags are checked by
  `tests/test_prompt_commands.py`. Not checked: workspace paths (`data/`, `daily/`, `applications/`), which exist
  only in a workspace, and the obscura browser tool names in `ad-reader.md:20-21` (an installed MCP server, which
  failed to connect in this session).
- **Group 3 tool descriptions:** the three subagent `description` fields say what the agent does, when to use it
  and when not; no steering or examples.
- **Guard messages:** each says what was blocked and why, with no approval promise (details in the harness report).

## Proposed diff

One finding per hunk. All three are behavioral wording changes; P-1 is proposed only (Group 2 conflict).

```diff
--- a/ROUTINE.md
+++ b/ROUTINE.md
@@ -63,1 +63,1 @@
-  - `build: OK` -> the "Apply today" table, with `personalise` as its sentence and the `keywords` line's ATS match.
+  - `build: OK` -> the "Apply today" table for the top 3 (step 8), with `personalise` as its sentence and the `keywords` line's ATS match; other built jobs go under "Drafts waiting to be sent" with the same sentence and match.
```

```diff
--- a/templates/workspace/.claude/skills/job-status/SKILL.md
+++ b/templates/workspace/.claude/skills/job-status/SKILL.md
@@ -12,1 +12,1 @@
-4. Reply in at most 15 lines:
+4. Reply with a short summary the candidate can read at a glance:
```

```diff
--- a/career-ops-playbook.md
+++ b/career-ops-playbook.md
@@ -69,1 +69,1 @@
-## F. Follow-up cadence (replaces the single 14-day follow-up)
+## F. Follow-up cadence
```

`templates/workspace/.claude/skills/job-status/SKILL.md` is installed into workspaces by "update the engine";
`tools/upgrade.py` and `tests/test_skills.py` hold no copy or hash of its text, and no test or tool matches the
"Follow-up cadence" heading. Each hunk needs a CHANGELOG line under `## [Unreleased]`; P-1 changes what an unattended run writes, so it goes
under **Behaviour changes**.

## Verification (Step 7)

- **P-1:** on the next weekday run with more than 3 built jobs, check that the top 3 are in "Apply today" and the
  rest under "Drafts waiting to be sent", and that `decisions.py` still parses the brief
  (`python -m pytest tests/test_decisions.py -q`).
- **P-2:** run "status" in a workspace with many drafts; the reply keeps every item the skill lists.
- **P-3:** `python engine/tools/playbook.py F` prints the section; `python -m pytest tests/test_playbook.py -q`.
- Before deleting or changing any prompt text, search the project for the exact string (tests and parsers can
  match it); done for the three hunks above: only `career-ops-playbook.md:69` holds the heading text, and no test
  asserts "at most 15 lines" or the line-63 wording.
- Re-run this audit at the next model release or when the scheduled task moves to another model.
