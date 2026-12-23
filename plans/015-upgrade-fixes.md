# Plan 015: Four upgrade defects: stash before the update check, rollback stops half way, lost comments, bad state file

> **Executor instructions**: Follow this plan step by step. Run every
> verification command and confirm the expected result before moving to the
> next step. If anything in the "STOP conditions" section occurs, stop and
> report — do not improvise. When done, update the status row for this plan
> in `plans/README.md` — unless a reviewer dispatched you and told you they
> maintain the index.
>
> **Drift check (run first)**: `tests/test_upgrade_steps.py` must exist (plan 014). If not, STOP.
> Then `git diff --stat c4b6e05..HEAD -- tools/upgrade.py`: if it changed, compare the "Current state" excerpts
> against the live code; on a mismatch, STOP.

## Status

- **Priority**: P2
- **Effort**: S
- **Risk**: MEDIUM (touches the update path of user installations)
- **Depends on**: 014
- **Category**: bug
- **Planned at**: commit `c4b6e05`, 2026-11-11

## Why this matters

`tools/upgrade.py` updates a user's `engine/` folder. Four defects, all on error paths:

1. **`apply` stashes local edits before it knows there is an update.** When there is none (or the fetch fails),
   it raises, and the state file was never saved: the edits sit in a git stash that `rollback` does not know.
2. **`rollback` stops when `git stash apply` conflicts.** It raises before `config.yaml` is copied back. The
   user is left with the old engine and the migrated config, which the old engine cannot read.
3. **`drop_key` deletes the comments that follow the dropped key.** Those comment lines describe the next key.
   `migrate` uses `drop_key` on the user's `config.yaml`.
4. **A damaged `upgrade.json` gives a Python traceback** instead of a `STOPPED:` message.

## Current state

`tools/upgrade.py`.

`load_state` (line 168):

```python
def load_state():
    p = state_path()
    return p, json.loads(p.read_text(encoding="utf-8"))
```

`blocks`, `drop_key` (lines 190-229):

```python
def blocks(text):
    """[(key or None, lines)] for the top-level blocks of a YAML text; comments stay with the block above them."""
    ...

def drop_key(text, key):
    return "".join("".join(lines) for k, lines in blocks(text) if k != key)
```

`set_key` already keeps the trailing comment lines of a block it replaces:
`trailing = [ln for ln in lines[1:] if ln.strip().startswith("#") or not ln.strip()]`.

`cmd_apply` (line 310):

```python
def cmd_apply(a):
    p, state = load_state()
    if "apply" in state["steps"]:
        raise UpgradeError("already applied; use 'migrate' next, or 'rollback'")
    if edits():
        git("stash", "push", "--include-untracked", "-m", f"jobhunt upgrade {state['date']}")
        state["stash"] = git("rev-parse", "stash@{0}")
        print("local edits put aside (git stash; 'rollback' brings them back)")
    chan = channel()
    if not fetch():
        raise UpgradeError("git fetch failed: check the internet connection and try again")
    found = version.update(chan, ENGINE)
    if not found:
        raise UpgradeError(f"no update on the {chan} channel (newest release {version.newest_tag(ENGINE)}); "
                           "nothing changed, run 'upgrade.py finish'")
    if chan == "stable":
        git("checkout", "--detach", found[0])             # main only moves at releases; the tag is the release
    else:
        git("checkout", "next")                           # creates the local branch from origin/next if needed
        git("pull", "--ff-only", "origin", "next", timeout=300)
    state["new_commit"] = git("rev-parse", "HEAD")
    state["steps"].append("apply")
    save_state(p, state)
```

`cmd_rollback` (line 690), the middle part:

```python
    if state.get("stash"):
        git("stash", "apply", state["stash"])
        print("local edits back in engine/")
    for name in ("config.yaml", "custom.md"):
        if (backup / name).exists():
            shutil.copy2(backup / name, ROOT / name)
```

`git(*args, check=True)` raises `UpgradeError` when a git command fails.

Existing test `tests/test_upgrade.py::test_set_and_drop_key`:

```python
    text = "# head\na: 1  # keep\nb:\n  x: 1\n# about c\nc: 3\n"
    t = upgrade.set_key(text, "b", {"y": 2})
    assert t == "# head\na: 1  # keep\nb: {y: 2}\n# about c\nc: 3\n"
    assert upgrade.drop_key(t, "b") == "# head\na: 1  # keep\nc: 3\n"
```

The third assertion pins the defect: the line `# about c` is lost.

`tests/test_upgrade_steps.py` (plan 014) has tests for prepare, apply, rollback, finish with the `remote` fixture
(`ws/engine` at tag `v0.5.0`, origin has `v0.6.0`).

## Commands you will need

| Purpose | Command | Expected on success |
|---|---|---|
| Narrow | `python -m pytest tests/test_upgrade_steps.py tests/test_upgrade.py tests/test_channels.py -q` | all pass |
| Full suite | `python -m pytest tests -q` | 0 failed |

