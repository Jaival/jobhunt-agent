# Plan 013: The ledger records only jobs that were read, accepts only known verdicts, and sees more gender forms as one job

> **Executor instructions**: Follow this plan step by step. Run every
> verification command and confirm the expected result before moving to the
> next step. If anything in the "STOP conditions" section occurs, stop and
> report — do not improvise. When done, update the status row for this plan
> in `plans/README.md` — unless a reviewer dispatched you and told you they
> maintain the index.
>
> **Drift check (run first)**: `git diff --stat c4b6e05..HEAD -- tools/ledger.py`
> If it changed, compare the "Current state" excerpts against the live code before proceeding; on a mismatch,
> treat it as a STOP condition.

## Status

- **Priority**: P1
- **Effort**: M
- **Risk**: MEDIUM (existing tests record jobs without extracts and need a fixture change)
- **Depends on**: none
- **Category**: bug
- **Planned at**: commit `c4b6e05`, 2026-11-11

## Why this matters

`data/seen_jobs.csv` (the ledger) decides which jobs a run skips as "already seen". Three defects make jobs
disappear or come back:

1. **`ledger.py record` records jobs nobody read.** It adds every job in `data/candidates.json` as `screened`,
   unless the job has a `read_error`. A job with no extract and no `read_error` (the reader was missing, the run
   stopped early, the fallback reader skipped it) is recorded as `screened` and never shown again for 90 days.
2. **`ledger.py set --verdict` accepts any text.** A typo (`--verdict tailord`) is stored. Expiry
   (`EXPIRES = {"screened", "skipped", "closed"}`) and the tools that read verdicts then treat the row wrongly.
3. **Some gender forms make the same job look new.** `(m/w/divers)`, `Kaufmann/-frau`, `Berater/in`,
   `Entwickler*in`, `Manager:in` are not normalised, so a repost with another form is tailored twice.

## Current state

`tools/ledger.py`.

Lines 59-60 and 71-76:

```python
GENDER = r"\((?:[mwfdxnb*/:|,\s.]|all genders?|alle|gn|mensch\*?|div\.?)+\)|\b(?:m/w/d|w/m/d|m/f/d|f/m/d|d/m/w|all genders)\b"

def norm_title(s):
    s = (s or "").lower()
    s = re.sub(GENDER, " ", s, flags=re.I)
    s = re.sub(r"werkstudent\s?\*?\s?:?in(nen)?\b", "werkstudent", s)
    s = re.sub(r"[^a-z0-9äöüß+#]+", " ", s)
    return " ".join(s.split())
```

Lines 83-97: `FEMININE`, `FEMININE_WORDS` and `title_words(title)` reduce `Praktikantin` → `praktikant`,
`kauffrau` → `kaufmann`. `same_words` compares two word sets.

`Index.match` looks up by URL, job id, exact key (`make_key`), then by company with `title_words`. Stored keys
of old rows are not recomputed; the company + `title_words` path still finds them.

`main()`, `set` parser (line 259): `s.add_argument("--verdict", required=True)` (no `choices`).

`main()`, `record` branch (lines 301-324):

```python
        for j in cands["jobs"]:
            error = j.get("read_error")
            if error and error != "gone":  # the reader couldn't read it: not seen, the next run tries again
                unread += 1
                continue
            verdict = "closed" if error else "screened"
```

It prints `recorded N new jobs, M in ledger` plus `; K unread job(s) left out, the next run tries them again`.

`backfill` writes `verdict=(d.get("Status") or "applied").lower()` from the tracker; tracker statuses are
Applied, Interview, Offer, Rejected.

`tools/extract.py` has `has_extract(job_id)`: True when `data/ads/<id>.json` exists and is valid. `extract.py`
imports `ledger` inside functions; `ledger.py` does not import `extract` today.

Tests: `tests/test_ledger_unread.py` (records `an-1` with no extract and expects `screened`),
`tests/test_ledger.py`, `test_ledger_expiry.py`, `test_ledger_subscores.py`, `test_stamping.py`,
`test_sample_workspace.py`, `test_commands.py` use `record`. Fixture `ledger_mod` (`tests/conftest.py`) loads
`ledger` against the sample workspace with the CSV in `tmp_path`.

`ROUTINE.md` step 4 already says: "not for UNREAD jobs: `record` leaves them out so they come back".

