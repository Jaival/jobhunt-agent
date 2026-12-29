# Plan 020: Five small fixes: update check wording, university check, ticked-box spacing, backup of edited agent files, "cold" wording

> **Executor instructions**: Follow this plan step by step. Run every
> verification command and confirm the expected result before moving to the
> next step. If anything in the "STOP conditions" section occurs, stop and
> report — do not improvise. When done, update the status row for this plan
> in `plans/README.md` — unless a reviewer dispatched you and told you they
> maintain the index.
>
> **Drift check (run first)**:
> `git diff --stat c4b6e05..HEAD -- tools/setup_check.py tools/decisions.py tools/permissions.py tools/archive.py`
> Plan 002 changes `guard_starts` in `setup_check.py`; plans 010/011 change `merge` in `permissions.py`. Those
> are expected. For any other change, compare the excerpts below with the live code; on a mismatch, STOP.

## Status

- **Priority**: P3
- **Effort**: M
- **Risk**: LOW
- **Depends on**: none (apply after 010 if it is planned: same file `tools/permissions.py`)
- **Category**: bug / dx
- **Planned at**: commit `c4b6e05`, 2026-11-11

## Why this matters

Five independent small defects. Each step is its own commit.

1. `setup_check.py` prints `ok engine is up to date` when `git fetch` failed. The user thinks there is no
   update; the truth is "unknown".
2. `config.yaml` `university` is not checked. An empty value switches the enrolment check of student letters
   off without a word; the template value (`TU Berlin`) passes as if it were the candidate's.
3. `decisions.py` ignores a ticked line written as `- [x ]`, `- [ x]` or `-[x]` (editors and phones produce
   these). The candidate ticked "sent" and nothing happens, with no message.
4. `permissions.install` overwrites agent, skill and hook files under `.claude/` when they differ from the
   template. A user who edited `.claude/agents/tailor.md` loses the edit on the next `--init` or engine update,
   with no backup.
5. `archive.py` archives an application as "cold: 2 follow-ups ... no reply". It counts follow-up **drafts**;
   it cannot know whether the candidate sent them. Decision (maintainer, 2026-11-11): keep the rule (the
   application is 3 weeks without a reply either way, and a reply moves the folder back), fix the wording.

Rejected in review (do not implement): the "Thesis roles: email.md, no build" line in `tailor.md` is
consistent with the builder (Thesis is not a built role type).

## Current state

### 1. `tools/setup_check.py`

```python
def engine_update(chan):
    """The update on this channel that GitHub has and engine/ doesn't (version.update), or None when up to date
    or unknown (offline). Only fetches; never changes engine/."""
    if os.environ.get("JOBHUNT_OFFLINE") or git("fetch", "--quiet", "--tags", timeout=60) is None:
        return None
    return version.update(chan)
```

and in `checks()`:

```python
    found = engine_update(chan)
    add("engine", f"engine is up to date ({chan} channel)", not found,
        f"engine update available ({found and found[1]}): say 'update the engine'", warn=True)
```

`git` here is `version.git`: it returns `None` when git is missing, `engine/` is not a clone, or the command
fails.

### 2. `tools/setup_check.py`, `checks()`

`cfg = read_config()`; `prof = cfg.get("profile")`; the `add(area, item, ok, fix="", warn=False)` helper.
`tools/build_application.py` reads `university` as a name or a list of names (empty = no check). Student role
types: `Werkstudent`, `HiWi`, `Internship` (`profile.role_types` in `config.yaml`). The template
`templates/workspace/config.yaml` line 12: `university: TU Berlin   # student letters must mention it (leave
empty for none); a list ...`.

### 3. `tools/decisions.py`

