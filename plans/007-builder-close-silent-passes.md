# Plan 007: The builder's checks read the whole document and catch more placeholders and numbers

> **Executor instructions**: Follow this plan step by step. Run every
> verification command and confirm the expected result before moving to the
> next step. If anything in the "STOP conditions" section occurs, stop and
> report — do not improvise. When done, update the status row for this plan
> in `plans/README.md` — unless a reviewer dispatched you and told you they
> maintain the index.
>
> **Drift check (run first)**: `git diff --stat c4b6e05..HEAD -- tools/build_application.py templates/workspace/config.yaml`
> Plan 006 changes `main()` and `letter_date()` in `tools/build_application.py`; that is expected. If `doc_text`,
> `check`, `NUMBER`, `numbers`, `grounding` or `build_letter` differ from the excerpts below, STOP.

## Status

- **Priority**: P2
- **Effort**: M
- **Risk**: MED (a stricter check can fail a build that passed before)
- **Depends on**: plans/006-builder-page-check-before-final-files.md (same file; land 006 first)
- **Category**: bug
- **Planned at**: commit `c4b6e05`, 2026-11-10

## Why this matters

`tools/build_application.py` builds a tailored CV and cover letter and is the last gate before the candidate
sends them. The project's rule (`RULES.md`): documents must be ready to send as written, with no placeholders
and no claim that is not in the candidate's own files. Five gaps let a wrong document pass with `OK`:

1. The text checks (placeholder, banned phrases, `never_write`) read only body paragraphs and top-level table
   cells. Text in headers, footers, text boxes and tables inside tables is never checked.
2. The placeholder check only looks for `[` or `]`. The project's own templates use angle-bracket placeholders
   such as `<role at company>`; those pass.
3. `application.md` must set `recipient` and `subject`, but when `cv/layout.yaml` does not map that letter part,
   the builder silently keeps the master letter's text (for example the master's example company as the
   recipient).
4. The number check skips numbers with a unit suffix: "over 10k users" or "€2.5M" are not seen at all, so an
   invented figure passes.
5. A number that appears only in the job ad counts as grounded with no notice, while a skill term that appears
   only in the ad gets a warning line.

Versioning rule of this repo (`docs/RELEASING.md`): "a check that fails builds that passed before" is a
behaviour change. Every new failure in this plan must be listed under `### Behaviour changes` in
`CHANGELOG.md`. Do not edit `VERSION`.

## Current state

File: `tools/build_application.py`.

`W` is the WordprocessingML namespace prefix: `W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"`.

Lines 497-504 (`documents`) and how `rename` walks every part (lines 507-521):

```python
def documents(d):
    """Every document part with paragraphs: the body and each section's headers and footers."""
    yield d
    for sec in d.sections:
        for hf in (sec.header, sec.footer, sec.first_page_header, sec.first_page_footer,
                   sec.even_page_header, sec.even_page_footer):
            if not hf.is_linked_to_previous:
                yield hf
...
    for part in documents(d):
        root = part.element if part is d else part._element
        for el in root.iter(f"{W}p"):
```

Lines 535-541:

```python
def doc_text(d):
    parts = [p.text for p in d.paragraphs]
    for t in d.tables:
        for r in t.rows:
            for c in r.cells:
                parts += [p.text for p in c.paragraphs]
    return "\n".join(parts)
```

