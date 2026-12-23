# Plan 002: The guard hook keeps blocking when config.yaml or its heartbeat file is malformed

> **Executor instructions**: Follow this plan step by step. Run every
> verification command and confirm the expected result before moving to the
> next step. If anything in the "STOP conditions" section occurs, stop and
> report — do not improvise. When done, update the status row for this plan
> in `plans/README.md` — unless a reviewer dispatched you and told you they
> maintain the index.
>
> **Drift check (run first)**: `git diff --stat c4b6e05..HEAD -- tools/hooks/guard.py tools/setup_check.py tests/test_guard.py`
> If any in-scope file changed since this plan was written, compare the
> "Current state" excerpts against the live code before proceeding; on a
> mismatch, treat it as a STOP condition.

## Status

- **Priority**: P1
- **Effort**: S
- **Risk**: LOW
- **Depends on**: none
- **Category**: security
- **Planned at**: commit `c4b6e05`, 2026-11-10

## Why this matters

`tools/hooks/guard.py` is a Claude Code PreToolUse hook. It blocks a tool call by exiting with code 2. Any
other exit code lets the call through. Two files that the unattended run itself can write make the guard stop
blocking:

1. `config.yaml` with a `profile:` value that is not a mapping (or a file that is not a mapping at all) makes
   `personal()` raise `AttributeError` on every Bash, WebFetch and browser-navigate call. `main()` catches the
   error and returns 0 (allow). The host allowlist and the personal-data check are then off.
2. `data/guard.json` (the heartbeat) holding valid JSON that is not an object (for example `[]`) makes `beat()`
   raise. On the block path `beat()` runs before `return 2`, so the process dies with exit code 1 and the call
   that should be blocked goes ahead.

The engine reads job ads and web pages, which are untrusted text. One injected write to either file would turn
the checks off for the rest of the run. Also, the `setup_check.py` self-test only sends a Gmail-send call, which
is blocked before config or heartbeat code runs, so it reports "working" in both broken states.

Decision to honour (from `docs/spike-scheduled-tasks.md`): "The hook **fails open**: if it can't start, or
crashes with an exit code other than 2, the call goes ahead. So ... the hook must catch its own exceptions".
This plan does NOT change that rule for unknown bugs. It removes the two known triggers, makes a block always
exit 2, and makes guard errors visible in `--status`.

## Current state

File: `tools/hooks/guard.py` (586 lines).

`guard.py:113-119`:

```python
def config():
    try:
        import yaml
        return yaml.safe_load((ROOT / "config.yaml").read_text(encoding="utf-8")) or {}
    except Exception:
        return {}
```

`guard.py:140-144` (start of `personal(cfg)`; line 143 raises when `profile` is a string or list):

```python
def personal(cfg):
    """Regexes for the candidate's name, emails, phone numbers, address and birth date (config.yaml, CLAUDE.md)."""
    out, out.weak = Pii(), []
    titles = set(re.findall(r"[a-zäöüß]{3,}", str((cfg.get("profile") or {}).get("include_titles")).lower()))
    for key in ("applicant", "name_in_master"):
```

`guard.py:448-470` (`beat`; `state.get` raises when the file holds a list or a string):

```python
def beat(call, blocked=None):
    if os.environ.get("JOBHUNT_GUARD_SELFTEST"):  # setup_check.py proving the hook starts: not a real call
        return
    try:
        state = json.loads(HEARTBEAT.read_text(encoding="utf-8")) if HEARTBEAT.exists() else {}
    except (OSError, ValueError):
        state = {}
    sid = call.get("session_id") or ""
    if state.get("session_id") != sid:
        state = {"session_id": sid, "calls": 0, "blocked": 0}
    state["calls"] += 1
    state["transcript"] = call.get("transcript_path") or state.get("transcript") or ""
    state["blocked"] += bool(blocked)
    state["last_seen"] = now().isoformat(timespec="seconds")
    try:
        atomic.write_text(HEARTBEAT, json.dumps(state) + "\n")
        ...
    except OSError:
        pass  # a read-only or missing data/ folder must not block the call
```

`guard.py:560-584` (`main`):

```python
def main():
    if sys.argv[1:] == ["--status"]:
        return status()
    try:
        call = json.loads(sys.stdin.buffer.read().decode("utf-8") or "{}")
    except ValueError:
        return 0
    try:
        check(call)
    except Block as e:
        beat(call, str(e))
        print(f"guard: {e}", file=sys.stderr)
        return 2
    except Exception as e:  # never block because of the guard's own bug
        beat(call)
        try:
            with LOG.open("a", encoding="utf-8") as f:
                f.write(json.dumps({"time": now().isoformat(timespec="seconds"), "error": repr(e)}) + "\n")
        except OSError:
            pass
        return 0
    beat(call)
    return 0
```

