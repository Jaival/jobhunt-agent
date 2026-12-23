# Plan 018: The workspace history keeps `engine/` and `backups/` out of a repo the user already had

> **Executor instructions**: Follow this plan step by step. Run every
> verification command and confirm the expected result before moving to the
> next step. If anything in the "STOP conditions" section occurs, stop and
> report — do not improvise. When done, update the status row for this plan
> in `plans/README.md` — unless a reviewer dispatched you and told you they
> maintain the index.
>
> **Drift check (run first)**: `git diff --stat c4b6e05..HEAD -- tools/history.py tests/test_history.py`
> If `tools/history.py` changed, compare the "Current state" excerpt against the live code; on a mismatch, STOP.

## Status

- **Priority**: P2
- **Effort**: S
- **Risk**: LOW
- **Depends on**: none
- **Category**: bug
- **Planned at**: commit `c4b6e05`, 2026-11-11

## Why this matters

`tools/history.py commit` runs at the end of every daily run: `git add -A` and one commit in the workspace
folder. When the engine creates the repo (`init()`), it writes ignore lines to `.gitignore` so that `engine/`
(a separate git clone), `backups/`, Office lock files and `data/candidates.json` stay out.

When the workspace **already was a git repo**, `init()` returns early and writes nothing. `commit()` then runs
`git add -A` without those ignore lines: it adds `engine/` as an embedded repository (git prints a warning and
records a broken gitlink), every backup copy of the CV, and lock files.

Decision (maintainer, 2026-11-11): write the missing lines to `.git/info/exclude`, the repo-local ignore file.
The user's own `.gitignore` is not touched.

## Current state

`tools/history.py` (87 lines):

```python
IGNORE = ["engine/", "engine-new/", "backups/", "~$*", "~build_*", "data/candidates.json"]

def git(root, *args, check=False): ...          # runs git -C root, returns CompletedProcess

def toplevel(root):
    """The repo folder that contains root, or None when root isn't in a git repo (or git is missing)."""

def init(root=ROOT):
    """git init the workspace when it isn't in a repo yet. Returns what it did (a list of lines for setup_check)."""
    if not shutil.which("git"):
        return ["no workspace history: git isn't installed"]
    if toplevel(root):
        return []
    git(root, "init", "-q", check=True)
    path = root / ".gitignore"
    ...writes the missing IGNORE lines to .gitignore...

def commit(root=ROOT, today=None):
    """Commit every change in the workspace. Returns the line to print."""
    top = toplevel(root)
    if top is None:
        return "no history: the workspace isn't a git repo (python engine/tools/setup_check.py --init starts one)"
    if top != root.resolve():
        return f"no history: the workspace is inside another repo ({top}); not committed"
    git(root, "add", "-A", check=True)
    if git(root, "diff", "--cached", "--quiet").returncode == 0:
        return "nothing to commit"
    ...
```

`tests/test_history.py` holds the existing tests; read it for how it builds a temp workspace and sets the git
identity (env vars or `IDENTITY`).

## Commands you will need

| Purpose | Command | Expected on success |
|---|---|---|
| Narrow | `python -m pytest tests/test_history.py -q` | all pass |
| Full suite | `python -m pytest tests -q` | 0 failed |

Run from the repo root with env `JOBHUNT_OFFLINE=1` and `PYTHONIOENCODING=utf-8`.

## Scope

**In scope**: `tools/history.py`, `tests/test_history.py`, `CHANGELOG.md`.

**Out of scope**: removing files a user's repo already tracks (`git rm --cached`); workspaces inside a parent
repo (still "not committed"); `setup_check.py`.

## Git workflow

- Branch `imp-018-history-exclude` from `next`, PR into `next`.
- Commit message: `Keep engine/ and backups/ out of a workspace repo the user already had`.
- Do NOT push or open a PR unless the operator instructed it.

## Steps

### Step 1: Failing test

Add to `tests/test_history.py`, following the file's existing setup helpers:

```python
def test_a_repo_the_user_already_had_gets_the_ignore_lines_in_info_exclude(tmp_path, monkeypatch):
    ws = tmp_path / "ws"
    (ws / "engine").mkdir(parents=True)
    (ws / "backups" / "2026-01-01").mkdir(parents=True)
    (ws / "data").mkdir()
    history.git(ws, "init", "-q")                      # the user's own repo, with their own .gitignore
    (ws / ".gitignore").write_text("*.tmp\n", encoding="utf-8")
    (ws / "engine" / "x.py").write_text("x", encoding="utf-8")
    (ws / "backups" / "2026-01-01" / "cv.docx").write_text("x", encoding="utf-8")
    (ws / "data" / "candidates.json").write_text("{}", encoding="utf-8")
    (ws / "~$letter.docx").write_text("x", encoding="utf-8")
    (ws / "daily.md").write_text("brief", encoding="utf-8")
    assert history.commit(ws).startswith("committed")
    tracked = history.git(ws, "ls-files").stdout.split()
    assert sorted(tracked) == [".gitignore", "daily.md"]
    assert (ws / ".gitignore").read_text(encoding="utf-8") == "*.tmp\n"          # untouched
    exclude = (ws / ".git" / "info" / "exclude").read_text(encoding="utf-8")
    assert all(line in exclude.splitlines() for line in history.IGNORE)
    (ws / "daily.md").write_text("brief 2", encoding="utf-8")
    history.commit(ws)
    assert (ws / ".git" / "info" / "exclude").read_text(encoding="utf-8") == exclude   # written once
```

The existing tests run the tool in a subprocess (`tool("history.py", "commit")`). This test calls the module
in-process: add `import history` at the top of the file (`tests/conftest.py` puts `tools/` on `sys.path`;
`history.commit(root)` and `history.git(root, ...)` take the folder as an argument, so no env var is needed).
`commit` supplies a git identity itself when none is configured.

The existing `test_an_existing_repo_is_left_as_it_is` (line 40) pins today's behaviour for `init`. Read it: if
it asserts that nothing at all is written into the repo after a `commit`, change that assertion to "the user's
`.gitignore` is unchanged".

**Verify**: `python -m pytest tests/test_history.py -q` → the new test FAILS (engine/, backups/ are tracked).

### Step 2: Write the missing lines to `.git/info/exclude`

Add to `tools/history.py`:

```python
def exclude(root):
    """Make sure the IGNORE lines apply: add the ones .gitignore lacks to .git/info/exclude (the repo's own
    ignore file), so a repo the user already had keeps its .gitignore as it is."""
    path = root / ".gitignore"
    have = path.read_text(encoding="utf-8").splitlines() if path.exists() else []
    info = Path(git(root, "rev-parse", "--git-path", "info/exclude").stdout.strip())
    info = info if info.is_absolute() else root / info
    have += info.read_text(encoding="utf-8").splitlines() if info.exists() else []
    missing = [line for line in IGNORE if line not in have]
    if missing:
        info.parent.mkdir(parents=True, exist_ok=True)
        with info.open("a", encoding="utf-8") as f:
            f.write("\n".join(["# Kept out of the workspace history (engine/tools/history.py)", *missing]) + "\n")
```

In `commit()`, call `exclude(root)` on the line before `git(root, "add", "-A", check=True)`.

Update the module docstring: replace "A workspace that already is a repo (or sits inside one) is left as it
is." with "A workspace that already is a repo keeps its .gitignore; `commit` adds the missing ignore lines to
.git/info/exclude. A workspace inside another repo is not committed."

**Verify**: `python -m pytest tests/test_history.py -q` → all pass.

### Step 3: Changelog

`CHANGELOG.md` under `## [Unreleased]` → `### Fixed`:

```
- In a workspace that already was a git repo before setup, the daily commit added engine/, backups/ and Office
  lock files. The ignore lines now go to .git/info/exclude; your .gitignore is not changed. Files such a repo
  already tracks stay tracked: `git rm -r --cached engine backups` removes them from the history going forward.
```

**Verify**: `python -m pytest tests -q` → 0 failed.

## Test plan

- `tests/test_history.py`: 1 new test.

## Done criteria

- [ ] `python -m pytest tests -q` exits 0
- [ ] `grep -n "info/exclude" tools/history.py` → at least 2 matches
- [ ] `git status --short` lists only the in-scope files and `plans/README.md`

## STOP conditions

- `tools/history.py` differs from the excerpt.
- `git rev-parse --git-path info/exclude` fails on the CI's git (check locally; the option exists since git 2.5).
- An existing test in `tests/test_history.py` fails after step 2.

## Maintenance notes

- A new entry in `IGNORE` reaches old workspaces automatically: `exclude()` runs on every commit.
- Engine-created repos have the lines in `.gitignore`; `exclude()` then writes nothing.
