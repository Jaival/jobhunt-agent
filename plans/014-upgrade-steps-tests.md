# Plan 014: Characterization tests for `upgrade.py` prepare, apply, rollback, finish and compare_files

> **Executor instructions**: Follow this plan step by step. Run every
> verification command and confirm the expected result before moving to the
> next step. If anything in the "STOP conditions" section occurs, stop and
> report — do not improvise. When done, update the status row for this plan
> in `plans/README.md` — unless a reviewer dispatched you and told you they
> maintain the index.
>
> **Drift check (run first)**: `git diff --stat c4b6e05..HEAD -- tools/upgrade.py tests/test_channels.py`
> If `tools/upgrade.py` changed, read the changed functions before writing tests; the tests must describe the
> live code.

## Status

- **Priority**: P2
- **Effort**: M
- **Risk**: LOW (tests only)
- **Depends on**: none
- **Category**: tests
- **Planned at**: commit `c4b6e05`, 2026-11-11

## Why this matters

`tools/upgrade.py` moves a user's `engine/` folder to a new version and can roll it back. It runs
`git stash`, `git checkout`, `git reset --hard` and copies `config.yaml` back. Only `migrate`, `status` and the
channel choice of `apply` have tests (`tests/test_upgrade.py`, `tests/test_channels.py`). Plan 015 changes
`apply`, `rollback`, `drop_key` and `load_state`. This plan pins today's behaviour first. **No tool code
changes in this plan.**

## Current state

`tools/upgrade.py` (760 lines). Functions under test:

- `cmd_prepare(a)` (line 265): creates `backups/pre-upgrade-<YYYY-MM-DD>/` (or `-2`, `-3` when it exists),
  copies `config.yaml`, `CLAUDE.md`, `custom.md`, `cv/` when present, copies `engine/` to `engine-old/` (without
  `.git`), writes `engine-local-changes.patch` (`git diff HEAD`) and `upgrade.json` with keys `date`, `backup`,
  `old_commit`, `old_branch`, `edits`, `stash` (None), `layout_existed`, `steps` (`["prepare"]`).
- `cmd_apply(a)` (line 310): raises `UpgradeError("already applied...")` when `"apply"` is in `steps`; stashes
  local edits (`git stash push --include-untracked`) and stores the stash commit in `state["stash"]`; fetches;
  stable channel: `git checkout --detach <newest tag>`; appends `"apply"` to `steps`, stores `new_commit`.
- `cmd_rollback(a)` (line 690): stashes edits made after the update; checks out `old_branch` and resets to
  `old_commit` (or checks out the commit when `old_branch == "HEAD"`); `git stash apply <stash>` when set;
  copies `config.yaml` and `custom.md` back from the backup; moves a `cv/layout.yaml` the upgrade created into
  the backup; appends `"rollback"`.
- `cmd_finish(a)` (line 717): removes `<backup>/test` and `<backup>/engine-old`, removes `engine-new/`, appends
  `"finish"`; keeps the rest of the backup.
- `state_path()` / `load_state()` (lines 161-170): newest `backups/pre-upgrade-*/upgrade.json`;
  `UpgradeError("no backups/pre-upgrade-*/upgrade.json: run 'upgrade.py prepare' first")` when none.
- `compare_files(old, new)` (line 571): compares two `.docx` files; returns `("identical", [])`,
  `("same text, formatting differs (...)", [])` or `("text differs", [diff lines])`.
- `main()` catches `UpgradeError`, prints `STOPPED: <message>` to stderr and returns 1.

Module globals `ROOT` and `ENGINE` are read at call time by `git()` and the commands.

`tests/test_channels.py` has what the new tests need:

- `run(cwd, *args)`: runs git, asserts success, returns stdout.
- `commit(repo, ver, msg)`: writes `VERSION`, commits, returns the sha.
- fixture `remote(tmp_path, monkeypatch)` → `(dev, ws, sha)`: a bare "origin", a dev clone, and a workspace `ws`
  whose `ws/engine` is a clone at tag `v0.5.0`; origin also has `v0.6.0` and a `next` branch. It writes
  `ws/config.yaml` (`applicant: Test`), sets git identity env vars and monkeypatches `upgrade.ROOT` and
  `upgrade.ENGINE`. `sha` has keys `"v0.5.0"`, `"v0.6.0"`, `"next"`.
- `head(ws)`: the engine's HEAD sha.

Its existing test `test_stable_status_and_apply_go_to_newest_tag` shows how commands are called
(`upgrade.cmd_prepare(None)` style) and how output is read with `capsys`. Read it before writing.

## Commands you will need

| Purpose | Command | Expected on success |
|---|---|---|
| Narrow | `python -m pytest tests/test_upgrade_steps.py -q` | all pass |
| Related | `python -m pytest tests/test_channels.py tests/test_upgrade.py -q` | all pass |
| Full suite | `python -m pytest tests -q` | 0 failed |

Run from the repo root with env `JOBHUNT_OFFLINE=1` and `PYTHONIOENCODING=utf-8`. `git` must be on PATH.

## Scope

**In scope**: new `tests/test_upgrade_steps.py`. Nothing else (no changelog line: tests only).

**Out of scope**: any change to `tools/upgrade.py`; tests for `cmd_compare` as a whole (it builds documents with
two engines; too heavy here) and for `migrate` (covered in `tests/test_upgrade.py`).

## Git workflow

- Branch `imp-014-upgrade-tests` from `next`, PR into `next`.
- Commit message: `Test the upgrade steps prepare, apply, rollback and finish`.
- Do NOT push or open a PR unless the operator instructed it.

## Steps

### Step 1: The test file

