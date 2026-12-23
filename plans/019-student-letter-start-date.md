# Plan 019: A student letter may state a start date instead of "as soon as possible"

> **Executor instructions**: Follow this plan step by step. Run every
> verification command and confirm the expected result before moving to the
> next step. If anything in the "STOP conditions" section occurs, stop and
> report — do not improvise. When done, update the status row for this plan
> in `plans/README.md` — unless a reviewer dispatched you and told you they
> maintain the index.
>
> **Drift check (run first)**: `git diff --stat c4b6e05..HEAD -- tools/build_application.py templates/workspace/.claude/agents/tailor.md`
> Plans 006 and 007 change `tools/build_application.py` (`main()` and other checks). Find the code by the names
> below, not by line number. If `START_WORDS` or the student block of `check()` differ from the excerpts, STOP.

## Status

- **Priority**: P2
- **Effort**: S
- **Risk**: LOW (makes a check accept more; nothing that built before fails)
- **Depends on**: none. If 007 is planned, apply this after 007 (same file).
- **Category**: bug
- **Planned at**: commit `c4b6e05`, 2026-11-11

## Why this matters

For student roles (Werkstudent, HiWi, Internship) the builder refuses a letter that does not state the start.
It accepts only a fixed phrase list ("as soon as possible", "immediately", "ab sofort", ...). The candidate's
`CLAUDE.md` has a line `Rule 9 values: start <as soon as possible>; hours <...>`, where a candidate can write a
real date ("1 March 2027"). A letter that states that date fails the build, so the tailor has to add the
phrase "as soon as possible" next to a date that says otherwise.

Decision (maintainer, 2026-11-11): the check accepts a concrete date as the start statement. No new
`config.yaml` key (a date written in two letter languages cannot be matched against one config value).

## Current state

`tools/build_application.py`:

```python
# Phrases the student-letter checks accept per language (RULES.md rule 9).
START_WORDS = {"en": ["as soon as possible", "immediately"],
               "de": ["ab sofort", "so bald wie möglich", "sobald wie möglich", "schnellstmöglich", "zum nächstmöglichen"]}
```

In `check(meta, bodies, cv_doc, letter_docs)`, inside `for lg, body in bodies.items():`

```python
        if meta["role_type"] in STUDENT_TYPES:
            letter = " ".join(body).lower()
            if UNIVERSITIES and not any(u.lower() in letter for u in UNIVERSITIES):
                problems.append(f"{tag(lg)}: student letter must mention {' or '.join(UNIVERSITIES)} enrolment")
            if not any(w in letter for w in START_WORDS[lg]):
                problems.append(f"{tag(lg)}: student letter must state the start ('{START_WORDS[lg][0]}')")
```

`letter` is lower-case.

`templates/workspace/.claude/agents/tailor.md`, lines 43-45:

```
     languages from the notes), each body after its `<!-- de -->` / `<!-- en -->` line. Student roles state the
     enrolment (degree and university from CLAUDE.md), hours per week, "as soon as possible", and for internships
     the duration; they lead with the candidate's most relevant real work (CLAUDE.md "Student letters") and name
```

Tests: `tests/test_university.py` and `tests/test_sample_workspace.py` build student applications in the sample
workspace; `tests/test_grounding.py` has an `edit()` helper that changes an `application.md` before a build.
Read `tests/test_university.py` first: it is the closest pattern (a student letter check that fails or passes).

## Commands you will need

| Purpose | Command | Expected on success |
|---|---|---|
| Narrow | `python -m pytest tests/test_university.py tests/test_sample_workspace.py -q` | all pass |
| Full suite | `python -m pytest tests -q` | 0 failed |

Run from the repo root with env `JOBHUNT_OFFLINE=1` and `PYTHONIOENCODING=utf-8`.

## Scope

**In scope**: `tools/build_application.py` (one constant, one condition, one message),
`templates/workspace/.claude/agents/tailor.md` (one sentence), `tests/test_university.py` (or a new
`tests/test_student_start.py`), `CHANGELOG.md`.

**Out of scope**: a config key; reading the date from `CLAUDE.md`; the hours and duration checks; `RULES.md`.

## Git workflow

- Branch `imp-019-student-start-date` from `next` (or stacked on 007), PR into `next`.
- Commit message: `Accept a start date in student letters`.
- Do NOT push or open a PR unless the operator instructed it.

## Steps

### Step 1: Failing tests

Unit-test the new matcher directly, and add one build test.

