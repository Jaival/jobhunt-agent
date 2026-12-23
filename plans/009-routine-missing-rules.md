# Plan 009: ROUTINE.md has a rule for every case, and no step the run cannot do

> **Executor instructions**: Follow this plan step by step. Run every
> verification command and confirm the expected result before moving to the
> next step. If anything in the "STOP conditions" section occurs, stop and
> report — do not improvise. When done, update the status row for this plan
> in `plans/README.md` — unless a reviewer dispatched you and told you they
> maintain the index.
>
> **Drift check (run first)**: `git diff --stat c4b6e05..HEAD -- ROUTINE.md RULES.md`
> Plan 005 changes three lines of step "7. Tracker" in `ROUTINE.md`; that is expected. For every edit below, the
> "find" text must be present exactly once in the file. If a "find" text is missing or appears twice, STOP.

## Status

- **Priority**: P2
- **Effort**: S
- **Risk**: LOW (text only), but these files steer an unattended agent: wording matters
- **Depends on**: plans/008-prompt-command-test.md (so new command lines are tested); plans/005-tracker-safe-writes.md (edits the same file; land it first)
- **Category**: docs (prompt correctness)
- **Planned at**: commit `c4b6e05`, 2026-11-10

## Why this matters

`ROUTINE.md` is the program a Claude Code agent follows every day with nobody watching. Where it gives an
instruction the agent cannot carry out, the agent wastes turns or improvises. Where it has no rule for a case,
two runs behave differently. An audit found these concrete gaps:

1. Step 1 says to read the master CV "with python-docx". The Read tool cannot read .docx, and inline Python is
   outside the workspace's permission allow rule (`Bash(python engine/tools/*)`). A tool for it exists and the
   tailor subagent already uses it: `python engine/tools/cv_map.py outline <file.docx>`.
2. The header says every tool shows usage with `--help`. `tools/tracker_to_md.py` and `tools/playbook.py` have no
   argparse: `tracker_to_md.py --help` just runs the tool, and `playbook.py --help` prints an error.
3. Step 0: when `setup_check.py` prints NOT READY, the routine says "run the setup interview". In a scheduled run
   nobody can answer. `ONBOARDING.md` has the right rule ("Nobody there to answer?": write a "Setup needed" brief
   and stop), but `ROUTINE.md` does not point to it.
