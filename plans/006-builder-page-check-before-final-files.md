# Plan 006: The builder writes final files only after every check, and always removes its temp files

> **Executor instructions**: Follow this plan step by step. Run every
> verification command and confirm the expected result before moving to the
> next step. If anything in the "STOP conditions" section occurs, stop and
> report — do not improvise. When done, update the status row for this plan
> in `plans/README.md` — unless a reviewer dispatched you and told you they
> maintain the index.
>
> **Drift check (run first)**: `git diff --stat c4b6e05..HEAD -- tools/build_application.py tools/pdf_export.py`
> If `main()` or `letter_date()` in `tools/build_application.py` differ from the excerpts below, STOP.

## Status

- **Priority**: P2
- **Effort**: S
- **Risk**: LOW
- **Depends on**: none
- **Category**: bug
- **Planned at**: commit `c4b6e05`, 2026-11-10

## Why this matters

`tools/build_application.py` builds a tailored CV and cover letter (.docx, then PDF) for one job. Its docstring
promises "It fails before writing anything if a check breaks." Two cases break that promise:

1. The page-limit check (CV max 2 pages, letter max 1 page) runs on the exported PDFs, and the export happens
   *after* the temp files were renamed to their final names. A 3-page CV therefore stays in the application
   folder under its final name, next to its PDF, while the tool exits 1. Anything that looks at the folder
   instead of the exit code sees a finished application.
2. Temp files (`~build_*.docx`) are removed only when a `BuildError` is raised. Any other exception leaves them
   behind and prints a traceback. A common trigger: `date: 19.10.2026` in `application.md` (the template asks for
   `YYYY-MM-DD`), which makes `dt.date.fromisoformat` raise `ValueError`.

Also, when Word or LibreOffice itself fails, `pdf_export.export` raises `subprocess.CalledProcessError`, which
the builder does not catch (only `PdfError`), again with final files already in place.

## Current state

`tools/build_application.py:356-358`:

```python
def letter_date(meta):
    date = meta.get("date") or dt.date.today()
    return dt.date.fromisoformat(date) if isinstance(date, str) else date
```

`tools/build_application.py:712-772` (`main()`, shortened where marked):

```python
def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("folder")
    ap.add_argument("--no-pdf", action="store_true")
    a = ap.parse_args()
    folder = appdirs.find(a.folder) or Path(a.folder)
    if not folder.is_absolute():
        folder = ROOT / folder
    try:
        meta, bodies = read_application(folder)
        variants = yaml.safe_load(VARIANTS.read_text(encoding="utf-8")) or {}
        layout = load_layout()
        short = meta["short"]
        langs = list(bodies)
        suffix = {lg: f"_{lg.upper()}" if len(langs) > 1 else "" for lg in langs}
        cv_out = folder / f"{FILE_PREFIX}_CV_{short}.docx"
        letter_out = {lg: folder / f"{FILE_PREFIX}_Cover_Letter_{short}{suffix[lg]}.docx" for lg in langs}
        tmp_cv = folder / f"~build_CV_{short}.docx"
        tmp_letter = {lg: folder / f"~build_Letter_{short}{suffix[lg]}.docx" for lg in langs}
        cv_doc, summary = build_cv(meta, variants, layout, tmp_cv)
        letter_docs = {lg: build_letter(meta, bodies[lg], lg, langs, layout, tmp_letter[lg]) for lg in langs}
        # ... rename(), apply_fonts(), set_metadata(), d.save(path) for each document ...
        problems, counts = check(meta, bodies, cv_doc, letter_docs)
        grounding_problems, warnings = grounding(meta, bodies, variants, folder)
        problems += grounding_problems
        if problems:
            raise BuildError("checks failed:\n  - " + "\n  - ".join(problems))
        tmp_cv.replace(cv_out)
        for lg in langs:
            tmp_letter[lg].replace(letter_out[lg])
    except BuildError as e:
        for f in folder.glob("~build_*.docx"):
            f.unlink()
        print(f"FAILED {folder.name}: {e}", file=sys.stderr)
        return 1
    print(f"OK {folder.name}: " + ", ".join(
        f"letter{' ' + lg.upper() if len(langs) > 1 else ''} {n} words" for lg, n in counts.items()))
    for line in summary + warnings:
        print(f"  {line}")
    if not a.no_pdf:
        try:
            engine = pdf_export.export([cv_out, *letter_out.values()], CFG.get("pdf_engine"))
        except pdf_export.PdfError as e:
            print(f"WARNING {folder.name}: no PDFs ({e}); the .docx files are built, page limits unchecked",
                  file=sys.stderr)
            return 0
        if engine == "none":
            print("  no PDFs (pdf_engine: none); page limits unchecked")
            return 0
        if engine == "libreoffice":
            print("  PDFs from LibreOffice: its page count can differ from Word's, open the CV PDF once to check")
        problems = check_pages(cv_out.with_suffix(".pdf"), [p.with_suffix(".pdf") for p in letter_out.values()])
        if problems:
            print(f"FAILED {folder.name}: page check:\n  - " + "\n  - ".join(problems), file=sys.stderr)
            return 1
    return 0
```