Run from the repo root with env `JOBHUNT_OFFLINE=1` and `PYTHONIOENCODING=utf-8`.

## Scope

**In scope**: `tools/upgrade.py` (`load_state`, `drop_key`, `cmd_apply`, `cmd_rollback`),
`tests/test_upgrade_steps.py`, `tests/test_upgrade.py` (one assertion), `CHANGELOG.md`.

**Out of scope**: `migrate`, `compare`, `prepare`, `finish`; tag signature checks; `UPGRADING.md`.

## Git workflow

- Branch `imp-015-upgrade-fixes`, stacked on plan 014's branch, PR into `next`.
- Commit message: `Upgrade: check for an update before the stash, finish a rollback after a stash conflict`.
- Do NOT push or open a PR unless the operator instructed it.

## Steps

### Step 1: Failing tests

Add to `tests/test_upgrade_steps.py`:

```python
def test_apply_without_an_update_leaves_local_edits_in_place(remote):
    _, ws, sha = remote
    upgrade.cmd_prepare(None)
    upgrade.cmd_apply(None)                                   # now at v0.6.0, the newest release
    upgrade.cmd_prepare(None)                                 # a second run: nothing newer
    (ws / "engine" / "local.txt").write_text("mine", encoding="utf-8")
    with pytest.raises(upgrade.UpgradeError, match="no update"):
        upgrade.cmd_apply(None)
    assert (ws / "engine" / "local.txt").read_text(encoding="utf-8") == "mine"
    assert state_of(ws)["stash"] is None


def test_apply_saves_the_stash_before_it_moves_the_engine(remote, monkeypatch):
    _, ws, sha = remote
    (ws / "engine" / "local.txt").write_text("mine", encoding="utf-8")
    upgrade.cmd_prepare(None)
    real = upgrade.git

    def failing(*args, **kw):
        if args[:1] == ("checkout",):
            raise upgrade.UpgradeError("checkout failed")
        return real(*args, **kw)
    monkeypatch.setattr(upgrade, "git", failing)
    with pytest.raises(upgrade.UpgradeError, match="checkout failed"):
        upgrade.cmd_apply(None)
    assert state_of(ws)["stash"]                               # rollback can bring the edits back


def test_rollback_restores_the_config_when_the_stash_does_not_apply(remote, monkeypatch, capsys):
    _, ws, sha = remote
    (ws / "engine" / "local.txt").write_text("mine", encoding="utf-8")
    upgrade.cmd_prepare(None)
    upgrade.cmd_apply(None)
    (ws / "config.yaml").write_text("applicant: Changed\n", encoding="utf-8")
    real = upgrade.git

    def failing(*args, **kw):
        if args[:2] == ("stash", "apply"):
            raise upgrade.UpgradeError("git stash apply failed: conflict")
        return real(*args, **kw)
    monkeypatch.setattr(upgrade, "git", failing)
    assert upgrade.cmd_rollback(None) == 0
    assert (ws / "config.yaml").read_text(encoding="utf-8") == "applicant: Test\n"
    assert head(ws) == sha["v0.5.0"]
    out = capsys.readouterr().out
    assert "NOT restored" in out and "engine-local-changes.patch" in out


@pytest.mark.parametrize("text", ["{broken", "[]", '{"backup": "x"}'])
def test_a_damaged_state_file_stops_with_a_message(remote, text):
    _, ws, sha = remote
    upgrade.cmd_prepare(None)
    upgrade.state_path().write_text(text, encoding="utf-8")
    with pytest.raises(upgrade.UpgradeError, match="upgrade.json"):
        upgrade.cmd_apply(None)
```

In `tests/test_upgrade.py::test_set_and_drop_key`, change the third assertion to the correct behaviour and add
one more:

```python
    assert upgrade.drop_key(t, "b") == "# head\na: 1  # keep\n# about c\nc: 3\n"
    assert upgrade.drop_key("a: 1\nb:\n  x: 1\n  # inside b\n\n# about c\nc: 3\n", "b") == "a: 1\n\n# about c\nc: 3\n"
```

**Verify**: the narrow command → the new and changed tests FAIL; the plan-014 tests pass. If a plan-014 test
has a `# plan 015 changes this` comment, expect it to change in the steps below.

### Step 2: `load_state` reports a damaged file

```python
def load_state():
    p = state_path()
    try:
        state = json.loads(p.read_text(encoding="utf-8"))
    except ValueError:
        state = None
    need = {"date", "backup", "old_commit", "old_branch", "steps"}
    if not isinstance(state, dict) or not need <= set(state):
        raise UpgradeError(f"{p.relative_to(ROOT).as_posix()} is damaged (not the upgrade.json that 'prepare' "
                           "wrote); run 'upgrade.py prepare' again")
    return p, state
```