The module reads `config.yaml` at import, so import it the way an existing test does (look for
`import build_application` or a fixture that loads it against the sample workspace in `tests/`; if no test
imports it in-process, test through the build as `tests/test_university.py` does and skip the unit test).

Unit test (if in-process import is available as `b`):

```python
@pytest.mark.parametrize("text", [
    "i can start on 1 march 2027.", "available from march 2027", "i can start on the 15th of april 2027",
    "ich kann ab dem 1. märz 2027 beginnen", "ab märz 2027 verfügbar", "start: 01.03.2027", "beginn am 1.3.2027",
    "from 1 may", "ab 1. mai",
])
def test_a_date_counts_as_the_start(text):
    assert b.START_DATE.search(text)


@pytest.mark.parametrize("text", [
    "i may join your team", "i worked there for 12 months", "in the summer semester", "version 1.3.2 of the tool",
    "mai tai", "we march forward",
])
def test_other_text_is_not_a_start_date(text):
    assert not b.START_DATE.search(text)
```

Build test: take the sample workspace's student application (the one `tests/test_university.py` builds), replace
its start phrase in the letter body ("as soon as possible", check the exact wording in
`examples/sample-workspace/applications/*/application.md`) with `from 1 March 2027`, build, expect exit code 0.
Then replace it with `soon`, build, expect a non-zero exit and `must state the start` in the output.

**Verify**: the new tests FAIL (`START_DATE` does not exist; the date build fails).

### Step 2: Accept a date

Add below `START_WORDS`:

```python
MONTHS = ("january|february|march|april|may|june|july|august|september|october|november|december|"
          "januar|februar|märz|maerz|mai|juni|juli|oktober|dezember")
# A concrete start: 01.03.2027, "March 2027", "1 March", "1. März", "15th of April". A month name alone doesn't
# count ("may" is also a verb).
START_DATE = re.compile(rf"\b\d{{1,2}}\.\s?\d{{1,2}}\.\s?\d{{4}}\b|\b(?:{MONTHS})\s+\d{{4}}\b|"
                        rf"\b\d{{1,2}}(?:\.|st|nd|rd|th)?\s+(?:of\s+)?(?:{MONTHS})\b")
```

Change the condition in `check()`:

```python
            if not any(w in letter for w in START_WORDS[lg]) and not START_DATE.search(letter):
                problems.append(f"{tag(lg)}: student letter must state the start ('{START_WORDS[lg][0]}' or a date)")
```

Check the "not a date" cases by hand against the regex: `12 months` (no month name), `version 1.3.2` (the
numeric form needs a 4-digit year), `we march forward` (no year, no day before it), `mai tai` (same).

**Verify**: the narrow command and the new tests → all pass.

### Step 3: Tell the tailor

In `tailor.md`, replace `hours per week, "as soon as possible", and for internships` with
`hours per week, the start ("as soon as possible", or the date CLAUDE.md gives under "Rule 9 values"), and for internships`.

Re-wrap nothing else. If `tests/test_tailor_agent.py` or plan 008's `tests/test_prompt_commands.py` pin that
sentence, update the expectation.

**Verify**: `python -m pytest tests -q -k "tailor or prompt or skills"` → all pass.

### Step 4: Changelog

`CHANGELOG.md` under `## [Unreleased]` → `### Fixed`:

```
- Student letters: the builder required a phrase like "as soon as possible" even when your CLAUDE.md gives a
  start date. A date in the letter ("from 1 March 2027", "ab 01.03.2027") now counts as the start.
```

**Verify**: `python -m pytest tests -q` → 0 failed.

## Test plan

- 9 accepted and 6 rejected phrases (unit), 1 build test with a date, 1 build test without a start.

## Done criteria

- [ ] `python -m pytest tests -q` exits 0
- [ ] `grep -n "START_DATE" tools/build_application.py` → 2 matches
- [ ] `grep -n "Rule 9 values" templates/workspace/.claude/agents/tailor.md` → 1 match
- [ ] `git status --short` lists only the in-scope files and `plans/README.md`

## STOP conditions

- `START_WORDS` or the student block of `check()` differ from the excerpts.
- A "not a date" case matches and cannot be excluded without dropping an accepted case. Report both.
- The sample student letter has no start phrase to replace.

## Maintenance notes

- The check cannot tell a start date from another date in the letter (a graduation date satisfies it). It is a
  reminder for the tailor, not a proof. The tailor's instruction carries the rule.
- Short month names ("Mar", "Okt.") and "September"/"November"/"August" in German share the English spelling
  and are covered; abbreviations are not.