`check_pages(cv_pdf, letter_pdfs)` (directly below `main`) returns a list of problem strings; it reads page
counts with `pypdf.PdfReader`.

`tools/pdf_export.py`: `export(files, setting="auto")` writes `<file>.pdf` next to each `.docx` (same name, `.pdf`
suffix) and returns the engine name: `"word"`, `"libreoffice"` or `"none"`. It raises `PdfError` when no engine
is found or when a PDF is missing afterwards. It calls Word / LibreOffice with `subprocess.run(..., check=True)`,
which raises `subprocess.CalledProcessError` on a non-zero exit.

Decided behaviour to keep: when no PDF engine is installed (or `pdf_engine: none`), the build succeeds with exit
code 0 and prints that page limits are unchecked. The README says ".docx files without Word or LibreOffice" is a
supported setup.

Output lines other code and prompts rely on (keep them byte-for-byte): `OK <folder>: letter N words`,
`FAILED <folder>: <reason>`, `FAILED <folder>: page check:\n  - ...`, `WARNING <folder>: no PDFs (...)`.

Tests: all builder tests pass `--no-pdf` through the `tool` fixture
(`tool("build_application.py", APP, "--no-pdf")`). `APP` is importable: `from test_sample_workspace import APP`
(the sample application folder, relative to the workspace). `tests/test_search_jobs.py` shows the pattern for
running a tool's `main()` in a subprocess with a stubbed dependency (a `SCRIPT` string run with
`subprocess.run([sys.executable, "-c", SCRIPT, str(TOOLS), ...], cwd=sample, env={..., "JOBHUNT_ROOT": str(sample)})`).

## Commands you will need

| Purpose | Command | Expected on success |
|---|---|---|
| New tests | `python -m pytest tests/test_page_check.py -q` | all pass |
| Builder tests | `python -m pytest tests/test_sample_workspace.py tests/test_sample_de.py tests/test_grounding.py -q` | all pass |
| Full suite | `python -m pytest tests -q` | 0 failed |

Run from the repo root with `JOBHUNT_OFFLINE=1` and `PYTHONIOENCODING=utf-8` set.

## Scope

**In scope**:
- `tools/build_application.py` (`main()`, `letter_date()`, the module docstring)
- `tests/test_page_check.py` (create)
- `CHANGELOG.md`

**Out of scope** (do NOT touch):
- `tools/pdf_export.py` and `tools/docx2pdf.ps1`.
- The checks themselves (`check`, `grounding`, `check_pages`): plan 007 covers gaps in them.
- The exit code 0 when no PDF engine exists (decided behaviour, see above).
- Deleting an older final PDF when a new build produced no PDF.

## Git workflow

- Branch from `next`: `imp-006-page-check-first`.
- One commit. Suggested message: `Builder: check page limits before the final files are written`.
- Do NOT push or open a PR unless the operator instructed it.

## Steps

### Step 1: Failing tests with a stub PDF engine

Create `tests/test_page_check.py`. It runs `build_application.main()` in a subprocess with `pdf_export.export`
replaced by a stub that writes PDFs with a chosen page count (made with `pypdf`, which is a dependency).

