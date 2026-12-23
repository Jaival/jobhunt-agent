# Plan 004: Characterization tests for the tracker and folder tools

> **Executor instructions**: Follow this plan step by step. Run every
> verification command and confirm the expected result before moving to the
> next step. If anything in the "STOP conditions" section occurs, stop and
> report — do not improvise. When done, update the status row for this plan
> in `plans/README.md` — unless a reviewer dispatched you and told you they
> maintain the index.
>
> **Drift check (run first)**: `git diff --stat c4b6e05..HEAD -- tools/add_applied.py tools/archive.py tools/appdirs.py tools/tracker_to_md.py`
> If any of these changed, compare the "Current state" facts against the live code; on a mismatch, STOP.

## Status

- **Priority**: P1
- **Effort**: M
- **Risk**: LOW (tests only)
- **Depends on**: none
- **Category**: tests
- **Planned at**: commit `c4b6e05`, 2026-11-10

## Why this matters

Four tools run in every daily run and have no test at all: `add_applied.py` (writes the Excel tracker),
`archive.py` (moves application folders), `appdirs.py` (finds and moves folders) and `tracker_to_md.py` (writes
the Markdown views). The tracker is the candidate's only record of sent applications. Plan 005 changes how the
tracker is written; these tests must exist first so that change is safe. This plan adds tests only and changes
no tool.

## Current state

All four tools are run as scripts from a workspace folder. They find the workspace through the environment
variable `JOBHUNT_ROOT` (read when `tools/config.py` is imported).

- `tools/add_applied.py` — `python engine/tools/add_applied.py <folder> [--date YYYY-MM-DD] [--via Portal|Email] [--id ID] [--note TEXT]`.
  Reads `<folder>/job.md`, appends a row to sheet `Applications` of `tracker/Job_Application_Tracker.xlsx`, copies
  a backup to `backups/<today>/Job_Application_Tracker_before-<part of folder name>.xlsx`, moves the folder to
  `applications/_sent/`, then runs `tracker_to_md.py`. Output lines: `OK row N: <Company> | <Title> | applied DD.MM.YYYY`,
  `MOVED <name> -> _sent/`, `SKIP: <name> is already in the tracker (row N)`, and on stderr
  `FAILED: the tracker is open in Excel (lock file found). Close it and run again.` (exit 1) when
  `tracker/~$Job_Application_Tracker.xlsx` exists, or `FAILED: no application folder named <x>` (exit 1).
- `tools/archive.py` — `auto [--dry-run]`, `archive <folder> --reason "..."`, `restore <folder> [--to drafts|sent]`.
  Prints `MOVED <name> -> _archive/ (<reason>)` (or `WOULD MOVE` with `--dry-run`) and a last line `N move(s)`.
  Rules in `decide()`: tracker Status `Rejected` → archive; row with Status `Applied`, no Response Date and 2+
  follow-up files, the last 7+ days old → archive ("cold"); a draft with a tracker row → `_sent/`; a draft with a
  `**Closed:**` line in the first 8 lines of `job.md` → archive; a draft whose folder date is more than 14 days
  old → archive; an archived folder whose row has Status `Interview`/`Offer`, an Interview Date or a Response
  Date → back to `_sent/`.
- `tools/appdirs.py` — `find(name_or_path)`, `move(path, bucket)`, `bucket_of(path)`, `name_from_path(text)`,
  `followups_for(folder)`, `mark(path, label, text)`. Folders: `applications/<name>` (drafts),
  `applications/_sent/<name>`, `applications/_archive/<name>`. Follow-up files: `follow-ups/<YYYY-MM-DD>_<Company>.md`
  where `<Company>` is the second `_`-separated part of the folder name.
- `tools/tracker_to_md.py` — no arguments; writes `tracker/applications.md` and `applications/INDEX.md`.

Tracker file: the only copy in the repo is `templates/workspace/tracker/Job_Application_Tracker.xlsx`. Its
sheet `Applications` has one header row and no data rows. Header (22 columns):