4. Step 2 has no rule for: `search_jobs.py` failing, a source reporting an error, or a run with no new jobs.
5. Step 3 lists the role types without `Other`, which the ad reader can return (schema: "Other = none of these
   (experienced, freelance, apprenticeship)"). No rule says what to do with such a job.
6. The weekend rule says "Monday tailors from the weekend's scored list first", but step 5 (Tailor) does not
   repeat it, and nothing says where that list is.
7. Outreach: `career-ops-playbook.md` section E says "For every tailored job with score >= 70"; step 5 of the
   routine gives no threshold.
8. German level: `ROUTINE.md` step 4 and `rubric.md` say C1+ German is a hard mismatch "for junior roles only"
   (student roles get a lower language sub-score instead). `ROUTINE.md` cites "RULES.md rule 3" for this, but
   rule 3 lists "required C1/C2 German" as a hard mismatch for every role.
9. Step 9: "Every second Friday" has no state. Nothing tells the agent how to know whether last Friday had a review.

Constraint: the whole of `ROUTINE.md` is read in every run and every later call of that run pays for its length
(`docs/research/token-usage-2026-11-08.md` measured it). Keep every addition as short as the texts given below.
Do not rewrite or reorder anything else.

## Current state

All edits are exact find-and-replace operations. Lines are long; the "find" texts below are substrings.

`ROUTINE.md` line 6:

```
Today = the current local date. Work in this order. All tools run from the workspace folder: `python engine/tools/<name>.py --help` shows usage.
```

`ROUTINE.md` line 9 (step 0), the relevant sentence:

```
Otherwise, if it prints NOT READY (exit code 1), or there is no config.yaml or CLAUDE.md yet, stop here and run the setup interview instead (the `onboarding` skill, engine/ONBOARDING.md).
```

`ROUTINE.md` line 11 (weekend mode) ends with: `Monday tailors from the weekend's scored list first.`

`ROUTINE.md` line 14 (step 1) starts:

```
- Read CLAUDE.md, projects.md and the master CV text (path in config.yaml; python-docx).
```

`ROUTINE.md` step 2 "Find new jobs": its first bullet starts `- API sources, one command: \`python engine/tools/search_jobs.py --days 3\``
and its last bullet starts `- Company watchlist: for companies with an empty Endpoint`. `search_jobs.py` prints one
status line per source (`Arbeitsagentur: ...`, `Arbeitnow: ...`, `Watchlist: ...`); a source that failed has
`error ...` in its line. The tool exits non-zero only when it cannot run at all (for example a config error).

`ROUTINE.md` line 38 (step 3):

```
- Role Type: Werkstudent / Internship / HiWi / Thesis / Junior (the script guesses from the title; the extract's role_type is read from the ad).
```

`ROUTINE.md` step 5 "Tailor (weekdays only)", first bullet:

```
- Tailor the top 3 (score >= 70, no hard mismatch) plus every other student role scoring >= 70, up to 6 per run; list further ones in the brief.
```

`ROUTINE.md` line 66 (step 5):

```
- outreach.md (you, after the tailor's reply): one confirmed contact and a LinkedIn note of max 200 characters (playbook E). Drafts only.
```

`ROUTINE.md` line 113 (step 9):

```
- Every second Friday (or after 5+ rejections in a week): the master CV review from playbook I, saved in reviews/; link it in the brief and list its open questions under "Your actions".
```

`RULES.md` rule 3:

```
3. Flag hard mismatches before drafting: required C1/C2 German (when the candidate's level is lower), required university enrolment (for Werkstudent roles, check the enrolment conditions), senior-only roles. CLAUDE.md may record exceptions (for example, drafting student roles despite a German requirement).
```

`rubric.md` (language anchors), for reference — do not edit:

```
| 2 | One level short on a required language for a student role (flag it; RULES.md rule 2 says how the letter handles it) |
| 1 | Two or more levels short on a required language for a student role |
| 0 | A junior role requiring C1+ in a language the candidate has below C1, unless CLAUDE.md records a different decision (RULES.md rule 3; ROUTINE.md step 4) |
```

`tools/cv_map.py` usage (from its docstring): `python engine/tools/cv_map.py outline <file.docx>` prints the
document's numbered lines with their container, style and bold flag.

Tests that read these files as text: `tests/test_skills.py`, `tests/test_stamping.py`, `tests/test_playbook.py`,
`tests/test_decisions.py`, and `tests/test_prompt_commands.py` (from plan 008; it checks every
`python engine/tools/...` command in the prompts against the tools).

Style of `ROUTINE.md`: second person, imperative, one dense bullet per rule, commands in backticks, brief
section names in double quotes ("Your actions", "Skipped").

## Commands you will need

| Purpose | Command | Expected on success |
|---|---|---|
| Prompt tests | `python -m pytest tests/test_prompt_commands.py tests/test_skills.py tests/test_stamping.py tests/test_playbook.py tests/test_decisions.py -q` | all pass |
| Full suite | `python -m pytest tests -q` | 0 failed |
| Size check | `wc -c ROUTINE.md` | at most 1,500 bytes more than before your edits |

Run from the repo root with `JOBHUNT_OFFLINE=1` and `PYTHONIOENCODING=utf-8` set. Record `wc -c ROUTINE.md`
before the first edit.

## Scope

**In scope**:
- `ROUTINE.md` (only the edits listed in the steps)
- `RULES.md` (rule 3 only)
- `CHANGELOG.md`

**Out of scope** (do NOT touch):
- `career-ops-playbook.md`, `rubric.md`, `ONBOARDING.md`, the agent files and the skills.
- Step "7. Tracker" of `ROUTINE.md` (plan 005 owns it).
- Any tool. Do not add argparse to `tracker_to_md.py` or `playbook.py`.
- Rewording, reordering or shortening any other text, even if it looks improvable.

## Git workflow

- Branch `imp-009-routine-rules`, based on the latest of the plan-005 / plan-008 branches (this repo stacks PRs)
  or on `next` if they are merged.
- One commit. Suggested message: `ROUTINE: rules for failed searches, role type Other and unattended setup`.
- Do NOT push or open a PR unless the operator instructed it.

## Steps

Make each edit as an exact replacement. After each step run the prompt tests from the commands table.

### Step 1: `--help` sentence (line 6)

Find: `` `python engine/tools/<name>.py --help` shows usage. ``
Replace with: `` `python engine/tools/<name>.py --help` shows usage (tracker_to_md.py and playbook.py take no options; don't call them with --help). ``

### Step 2: Unattended setup (step 0, line 9)

Find: `stop here and run the setup interview instead (the \`onboarding\` skill, engine/ONBOARDING.md).`
Replace with: `stop here and run the setup interview instead (the \`onboarding\` skill, engine/ONBOARDING.md); in a scheduled run with nobody to answer, write the "Setup needed" brief as its "Nobody there to answer?" rule says and stop.`

### Step 3: Master CV text (step 1, line 14)

Find: `the master CV text (path in config.yaml; python-docx).`
Replace with: `the master CV text (\`python engine/tools/cv_map.py outline <master_cv from config.yaml>\`).`

### Step 4: Failure rules in step 2

Insert one new bullet directly before the bullet that starts `- Company watchlist: for companies with an empty Endpoint`:

```
- When something fails: a source with `error` in the search_jobs.py output, or a `list` source the reader reports as unreadable, is named on the brief's Sources line and under "Your actions"; go on with the other sources. If search_jobs.py itself fails (non-zero exit), run only the `list` sources and say so. No new jobs at all: skip steps 3 to 5 and still do steps 6 to 9.
```

### Step 5: Role type Other (step 3, line 38)

Find: `(the script guesses from the title; the extract's role_type is read from the ad).`
Replace with: `(the script guesses from the title; the extract's role_type is read from the ad). An extract with role_type Other (experienced, freelance, apprenticeship) is skipped with the reason "role type".`

### Step 6: Monday rule in step 5

Find: `up to 6 per run; list further ones in the brief.`
Replace with: `up to 6 per run; list further ones in the brief. On Monday, jobs the weekend briefs list with a score >= 70 and no hard mismatch come first and count toward the 6.`

### Step 7: Outreach threshold (step 5, line 66)

Find: `- outreach.md (you, after the tailor's reply): one confirmed contact`
Replace with: `- outreach.md (you, after the tailor's reply, for jobs with score >= 70): one confirmed contact`

### Step 8: Second-Friday state (step 9, line 113)

Find: `- Every second Friday (or after 5+ rejections in a week): the master CV review from playbook I, saved in reviews/;`
Replace with: `- Every second Friday, that is when reviews/ has no file from the last 13 days (or after 5+ rejections in a week): the master CV review from playbook I, saved in reviews/;`

### Step 9: `RULES.md` rule 3

Find: `required C1/C2 German (when the candidate's level is lower),`
Replace with: `required C1/C2 German for junior roles (when the candidate's level is lower; for student roles it lowers the language sub-score instead, engine/rubric.md),`

Leave the rest of rule 3 unchanged, including the sentence about exceptions in CLAUDE.md.

**Verify (after steps 1-9)**: the prompt tests pass. Then run each of these and confirm one match each:

```
grep -c "don't call them with --help" ROUTINE.md
grep -c "Nobody there to answer" ROUTINE.md
grep -c "cv_map.py outline <master_cv from config.yaml>" ROUTINE.md
grep -c "When something fails:" ROUTINE.md
grep -c 'role_type Other' ROUTINE.md
grep -c "weekend briefs list with a score" ROUTINE.md
grep -c "for jobs with score >= 70" ROUTINE.md
grep -c "no file from the last 13 days" ROUTINE.md
grep -c "for junior roles (when the candidate's level is lower" RULES.md
grep -c "python-docx" ROUTINE.md
```

Expected: `1` for the first nine, `0` for the last.

### Step 10: Changelog and size check

`CHANGELOG.md` → `## [Unreleased]`:

Under `### Changed` add:

```
- ROUTINE.md: the daily run reads the master CV with `cv_map.py outline` (it had no allowed way to read a
  .docx), names failed sources and goes on, skips steps 3 to 5 when nothing is new, and writes the "Setup
  needed" brief when a scheduled run finds the setup unfinished.
```

Under `### Behaviour changes` add:

```
- Jobs whose ad the reader classes as role type Other (experienced, freelance, apprenticeship) are skipped with
  the reason "role type". Outreach drafts are written for jobs with a score of 70 or more only (playbook E
  already said so). On Mondays, weekend jobs that scored 70 or more are tailored first. RULES.md rule 3 now
  says what the rubric already did: C1/C2 German is a hard mismatch for junior roles; for student roles it
  lowers the language sub-score.
```

**Verify**: `wc -c ROUTINE.md` → at most 1,500 bytes more than the size you recorded. `python -m pytest tests -q` →
0 failed.

## Test plan

- No new test file. `tests/test_prompt_commands.py` (plan 008) checks the new `cv_map.py outline` command line.
- The grep list in the verify block is the check that each edit landed once.

## Done criteria

- [ ] All ten greps in the verify block give the expected counts
- [ ] `python -m pytest tests -q` exits 0
- [ ] `git diff --stat` shows only `ROUTINE.md`, `RULES.md`, `CHANGELOG.md`, `plans/README.md`
- [ ] `git diff ROUTINE.md | grep -c "^-[^-]"` is at most 8 (one changed line per edit; step 4 only adds a line)
- [ ] `ROUTINE.md` grew by at most 1,500 bytes

## STOP conditions

- A "find" text is not in the file exactly once (the file drifted, or plan 005 changed that line).
- A test pins the old wording of an edited sentence (for example `tests/test_skills.py` asserting the step-1 line).
- `tests/test_prompt_commands.py` does not exist (plan 008 not landed): stop, because step 3 adds a command line
  that should be covered.
- You think a replacement text is wrong for the product (for example skipping role type Other). Do not adjust
  it; report the concern. These are product rules the maintainer approved as written here.

## Maintenance notes

- The maintainer should read the diff of this plan word for word: it changes what an unattended agent does.
  The three behaviour changes (role type Other, outreach threshold, Monday order) are choices, each taken from
  the nearest existing rule (the schema's definition of Other, playbook E, the weekend-mode sentence).
- Not covered: what a missing Gmail or Indeed connector looks like in the ad reader's reply. Step 4's rule
  relies on the reader reporting the `list` task as unreadable. Check one real run with a connector switched off.
- Splitting ROUTINE.md by day or case (token note item P4) would move some of these lines; keep the greps in
  mind if that happens.