```python
"""build_application.py: the page limits are checked before the final files exist, and temp files never stay."""
import json
import os
import subprocess
import sys

from conftest import TOOLS
from test_sample_workspace import APP

# argv: tools dir, application folder, JSON {"cv": pages, "letter": pages} or {"raise": "pdf" | "process"}
SCRIPT = r"""
import json, subprocess, sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
plan = json.loads(sys.argv[3])
sys.argv = ["build_application.py", sys.argv[2]]
import pypdf
import build_application as b

def fake_export(files, setting="auto"):
    if plan.get("raise") == "pdf":
        raise b.pdf_export.PdfError("no PDF engine found")
    if plan.get("raise") == "process":
        raise subprocess.CalledProcessError(1, ["soffice"])
    for f in files:
        w = pypdf.PdfWriter()
        for _ in range(plan["cv" if "CV" in Path(f).name else "letter"]):
            w.add_blank_page(width=200, height=200)
        with open(Path(f).with_suffix(".pdf"), "wb") as out:
            w.write(out)
    return "word"

b.pdf_export.export = fake_export
sys.exit(b.main())
"""


def build(sample, plan):
    env = {**os.environ, "JOBHUNT_ROOT": str(sample), "PYTHONIOENCODING": "utf-8", "JOBHUNT_OFFLINE": "1"}
    return subprocess.run([sys.executable, "-c", SCRIPT, str(TOOLS), APP, json.dumps(plan)], cwd=sample, env=env,
                          capture_output=True, text=True, encoding="utf-8")


def files(sample):
    return sorted(p.name for p in (sample / APP).iterdir() if p.suffix in (".docx", ".pdf"))
```

Tests:

1. `test_pages_within_limits_gives_final_docx_and_pdf`: plan `{"cv": 2, "letter": 1}` → return code 0; `files()`
   holds exactly one `*_CV_*.docx`, one `*_CV_*.pdf`, one `*_Cover_Letter_*.docx`, one `*_Cover_Letter_*.pdf`; no
   name starts with `~build_`.
2. `test_too_many_pages_writes_no_final_file`: plan `{"cv": 3, "letter": 1}` → return code 1; stderr contains
   `page check:` and `CV has 3 pages (max 2)`; `files(sample) == []`.
3. `test_letter_over_one_page_fails_too`: plan `{"cv": 2, "letter": 2}` → return code 1; `files(sample) == []`.
4. `test_no_pdf_engine_still_builds_the_docx`: plan `{"raise": "pdf"}` → return code 0; stderr has
   `WARNING` and `page limits unchecked`; the two final `.docx` exist; no `.pdf`; no `~build_` file.
5. `test_a_failing_pdf_engine_is_reported_like_a_missing_one`: plan `{"raise": "process"}` → return code 0; stderr
   has `WARNING` and `no PDFs`; final `.docx` exist; no traceback (`"Traceback" not in r.stderr`).
6. `test_a_wrong_date_format_fails_cleanly`: edit `sample / APP / "application.md"`: put `date: 19.10.2026` into
   the YAML frontmatter (insert the line after the first `---` line; if a `date:` line exists, replace it). Run
   `tool("build_application.py", APP, "--no-pdf")` (fixture `tool`). Assert return code 1; stderr starts with
   `FAILED` and contains `YYYY-MM-DD`; `"Traceback" not in r.stderr`; `files(sample) == []`.

Before writing the asserts for test 1, check what the sample build's final file names look like
(`python -m pytest tests/test_sample_workspace.py -q` and read that test file) and use `fnmatch`-style checks.

**Verify**: `python -m pytest tests/test_page_check.py -q` → tests 2, 3, 5 and 6 FAIL; 1 and 4 pass.

### Step 2: `letter_date` raises `BuildError` on a bad date

```python
def letter_date(meta):
    date = meta.get("date") or dt.date.today()
    if not isinstance(date, str):
        return date
    try:
        return dt.date.fromisoformat(date)
    except ValueError:
        raise BuildError(f"date: '{date}' must be YYYY-MM-DD (application.md)") from None
```

**Verify**: `python -m pytest tests/test_page_check.py -q -k wrong_date` → passes.

### Step 3: Reorder `main()`: export and page check on the temp files, then promote

Restructure the part of `main()` from the `try:` to the end. Target shape (keep every existing line inside the
`try` up to the `if problems: raise BuildError("checks failed...")` unchanged):

```python
    pdf_note = None
    try:
        ...                                   # unchanged: build temp files, checks, grounding
        if problems:
            raise BuildError("checks failed:\n  - " + "\n  - ".join(problems))
        pairs = [(tmp_cv, cv_out)] + [(tmp_letter[lg], letter_out[lg]) for lg in langs]
        engine = "skipped"
        if not a.no_pdf:
            try:
                engine = pdf_export.export([tmp for tmp, _ in pairs], CFG.get("pdf_engine"))
            except (pdf_export.PdfError, subprocess.CalledProcessError) as e:
                engine = "failed"
                pdf_note = f"WARNING {folder.name}: no PDFs ({e}); the .docx files are built, page limits unchecked"
        if engine in ("word", "libreoffice"):
            problems = check_pages(tmp_cv.with_suffix(".pdf"),
                                   [tmp_letter[lg].with_suffix(".pdf") for lg in langs])
            if problems:
                raise BuildError("page check:\n  - " + "\n  - ".join(problems))
        for tmp, out in pairs:                # every check passed: the final names appear only now
            tmp.replace(out)
            if tmp.with_suffix(".pdf").exists():
                tmp.with_suffix(".pdf").replace(out.with_suffix(".pdf"))
    except BuildError as e:
        print(f"FAILED {folder.name}: {e}", file=sys.stderr)
        return 1
    finally:
        for f in folder.glob("~build_*"):
            if f.suffix in (".docx", ".pdf"):
                f.unlink()
    print(f"OK {folder.name}: " + ...)       # unchanged
    for line in summary + warnings:
        print(f"  {line}")
    if pdf_note:
        print(pdf_note, file=sys.stderr)
    elif engine == "none":
        print("  no PDFs (pdf_engine: none); page limits unchecked")
    elif engine == "libreoffice":
        print("  PDFs from LibreOffice: its page count can differ from Word's, open the CV PDF once to check")
    return 0
```