```
Job ID, Date, Status, Title, Company, Location, Source, Fit Score, German Required, Match Reasons, Gaps,
Job URL, Application Email, CV Doc, Cover Letter Doc, Applied Via, Applied On, Contact Person, Response Date,
Interview Date, Next Step, Notes
```

`add_applied.py` reads these fields from `job.md` with the regex `^\s*-?\s*\*\*([^*:]+):\*\*\s*(.+)$`: the title
is the first `# ` heading; fields used are `Company`, `Location`, `Source`, `Fit score`, `German required`,
`Match reasons`, `Gaps`, `URL`. The folder name must start with a date `YYYY-MM-DD` (it calls
`dt.date.fromisoformat(folder.name[:10])`).

Test helpers that exist (`tests/conftest.py`):

```python
@pytest.fixture
def sample(tmp_path):
    """The marketing-student sample workspace (single-column English CV)."""
    return make_workspace(SAMPLE, tmp_path / "workspace")

@pytest.fixture
def tool(sample):
    return runner(sample)      # tool("archive.py", "auto") -> CompletedProcess (returncode, stdout, stderr)
```

`ENGINE` (repo root path) is importable from `conftest`. The sample workspace has one application folder,
`applications/2026-10-23_Example-Company_Working-Student-Marketing/` (files `ad.json`, `application.md`; no
`job.md`), and no `tracker/` folder.

Exemplar test file for style: `tests/test_decisions.py` (module docstring, small helpers, plain asserts on
`r.returncode`, `r.stdout`, `r.stderr`).

## Commands you will need

| Purpose | Command | Expected on success |
|---|---|---|
| New test file | `python -m pytest tests/test_tracker_tools.py -q` | all pass |
| Full suite | `python -m pytest tests -q` | 0 failed (baseline 584 passed, 1 skipped) |

Run from the repo root with `JOBHUNT_OFFLINE=1` and `PYTHONIOENCODING=utf-8` set.

## Scope

**In scope**:
- `tests/test_tracker_tools.py` (create)

**Out of scope** (do NOT touch):
- Every file under `tools/`. If a test shows surprising behaviour, pin what the tool does today and list the
  surprise in your report. Do not fix it.
- `tests/conftest.py`.
- Known bugs that plan 005 fixes — do NOT write a test that pins them as correct: (1) the duplicate check in
  `add_applied.py` is a substring test, so a folder whose name is a prefix of another folder's name counts as
  "already in the tracker"; (2) the tracker is saved in place. Leave both untested here.

## Git workflow

- Branch from `next`: `imp-004-tracker-tools-tests`.
- One commit. Suggested message: `Tests for add_applied, archive, appdirs and tracker_to_md`.
- Do NOT push or open a PR unless the operator instructed it.

## Steps

### Step 1: Test file skeleton and helpers

Create `tests/test_tracker_tools.py` with a module docstring and these helpers:

```python
"""The tracker and folder tools: add_applied.py (the Excel row), archive.py (folder moves), tracker_to_md.py."""
import datetime as dt
import shutil

import openpyxl
import pytest

from conftest import ENGINE

TODAY = dt.date.today()
TRACKER = "tracker/Job_Application_Tracker.xlsx"
JOB_MD = """# Werkstudent Marketing (m/w/d)

- **Company:** Acme GmbH, Mannheim
- **Location:** Mannheim (hybrid)
- **Source:** Arbeitsagentur
- **Fit score:** 78
- **German required:** B2
- **Match reasons:** social media, analytics
- **Gaps:** no SEO tool experience
- **URL:** https://jobs.example/acme/1
"""


def day(offset):
    return f"{TODAY + dt.timedelta(days=offset):%Y-%m-%d}"


@pytest.fixture
def ws(sample):
    """The sample workspace with the template tracker and no application folders."""
    (sample / "tracker").mkdir()
    shutil.copy2(ENGINE / "templates" / "workspace" / TRACKER, sample / TRACKER)
    shutil.rmtree(sample / "applications")
    (sample / "applications").mkdir()
    return sample


def draft(ws, name, job_md=JOB_MD, bucket=""):
    folder = ws / "applications" / bucket / name
    folder.mkdir(parents=True)
    (folder / "job.md").write_text(job_md, encoding="utf-8")
    return folder


def rows(ws):
    wb = openpyxl.load_workbook(ws / TRACKER)
    data = list(wb["Applications"].iter_rows(values_only=True))
    wb.close()
    return [dict(zip(data[0], r)) for r in data[1:] if r[0]]


def set_cells(ws, job_id, **cells):
    """Change cells of the tracker row with this Job ID (as the candidate would in Excel)."""
    wb = openpyxl.load_workbook(ws / TRACKER)
    sheet = wb["Applications"]
    col = {c.value: i + 1 for i, c in enumerate(sheet[1])}
    row = next(r for r in range(2, sheet.max_row + 1) if sheet.cell(r, col["Job ID"]).value == job_id)
    for name, value in cells.items():
        sheet.cell(row, col[name.replace("_", " ")]).value = value
    wb.save(ws / TRACKER)
```