## Commands you will need

| Purpose | Command | Expected on success |
|---|---|---|
| Narrow | `python -m pytest tests -q -k ledger` | all pass |
| Full suite | `python -m pytest tests -q` | 0 failed |

Run from the repo root with env `JOBHUNT_OFFLINE=1` and `PYTHONIOENCODING=utf-8`.

## Scope

**In scope**: `tools/ledger.py`, `tests/test_ledger_unread.py`, `tests/test_ledger.py` (new cases), other test
files only where `record` now needs an extract, `CHANGELOG.md`.

**Out of scope**: a new `unread` verdict (jobs stay out of the ledger instead, the rule the tool already has
for `read_error`); recomputing stored keys; `ROUTINE.md`; `tools/extract.py`.

## Git workflow

- Branch `imp-013-ledger-verdicts` from `next` (or stacked), PR into `next`.
- Commit message: `Ledger records only jobs that were read`.
- Do NOT push or open a PR unless the operator instructed it.

## Steps

### Step 1: Failing tests

`tests/test_ledger_unread.py`: change the existing test so it also covers a job that was never read. Add a
fourth job `dict(job, id="an-4", title="Werkstudent Einkauf", url="https://example.org/4")`, and before
`ledger_mod.main()`:

```python
    import extract
    monkeypatch.setattr(extract, "has_extract", lambda job_id: job_id != "an-4")
```

Expected output becomes `recorded 2 new jobs, 2 in ledger; 2 unread job(s) left out`, and the ledger still holds
only `an-1` (screened) and `an-3` (closed).