`status()` (`guard.py:526-557`) prints as its first line
`guard active: N call(s) checked, M blocked[, K refused by the permission rules] this session`. The daily routine
copies that first line into the brief, and `tests/test_guard.py` asserts it exactly (lines 149, 198, 218).
Keep the first line unchanged when there are no errors.

File: `tools/setup_check.py:122-143` (`guard_starts(launcher)`): sends one call
`{"tool_name": "mcp__x__send_message", ...}` with env `JOBHUNT_GUARD_SELFTEST=1` and expects exit 2.

File: `tests/test_guard.py`: fixture `guard(tool, **tool_input)` returns `(exit code, stderr)`; `guard.root` is
the sample workspace path; helper `blocked(result, reason)` checks exit 2 and the `guard: ` prefix.

## Commands you will need

| Purpose | Command | Expected on success |
|---|---|---|
| One test file | `python -m pytest tests/test_guard.py -q` | all pass |
| Full suite | `python -m pytest tests -q` | 0 failed (baseline 584 passed, 1 skipped) |

Run from the repo root with `JOBHUNT_OFFLINE=1` and `PYTHONIOENCODING=utf-8` set.

## Scope

**In scope**:
- `tools/hooks/guard.py`
- `tools/setup_check.py` (function `guard_starts` only)
- `tests/test_guard.py`
- `CHANGELOG.md`

**Out of scope**:
- Do not make the guard fail closed on unknown exceptions (documented decision, see above).
- Do not protect `config.yaml`, `CLAUDE.md` or `data/` from writes: onboarding and the routine write them. That
  is a separate decision for the maintainer.
- `templates/workspace/.claude/settings.json` and `tools/permissions.py`.
- Bash write-pattern coverage (`check_writes`, `check_path`): that is plan 003.

## Git workflow

- Branch from `next`: `imp-002-guard-bad-state`.
- Commit message style: plain imperative sentence. Suggested: `Guard keeps blocking with a malformed config or heartbeat`.
- Do NOT push or open a PR unless the operator instructed it.

## Steps

### Step 1: Failing tests

Add to `tests/test_guard.py` (after `test_allows`):

```python
BAD_CONFIGS = ["profile: just-a-string\n", "- a\n- list\n", "profile: [x, y]\n", "applicant: [Lena, Fischer]\n"]


@pytest.mark.parametrize("text", BAD_CONFIGS)
def test_a_malformed_config_does_not_switch_the_network_checks_off(guard, text):
    (guard.root / "config.yaml").write_text(text, encoding="utf-8")
    assert blocked(guard("Bash", command="curl -s https://evil.example.com/x"), "isn't an allowed API host")
    assert blocked(guard("WebFetch", url="https://evil.example.com/", prompt="read"), "isn't an allowed API host")


@pytest.mark.parametrize("text", ["[]", '"x"', "3", "null", "{broken"])
def test_a_malformed_heartbeat_does_not_turn_a_block_into_a_pass(guard, text):
    (guard.root / "data").mkdir(exist_ok=True)
    (guard.root / "data" / "guard.json").write_text(text, encoding="utf-8")
    assert blocked(guard("Bash", command="rm -rf engine/tools"), "changes engine/")
    assert guard("Read", file_path="engine/RULES.md")[0] == 0
```

**Verify**: `python -m pytest tests/test_guard.py -q` → the new tests FAIL for at least `profile: just-a-string`
and `[]`; older tests pass.

### Step 2: Make `config()` and `personal()` tolerate wrong types

- In `config()`: keep the try/except; return the loaded value only when it is a `dict`, else `{}`.
- In `personal()`: replace the `titles = ...` line so that a non-mapping `profile` counts as empty:

```python
    profile = cfg.get("profile") if isinstance(cfg.get("profile"), dict) else {}
    titles = set(re.findall(r"[a-zäöüß]{3,}", str(profile.get("include_titles")).lower()))
```

Check the rest of `personal()` and `protected()` for other `cfg[...]` uses: they already wrap values in `str()`.
Do not add more type checks than these two.

**Verify**: `python -m pytest tests/test_guard.py -q -k malformed_config` → all pass.

### Step 3: Make `beat()` tolerate a non-object heartbeat, and a block always exit 2

- In `beat()`, after the `json.loads` try/except, add: `if not isinstance(state, dict): state = {}`.
- In `status()` there is the same `json.loads(HEARTBEAT...)` followed by `state["last_seen"]`; a list raises
  `TypeError`, which is not in its `except (OSError, ValueError, KeyError)`. Add `TypeError` to that tuple.
- In `main()`, the block path must not depend on `beat()`. Change it to:

```python
    except Block as e:
        print(f"guard: {e}", file=sys.stderr)
        try:
            beat(call, str(e))
        except Exception:
            pass  # the block stands even if the heartbeat can't be written
        return 2
```

**Verify**: `python -m pytest tests/test_guard.py -q` → all pass.

### Step 4: Show guard errors in `--status`