Add one smoke test: `test_template_tracker_has_the_expected_header(ws)` asserting `rows(ws) == []` and that the
header tuple starts with `("Job ID", "Date", "Status")` and contains `"Response Date"` and `"Interview Date"`.

**Verify**: `python -m pytest tests/test_tracker_tools.py -q` → 1 passed.

### Step 2: `add_applied.py` tests

Each test uses the `tool` and `ws` fixtures together (`def test_x(tool, ws):` — both resolve to the same
workspace because `tool` is built on `sample`). Write:

1. `test_add_applied_writes_the_row_and_moves_the_folder`: `draft(ws, f"{day(-2)}_Acme_Werkstudent-Marketing")`;
   run `tool("add_applied.py", f"applications/{name}", "--date", day(0), "--via", "Email", "--note", "n")`.
   Assert: return code 0; stdout contains `OK row 2: Acme GmbH | Werkstudent Marketing (m/w/d) | applied`;
   stdout contains `MOVED {name} -> _sent/`; the folder exists under `applications/_sent/` and not under
   `applications/`; `rows(ws)` has 1 row with `Job ID == name`, `Status == "Applied"`, `Company == "Acme GmbH"`,
   `Fit Score == 78`, `German Required == "B2"`, `Job URL == "https://jobs.example/acme/1"`,
   `Applied Via == "Email"`, `Notes == "n"`, `CV Doc` starting with `applications/_sent/{name}`, and
   `Next Step` containing the date 7 days after today formatted `%d.%m.%Y`; a file matching
   `backups/{day(0)}/Job_Application_Tracker_before-*.xlsx` exists; `tracker/applications.md` exists.
2. `test_add_applied_skips_a_folder_already_in_the_tracker`: run the tool twice for the same folder (second time
   by bare folder name). Second run: return code 0, stdout starts with `SKIP: `, still 1 row.
3. `test_add_applied_refuses_while_excel_has_the_tracker_open`: create an empty file
   `tracker/~$Job_Application_Tracker.xlsx`; run the tool; assert return code 1, `lock file found` in stderr,
   `rows(ws) == []`, folder still in `applications/`.
4. `test_add_applied_reports_an_unknown_folder`: run with `applications/2026-01-01_Nope_X`; return code 1,
   `no application folder named` in stderr.
5. `test_add_applied_second_row_goes_below_the_first`: two drafts with different names, e.g.
   `{day(-2)}_Acme_Werkstudent-Marketing` and `{day(-1)}_Beta_Praktikum-Sales`; add both; `rows(ws)` has 2 rows in
   that order.

If an expected value differs from what the tool really writes (for example `Company`), read the tool's code,
set the assert to the real value, and add a one-line comment in the test saying what the tool does. Do not
change the tool.

**Verify**: `python -m pytest tests/test_tracker_tools.py -q` → 6 passed.

### Step 3: `archive.py` tests

Use `tool("archive.py", "auto")` and assert on stdout lines and folder locations. Set up tracker rows by running
`add_applied.py` first and then `set_cells(...)`. Write:

1. `test_auto_archives_a_rejected_application`: add a row; `set_cells(ws, name, Status="Rejected")`; run `auto`;
   stdout has `MOVED {name} -> _archive/ (rejected)`; folder is in `applications/_archive/`; its `job.md` now has a
   line starting with `**Archived:**`; a second `auto` run prints `0 move(s)`.
2. `test_auto_archives_an_old_or_closed_draft_and_keeps_a_fresh_one`: three drafts with no tracker row:
   `day(-20)` (old), `day(-1)` with `"**Closed:** page gone\n"` inserted as the third line of `job.md` (closed),
   `day(-1)` plain (fresh). After `auto`: old and closed are in `_archive/` (reasons contain `unsent draft` and
   `closed: page gone`), fresh stays in `applications/`.
3. `test_auto_archives_a_cold_application`: add a row with `--date day(-20)`; write two follow-up files
   `follow-ups/{day(-14)}_Acme.md` and `follow-ups/{day(-8)}_Acme.md` (any text; the folder's company token is the
   second `_` part of its name, here `Acme`); run `auto`; stdout has `cold: 2 follow-ups`.
4. `test_auto_brings_an_archived_application_back_after_an_interview`: add a row; set Status `Rejected`; `auto`
   (archived); then `set_cells(ws, name, Status="Interview")`; `auto` again; stdout has `-> _sent/ (reply or
   interview after archiving)` and the folder is back in `_sent/`.
5. `test_dry_run_moves_nothing`: old draft; `tool("archive.py", "auto", "--dry-run")`; stdout has `WOULD MOVE` and
   `1 move(s) (dry run)`; folder still in `applications/`.
6. `test_archive_and_restore_by_hand`: `tool("archive.py", "archive", name, "--reason", "by hand")` then
   `tool("archive.py", "restore", name, "--to", "drafts")`; folder ends in `applications/`; `job.md` has a
   `**Restored:**` line.

**Verify**: `python -m pytest tests/test_tracker_tools.py -q` → 12 passed.

### Step 4: `tracker_to_md.py` test

`test_tracker_to_md_lists_sent_and_drafts`: one sent application (via `add_applied.py`) and one fresh draft; run
`tool("tracker_to_md.py")`; assert return code 0; `tracker/applications.md` starts with
`# Applications (generated, do not edit)` and contains `## Sent applications (1: Applied 1)` and `Acme GmbH`;
`applications/INDEX.md` exists and contains the draft's folder name.

**Verify**: `python -m pytest tests/test_tracker_tools.py -q` → 13 passed.

### Step 5: Full suite

**Verify**: `python -m pytest tests -q` → 0 failed; 13 more passed than the baseline.

## Test plan

This plan is the test plan: 13 tests in `tests/test_tracker_tools.py`. Dates are always relative to today
(`day(offset)`), never fixed, because the tools use `dt.date.today()`.

## Done criteria

- [ ] `python -m pytest tests/test_tracker_tools.py -q` → 13 passed (12 if one case had to be dropped, with the reason in your report)
- [ ] `python -m pytest tests -q` exits 0
- [ ] `git status --short` lists only `tests/test_tracker_tools.py` and `plans/README.md`
- [ ] `git diff --stat -- tools/` is empty

## STOP conditions

- `templates/workspace/tracker/Job_Application_Tracker.xlsx` has data rows or a different header than listed.
- `add_applied.py` fails on the template tracker for the first row (for example in the style-copy loop). Report
  the traceback; that is a tool bug for the maintainer, not something to work around in the test.
- A tool writes outside the temporary workspace (check `git status --short` after the test run: nothing new in
  the repo except your test file).
- You need to change a file under `tools/` to make a test pass.

## Maintenance notes

- Plan 005 changes `add_applied.py` (atomic save, exact duplicate check) and adds a status tool. It adds its own
  tests to this file.
- These tests copy the template tracker; a change to the template's header must update `JOB_MD`/asserts here.
- Reviewer: check that no test depends on a fixed calendar date.