`tests/test_ledger.py`, new tests (use the `ledger_mod` fixture as the file's other tests do):

```python
@pytest.mark.parametrize("a, b", [
    ("Werkstudent Marketing (m/w/divers)", "Werkstudent Marketing (m/w/d)"),
    ("Kaufmann/-frau für Büromanagement", "Kauffrau für Büromanagement"),
    ("Kauffrau/-mann Büromanagement", "Kaufmann Büromanagement"),
    ("Berater/in Vertrieb", "Berater Vertrieb"),
    ("Berater/-in Vertrieb", "Beraterin Vertrieb"),
    ("Entwickler*in Backend", "Entwickler Backend"),
    ("Manager:in Marketing", "Manager Marketing"),
    ("Praktikant_in Controlling", "Praktikant Controlling"),
])
def test_gender_forms_are_the_same_job(ledger_mod, a, b):
    idx = ledger_mod.Index([])
    idx.add(company="Acme GmbH", title=a, url="https://example.org/a")
    assert idx.match("Acme", b) is not None


@pytest.mark.parametrize("a, b", [
    ("Trainer Inhouse", "Trainer"),
    ("Sales Manager Inbound", "Sales Manager"),
    ("SAP FI Berater", "SAP CO Berater"),
])
def test_different_jobs_stay_different(ledger_mod, a, b):
    idx = ledger_mod.Index([])
    idx.add(company="Acme GmbH", title=a, url="https://example.org/a")
    assert idx.match("Acme", b) is None


def test_set_rejects_an_unknown_verdict(ledger_mod, monkeypatch, capsys):
    monkeypatch.setattr(sys, "argv", ["ledger.py", "set", "x", "--verdict", "tailord"])
    with pytest.raises(SystemExit) as e:
        ledger_mod.main()
    assert e.value.code == 2 and "tailord" in capsys.readouterr().err
```

**Verify**: `python -m pytest tests -q -k ledger` → the new and changed tests FAIL.

### Step 2: `record` leaves out jobs that have no extract

In the `record` branch, import `extract` inside the branch (`import extract`, first line of the branch) and
change the skip condition:

```python
            error = j.get("read_error")
            # not read (the reader failed, was missing or never got to it): not seen, the next run tries again
            if (error and error != "gone") or (not error and not extract.has_extract(j["id"])):
                unread += 1
                continue
```

A `gone` job has no extract by design and is still recorded as `closed`.

Update the module docstring's `record` entry: `(verdict "screened"; "closed" when its page is gone; jobs without
an extract - the reader couldn't read them or never got them - stay out, so the next run tries again)`.

Now run the full suite. Tests that call `record` on jobs without extracts fail. For each:

- In-process tests (fixture `ledger_mod`): add `import extract` and
  `monkeypatch.setattr(extract, "has_extract", lambda job_id: True)`.
- Subprocess tests (`tool("ledger.py", "record")`): write a valid extract file for each job into
  `<workspace>/data/ads/<extract.file_stem(id)>.json` before `record`. Copy a valid extract from
  `tests/test_extract.py` (its fixture dict) and set `id` and `url`.

**Verify**: `python -m pytest tests -q` → only the gender and verdict tests from step 1 fail.

### Step 3: `set` accepts only known verdicts

Add near `EXPIRES`:

```python
VERDICTS = ("screened", "skipped", "closed", "tailored", "applied", "rejected", "interview", "offer")
```

Change the parser line to `s.add_argument("--verdict", required=True, choices=VERDICTS)`. argparse then exits
with code 2 and names the bad value. Update the `set` usage line in the module docstring to list all eight.

**Verify**: `python -m pytest tests -q -k "ledger or commands"` → the verdict test passes. If an existing test
or a prompt file uses another verdict word (`grep -rn "\-\-verdict" --include=*.md --include=*.py . | grep -v plans/`),
STOP and report the word.

### Step 4: More gender forms

In `GENDER`, inside the parenthesised alternation, add `divers[e]?|` before `div\.?`:

```python
GENDER = r"\((?:[mwfdxnb*/:|,\s.]|all genders?|alle|gn|mensch\*?|divers[e]?|div\.?)+\)|\b(?:m/w/d|w/m/d|m/f/d|f/m/d|d/m/w|all genders)\b"
```

In `norm_title`, replace the `werkstudent` line with:

```python
    s = re.sub(r"kaufmann\s*/\s*-?\s*frau|kauffrau\s*/\s*-?\s*mann", "kaufmann", s)
    s = re.sub(r"(?<=[a-zäöüß])\s?(?:/-?|[*:_])\s?in(?:nen)?\b", "", s)   # Berater/in, /-in, *in, :in, _in
```

The second line covers the old `werkstudent:in` rule. It needs `/`, `*`, `:` or `_` before `in` and a word end after it, so
`Inhouse` and `Inbound` are untouched. Update the module docstring's list of removed suffixes.

**Verify**: `python -m pytest tests -q -k ledger` → all pass, including `test_different_jobs_stay_different`.

### Step 5: Changelog

`CHANGELOG.md` under `## [Unreleased]` → `### Fixed`:

```
- `ledger.py record` recorded jobs that were never read (no extract, no read error) as "screened", so they
  didn't come back. They now stay out of the ledger until the reader has read them.
- `ledger.py set --verdict` accepts only screened, skipped, closed, tailored, applied, rejected, interview or
  offer; a typo stops with an error.
- The same job with another gender form ("(m/w/divers)", "Kaufmann/-frau", "Berater/in", "Entwickler*in",
  "Manager:in") counts as seen.
```

**Verify**: `python -m pytest tests -q` → 0 failed.

## Test plan

- `tests/test_ledger_unread.py`: changed test (never-read job stays out).
- `tests/test_ledger.py`: 8 same-job cases, 3 different-job cases, 1 verdict test.

## Done criteria

- [ ] `python -m pytest tests -q` exits 0
- [ ] `grep -n "choices=VERDICTS" tools/ledger.py` → 1 match
- [ ] `grep -n "has_extract" tools/ledger.py` → 1 match
- [ ] `git status --short` lists only `tools/ledger.py`, test files, `CHANGELOG.md` and `plans/README.md`

## STOP conditions

- The "Current state" excerpts do not match the live code.
- More than 12 existing tests need a change in step 2. Report the list.
- `import extract` inside the `record` branch causes an import cycle error.
- A verdict word outside `VERDICTS` is used in a prompt file or a tool (step 3).
- A case of `test_different_jobs_stay_different` cannot pass without narrowing a rule of step 4.

## Maintenance notes

- A job stays in `candidates.json` only while `search_jobs.py` finds it again (`--days` window) or, after plan
  001, while it is a manual job. So "comes back until read" is bounded.
- Stored keys of old rows keep the old normalisation. `Index.match` finds them through the company +
  `title_words` path. Do not add a migration.
- Reviewer: confirm `gone` jobs are still recorded as `closed`.