`doc_text` has two callers: `check()` (below) and `own_sources()` (`parts = [doc_text(docx.Document(MASTER_CV)), ...]`,
the candidate's own files for the grounding check).

Lines 553-565 (start of `check`):

```python
def check(meta, bodies, cv_doc, letter_docs):
    problems = []
    tag = lambda lg: "letter" if len(bodies) == 1 else f"letter {lg.upper()}"
    for name, d in [("CV", cv_doc)] + [(tag(lg), d) for lg, d in letter_docs.items()]:
        txt = doc_text(d)
        if "[" in txt or "]" in txt:
            problems.append(f"{name}: contains '[' or ']' (placeholder?)")
        low = txt.lower()
        problems += [f"{name}: banned phrase '{b}'" for b in BANNED if b in low]
        for phrase, pattern in NEVER_WRITE:
            m = pattern.search(txt)
            if m:
                problems.append(f"{name}: never_write '{phrase}' matches '{m.group(0)}' (config.yaml)")
```

Lines 406-417 (inside `build_letter`; `parts` is the dict of mapped letter parts, `meta` the frontmatter):

```python
    for part, text in (("date", f"{CFG['letter_city']}, {letter_date(meta):%d.%m.%Y}"),
                       ("subject", pick_lang(meta["subject"], lang, "subject")),
                       ("greeting", pick_lang(meta["greeting"], lang, "greeting"))):
        if part in parts:
            set_text(parts[part], text)
    headline = letter_headline(meta, lang)
    if "headline" in parts and headline:
        set_text(parts["headline"], headline)
    elif meta.get("letter_headline"):
        raise BuildError("letter_headline is set but cv/layout.yaml maps no letter headline")
    if "recipient" in parts:
        fill_recipient(parts["recipient"], pick_lang(meta["recipient"], lang, "recipient"))
```

In `cv/layout.yaml` only the `greeting` letter part is required; `date`, `subject` and `recipient` are optional
(a candidate's own letter design may have no subject line). So an unmapped part must be a **warning**, not an
error.

Lines 587-600:

```python
NUMBER = re.compile(r"(?<![\w.,])(\d+(?:[.,]\d+)*)(?!\w)(\s*(?:%|prozent\b|percent\b|per cent\b))?", re.I)


def numbers(text):
    """The numbers in a text, normalised: "1,200" / "1.200" -> 1200, "2,5" -> 2.5, "18 Prozent" -> 18%; other
    forms (dates) as written."""
    found = set()
    for n, percent in NUMBER.findall(text):
        if re.fullmatch(r"\d{1,3}(?:[.,]\d{3})+", n):
            n = re.sub(r"[.,]", "", n)
        elif re.fullmatch(r"\d+[.,]\d+", n):
            n = n.replace(",", ".")
        found.add((str(int(n)) if n.isdigit() else n) + ("%" if percent else ""))
    return found
```

In `grounding()` (lines 663-708) the relevant lines are:

```python
    own_numbers, ad_numbers = numbers(own) | word_numbers(own), numbers(ad) | word_numbers(ad)
    ...
    problems, ad_only, word_warnings = [], set(), []
    grounded = lambda n: grounded_number(n, own_numbers | ad_numbers) or n in ok or n.rstrip("%") in ok
    for name, text in texts.items():
        missing = [n for n in sorted(numbers(text)) if not grounded(n)]
    ...
    warnings = [f"from the ad only, not in your files: {', '.join(sorted(ad_only))} "
                "(the letter may name them, never claim them)"] if ad_only else []
    return problems, warnings + word_warnings
```

`grounded_number(n, sources)` returns `n in sources or (not n.endswith("%") and f"{n}%" in sources)`.
`main()` prints each warning as an indented line under the `OK <folder>: ...` line.
`build_letter(meta, body, lang, langs, layout, out)` returns the letter document; `main()` collects a list
`summary` from `build_cv` and prints `summary + warnings`.

`tools/setup_check.py:49-53` already holds the template placeholders as a regex named `PLACEHOLDER`
(`<Your Name>`, `<role at company>`, `<...>` and so on).

`templates/workspace/config.yaml:17-18`:

```yaml
never_write: []                                 # phrases or regexes a CV or letter must never contain; a match fails
                                                # the build, e.g. ["3 products", 'stopped deploying\s+by hand']
```

Each `never_write` entry is compiled as a regular expression. So the entry `C++` is the regex "one or more C"
and matches any letter c; a phrase with `+ . ( ) ? *` must be escaped. The comment does not say so.

Tests: `tests/test_grounding.py` shows the pattern:

```python
from test_sample_workspace import APP

def edit(root, app, old, new):
    path = root / app / "application.md"
    text = path.read_text(encoding="utf-8")
    assert old in text
    path.write_text(text.replace(old, new, 1), encoding="utf-8")

def test_invented_metric_fails(tool, sample):
    edit(sample, APP, "the account gained 1,200 new followers", "website traffic increased by 40%")
    r = tool("build_application.py", APP, "--no-pdf")
    assert r.returncode == 1
    assert "letter: not in your CV, CLAUDE.md, projects.md or the ad: 40%" in r.stderr
```

The sample master documents are generated by `examples/sample-workspace/make_docs.py` (python-docx); a test can
open `sample / "cv" / <file>.docx` with `docx.Document`, change it and save it before building. The master file
paths are in `sample / "config.yaml"` (`master_cv`, `master_letter`).

## Commands you will need

| Purpose | Command | Expected on success |
|---|---|---|
| New tests | `python -m pytest tests/test_builder_checks.py -q` | all pass |
| Builder tests | `python -m pytest tests/test_sample_workspace.py tests/test_sample_de.py tests/test_grounding.py tests/test_letter_headline.py tests/test_project_pool.py tests/test_variants.py tests/test_fonts.py -q` | all pass |
| Upgrade compare | `python -m pytest tests/test_upgrade.py -q` | all pass |
| Full suite | `python -m pytest tests -q` | 0 failed |

Run from the repo root with `JOBHUNT_OFFLINE=1` and `PYTHONIOENCODING=utf-8` set.

## Scope

**In scope**:
- `tools/build_application.py`
- `tests/test_builder_checks.py` (create)
- `templates/workspace/config.yaml` (the `never_write` comment only)
- `CHANGELOG.md`

**Out of scope** (do NOT touch):
- `own_sources()`: keep it on `doc_text` (the candidate's files; widening it is a separate decision).
- How `never_write` entries are matched (regex stays; only the comment changes).
- Number *words* ("three hundred", German compounds): the word check is a warning by default; not in this plan.
- `examples/**` and `tools/setup_check.py`.
- Making an unmapped `recipient`/`subject`/`date` an error.

## Git workflow

- Branch `imp-007-builder-checks`, based on the plan-006 branch (this repo stacks PRs) or on `next` if 006 is merged.
- Commit per step. Message style: plain imperative sentence, e.g. `Builder: check header and footer text too`.
- Do NOT push or open a PR unless the operator instructed it.

## Steps

### Step 1: Failing tests

Create `tests/test_builder_checks.py` (docstring: "build_application.py checks: whole-document text,
placeholders, unmapped letter parts, numbers with a unit."). Use the `tool` and `sample` fixtures and the `edit`
helper pattern from `tests/test_grounding.py` (copy the 5-line helper; do not import across test files beyond `APP`).

Read `examples/sample-workspace/applications/2026-10-23_Example-Company_Working-Student-Marketing/application.md`
and `examples/sample-workspace/cv/layout.yaml` first so your edits target text that exists.

Tests:

1. `test_text_in_a_footer_is_checked`: open the master letter (`sample / <master_letter from config.yaml>`) with
   `docx.Document`, set `doc.sections[0].footer.paragraphs[0].text = "Synergy [DATE]"`, save; build with
   `--no-pdf`. Assert return code 1 and stderr contains `contains '[' or ']'`.
2. `test_an_angle_bracket_placeholder_fails`: `edit(...)` one sentence of the letter body so that it contains
   `<role at company>`; build; return code 1; stderr contains `placeholder`.
3. `test_a_plain_less_than_sign_is_not_a_placeholder`: put `under 5 % (< 10 posts)` style text is risky for the
   number check; instead add the text ` (a < b)` to a body sentence; build; assert `placeholder` is not in stderr.
4. `test_an_unmapped_recipient_is_reported`: remove the `recipient:` line from the `letter:` block of
   `sample / "cv" / "layout.yaml"`; build; return code 0; stdout contains
   `recipient is set in application.md but cv/layout.yaml maps no letter recipient`.
5. `test_a_number_with_a_unit_suffix_is_checked`: `edit(...)` the sentence with `1,200 new followers` to
   `10k new followers`; build; return code 1; stderr contains `10k`.
6. `test_a_number_from_the_ad_only_gets_a_warning`: find a number that is in the sample's `ad.json` and not in
   the candidate's files. If the sample ad has none, add one in the test: load `sample / APP / "ad.json"`, append
   the text `team of 37` to one of its string fields (for example the first item of `tasks`, or `company_about`
   — read the file to pick an existing string field), save. Then `edit(...)` a body sentence to mention
   `your team of 37`; build; return code 0; stdout contains `numbers from the ad only, not in your files: 37`.

**Verify**: `python -m pytest tests/test_builder_checks.py -q` → tests 1, 2, 4, 5, 6 FAIL; test 3 passes.

### Step 2: Whole-document text for `check()`

Add below `doc_text`:

```python
def all_text(d):
    """The text of every paragraph wherever it sits: body, tables in tables, text boxes, headers and footers."""
    parts = []
    for part in documents(d):
        root = part.element if part is d else part._element
        parts += ["".join(t.text or "" for t in p.iter(f"{W}t")) for p in root.iter(f"{W}p")]
    return "\n".join(parts)
```

In `check()`, change `txt = doc_text(d)` to `txt = all_text(d)`. Leave `own_sources()` on `doc_text`.

**Verify**: test 1 passes; `python -m pytest tests/test_sample_workspace.py tests/test_sample_de.py -q` → all pass
(the sample documents must still build; if a sample build now fails on header/footer text, STOP).

### Step 3: Placeholder patterns

Add near the other module constants:

```python
# Template-style placeholders: <role at company>, <...>; and the usual "fill me in" marks.
PLACEHOLDER = re.compile(r"<[^<>\n]{1,60}>|\b(?:TBD|TODO|XXX)\b|\blorem ipsum\b")
```

A real `<` needs a matching `>` within 60 characters on the same line to count, so "a < b" alone does not match;
"(a < b) and (c > d)" would. That is accepted: such text is not expected in a CV or letter.

In `check()`, after the `[`/`]` test, add:

```python
        m = PLACEHOLDER.search(txt)
        if m:
            problems.append(f"{name}: contains '{m.group(0)}' (placeholder?)")
```

**Verify**: tests 2 and 3 pass; the builder test files from the commands table all pass.

### Step 4: Warn about unmapped letter parts

`build_letter` returns only the document today. Do not change its return type. Instead add a small function next
to it and call it once from `main()`:

```python
def unmapped_letter_parts(meta, layout):
    """Warnings for letter parts application.md sets but cv/layout.yaml doesn't map: the master's text stays."""
    mapped = layout.get("letter") or {}
    return [f"{part} is set in application.md but cv/layout.yaml maps no letter {part}: the master letter's "
            f"own text stays there (say 'remap my CV' to map it)"
            for part in ("recipient", "subject", "date") if meta.get(part) and not mapped.get(part)]
```

`date` is only reported when `application.md` sets a `date:`; `recipient` and `subject` are required keys, so they
are always reported when unmapped. In `main()`, extend the printed lines: where it prints
`for line in summary + warnings:`, use `summary + warnings + unmapped_letter_parts(meta, layout)`.

Check that `layout` in `main()` is the loaded `cv/layout.yaml` dict with a `letter` key
(`grep -n "layout\[\"letter\"\]\|layout.get(\"letter\")" tools/build_application.py`).

**Verify**: test 4 passes. Both sample workspaces map `recipient`, `subject` and `date`, so their builds print no
new line: `python -m pytest tests/test_sample_workspace.py tests/test_sample_de.py -q` → all pass.

### Step 5: Numbers with a unit suffix

Change `NUMBER` so an optional unit directly after the digits is part of the number, and `numbers()` keeps it:

```python
NUMBER = re.compile(r"(?<![\w.,])(\d+(?:[.,]\d+)*)(k|m|mio|mrd|bn)?(?!\w)(\s*(?:%|prozent\b|percent\b|per cent\b))?",
                    re.I)
```

`NUMBER.findall` now yields 3-tuples `(n, unit, percent)`. Update the loop in `numbers()`:

```python
    for n, unit, percent in NUMBER.findall(text):
        ...                                   # the two normalisation branches stay as they are
        found.add((str(int(n)) if n.isdigit() else n) + unit.lower() + ("%" if percent else ""))
```

Result: "10k" → `10k`, "€2.5M" → `2.5m`, "10 k" (with a space) stays `10` as before. A letter that says "10k"
needs "10k" in the candidate's files or the ad (same spelling apart from case); `grounding_ok: ["10k"]` in
`application.md` still lets a reviewed value through — check that the `ok` handling in `grounding()` lowercases
both sides (`ok = {str(t).lower() ...}` does).

Search for other users of `NUMBER`: `grep -n "NUMBER\b" tools/*.py`. Update any other `findall` unpacking.

**Verify**: test 5 passes; `python -m pytest tests/test_grounding.py -q` → all pass.

### Step 6: Warning for numbers only the ad has

In `grounding()`:

- Add a set `ad_numbers_used = set()` next to `ad_only`.
- In the `for name, text in texts.items():` loop, after `missing` is computed:

```python
        ad_numbers_used |= {n for n in numbers(text)
                            if grounded_number(n, ad_numbers) and not grounded_number(n, own_numbers)
                            and n not in ok and n.rstrip("%") not in ok}
```

- Add to the returned warnings (after the ad-only terms warning):

```python
    if ad_numbers_used:
        warnings.append(f"numbers from the ad only, not in your files: {', '.join(sorted(ad_numbers_used))} "
                        "(fine for facts about the job, never for the candidate's own results)")
```

This adds a warning line only; it never fails a build.

**Verify**: test 6 passes. Run the builder test files from the commands table. If a test asserts the exact
stdout of a sample build and now sees the new line, the sample letter uses an ad-only number: update that
assert to include the new line and name the test in your report. If a sample build's **exit code** changes, STOP.

### Step 7: `never_write` comment, changelog

`templates/workspace/config.yaml:17-18` — replace the comment text (keep the key and alignment):

```yaml
never_write: []                                 # regexes a CV or letter must never contain; a match fails the build,
                                                # e.g. ["3 products", 'stopped deploying\s+by hand']. Escape special
                                                # characters in a plain phrase: 'C\+\+', 'Node\.js'
```

Check whether a test compares the template with another file (`grep -rn "never_write" tests/ tools/upgrade.py`);
if the migration or a test copies this comment text, update it the same way or STOP if unclear.

`CHANGELOG.md` → `## [Unreleased]` → `### Behaviour changes` (the heading exists), add:

```
- The builder's placeholder, banned-phrase and `never_write` checks now read the whole document, including
  headers, footers, text boxes and tables inside tables. A master CV or letter with `[`, `]` or a banned phrase
  in such a place now fails the build until it is fixed.
- Angle-bracket placeholders (`<role at company>`), TBD, TODO, XXX and "lorem ipsum" fail the build like
  square brackets do.
- Numbers with a unit ("10k", "2.5M", "3 Mio" written as "3mio") are checked against your files and the ad;
  before, they were skipped.
```

Under `### Changed` add:

```
- The builder warns when application.md sets a recipient, subject or date that cv/layout.yaml doesn't map
  (the master letter's own text would stay), and lists numbers that come from the ad only.
```

**Verify**: `python -m pytest tests -q` → 0 failed.

## Test plan

- 6 new tests in `tests/test_builder_checks.py` (step 1).
- Existing builder tests and `tests/test_upgrade.py` (it builds both sample workspaces and compares documents)
  must pass; only stdout asserts may gain the new warning line (step 6).

## Done criteria

- [ ] `python -m pytest tests -q` exits 0
- [ ] `python -m pytest tests/test_builder_checks.py -q` → 6 passed
- [ ] `grep -n "def all_text\|PLACEHOLDER = \|def unmapped_letter_parts" tools/build_application.py` → 3 matches
- [ ] `grep -n "txt = all_text(d)" tools/build_application.py` → 1 match
- [ ] `grep -n "Behaviour changes" -A 12 CHANGELOG.md | grep -c "whole document"` → 1
- [ ] `git status --short` lists only the in-scope files and `plans/README.md`

## STOP conditions

- A sample workspace build (`examples/sample-workspace`, `examples/sample-workspace-de`) changes its exit code
  after any step.
- `tests/test_upgrade.py` reports different documents ("SAME DOCUMENTS" no longer holds).
- `NUMBER` is used outside `numbers()` in a way the 3-group form breaks and the fix is not a one-line unpacking change.
- The new `PLACEHOLDER` regex matches text in either sample's built documents.
- More than 3 existing tests need their expected output changed.

## Maintenance notes

- New failures here are behaviour changes for existing workspaces; the release that ships them must say so
  (the CHANGELOG entries from step 7). Whether that makes the release MAJOR is the maintainer's call
  (`docs/RELEASING.md`, "What the numbers mean").
- `own_sources()` still reads the master CV through `doc_text` (body and top-level tables). A master CV that
  keeps skills in a text box will have those skills reported as "not in your CV". If that shows up, switch
  `own_sources()` to `all_text` in a follow-up.
- Deferred: number words above ninety-nine ("three hundred"), German compound number words, and a literal
  mode for `never_write` entries.
- Reviewer: check the `PLACEHOLDER` regex against real letters for false alarms (HTML-like text is the risk).
