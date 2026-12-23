# Plan 005: Tracker writes go through tools, are atomic, and match folders exactly

> **Executor instructions**: Follow this plan step by step. Run every
> verification command and confirm the expected result before moving to the
> next step. If anything in the "STOP conditions" section occurs, stop and
> report — do not improvise. When done, update the status row for this plan
> in `plans/README.md` — unless a reviewer dispatched you and told you they
> maintain the index.
>
> **Drift check (run first)**: `git diff --stat c4b6e05..HEAD -- tools/add_applied.py tools/atomic.py ROUTINE.md SETUP.md templates/workspace/.claude/skills/sent/SKILL.md README.md`
> If `tools/add_applied.py` changed, or lines 76-79 of `ROUTINE.md` differ from the excerpt below, STOP.
> `tests/test_tracker_tools.py` must exist (plan 004). If it does not, STOP.

## Status

- **Priority**: P1
- **Effort**: M
- **Risk**: MED (writes the candidate's only tracker file)
- **Depends on**: plans/004-tracker-tools-tests.md (must be DONE)
- **Category**: bug
- **Planned at**: commit `c4b6e05`, 2026-11-10

## Why this matters

`tracker/Job_Application_Tracker.xlsx` is the candidate's only record of sent applications. Five problems:

1. `add_applied.py` saves the workbook in place (`wb.save(XLSX)`). A crash or a sync client during the save
   leaves a truncated file; `archive.py` and `tracker_to_md.py` then fail on every run.
2. Its duplicate check is a substring test. Folder `2026-10-20_Acme_Data` counts as "already in the tracker"
   when a row for `2026-10-20_Acme_Data-Engineer` exists: the tool prints SKIP, moves the folder to `_sent/`,
   and writes no row.
3. Rejections and interview invitations have no tool. `ROUTINE.md` tells the model to "update Status, Response
   Date (and Interview Date) in the Excel file with openpyxl". That is free-form inline Python: no lock check, no
   test, outside the permission allow rule (`Bash(python engine/tools/*)`), different every run.
4. `ROUTINE.md` and `SETUP.md` promise that rows go to `tracker/pending_rows.csv` when the tracker is locked. No
   code reads or writes that file.
5. When a confirmation email shows an application was sent, the routine adds the tracker row but never runs
   `ledger.py set ... --verdict applied` (the "sent" command and the ticked-box path both do).

After this plan: one small module owns lock check, backup and atomic save; a `tracker.py status` command records
rejections and interviews; the docs describe what the code does.

## Current state

`tools/add_applied.py:119-149` (the write path):

```python
    if LOCK.exists():
        print("FAILED: the tracker is open in Excel (lock file found). Close it and run again.", file=sys.stderr)
        return 1
    wb = openpyxl.load_workbook(XLSX)
    ws = wb["Applications"]
    hdr = [c.value for c in ws[1]]
    col = {h: i + 1 for i, h in enumerate(hdr)}
    last = max(r for r in range(1, ws.max_row + 1) if ws.cell(r, 1).value)
    for r in range(2, last + 1):
        if ws.cell(r, col["Job ID"]).value == row["Job ID"] or folder.name in str(ws.cell(r, col["CV Doc"]).value or ""):
            print(f"SKIP: {folder.name} is already in the tracker (row {r})")
            if appdirs.bucket_of(folder) == "drafts":
                appdirs.move(folder, "sent")
                print(f"MOVED {folder.name} -> _sent/")
            return 0
    backup = ROOT / "backups" / f"{dt.date.today():%Y-%m-%d}"
    backup.mkdir(parents=True, exist_ok=True)
    shutil.copy2(XLSX, backup / f"Job_Application_Tracker_before-{folder.name[11:40]}.xlsx")
    r = last + 1
    for h, v in row.items():
        c = ws.cell(r, col[h])
        c.value = v
        src = ws.cell(r - 1, col[h])
        if src.has_style:
            c._style = copy.copy(src._style)
    wb.save(XLSX)
    print(f"OK row {r}: {row['Company']} | {row['Title']} | applied {applied:%d.%m.%Y}")
```

Top of the file: `XLSX = ROOT / "tracker" / "Job_Application_Tracker.xlsx"`,
`LOCK = ROOT / "tracker" / "~$Job_Application_Tracker.xlsx"`, `from config import ROOT`, `import appdirs`.
After the save it moves the folder and runs `tracker_to_md.py` as a subprocess:

```python
    subprocess.run([sys.executable, str(Path(__file__).resolve().parent / "tracker_to_md.py")], check=True,
                   env={**os.environ, "JOBHUNT_ROOT": str(ROOT)})
```

`tools/appdirs.py` has `name_from_path(text)`: the folder name from a stored path such as
`applications/_sent/<name>/file.docx` (returns `<name>`), and `find(name_or_path)`.

`tools/atomic.py` has `write_text(path, text)` (text only) and a public helper:

```python
def replace(tmp, path):
    """os.replace, retried briefly: on Windows a virus scanner or sync client can hold the file for a moment."""
```

Tracker sheet `Applications`, header row (22 columns): `Job ID, Date, Status, Title, Company, Location, Source,
Fit Score, German Required, Match Reasons, Gaps, Job URL, Application Email, CV Doc, Cover Letter Doc, Applied Via,
Applied On, Contact Person, Response Date, Interview Date, Next Step, Notes`. `add_applied.py` writes dates as
`dt.datetime.combine(date, dt.time())`. `archive.py` and `tracker_to_md.py` read Status values `Applied`,
`Rejected`, `Interview`, `Offer` and the columns `Response Date` and `Interview Date`.

`ROUTINE.md` lines 76-79 (step "7. Tracker"; long lines, shown shortened with `[...]`):

```
- **Sent = the candidate says so, or an employer/portal confirmation email arrived:** the reader's `list mail` task (step 2) returns each reply to an application as a `MAIL` line of `extract.py save`. Match the `MAIL sent` lines (company and role) to unsent folders. For each match: `python engine/tools/add_applied.py applications/<folder> --date <the MAIL date> [--via Email when the MAIL line says via Email] --note "Added from the <via> confirmation of <date>"`. It backs up the tracker, refuses to run while Excel has it open, skips folders already in the tracker and refreshes tracker/applications.md. List every row added this way in the brief so the candidate can correct it.
- `MAIL rejection` and `MAIL interview` lines: update Status, Response Date (and Interview Date) in the Excel file with openpyxl, keeping formatting (backup first to backups/<today>/), then `python engine/tools/tracker_to_md.py`.
- If the tracker is locked or saving fails, write the rows to tracker/pending_rows.csv and say so in the brief.
```

A `MAIL` line printed by `extract.py save` looks like:
`MAIL    rejection | Acme GmbH | Werkstudent Marketing | 2026-11-09 | via Email` or
`MAIL    interview | Acme GmbH | - | 2026-11-09 | via Email | interview 2026-11-14`.

`SETUP.md:48`:

```
7. Close the tracker in Excel before the routine runs; an open file can't be saved. If it was open, rows go to tracker/pending_rows.csv.
```

`README.md` (inside the folder diagram) lists the tools:

```
   ├─ tools/                 setup_check, search_jobs, scope, ats_scan, cv_map, build_application, pdf_export,
   │                         upgrade, ledger, add_applied, archive, tracker_to_md, version, decisions, history
```

Conventions: tools are single-file scripts with a module docstring that holds the usage text, `argparse` with
`description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter`, `main()` returning an exit code,
`if __name__ == "__main__": sys.exit(main())`. Output lines start with a capital keyword (`OK`, `SKIP`,
`FAILED`, `MOVED`). Errors go to stderr with exit 1. See `tools/archive.py` for the subcommand style.

Tests: `tests/test_tracker_tools.py` (from plan 004) has helpers `ws` (fixture: sample workspace with the template
tracker), `draft(ws, name)`, `rows(ws)`, `set_cells(ws, job_id, **cells)`, `day(offset)`, `TRACKER`, `JOB_MD`.

## Commands you will need

| Purpose | Command | Expected on success |
|---|---|---|
| Tracker tests | `python -m pytest tests/test_tracker_tools.py -q` | all pass |
| Prompt tests | `python -m pytest tests/test_skills.py tests/test_stamping.py tests/test_playbook.py -q` | all pass |
| Full suite | `python -m pytest tests -q` | 0 failed |

Run from the repo root with `JOBHUNT_OFFLINE=1` and `PYTHONIOENCODING=utf-8` set.

## Scope

**In scope**:
- `tools/tracker.py` (create)
- `tools/add_applied.py`
- `tests/test_tracker_tools.py`
- `ROUTINE.md` (the three lines shown above only)
- `SETUP.md` (line 48 only)
- `README.md` (the tools list line only)
- `CHANGELOG.md`

**Out of scope** (do NOT touch):
- `tools/archive.py`, `tools/tracker_to_md.py`, `tools/appdirs.py` — readers; unchanged.
- `templates/workspace/tracker/Job_Application_Tracker.xlsx` — never edit the template workbook.
- `templates/workspace/.claude/skills/sent/SKILL.md` — it already runs `ledger.py set`.
- A "pending rows" queue that replays writes later: deliberately not built (see Maintenance notes).
- The "cold" archive rule and follow-up counting.
- `tools/atomic.py` — use its `replace()`; do not add a bytes writer there.

## Git workflow

- Branch `imp-005-tracker-safe-writes`, based on the plan-004 branch (this repo stacks PRs) or on `next` if 004
  is merged.
- Commits per step. Message style: plain imperative sentence, e.g. `Tracker: status command for rejections and interviews`.
- Do NOT push or open a PR unless the operator instructed it.

## Steps

### Step 1: Failing tests

Add to `tests/test_tracker_tools.py`:

1. `test_add_applied_does_not_confuse_a_folder_with_a_longer_name`: add `{day(-2)}_Acme_Data-Engineer` to the
   tracker; then create draft `{day(-2)}_Acme_Data` and run `add_applied.py` for it. Assert: stdout has `OK row 3`
   (not `SKIP`), `rows(ws)` has 2 rows, the second with `Job ID == f"{day(-2)}_Acme_Data"`.
2. `test_add_applied_leaves_no_temp_file_and_a_readable_tracker`: after one successful run, assert
   `list((ws / "tracker").glob("*.tmp")) == []` and `rows(ws)` has 1 row.
3. `test_status_records_a_rejection`: add a row; run
   `tool("tracker.py", "status", name, "--status", "Rejected", "--response-date", day(0), "--note", "mail of today")`.
   Assert return code 0; stdout starts with `OK row 2: `; the row has `Status == "Rejected"`, a `Response Date`
   whose `.date()` equals today, and `Notes` ending with `mail of today`; a backup file exists under
   `backups/{day(0)}/`; then `tool("archive.py", "auto")` prints `-> _archive/ (rejected`.
4. `test_status_records_an_interview`: `--status Interview --response-date day(0) --interview-date day(5)`; both
   date cells set; Status `Interview`.
5. `test_status_refuses_while_excel_has_the_tracker_open`: create `tracker/~$Job_Application_Tracker.xlsx`; return
   code 1; `lock file found` in stderr; row unchanged.
6. `test_status_reports_a_folder_without_a_row`: a draft with no tracker row; return code 1; stderr contains
   `isn't in the tracker`.
7. `test_status_rejects_an_unknown_status_or_date`: `--status Maybe` → return code 2 (argparse); `--response-date
   09.11.2026` → return code not 0 and the row unchanged.

**Verify**: `python -m pytest tests/test_tracker_tools.py -q` → test 1 fails, tests 3-7 fail (no `tracker.py`);
older tests pass.

### Step 2: Create `tools/tracker.py`

A single-file tool that also holds the three helpers `add_applied.py` will share. Target shape:

```python
"""The Excel tracker (tracker/Job_Application_Tracker.xlsx): safe writes, and the `status` command.

The tracker is the candidate's only record of sent applications. Every write goes through here: it refuses to
run while Excel has the file open, copies a backup to backups/<today>/, and saves to a temp file that replaces
the tracker in one step, so the file is never half written.

Usage (from the JobHunt folder):
    python engine/tools/tracker.py status <folder> --status Rejected|Interview|Offer|Applied
                                [--response-date YYYY-MM-DD] [--interview-date YYYY-MM-DD] [--note "text"]
        Record a reply to a sent application (a rejection, an interview invitation, an offer), then refresh
        tracker/applications.md. <folder> is the application folder's name or path.
"""
```

Module contents:

- Constants `XLSX`, `LOCK` (same definitions as in `add_applied.py` today), `STATUSES = ("Applied", "Interview",
  "Offer", "Rejected")`.
- `locked()` → `LOCK.exists()`.
- `backup(label)` → makes `ROOT / "backups" / f"{dt.date.today():%Y-%m-%d}"`, copies `XLSX` to
  `Job_Application_Tracker_before-{label}.xlsx` in it with `shutil.copy2`, returns the path.
- `save(wb)`:

```python
def save(wb):
    """Write the workbook to a temp file beside the tracker, check it opens, then swap it in."""
    fd, tmp = tempfile.mkstemp(prefix=".tracker.", suffix=".xlsx.tmp", dir=XLSX.parent)
    os.close(fd)
    try:
        wb.save(tmp)
        openpyxl.load_workbook(tmp, read_only=True).close()
        atomic.replace(tmp, XLSX)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise
```

- `refresh()` → the `subprocess.run([... "tracker_to_md.py"], check=True, env={**os.environ, "JOBHUNT_ROOT": str(ROOT)})`
  call, moved here from `add_applied.py`.
- `row_of(ws, col, name)` → the row number (2-based) whose `Job ID`, `CV Doc` or `Cover Letter Doc` cell maps to
  folder name `name`, else `None`. Compare with `appdirs.name_from_path(cell) == name` for the two Doc columns
  and `cell == name or appdirs.name_from_path(cell) == name` for `Job ID`. No substring test.
- `cmd_status(a)`:
  1. `folder = appdirs.find(a.folder)`; if `None`: `FAILED: no application folder named <x>` on stderr, return 1.
  2. Parse `--response-date` / `--interview-date` with `dt.date.fromisoformat` inside `argparse` (use
     `type=dt.date.fromisoformat` on the arguments, so a bad date is an argparse error with exit code 2).
  3. If `locked()`: print the same lock message `add_applied.py` prints, return 1.
  4. Load the workbook (`openpyxl.load_workbook(XLSX)`), sheet `Applications`, build `col` as `add_applied.py` does.
  5. `r = row_of(...)`; if `None`: `FAILED: <folder name> isn't in the tracker (add it with add_applied.py first)`
     on stderr, return 1.
  6. `backup(f"status-{folder.name[11:40]}")`.
  7. Set `Status`; set `Response Date` and `Interview Date` when given, as `dt.datetime.combine(date, dt.time())`;
     if `--note` is given, set `Notes` to the old text plus `"; "` plus the note (or just the note if the cell is
     empty). Change no other cell and no style.
  8. `save(wb)`; print `OK row {r}: {Company} | {Title} | {status}` plus `, response DD.MM.YYYY` and
     `, interview DD.MM.YYYY` when given; `refresh()`; return 0.
- `main()` with `sub = ap.add_subparsers(dest="cmd", required=True)` and one subparser `status`
  (`--status` required, `choices=STATUSES`). Call `sys.stdout.reconfigure(encoding="utf-8")` first (company names
  can hold characters outside the Windows console code page).

`tools/` modules import each other by plain name (`import appdirs`, `import atomic`, `from config import ROOT`).

**Verify**: `python -m pytest tests/test_tracker_tools.py -q -k status` → the 5 status tests pass.

### Step 3: `add_applied.py` uses the shared helpers

- `import tracker`; delete the local `XLSX`/`LOCK` constants and use `tracker.XLSX`, `tracker.locked()`.
- Replace the duplicate loop condition with `tracker.row_of(ws, col, folder.name)` plus the existing
  `--id` case: a row is a duplicate when `row_of(...)` finds one, or when a row's `Job ID` equals `row["Job ID"]`.
  Keep the `SKIP:` output and the move to `_sent/` exactly as they are.
- Replace the inline backup with `tracker.backup(folder.name[11:40])` (same file name as today).
- Replace `wb.save(XLSX)` with `tracker.save(wb)`.
- Replace the trailing `subprocess.run(... tracker_to_md.py ...)` with `tracker.refresh()`.
- Add `sys.stdout.reconfigure(encoding="utf-8")` as the first line of `main()` after `parse_args()`.
- Remove imports that are now unused (`shutil`, `subprocess`, `os`, `Path` — check each with a search first).
- Update the module docstring only if it becomes wrong.

**Verify**: `python -m pytest tests/test_tracker_tools.py -q` → all pass (the 13 from plan 004 and the 7 new).

### Step 4: `ROUTINE.md`, `SETUP.md`, `README.md`

`ROUTINE.md`:
- In the "Sent = ..." line, after `--note "Added from the <via> confirmation of <date>"` and its closing backtick,
  insert: `, then \`python engine/tools/ledger.py set <the URL in job.md> --verdict applied --model <your model id>\``.
- Replace the `MAIL rejection` line with:

```
- `MAIL rejection` and `MAIL interview` lines: match each to its folder in applications/_sent/ (company and role), then `python engine/tools/tracker.py status <folder> --status Rejected|Interview --response-date <the MAIL date> [--interview-date <date>] --note "From the mail of <date>"`. It backs up the tracker, refuses to run while Excel has it open and refreshes tracker/applications.md. Never edit the Excel file yourself.
```

- Replace the `pending_rows.csv` line with:

```
- If a tracker tool prints "FAILED: the tracker is open in Excel", nothing was written: put under "Your actions" that the tracker must be closed, with the exact command that failed, so the candidate can say "run it again". Don't write the row anywhere else.
```

`SETUP.md:48`: replace the second sentence ("If it was open, rows go to tracker/pending_rows.csv.") with
"If it was open, the brief lists what couldn't be recorded and the command to run again."

`README.md`: add `tracker` after `add_applied` in the tools list line (keep the line under 120 characters; wrap
like its neighbours if needed).

**Verify**: `grep -rn "pending_rows" --include=*.md --include=*.py . | grep -v "^./plans/\|^./CHANGELOG.md"` →
no output. Then `python -m pytest tests/test_skills.py tests/test_stamping.py tests/test_playbook.py -q` → all pass.

### Step 5: Changelog

`CHANGELOG.md`, under `## [Unreleased]`:

Under `### Changed` add:

```
- Rejections and interview invitations are recorded with a tool: `python engine/tools/tracker.py status <folder>
  --status Rejected|Interview|Offer [--response-date ...] [--interview-date ...]`, with the same backup and
  Excel-open check as `add_applied.py`. The daily run no longer edits the Excel file itself.
```

Under `### Fixed` (create if missing) add:

```
- The tracker is saved to a temp file and swapped in, so a run that is cut off can't leave a half-written
  Excel file.
- `add_applied.py` treated a folder as "already in the tracker" when its name was the start of another
  folder's name (`..._Acme_Data` vs `..._Acme_Data-Engineer`) and moved it to _sent/ without a row.
- An application confirmed by email now also gets the ledger verdict `applied`.
- The docs promised a tracker/pending_rows.csv fallback that never existed; when the tracker is open in
  Excel the brief now lists what to run again.
```

**Verify**: `python -m pytest tests -q` → 0 failed.

## Test plan

- 7 new tests in `tests/test_tracker_tools.py` (step 1): prefix-name duplicate, no temp file left, rejection,
  interview, lock, unknown folder row, bad status/date.
- The 13 tests from plan 004 must pass unchanged: they pin `add_applied.py` output and behaviour.

## Done criteria

- [ ] `python -m pytest tests -q` exits 0
- [ ] `python -m pytest tests/test_tracker_tools.py -q` → 20 passed
- [ ] `grep -n "wb.save(XLSX)" tools/add_applied.py` → no match
- [ ] `grep -rn "pending_rows" ROUTINE.md SETUP.md tools/` → no match
- [ ] `grep -n "tracker.py status" ROUTINE.md` → 1 match
- [ ] `git diff --stat -- tools/archive.py tools/tracker_to_md.py tools/appdirs.py templates/` is empty
- [ ] `plans/README.md` status row updated

## STOP conditions

- `tests/test_tracker_tools.py` is missing, or any of its plan-004 tests fails before you change anything.
- The plan-004 tests fail after step 3 and the cause is an output or behaviour difference you cannot remove.
- The template workbook has data validation or formulas on `Status` that reject one of `Applied`, `Interview`,
  `Offer`, `Rejected` (check: `openpyxl.load_workbook(...)["Applications"].data_validations.dataValidation`). Report
  the allowed values instead of guessing.
- `openpyxl` loses formatting, the `Dashboard` sheet or formulas on a load-and-save round trip that the old
  `wb.save(XLSX)` kept (it should be identical: the same `wb.save` call, only to another path).
- A test in `tests/test_skills.py` or elsewhere pins the old `ROUTINE.md` wording of the three lines.

## Maintenance notes

- Not built on purpose: a queue that replays tracker writes when Excel had the file open. It needs state and a
  replay step in the routine. If it is wanted later, `tracker.py` is the place (a `pending` subcommand).
- Any future tool that writes the tracker must use `tracker.save()` and `tracker.locked()`.
- The guard hook and permission rules need no change: `python engine/tools/tracker.py ...` matches the existing
  allow rule `Bash(python engine/tools/*)`.
- Reviewer: open the tracker written by the tests in Excel or LibreOffice once and check the row style and the
  Dashboard sheet survive.
- Plan 009 also edits `ROUTINE.md` (other lines). Land this plan first.