Notes:
- `subprocess` must be imported at the top of the file if it is not already (`grep -n "^import subprocess" tools/build_application.py`).
- The `FAILED <folder>: page check:\n  - ...` text stays the same as before because `BuildError`'s message starts
  with `page check:`.
- The `finally` block replaces the cleanup that was inside `except BuildError`. It also runs on success (nothing
  left to remove then) and on unexpected exceptions.
- `folder.glob("~build_*")` must not match Word's own lock files (`~$...`); it does not, the prefix differs.
- The PDF of a temp file is named after the temp file (`~build_CV_<short>.pdf`); `check_pages` only reports "CV"
  or the letter file's stem in its messages. After this change a letter problem reads `letter ~build_Letter_<short>
  has 2 pages (max 1)`. Fix that: build the letter names for `check_pages` messages from the final names. The
  smallest change is to give `check_pages` an optional third argument `names=None` (list of display names for the
  letters, default: the PDF stems) and pass `[letter_out[lg].stem for lg in langs]`.

**Verify**: `python -m pytest tests/test_page_check.py -q` → 6 passed.

### Step 4: Docstring, changelog, full suite

- The module docstring line "It fails before writing anything if a check breaks." — extend to: "It fails before
  writing anything if a check breaks: the page limits are checked on temp files, and the final files appear only
  when everything passed."
- `CHANGELOG.md` → `## [Unreleased]` → `### Fixed` (create if missing):

```
- A CV over 2 pages or a letter over 1 page stayed in the folder under its final name although the build
  failed: the page check ran after the files were renamed. The builder now exports and checks the temp files
  and writes the final .docx and PDF only when every check passed.
- A date in application.md that isn't YYYY-MM-DD, or a crash of Word / LibreOffice during the PDF export, gave
  a traceback and left ~build_ files behind. Both are reported as normal build messages now, and temp files
  are always removed.
```

**Verify**: `python -m pytest tests -q` → 0 failed.

## Test plan

- 6 new tests in `tests/test_page_check.py` (step 1).
- All existing builder tests use `--no-pdf` and must pass unchanged.

## Done criteria

- [ ] `python -m pytest tests -q` exits 0
- [ ] `python -m pytest tests/test_page_check.py -q` → 6 passed
- [ ] In `tools/build_application.py`, the line `tmp.replace(out)` (or equivalent promotion) comes after the `check_pages(` call inside `main()` (`grep -n "check_pages(\|\.replace(" tools/build_application.py`)
- [ ] `grep -n "finally:" tools/build_application.py` → at least 1 match inside `main()`
- [ ] `git status --short` lists only `tools/build_application.py`, `tests/test_page_check.py`, `CHANGELOG.md`, `plans/README.md`

## STOP conditions

- `main()` does not match the excerpt (someone restructured it).
- An existing test asserts stdout/stderr ordering that the new print order breaks, and you cannot keep both.
- `tools/upgrade.py compare` (it builds documents; see `grep -n "build_application" tools/upgrade.py`) depends on
  temp or final file timing in a way this change breaks (`python -m pytest tests/test_upgrade.py -q` fails).
- The stub approach cannot replace `pdf_export.export` (the builder imports it differently than `b.pdf_export`).

## Maintenance notes

- Real Word / LibreOffice exports are still untested in CI (no engine on the runners). After merging, run one
  real build in a workspace with Word: the temp name `~build_CV_<short>.docx` is what Word now opens.
- Not done here: an older final PDF stays in the folder when a rebuild produces no PDF (engine missing).
- Plan 007 changes `check()` and `grounding()` in the same file; land this plan first to avoid conflicts.