`cmd_migrate` calls `load_state()` inside `try/except UpgradeError: pass`; that still works.

**Verify**: `-k damaged_state` → 3 passed.

### Step 3: `drop_key` keeps the comments that follow the block

```python
def drop_key(text, key):
    """text without the top-level block `key`. Comment and blank lines at the end of the block start at column 0
    and describe the next key, so they stay."""
    out = []
    for k, lines in blocks(text):
        if k != key:
            out += lines
            continue
        keep = []
        for ln in reversed(lines[1:]):
            if ln.strip() and not ln.startswith("#"):
                break
            keep.insert(0, ln)
        out += keep
    return "".join(out)
```

An indented comment (`  # inside b`) is part of the block and is dropped with it. The loop stops at the first
line (from the end) that is neither blank nor a column-0 comment.

Check the second new assertion by hand: block `b` = `b:\n`, `  x: 1\n`, `  # inside b\n`, `\n`, `# about c\n`.
From the end: `# about c` kept, blank kept, `  # inside b` is not blank and does not start with `#` at column
0 → stop. Result `a: 1\n\n# about c\nc: 3\n`.

**Verify**: `python -m pytest tests/test_upgrade.py -q` → all pass (`test_migrate_edited_engine_config` too: it
compares a migrated config; if its expected text now has extra comment lines that are correct, update the
expectation; if lines look wrong, STOP).

### Step 4: `apply` checks for the update first and saves the stash at once

Reorder `cmd_apply`: move the `chan = channel()`, `fetch()` and `version.update` checks above the stash, and
save the state right after the stash:

```python
def cmd_apply(a):
    p, state = load_state()
    if "apply" in state["steps"]:
        raise UpgradeError("already applied; use 'migrate' next, or 'rollback'")
    chan = channel()
    if not fetch():
        raise UpgradeError("git fetch failed: check the internet connection and try again")
    found = version.update(chan, ENGINE)
    if not found:
        raise UpgradeError(f"no update on the {chan} channel (newest release {version.newest_tag(ENGINE)}); "
                           "nothing changed, run 'upgrade.py finish'")
    if edits():
        git("stash", "push", "--include-untracked", "-m", f"jobhunt upgrade {state['date']}")
        state["stash"] = git("rev-parse", "stash@{0}")
        save_state(p, state)                              # before the engine moves: rollback must know the stash
        print("local edits put aside (git stash; 'rollback' brings them back)")
    ...rest unchanged...
```

Note: `version.update` on the stable channel reads `engine/VERSION`. A local edit of `VERSION` is now read
before the stash. That is accepted: `prepare` already listed the edit.

**Verify**: `-k "apply"` in `tests/test_upgrade_steps.py` and `tests/test_channels.py` → all pass.

### Step 5: `rollback` finishes when the stash does not apply

Replace the `if state.get("stash"):` block with:

```python
    if state.get("stash"):
        try:
            git("stash", "apply", state["stash"])
            print("local edits back in engine/")
        except UpgradeError as e:
            print(f"local edits NOT restored ({e}). They are in git stash {state['stash'][:7]} and in "
                  f"backups/{state['backup']}/engine-local-changes.patch; apply them by hand")
```

The rest of the function (config restore, layout move, state save) then always runs.

**Verify**: narrow command → all pass.

### Step 6: Changelog

`CHANGELOG.md` under `## [Unreleased]` → `### Fixed`:

```
- "update the engine": `upgrade.py apply` put local engine edits aside before it knew there was an update, and
  lost track of them when there was none. `upgrade.py rollback` stopped before it restored config.yaml when the
  local edits didn't apply cleanly. `migrate` deleted the comment lines after a config key it removed. A damaged
  upgrade.json now gives a message instead of a traceback.
```

**Verify**: `python -m pytest tests -q` → 0 failed.

## Test plan

- `tests/test_upgrade_steps.py`: 3 new tests + 3 parametrised cases.
- `tests/test_upgrade.py`: 1 changed and 1 new assertion.

## Done criteria

- [ ] `python -m pytest tests -q` exits 0
- [ ] `grep -n "NOT restored" tools/upgrade.py` → 1 match
- [ ] In `cmd_apply`, the line `found = version.update(chan, ENGINE)` comes before `git("stash", "push"`
- [ ] `git status --short` lists only the in-scope files and `plans/README.md`

## STOP conditions

- The "Current state" excerpts do not match the live code.
- `test_migrate_edited_engine_config` fails in a way that is not "extra, correct comment lines kept".
- A test in `tests/test_channels.py` fails after step 4.

## Maintenance notes

- `drop_key` and `set_key` share one rule now: column-0 comments after a block belong to the next key.
- A stash conflict in `rollback` leaves conflict markers in `engine/` files. The message names the stash and
  the patch; a later improvement could run `git checkout -- .` first.
- Reviewer: read `cmd_apply` once more for any path that stashes and then raises before `save_state`.
