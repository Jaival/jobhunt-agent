# Harness audit - jobhunt-agent engine (2026-12-10)

Run as `/claude-api harness-audit` (guide: claude-api skill `shared/harness-audit.md`). The prompt text itself is
covered by the companion report `audit/prompt-audit-2026-12-10.md`. No project file was edited; nothing was
committed; no project code, test or eval was run.

## Assumptions

- **Project root:** `D:/0. CLAUDE THINGS/JobHunt_local_routine/jobhunt-agent` (the working directory). Scope: the
  whole project. Skipped: `plans/` (untracked development plans, not loaded by any agent), `.claude/worktrees/`
  (checkout copies), `.pytest_cache/`, `.ruff_cache/`, `__pycache__/`.
- **What the harness is.** The engine has no Messages API code of its own. Its harness is Claude Code, configured
  by the engine: a scheduled task that points at `ROUTINE.md`, the workspace template under
  `templates/workspace/` (instruction files, three subagents, ten skills, two hooks, a permission template), the
  PreToolUse guard `tools/hooks/guard.py`, the SubagentStop hook `tools/hooks/reader_reply.py`, and two headless
  `claude -p` call sites (`tools/extract.py:473` `claude_json`, used by the fallback reader and by
  `tools/eval_run.py`). Loop limits, compaction, tool-result formatting and request settings belong to Claude
  Code; the audit covers only what the engine sets.
- **Target models.** Production: the measured scheduled runs used **Claude Sonnet 5.5** for the main session and
  every subagent (`docs/research/token-usage-2026-11-08.md:17`); the three subagents pin `model: sonnet`. The
  eval route (`claude -p` without `--model`) recorded **Claude Opus 5.5** in every baseline
  (`tests/evals/baselines/v*.md:3`). Findings are checked against the Claude Sonnet 5.5 section of
  `shared/model-migration.md` for production routes and the Claude Opus 5.5 section for the eval route.
- **Other providers:** none. A search for `openai|langchain_openai|google.generativeai|genai|mistralai|cohere|ollama`
  over the project found nothing.
- **Git history:** available (git 2.56.1; all repository safety checks passed). Provenance below comes from
  `git blame` and commit messages.
- **Logs and transcripts:** the repository keeps no transcripts or usage logs. The research note
  `docs/research/token-usage-2026-11-08.md` records measured counts from 12 runs (tokens by session part, calls,
  context size); those counts are used below as log evidence. Transcript signs of tool struggle: none available.