```python
ITEM = re.compile(r"^\s*[-*] \[([ xX])\] .*`(\w+) ([^`\s]+)`.*$")
...
def items(day, lines):
    ...
        m = ITEM.match(line)
        if not m:
            continue
        ...
        out.append((m[1] != " ", m[2], m[3], dt.date.fromisoformat(since[1]) if since else day, line.strip()))
```

Run `grep -n "ITEM\|\[x\]\|\[ \]" tools/decisions.py` to find every other place that reads or writes the
checkbox (the `--no-tailor` path rewrites a line as a ticked KEEP line).

### 4. `tools/permissions.py`

```python
def install(root, cfg=None, dry_run=False):
    merged, added = merge(load(root), wanted(cfg))
    files = stale_files(root)
    if not dry_run:
        ...
        for src in files:  # the launcher first, so the hook entry never points at a missing file
            atomic.write_text(Path(root) / ".claude" / src.relative_to(TEMPLATE.parent),
                              src.read_text(encoding="utf-8"))
```

`stale_files(root)` returns template files that the workspace lacks **or has with other content**. It cannot
tell a user edit from an older engine version. The workspace has a `backups/` folder (git-ignored).

### 5. `tools/archive.py`

Docstring line 5: `to _archive/   tracker Status "Rejected"; cold (2 follow-ups, the last one 7+ days old, no response);`
and in `decide()`:

```python
                return "archive", f"cold: 2 follow-ups, last on {last:%d.%m.%Y}, no reply"
```

`ROUTINE.md` step 7 says: `cold ones (2 follow-ups, the last one 7+ days old, no reply)`.
`A.followups_for(folder)` returns the files in `follow-ups/` that belong to the folder (drafts the routine wrote).

## Commands you will need

| Purpose | Command | Expected on success |
|---|---|---|
| Narrow | `python -m pytest tests -q -k "setup or sample_workspace or decisions or permissions or tracker or archive"` | all pass |
| Full suite | `python -m pytest tests -q` | 0 failed |

Run from the repo root with env `JOBHUNT_OFFLINE=1` and `PYTHONIOENCODING=utf-8`.

## Scope

**In scope**: `tools/setup_check.py` (`engine_update`, two `add` calls in `checks()`), `tools/decisions.py`
(`ITEM`, `items`), `tools/permissions.py` (`install`), `tools/archive.py` (two strings), `ROUTINE.md` (one
phrase), the tests named per step, `CHANGELOG.md`.

**Out of scope**: `tailor.md`; a "sent" marker for follow-ups; telling user edits from old engine versions.

## Git workflow

- Branch `imp-020-small-fixes` from `next` (or stacked), PR into `next`. One commit per step.
- Commit message style: plain imperative sentence, e.g. `Say when the engine update check could not run`.
- Do NOT push or open a PR unless the operator instructed it.

## Steps

### Step 1: "could not check" instead of "up to date"

Change `engine_update` to return a pair `(found, checked)`:

```python
def engine_update(chan):
    """(update, checked): the update on this channel that GitHub has and engine/ doesn't (version.update) or
    None, and whether the check ran. JOBHUNT_OFFLINE=1 skips it; a failed fetch means not checked."""
    if os.environ.get("JOBHUNT_OFFLINE"):
        return None, None          # skipped on purpose
    if git("fetch", "--quiet", "--tags", timeout=60) is None:
        return None, False
    return version.update(chan), True
```

In `checks()`:

```python
    found, checked = engine_update(chan)
    if checked is False:
        add("engine", f"engine update check ({chan} channel)", False,
            "couldn't reach GitHub (offline, or engine/ isn't a git clone): engine updates unknown", warn=True)
    else:
        add("engine", f"engine is up to date ({chan} channel)", not found,
            f"engine update available ({found and found[1]}): say 'update the engine'", warn=True)
```

`grep -rn "engine_update" tools tests` and fix every other caller for the new return shape.

Test (in the file that tests `setup_check` checks; `grep -ln "setup_check" tests/`): monkeypatch
`setup_check.git` to return `None` and `os.environ` without `JOBHUNT_OFFLINE` (`monkeypatch.delenv(..., raising=False)`);
assert `setup_check.engine_update("stable") == (None, False)`; with `JOBHUNT_OFFLINE=1` assert `(None, None)`.
If `setup_check` is only tested through the subprocess `tool(...)`, import it in-process the way
`tests/test_channels.py` imports `upgrade`.

**Verify**: narrow command → all pass.

### Step 2: The `university` check

In `checks()`, after the `profile is valid` block (still inside `if cfg_path.exists():`), add:

```python
        student = isinstance(prof, dict) and {"Werkstudent", "HiWi", "Internship"} & set(prof.get("role_types") or [])
        uni = cfg.get("university")
        names = [uni] if isinstance(uni, str) else [u for u in uni or [] if isinstance(u, str)]
        if student:
            claude_text = (ROOT / "CLAUDE.md").read_text(encoding="utf-8") if (ROOT / "CLAUDE.md").exists() else ""
            add("config.yaml", "university (student letters name it)",
                bool(names) and any(n.lower() in claude_text.lower() for n in names),
                "university is empty, so student letters aren't checked for your enrolment: set it" if not names else
                f"university '{names[0]}' isn't named in CLAUDE.md: is it still the template value?", warn=True)
```

It is a warning, never a TODO: the workspace stays READY.

Test: in a copy of the sample workspace (`sample` fixture; its `config.yaml` has `university` and its
`CLAUDE.md` names it, check both first), run `tool("setup_check.py", "--json")` and assert the check is `ok`.
Then set `university:` to empty in `config.yaml` and assert the check's status is `warn` and `ready` is
unchanged.

**Verify**: narrow command → all pass. If the sample's `CLAUDE.md` does not name the university, STOP.

### Step 3: Ticked boxes with odd spacing

```python
ITEM = re.compile(r"^\s*[-*]\s*\[\s*([xX]?)\s*\]\s*.*`(\w+) ([^`\s]+)`.*$")
```

In `items()`, change `m[1] != " "` to `bool(m[1])`. Fix every other use of `m[1]` / the checkbox found by the
grep in "Current state" the same way. Lines the tool writes itself keep the normal form `- [x] ` / `- [ ] `.

Tests in `tests/test_decisions.py` (follow its existing pattern for a brief with a Decisions section):
parametrise over `"- [x ]"`, `"- [ x]"`, `"-[x]"`, `"- [X]"`, `"*  [x]"` → each gives a `DO sent <folder>` line;
and `"- []"`, `"- [  ]"` → a `KEEP` line.

**Verify**: `python -m pytest tests/test_decisions.py -q` → all pass.

### Step 4: Back up a `.claude/` file before it is overwritten

In `install()`, inside `for src in files:` and before the write:

```python
            dst = Path(root) / ".claude" / src.relative_to(TEMPLATE.parent)
            if dst.is_file():   # other content: an older engine's file, or the user's edit; keep a copy
                keep = Path(root) / "backups" / f"claude-files-{dt.date.today().isoformat()}" / src.relative_to(TEMPLATE.parent)
                if not keep.exists():
                    keep.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(dst, keep)
            atomic.write_text(dst, src.read_text(encoding="utf-8"))
```

Extend the returned list: for each backed-up file add
`f"saved the old .claude/{rel} to backups/claude-files-<date>/"`. Callers print the list
(`setup_check.init` prints only a count; `upgrade.cmd_migrate` prints each line): leave the callers as they are.

Update the module docstring: "The other template files ... are copied when missing or changed; a changed file
is first saved under backups/claude-files-<date>/."

Test in `tests/test_permissions.py`: install into `tmp_path`; edit `tmp_path/.claude/agents/tailor.md` (append a
line); install again; assert the file equals the template again and
`tmp_path/backups/claude-files-<today>/agents/tailor.md` ends with the appended line; a third install creates no
new backup and returns no "saved" line.

**Verify**: `python -m pytest tests/test_permissions.py -q` → all pass. If a test asserts the exact return list
of `install`, STOP only when more than 2 tests need changes.

### Step 5: "cold" wording

- `tools/archive.py` docstring: `cold (2 follow-up drafts, the last one 7+ days old, no response; whether you
  sent them isn't known)`.
- `decide()`: `f"cold: 2 follow-ups drafted, last on {last:%d.%m.%Y}, no reply"`.
- `ROUTINE.md`: replace `cold ones (2 follow-ups, the last one 7+ days old, no reply)` with
  `cold ones (2 follow-up drafts, the last one 7+ days old, no reply)`.

`grep -rn "cold: 2 follow-ups" tests tools` and update expectations (plan 004's `tests/test_tracker_tools.py`
may pin the old text).

**Verify**: `python -m pytest tests -q -k "archive or tracker"` → all pass.

### Step 6: Changelog

`CHANGELOG.md` under `## [Unreleased]` → `### Fixed`:

```
- `setup_check.py` said "engine is up to date" when it couldn't reach GitHub; it now says the check didn't run.
- `setup_check.py` warns when `university` in config.yaml is empty or isn't the one in your CLAUDE.md.
- A ticked decision written as `[x ]`, `[ x]` or `-[x]` is now read as ticked.
- `setup_check.py --init` and "update the engine" save a changed file under .claude/ (an agent or skill you
  edited) to backups/claude-files-<date>/ before they replace it.
- The archive reason for a cold application says "2 follow-ups drafted": the engine doesn't know if you sent them.
```

**Verify**: `python -m pytest tests -q` → 0 failed.

## Test plan

- Step 1: 2 assertions on `engine_update`. Step 2: 1 test, 2 states. Step 3: 7 parametrised cases.
  Step 4: 1 test. Step 5: updated expectations only.

## Done criteria

- [ ] `python -m pytest tests -q` exits 0
- [ ] `grep -n "engine update check" tools/setup_check.py` → 1 match
- [ ] `grep -n "claude-files-" tools/permissions.py` → at least 1 match
- [ ] `grep -rn "cold: 2 follow-ups," tools` → 0 matches
- [ ] `git status --short` lists only the in-scope files, test files and `plans/README.md`

## STOP conditions

- An excerpt in "Current state" does not match the live code (outside the expected plan 002/010/011 changes).
- The sample workspace fails READY after step 2 (the new check must be a warning only).
- Step 3's new `ITEM` matches a line of an existing brief fixture that was not a checklist item before.

## Maintenance notes

- Step 4 backs up on every engine update that changes a template file, also when the user never edited it.
  The copies are small and in `backups/`, which is git-ignored.
- The university check compares names as text. A candidate who writes the university differently in
  `CLAUDE.md` gets a warning that names the fix.