Create `tests/test_upgrade_steps.py`. Start with:

```python
"""upgrade.py prepare / apply / rollback / finish against a local git remote (the fixture of test_channels.py)."""
import datetime as dt
import json

import pytest

import upgrade
from test_channels import head, remote, run  # noqa: F401  (remote is a fixture)


def state_of(ws):
    return json.loads(upgrade.state_path().read_text(encoding="utf-8"))
```

Write these tests. Each takes `remote` (and `capsys` where output is checked). Use `upgrade.cmd_<name>(None)`;
`cmd_apply` and the others ignore their argument.

1. `test_prepare_backs_up_the_workspace_and_the_engine`: add `ws/CLAUDE.md` and `ws/cv/a.txt`; run
   `cmd_prepare`. Assert the folder `ws/backups/pre-upgrade-<today>/` holds `config.yaml`, `CLAUDE.md`,
   `cv/a.txt`, `engine-old/VERSION` (text `0.5.0`), no `engine-old/.git`, and `upgrade.json` with
   `steps == ["prepare"]`, `stash is None`, `old_commit == sha["v0.5.0"]`, `edits == []`,
   `layout_existed is False`.
2. `test_a_second_prepare_on_the_same_day_gets_its_own_folder`: run `cmd_prepare` twice; assert
   `pre-upgrade-<today>-2` exists and `state_of(ws)["backup"]` ends with `-2`.
3. `test_prepare_saves_local_edits_as_a_patch`: change the tracked file (`(ws/"engine"/"VERSION")` → text
   `0.5.0\nlocal\n`) and add an untracked `ws/engine/local.txt`; run `cmd_prepare`. Assert `edits` holds both
   names and `engine-local-changes.patch` contains `+local`.
4. `test_apply_stashes_local_edits_and_moves_to_the_release`: add untracked `ws/engine/local.txt`;
   `cmd_prepare`, `cmd_apply`. Assert `head(ws) == sha["v0.6.0"]`, `local.txt` is gone, and the state has a
   non-empty `stash`, `new_commit == sha["v0.6.0"]` and `steps == ["prepare", "apply"]`.
5. `test_apply_twice_stops`: after prepare + apply, `pytest.raises(upgrade.UpgradeError, match="already applied")`.
6. `test_rollback_restores_the_engine_the_edits_and_the_config`: untracked `local.txt` with text `mine`;
   prepare; apply; then overwrite `ws/config.yaml` with `applicant: Changed\n`; `cmd_rollback`. Assert
   `head(ws) == sha["v0.5.0"]`, `local.txt` is back with `mine`, `config.yaml` is `applicant: Test\n`, and
   `steps[-1] == "rollback"`.
7. `test_rollback_moves_a_layout_the_upgrade_created`: prepare (no `cv/layout.yaml`); apply; create
   `ws/cv/layout.yaml`; rollback. Assert `ws/cv/layout.yaml` is gone and
   `<backup>/layout.yaml.from-upgrade` exists.
8. `test_finish_removes_the_engine_copy_and_keeps_the_backup`: prepare; apply; create `<backup>/test/x.txt`;
   `cmd_finish`. Assert `<backup>/engine-old` and `<backup>/test` are gone, `<backup>/config.yaml` exists,
   `steps[-1] == "finish"`.
9. `test_a_step_without_prepare_stops_with_a_message`: `pytest.raises(upgrade.UpgradeError, match="prepare")`
   for `cmd_apply(None)`, then for `cmd_rollback(None)`.
10. `test_compare_files`: with `python-docx` (`import docx`), write three small files into `tmp_path`: `a.docx`
    and `b.docx` with the same paragraph text, `c.docx` with another text. Assert
    `upgrade.compare_files(a, a)[0] == "identical"`, and `upgrade.compare_files(a, c)` returns
    `"text differs"` with a diff list that contains a `-` line and a `+` line. For `a` vs `b`, assert the verdict
    is `"identical"` or starts with `"same text"` (two saves can differ in zip metadata).

Notes:

- The `remote` fixture's `ws` has no `backups/` folder; `cmd_prepare` creates it (`dest.mkdir(parents=True)`).
- "today" = `f"{dt.date.today():%Y-%m-%d}"`.
- When a test describes behaviour that looks wrong, keep the test true to the live code and add a comment
  `# plan 015 changes this`. Do not fix the tool.

**Verify**: `python -m pytest tests/test_upgrade_steps.py -q` → 10 passed (more if you parametrised).

### Step 2: Full suite

**Verify**: `python -m pytest tests -q` → 0 failed; the count rose by the number of new tests.

## Test plan

- New `tests/test_upgrade_steps.py`, 10 tests, pattern: `tests/test_channels.py`.

## Done criteria

- [ ] `python -m pytest tests/test_upgrade_steps.py -q` → at least 10 passed
- [ ] `git status --short` lists only `tests/test_upgrade_steps.py` and `plans/README.md`
- [ ] `git diff --stat -- tools/` is empty

## STOP conditions

- A test cannot pass without a change to `tools/upgrade.py`. Report the test and what the tool does.
- The `remote` fixture cannot be imported from `tests/test_channels.py` (pytest reports a fixture error). Then
  move `run`, `commit`, `remote` and `head` into `tests/conftest.py`, import them back in `test_channels.py`,
  and say so in your report.
- Tests pass alone but fail in the full suite (shared module state): report it.

## Maintenance notes

- Plan 015 changes four behaviours and edits these tests where it says so.
- `cmd_compare` has no end-to-end test. It needs a workspace with a master CV and two engine copies; the
  sample workspace fixture (`tests/conftest.py`, `sample`) is the place to start.