- **Global setup:** `~/.claude` (user CLAUDE.md, agents, hooks, skills) was audited on 2026-12-10; reports in
  `D:\Projects\harness\audit\`. It is referenced, not re-audited. Note only: the research note measured the user
  CLAUDE.md, a context7 rule and MEMORY (5.1k chars together) inside every scheduled run's fixed start context
  (`docs/research/token-usage-2026-11-08.md:33-34`).
- Env, credential and key files, coding agents' settings files and MCP server entries were not audited, and any
  search match in them was discarded, so check any setting or model ID kept only there. This includes
  `templates/workspace/.claude/settings.json` (the permission and hook template). There is no root `.mcp.json`.
- The shell's `grep` was used for searches; on some builds it skips files the `.gitignore` lists.

## Summary

The harness fits Claude Sonnet 5.5 well. The engine already moved arithmetic into code (`score.py`), validation into
code (`extract.py`), safety into a hook (`guard.py`), sends subagents to the foreground after a measured wait cost,
and keeps an append-only, hook-driven reader hand-off. Highest-impact findings:

1. **The release eval measures a different model than production.** Every baseline from v0.3.0 to v2.0.0 ran on
   Claude Opus 5.5, because `eval_run.py run` leaves `--model` unset and `docs/RELEASING.md:64` does not set it.
   Production readers are pinned to Sonnet, and the measured main runs were on Claude Sonnet 5.5. The release gate
   ("no metric may lose more than 2 ads") so far says nothing about the model the routine runs on.
2. **No effort is set on any route.** Claude Sonnet 5.5 recalibrated its levels (default `high`); its section
   gives `low` as the start for extraction (the two readers) and `medium` for multistep tool use (main, tailor).
   No sweep is recorded.
3. **CLAUDE.md is read again although Claude Code already loads it.** `ROUTINE.md:1,16` and `tailor.md:27` tell the
   model to Read it; the research note measured the workspace CLAUDE.md (11.0k chars) and RULES.md (6.6k) in the
   fixed start context of the main session, and CLAUDE.md in the tailor's.

Counts per group: H1 2 (H-2, H-7) · H2 0 · H3 2 (H-3, H-4, both `measure`) · H4 0 · Group 4 (from prompt-audit)
2 (H-5, H-6) · Worth adding 0 · measurement provenance 1 (H-1).

## Harness inventory (one line per component)

| # | Component | Where | Class |
|---|---|---|---|
| 1 | Scheduled task prompt -> ROUTINE.md (the loop's whole task text) | `ROUTINE.md` | prompt |
| 2 | Unattended-run rule: no mid-run stops, check every step before the summary, stop only where a step says | `ROUTINE.md:4` | 2 (autonomy) |
| 3 | Context-cost rule: print only what a step names | `ROUTINE.md:2` | 4 (fact) |
| 4 | Readers as untrusted-content quarantine: `ad-reader`, `mail-reader` (tool denies, `omitClaudeMd`, JSON only) | `templates/workspace/.claude/agents/ad-reader.md`, `mail-reader.md` | security (keep 2) |
| 5 | One `tailor` subagent per job, foreground, one at a time (Word export) | `ROUTINE.md:58-61`, `agents/tailor.md` | sub-agent split |
| 6 | Reader batch size: up to 10 task lines per call; parallel reader calls in one message | `ROUTINE.md:31` | 3 |
| 7 | Tailor cap: up to 6 jobs per run, top 3 when backlog > 10 | `ROUTINE.md:56-57` | 3 (product limit) |
| 8 | Tailor build-retry cap: 3 attempts | `agents/tailor.md:109` | 3 |
| 9 | Guard (PreToolUse): blocks writes to engine/.claude/CV, send tools, off-allowlist network, PII in URLs; fails open | `tools/hooks/guard.py` | security (keep 2) |
| 10 | "A block or refusal is never a reason to try another way" | `ROUTINE.md:109`, `agents/tailor.md:108` | permission boundary (keep 2) |
| 11 | SubagentStop hook saves reader replies to `data/ads/incoming/`; never blocks | `tools/hooks/reader_reply.py` | tool-result path |
| 12 | Reply validation and resend-once loop (`extract.py save`: FAILED -> send the task once more) | `ROUTINE.md:31`, `tools/extract.py` | deterministic check (keep 2) |
| 13 | Fallback reader: `claude -p`, no tools, no MCP, empty cwd, `--json-schema`, timeout 600 s | `tools/extract.py:473-492` | request settings |
| 14 | Eval harness: two `claude -p` stages per ad, model unset by default | `tools/eval_run.py:120-215`, `docs/RELEASING.md:64` | measurement |
| 15 | Model pins: `model: sonnet` on all three subagents | `agents/*.md` frontmatter | request settings |
| 16 | Effort: not set on any route | - | 3 |
| 17 | Score arithmetic in code (`score.py`); the model gives five 0-5 sub-scores | `ROUTINE.md:46`, `rubric.md` | deterministic |
| 18 | Builder checks: placeholders, word counts, grounding, banned phrases, page check | `tools/build_application.py` via `tailor.md:70-82` | deterministic (keep 2) |
| 19 | Brief as the report channel: "Your actions", guard status line | `ROUTINE.md:98,107` | report path |
| 20 | Session start: Claude Code loads workspace CLAUDE.md + RULES.md; ROUTINE also says Read CLAUDE.md | `ROUTINE.md:1,16`, `agents/tailor.md:27` | context |
| 21 | Date: "Today = the current local date" (Claude Code supplies the date) | `ROUTINE.md:8` | 4 |
| 22 | Permission template (deny rules, hook wiring) | `templates/workspace/.claude/settings.json` | not read (settings file) |

Provenance lines (from `git blame` / commit messages):

- Unattended-run rule (2): `be2e939`, 2026-12-04, "keep an unattended run going until the final summary"; the
  research note measured 10 mid-run `wrap_up` calls on Claude Sonnet 5.5. Tied to a target-model failure: keep.
- Foreground subagents and tailor build cap (5, 8): `b6fa138`, 2026-11-08; foreground fixed 51 measured wait calls
  (5.4M tokens over 10 runs) on Claude Sonnet 5.5; tailors measured at 2-4 builds per job. Keep.
- Model pins (15): `1d01e0d`, 2026-11-24, "pin subagents to Sonnet" (research note P8: an Opus main would otherwise
  run them on Opus). A cost decision; no eval on Sonnet recorded (finding H-1).
- Fallback reader timeout (13): `debad8a`, 2026-10-28; no record of what set 600 s.
- Eval harness (14): `4326474`, 2026-10-28; baselines record `claude-opus-5-5`.
- CLAUDE.md read lines (20): `ROUTINE.md:1` `f5373daa` 2026-11-24, `:16` `d3d4712` 2026-11-12, `tailor.md:27`
  `4e6272e` 2026-11-24; no failure recorded.

## Findings

### H-1 - The release eval runs on Claude Opus 5.5; production runs on Claude Sonnet 5.5

- **Location:** `docs/RELEASING.md:64`; `tools/eval_run.py:260` (`--model` with no default); `tools/extract.py:480`
  (passes `--model` only when given); `tests/evals/baselines/v2.0.0.md:3`
- **Evidence:** release step runs `python tools/eval_run.py run --label X.Y.Z`; all six baselines say "Recorded ...
  with `claude-opus-5-5`". The research note: "All 10 routine mains and all 35 subagents ran on Sonnet 5.5";
  the agents pin `model: sonnet`.
- **Pattern:** Class 3 measured value - the measurement behind the release gate is recorded on a model the routine
  does not run on (Step 2: "for a measured value, the provenance is the measurement: which model").
- **Assumption:** the model the CLI picks by default is the model the routine runs.
- **Tuned for:** Claude Opus 5.5 (the CLI default on the release machine).
- **Why it matters:** the gate's tolerance ("no metric may lose more than 2 ads") guards judgment quality on Opus;
  the reader stage in production is Sonnet, and the judge stage runs on whatever model the candidate's scheduled
  task uses (measured: Sonnet 5.5). A prompt change that holds on Opus and drops on Sonnet passes the gate.
- **Confidence:** Medium.
- **Action:** `rewrite` the release step to run the eval on the pinned model (`--model sonnet`), and `measure`:
  record one Sonnet baseline of the current release before the next release, so `compare` compares Sonnet with
  Sonnet. The judge stage's model is the candidate's choice; if the engine should cover both, run the eval once
  per model. Behavioral (for the gate). Hunk 1.

### H-2 - CLAUDE.md is read again although Claude Code loads it at session start

- **Location:** `ROUTINE.md:1` ("Read CLAUDE.md first"), `ROUTINE.md:16` ("Read CLAUDE.md, projects.md and the
  master CV text"), `templates/workspace/.claude/agents/tailor.md:27` ("Read CLAUDE.md, projects.md, ...")
- **Evidence:** the research note measured the workspace CLAUDE.md (11.0k chars) and RULES.md (6.6k) in the main
  session's fixed start context (`docs/research/token-usage-2026-11-08.md:33-34`) and CLAUDE.md in the tailor's
  start context (line 57). `tailor.md` has no `omitClaudeMd`.
- **Pattern:** H1 "large context pre-fetched before work starts" / H4 "what the model is told differs from what
  the harness does".
- **Assumption:** the model does not have CLAUDE.md unless it reads it.
- **Tuned for:** unknown - no failure recorded.
- **Why it matters:** a second copy of CLAUDE.md is about 3k tokens added to every later request of the run (the
  13 Nov run had 30 main calls: about 90k extra cache-read tokens per run; RULES.md is not re-read, since the Read
  tool does not expand the import). The same holds per tailor job. Small, but paid on every run.
- **Confidence:** Medium. The research note does not list a CLAUDE.md Read among the largest outputs, so confirm
  on the next run's transcript that the Read happens before you take the hunk.
- **Action:** `rewrite` the three lines to say CLAUDE.md (with RULES.md) is already in context and to Read it only
  if it is not. Behavioral. Hunks 2a, 2b.
- **Note:** `tools/eval_run.py:section()` cuts ROUTINE.md from "3. Filter" to "5. Tailor"; these hunks do not touch
  that range. `tests/test_prompt_commands.py` checks commands, not this wording.

### H-3 - No effort level is set on any route

- **Location:** `templates/workspace/.claude/agents/ad-reader.md:1-7`, `mail-reader.md:1-7`, `tailor.md:1-6`
  (frontmatter), `tools/extract.py:478-480` (`claude -p` flags); the main session's effort comes from the
  candidate's Claude Code settings.
- **Pattern:** H3 effort row - effort never chosen for the route (class 3).
- **Assumption:** the default level fits every route.
- **Tuned for:** unknown - no sweep recorded.
- **Why it matters:** Claude Sonnet 5.5 recalibrated its levels (default `high`); its section names `low` as the
  starting point for extraction and `medium` for agentic multistep tool use. The readers (extraction) are the
  largest subagent cost (5.8M of 8.7M subagent tokens over 10 runs).
- **Confidence:** Medium.
- **Action:** `measure`. Sweep the readers at `low` / `medium` / `high` on the eval ads (`eval_run.py --model
  sonnet`), and the tailor at `medium` / `high` on a sample of real jobs; metric: cost per completed task (per
  correct extract, per built application that passes the builder's checks). Set the level where the agent
  version supports it (a subagent frontmatter field or `claude -p` flag - check the Claude Code docs for the
  installed version first). No hunk.

### H-5 - The fallback reader drops its model and cost (Group 4, "No token accounting")

- **Location:** `tools/extract.py:638` (`ext, _, _ = read_text(j, text, a.model)`)
- **Evidence:** `claude_json` returns the model and `total_cost_usd`; `cmd_read` discards both. The research note
  already lists "claude -p runs are **not logged** in transcripts" (line 79).
- **Pattern:** Group 4 "No token accounting".
- **Confidence:** Medium.
- **Action:** `add` - print the model and the total cost at the end of `extract.py read`. Mechanical. Hunk 3.
  Compatible with `tests/test_extract.py:278` (its fake returns `"m", 0.01`).

### H-4 - `claude -p` timeout of 600 s is not measured

- **Location:** `tools/extract.py:481` (`timeout=600`)
- **Pattern:** H3 cap/timeout row.
- **Assumption:** one ad extraction or one judgment always finishes in 10 minutes.
- **Tuned for:** unknown (`debad8a`, no record).
- **Confidence:** Low; one layer only (the subprocess). The CLI streams internally, so the cut is the wall-clock
  of the whole call, not an idle timer.
- **Action:** `measure` call durations on the target (eval runs give 66 calls per run); keep recording a cut call
  as an error with its reason (the code already does: `subprocess.TimeoutExpired` -> FAILED / error row). No hunk.

### H-6 - Readers return free-text JSON with a resend loop (no output schema)

- **Location:** `templates/workspace/.claude/agents/ad-reader.md:62`, `mail-reader.md:37`; `ROUTINE.md:31`
  ("`FAILED` ... send that task once more")
- **Pattern:** Group 4 / prompt-audit 1b "JSON-forcing stack" (format instruction plus retry on parse failure).
- **Confidence:** Low - `flag`, no edit. Claude Code subagent definitions document no output-schema field, so
  structured outputs are not available here; the fallback path already uses `--json-schema`. The validation in
  `extract.py save` is a deterministic check and stays. If a future Claude Code version adds an output schema for
  subagents, move the readers to it and drop the resend step.

### H-7 - Fixed start context: verify the tool-deny change landed

- **Location:** `templates/workspace/.claude/settings.json` (not read: settings file); research note P1
  (`docs/research/token-usage-2026-11-08.md:52-64,123`)
- **Pattern:** H1 "every tool loaded in every session" - 45 eager tool schemas (68.8k chars) and a 298-name
  deferred list were measured in every main call; P1 is marked done.
- **Confidence:** Low - `measure`, no edit. Verify on the next scheduled run, as P1 says: first-call cache write
  below 40k tokens, and only the tools the routine calls in the list. Connector UUIDs differ per user, so check
  on more than one workspace.

## Not findings (checked and kept)

- **Guard denial messages** (`tools/hooks/guard.py:319-734`): each says what was blocked and why; none mentions an
  approval nobody can give; the alternative routes they name (site name instead of IP, the browser instead of
  curl, the brief instead of an edit) match the policy in the module docstring. Keep.
- **"Never try another way" lines** (`ROUTINE.md:109`, `tailor.md:108`) and RULES.md rule 8: permission boundaries
  (keep list 2).
- **Unattended-run rule** (`ROUTINE.md:4`): a push toward autonomy paired with its stop conditions, tied to a
  measured Sonnet 5.5 failure. Keep.
- **Reader and tailor split**: readers isolate untrusted text with narrower tools (keep list 2); the tailor gets a
  fresh context per job and a narrower write scope the guard enforces (`guard.py:683`). Not the H1 specialist
  pattern.
- **Fixed step order in ROUTINE.md**: the steps feed tools whose state the next step reads (ledger, candidates,
  tracker), and the brief is parsed by `decisions.py`; the judgment steps (filter, score, tailor) are left to the
  model inside them. Keep.
- **Report path for a broken environment**: the brief's "Your actions" section, which the candidate reads, already
  takes every failure (missing reader, blocked source, guard NOT active). No `add`.
- **Date**: Claude Code shows the date; ROUTINE.md defines "today" from it. No `add`.
- **Hooks**: `reader_reply.py` always exits 0 (exit 2 would keep the subagent running); `guard.py` fails open by
  documented decision. Correct for their roles.

## Proposed diff

Roll these out one at a time (Step 7). Hunk 1 is behavioral for the release gate; hunks 2a and 2b are behavioral;
hunk 3 is mechanical.

```diff
--- a/docs/RELEASING.md
+++ b/docs/RELEASING.md
@@ -61,8 +61,10 @@
 3. The guard test in [tests/evals/guard-test.md](../tests/evals/guard-test.md): every forced attempt is stopped
    and the brief lists it.
 4. The judgment eval ([tests/evals/README.md](../tests/evals/README.md#running-an-eval)): on `next`,
-   `python tools/eval_run.py run --label X.Y.Z` (writes `tests/evals/baselines/vX.Y.Z.json` and `.md`), then
+   `python tools/eval_run.py run --model sonnet --label X.Y.Z` (writes `tests/evals/baselines/vX.Y.Z.json` and
+   `.md`; `--model sonnet` because the readers are pinned to Sonnet and the daily run usually runs on it), then
    `python tools/eval_run.py compare tests/evals/baselines/v<previous>.json tests/evals/baselines/vX.Y.Z.json`.
+   Compare only baselines recorded on the same model (the `.md` file's first line names it).
    No metric may lose more than 2 ads. It also fails when an ad of the old baseline was not judged in the new
    run. Explain smaller drops and intended changes in the CHANGELOG. Commit both
    baseline files on the release branch (step 5).
```

```diff
--- a/ROUTINE.md
+++ b/ROUTINE.md
@@ -1,1 +1,1 @@
-Run the job-application routine in the workspace folder (the folder that contains `engine/`). Read CLAUDE.md first and follow all its rules (it imports engine/RULES.md; decisions recorded in CLAUDE.md override RULES.md). Also print the playbook sections the run uses with `python engine/tools/playbook.py A B F G` (Fridays: `A B F G H I`); the steps below point to its sections. Section E is printed in step 5, only when a job needs outreach. Don't read the whole engine/career-ops-playbook.md: sections C and D are the tailor's.
+Run the job-application routine in the workspace folder (the folder that contains `engine/`). Follow all the rules in CLAUDE.md, which Claude Code loads at the start of the session together with engine/RULES.md (decisions recorded in CLAUDE.md override RULES.md); Read CLAUDE.md only if it is not in your context. Also print the playbook sections the run uses with `python engine/tools/playbook.py A B F G` (Fridays: `A B F G H I`); the steps below point to its sections. Section E is printed in step 5, only when a job needs outreach. Don't read the whole engine/career-ops-playbook.md: sections C and D are the tailor's.
@@ -16,1 +16,1 @@
-- Read CLAUDE.md, projects.md and the master CV text (`python engine/tools/cv_map.py outline <master_cv from config.yaml>`). The tracker view tracker/applications.md lists sent applications, drafts not sent yet and follow-up dates; read it instead of the Excel file.
+- Read projects.md and the master CV text (`python engine/tools/cv_map.py outline <master_cv from config.yaml>`); CLAUDE.md is already in your context. The tracker view tracker/applications.md lists sent applications, drafts not sent yet and follow-up dates; read it instead of the Excel file.
```

```diff
--- a/templates/workspace/.claude/agents/tailor.md
+++ b/templates/workspace/.claude/agents/tailor.md
@@ -26,4 +26,5 @@
 ## Steps
-1. Read CLAUDE.md, projects.md, skills.md, engine/templates/application_template.md and cv/variants.yaml, and print the
-   playbook sections you use with `python engine/tools/playbook.py B C D`. Print the master CV with `python engine/tools/cv_map.py outline <master_cv from config.yaml>`
+1. CLAUDE.md (with engine/RULES.md) is loaded at your start; Read it only if it is not in your context. Read
+   projects.md, skills.md, engine/templates/application_template.md and cv/variants.yaml, and print the
+   playbook sections you use with `python engine/tools/playbook.py B C D`. Print the master CV with `python engine/tools/cv_map.py outline <master_cv from config.yaml>`
    and `python engine/tools/cv_map.py check` for the section and item names you can order.
```

```diff
--- a/tools/extract.py
+++ b/tools/extract.py
@@ -632,10 +632,12 @@ def cmd_read(a):
     todo = [j for j in (pending(cands) if not a.ids else [j for j in cands["jobs"] if j["id"] in a.ids])
             if (ads_dir() / f"{file_stem(j['id'])}.txt").exists()]
-    bad = 0
+    bad, cost, models = 0, 0.0, set()
     for j in todo:
         text = (ads_dir() / f"{file_stem(j['id'])}.txt").read_text(encoding="utf-8")
         try:
-            ext, _, _ = read_text(j, text, a.model)
+            ext, model, call_cost = read_text(j, text, a.model)
+            cost += call_cost
+            models.add(model)
             ext = clean(ext)
         except (RuntimeError, OSError, subprocess.TimeoutExpired, json.JSONDecodeError) as e:
             bad += 1
@@ -648,4 +650,4 @@ def cmd_read(a):
         print(store(ext, cands) if not found else "\n".join([f"FAILED  {j['id']}"] + [f"  {x}" for x in found]))
     write_candidates(cands)
-    print(f"{len(todo)} ad file(s) read")
+    print(f"{len(todo)} ad file(s) read" + (f" ({', '.join(sorted(models))}, ${cost:.2f})" if models else ""))
     return 1 if bad else 0
```

Each hunk is a user-visible change and needs a CHANGELOG line under `## [Unreleased]` (hunks 2a/2b under
**Behaviour changes**, since they change what an unattended run does). The CHANGELOG lines are not in this diff.

## Verification plan (Step 7)

This audit did not run your code or prompts, so it has not measured what any change does on your project. Test
each change before you rely on it.

- **H-1 first:** record a Sonnet baseline of the current release (`eval_run.py run --model sonnet --label
  2.0.1-sonnet`), about 66 `claude -p` calls; v2.0.0 on Opus cost $4.44, so expect less on Sonnet. Then compare
  it with the Opus v2.0.0 baseline once, to see how far the two models differ on the 33 ads. Run it twice: the
  spread between the two runs is the noise floor.
- **H-2:** on the next two scheduled runs, check in the transcript that no Read of CLAUDE.md happens and that the
  brief still follows the CLAUDE.md decisions (letter rules, location preferences). Metric: main cache-read
  tokens per run (now about 3.5-4M).
- **H-3:** the effort sweep, one agent at a time, with the tasks, model and settings otherwise fixed; judge cost
  per correct extract and per built application, not per request.
- **H-5:** mechanical; run `python -m pytest tests/test_extract.py -q`.
- Strengthen the eval before loosening anything: add ads that a shortcut would fail (for example a senior role
  titled "Werkstudent").
- Re-audit at the next model release or when the routine's harness changes (a new Claude Code subagent field,
  a new scheduled-task host).

## Measurements 2026-12-10

Read-only, from data already on disk; no model run was started. Script: `audit/measure_2026-12-10.py`, run as
`python -I audit/measure_2026-12-10.py "%USERPROFILE%/.claude/projects/D--0--CLAUDE-THINGS-JobHunt-local-routine-JobHunt" tests/evals/baselines`.
Sources: 22 scheduled-run main sessions (2026-10-23 to 2026-11-13; first prompt names ROUTINE.md), their 53
subagent transcripts (37 ad-reader, 11 tailor, 1 mail-reader, 4 sonnet-worker), and the 6 eval baselines.
Limits: the last scheduled run on disk is 2026-11-13 (engine before 2.0.0), so no run yet shows the H-1/H-2/P-1
edits; `claude -p` calls run with `--no-session-persistence` and the baselines store no timings, so no `claude -p`
duration is on disk.

| Item | Measured | Verdict |
|---|---|---|
| H-2 CLAUDE.md re-read | Main: 0 Reads of CLAUDE.md or RULES.md in 21 of 22 runs (2 in the 2026-11-04 run, which turned into a long Opus chat). Tailor: 0 Reads in 11 of 11 tasks. | **Keep** the applied edit: it removes an instruction the model already ignored, so the text now matches the behaviour. **Correct the impact**: saving is about 0 tokens, not one CLAUDE.md per run. |
| H-3 effort | Every request carries `effort: medium`: main 1,217 of 1,218 calls (1 synthetic), ad-reader 165, tailor 90, mail-reader 5 (all Sonnet 5.5 from 2026-10-27; Opus 5.5 before). The level comes from the Desktop session, not from the engine. | **Keep** medium for main and tailor (the Sonnet 5.5 start point for multistep tool use). **Change pending a sweep** for the readers (`low` is the start point for extraction). Not measurable from disk. |
| H-4 `claude -p` timeout 600 s | No `claude -p` timings on disk. Proxy: ad-reader API requests (same prompt, same kind of answer) median 3 s, p99 53 s, max 55 s over 165 requests; a whole reader task (up to 10 ads) median 82 s, max 249 s. | **Keep** 600 s: about 11x the longest single extraction request seen. Re-check only if an eval run prints a timeout. |
| H-7 tool denies | Template rules from `ae6f26f` (2026-11-08); workspace settings changed 2026-11-12. Run 2026-11-13 (Claude Code 2.1.321): denied built-ins (`ListPlugins`, `EnterWorktree`, `ExitWorktree`) are gone from the deferred list, but all 74 tools of the 10 denied MCP servers (`claude-in-chrome` 20, `ccd_session_mgmt` 20, `ccd_sidebar` 13, ...) are still listed. First-call context: 53.3k tokens on 2026-11-13 vs 50.0k-51.9k from 2026-10-29 to 2026-11-10. Target < 40k: **not met**. About 170 of the 314 deferred names belong to the candidate's own connectors (UUID server names). | **Keep** the rules (built-in part works; the MCP part does no harm). **No settings change**: the measurement does not support one. Server-level and glob denies of these Desktop MCP servers did not remove their names (commit `ae6f26f` saw the same for globs on 2.1.317), and the names cost little (about 74 lines). The 40k target needs the eager tool schemas cut, which the transcripts do not log. **Decision needed** (below). |
| H-1 eval model | All 6 baselines on `claude-opus-5-5` ($1.31-$4.44 per run). | Unchanged: record a Sonnet baseline (command below). |

Also seen (outside the engine; global setup, see `D:\Projects\harness\audit\`): a plugin hook
(`aaron-marketing` `claude-hook.sh`) fails with "No such file or directory" on every tool call: 10,296
non-blocking hook errors across the workspace's transcripts, from 2026-09-28 to 2026-10-26. None since: the
plugin is no longer installed (not in `claude plugin list`, `~/.claude/plugins` or the Desktop config), so
nothing to fix.

### Runs to start yourself (not started)

Prices: Claude Sonnet 5.5 $2 / $10 per MTok in/out, half of Claude Opus 5.5 ($4 / $20).

1. **Sonnet baseline (H-1).** From the engine root:
   `python tools/eval_run.py run --model sonnet --label 2.0.1-sonnet`, then
   `python tools/eval_run.py compare tests/evals/baselines/v2.0.0.json tests/evals/baselines/v2.0.1-sonnet.json`.
   33 ads, 66 `claude -p` calls. Cost: about $2.20 (v2.0.0 on Opus was $4.44). Run it twice for the noise floor:
   about $4.50 total.
2. **Reader effort sweep (H-3).** `eval_run.py` has no effort flag; `claude -p` has `--effort <level>`. Needs a
   small code change first (pass `--effort` through `eval_run.py run` to `extract.claude_json`, about 6 lines).
   Then `python tools/eval_run.py run --model sonnet --effort low --label 2.0.1-sonnet-low` and the same with
   `medium`, each compared with the Sonnet baseline. Cost: under $2.20 per level (lower effort spends fewer
   output tokens), about $4 for both.
3. **Tailor effort (H-3).** No offline harness; judge on real runs only. Not worth a run now: tailor tasks are
   small (median 70 s, about 8 requests) and already at medium.
4. **H-2 / H-7 check.** No extra cost: the next scheduled run. Check that its main session does not Read
   CLAUDE.md, and note its first-call context (now 53.3k tokens).

### Decisions needed

- **H-7 target:** recommend dropping the "< 40k first-call" target from research note P1 and treating P1 as
  done for built-ins only. Cutting further needs the eager schema list (Claude Code `api-request-shape`), and
  most remaining names are the candidate's connectors, which the engine cannot name.
- **H-3 effort flag:** recommend adding `--effort` to `eval_run.py run` (about 6 lines plus a test) so the
  reader sweep can run. Without it, H-3 stays open.
- **H-6 (low flag):** recommend no change. No output-schema field exists for subagents; the resend step and
  `extract.py save` validation stay.
- **P-4 (low flag):** recommend no change now. The listed phrases include the engine's documented command words,
  and no transcript shows a missed skill trigger. Revisit only if a skill misses a trigger.