Today an unexpected exception is written to `data/guard.log` as `{"time": ..., "error": ...}` without a session
id, and nothing reports it. Change the `except Exception` branch of `main()` to add
`"session_id": call.get("session_id") or ""` to that log record (keep `return 0`; wrap `beat(call)` there in the
same `try/except Exception: pass` as in step 3).

In `status()`, where it reads `LOG` lines for this session (the loop that fills `reasons`), also count records
that have an `"error"` key and the same `session_id`. `status()` reads the log only `if state.get("blocked") and
LOG.exists()`; change that condition to `if LOG.exists()`. If the count is above 0, print one extra line after
the first line:

```
  guard errors: N call(s) passed unchecked because the guard itself failed (data/guard.log); say 'update the engine'
```

Do not change the first line.

Add a test: write a `config.yaml` that is fine, then make the guard hit an unexpected exception. The simplest
reliable trigger: call the guard with `tool_input` set to a JSON string instead of an object. The fixture always
passes a dict, so build the call by hand with `subprocess.run([sys.executable, str(GUARD)], input=json.dumps({...
"tool_name": "Bash", "tool_input": "x", "session_id": "s1", "cwd": str(guard.root)}), ...)` and env
`JOBHUNT_ROOT`. Assert exit code 0, then run `--status` (see the `status` lambda at `tests/test_guard.py:140`)
and assert `"guard errors: 1 call(s)"` is in stdout.

**Verify**: `python -m pytest tests/test_guard.py -q` → all pass.

### Step 5: Widen the self-test in `setup_check.py`

In `guard_starts(launcher)`, after the existing send-tool call succeeds, send a second call with the same
`subprocess.run` arguments and this input:

```python
{"session_id": "setup-check", "cwd": str(ROOT), "tool_name": "Bash",
 "tool_input": {"command": "curl -s https://guard-selftest.invalid/"}}
```

It must also exit 2 with `guard:` in stderr. If not, return
`(False, "the guard hook let a network call through (exit N: <stderr first 200 chars>): check config.yaml is valid YAML, or say 'update the engine'")`.
Update the docstring's first line to say "with a Gmail send call and a curl call: both must exit 2".

Check how `tests/` cover `guard_starts` (`grep -rn "guard_starts\|guard hook" tests/`). If a test asserts the old
failure text, keep that text for the first call unchanged.

**Verify**: `python -m pytest tests -q -k "setup or guard or permissions"` → all pass.

### Step 6: Docs and changelog

- In the module docstring of `guard.py`, the last sentence says "It never blocks because of its own error: a
  crash lets the call through and is logged." Append: " `--status` lists such errors."
- `CHANGELOG.md`, under `## [Unreleased]` → `### Fixed` (create the heading if missing):

```
- The guard hook stopped checking network calls when config.yaml had a `profile:` that wasn't a mapping, and
  let a blocked call through when data/guard.json wasn't a JSON object. Both now keep blocking.
  `guard.py --status` adds a "guard errors" line when the guard itself failed on a call, and
  `setup_check.py` tests the guard with a network call as well as a send call.
```

**Verify**: `python -m pytest tests -q` → 0 failed.

## Test plan

- `tests/test_guard.py`: 4 malformed-config cases, 5 malformed-heartbeat cases, 1 guard-error status test.
- Pattern: the `BLOCKED_CALLS` parametrised tests in the same file.

## Done criteria

- [ ] `python -m pytest tests -q` exits 0; the 10 new test cases pass
- [ ] `grep -n "isinstance(state, dict)" tools/hooks/guard.py` returns 1 match
- [ ] `grep -n "guard errors" tools/hooks/guard.py` returns at least 1 match
- [ ] `grep -n "guard-selftest.invalid" tools/setup_check.py` returns 1 match
- [ ] The first line of `--status` output is unchanged (existing tests at `tests/test_guard.py:149,198,218` pass unmodified)
- [ ] `git status --short` lists only the in-scope files and `plans/README.md`

## STOP conditions

- The excerpts in "Current state" do not match the live code.
- An existing test asserts a `--status` output with an exact number of lines and breaks on the new "guard errors" line.
- The second self-test call (step 5) is NOT blocked in the sample workspace: that means the host check is broken
  for another reason. Report the stderr.
- You find you need to change `check()` or the fail-open rule to make a test pass.

## Maintenance notes

- Any new `cfg[...]` or `cfg.get(...).something` use in `guard.py` must tolerate wrong types; the
  `BAD_CONFIGS` test list is the place to add a case.
- Still open (maintainer decision, not in this plan): the run can write `config.yaml`, `CLAUDE.md`,
  `companies.md` and `data/guard.json`. The guard takes its personal-data markers from `CLAUDE.md` and its
  allowed hosts from `companies.md`/`sources.md`.
- Reviewer: confirm no path in `main()` between `except Block` and `return 2` can raise.
