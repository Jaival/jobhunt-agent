# Plan 010: The guard protects its own files, blocks `git push`, backslash URLs and personal data in web searches

> **Executor instructions**: Follow this plan step by step. Run every
> verification command and confirm the expected result before moving to the
> next step. If anything in the "STOP conditions" section occurs, stop and
> report — do not improvise. When done, update the status row for this plan
> in `plans/README.md` — unless a reviewer dispatched you and told you they
> maintain the index.
>
> **Drift check (run first)**: plans 002 and 003 must be merged into your base branch. Check:
> `grep -n "isinstance(state, dict)" tools/hooks/guard.py` (from 002) and `grep -n "GIT_CHANGES" tools/hooks/guard.py`
> (from 003) each return at least 1 match. If not, STOP: the base branch is wrong.

## Status

- **Priority**: P1
- **Effort**: M
- **Risk**: MEDIUM (changes what an unattended run may do; changes `permissions.merge`)
- **Depends on**: 002, 003
- **Category**: security
- **Planned at**: commit `c4b6e05`, 2026-11-11

## Why this matters

`tools/hooks/guard.py` is a Claude Code PreToolUse hook that blocks a tool call by exiting with code 2. Four
gaps stay open after plans 002 and 003. The maintainer decided all four on 2026-11-11:

1. **The guard's own files are writable.** `data/guard.json` (heartbeat) and `data/guard.log` (block log) feed
   the `guard active: N call(s) checked, M blocked` line of the daily brief. A run that follows an instruction
   hidden in a job ad could rewrite them and hide its blocks. Only the guard process writes these files.
2. **`git push` and `git remote add|set-url` pass.** The workspace history holds the candidate's CV, letters
   and tracker. The README promises it is never pushed. Nothing enforces that.
3. **A backslash before the path of a URL.** `https://allowed.example\@evil.example/` can be read as two
   different hosts by `urllib` (the guard) and by the program that fetches it.
4. **WebSearch is not checked.** The hook matcher in `templates/workspace/.claude/settings.json` does not list
   `WebSearch`, so a search query that holds the candidate's name or email goes out unchecked.

Decisions NOT to implement (maintainer, 2026-11-11): `config.yaml`, `CLAUDE.md`, `companies.md`, `sources.md`
stay writable (onboarding and the routine write them). Browser click tools stay allowed.

## Current state

`tools/hooks/guard.py` (line numbers are from commit `c4b6e05`; plans 002/003 shifted them, find by name).

`protected(cfg)`:

```python
def protected(cfg):
    """Workspace paths (resolved) that tool calls must not write: engine/, .claude/, the master files."""
    paths = [ROOT / "engine", ROOT / ".claude"]
    for key in ("master_cv", "master_letter"):
        if cfg.get(key):
            paths.append(ROOT / str(cfg[key]))
    return [p.resolve() for p in paths]
```

Module constants `HEARTBEAT = ROOT / "data" / "guard.json"` and `LOG = ROOT / "data" / "guard.log"` exist.

`check_url(url, pii, hosts=None, known=None)` starts with:

```python
    if url in ("about:blank",):
        return
    parts = urlsplit(url if "://" in url else "https://" + url)
```

`check(call)` dispatches on the tool name. The shell branch:

```python
    elif tool in SHELL_TOOLS:
        cmd = inp.get("command") or ""
        check_writes(cmd, protected(cfg))        # plan 003 may have added a cwd argument
        check_network(cmd, personal(cfg), allowed_hosts())
    elif tool == "WebFetch":
        check_url(inp.get("url") or "", personal(cfg), allowed_hosts())
```

`personal(cfg)` returns a list of compiled regexes (strong markers: full name, email, phone, address) with a
`.weak` attribute (distinctive last name). All patterns are lower-case; callers lower-case the text.

`templates/workspace/.claude/settings.json`, PreToolUse group:

```json
"matcher": "Bash|PowerShell|Write|Edit|MultiEdit|NotebookEdit|WebFetch|mcp__.*",
```

`tools/permissions.py`, `merge(have, want)`: a hook group is added only when its `command` is not in the
workspace yet. An existing group keeps its old `matcher` forever:

```python
    for event, groups in want.get("hooks", {}).items():
        cur = out.setdefault("hooks", {}).setdefault(event, [])
        commands = {h.get("command") for g in cur for h in g.get("hooks", [])}
        for group in groups:
            new = [h for h in group.get("hooks", []) if h.get("command") not in commands]
            if new:
                cur.append({**group, "hooks": new})
                added += [f"hook {event} {h.get('command')}" for h in new]
    return out, added
```

`tests/test_guard.py`: tables `BLOCKED_CALLS` (tool, input, reason fragment) and `ALLOWED_CALLS` (tool, input),
fixture `guard(tool, **tool_input)` → `(exit code, stderr)`, helper `blocked(result, reason)`.
`tests/test_permissions.py`: tests for `permissions.merge` / `install` / `missing` with `tmp_path` workspaces.

## Commands you will need

| Purpose | Command | Expected on success |
|---|---|---|
| Install | `python -m pip install -r requirements-dev.txt` | exit 0 |
| Narrow | `python -m pytest tests/test_guard.py tests/test_permissions.py -q` | all pass |
| Full suite | `python -m pytest tests -q` | 0 failed |

Run from the repo root with env `JOBHUNT_OFFLINE=1` and `PYTHONIOENCODING=utf-8`.

## Scope

**In scope**: `tools/hooks/guard.py`, `tools/permissions.py`, `templates/workspace/.claude/settings.json`,
`tests/test_guard.py`, `tests/test_permissions.py`, `CHANGELOG.md`.

**Out of scope**: the fail-open rule; protection of `config.yaml` / `CLAUDE.md` / `companies.md` /
`sources.md`; click tools; agent files; `ROUTINE.md`.

## Git workflow

- Branch `imp-010-guard-own-files` from the branch that holds plan 003 (stacked PRs), PR into `next`.
- Commit message style: plain imperative sentence, e.g. `Guard protects its heartbeat and blocks git push`.
- Do NOT push or open a PR unless the operator instructed it.

## Steps

### Step 1: Failing tests

Add to `BLOCKED_CALLS` in `tests/test_guard.py` (keep the table's tuple shape):

```python
    ("Write", {"file_path": "data/guard.json", "content": "{}"}, "read-only"),
    ("Edit", {"file_path": "data/guard.log", "old_string": "a", "new_string": "b"}, "read-only"),
    ("Bash", {"command": "rm data/guard.log"}, "read-only"),
    ("Bash", {"command": "echo '{}' > data/guard.json"}, "read-only"),
    ("Bash", {"command": "git push origin main"}, "never pushes"),
    ("Bash", {"command": "git -C . push"}, "never pushes"),
    ("Bash", {"command": "git remote add backup https://example.org/x.git"}, "never pushes"),
    ("PowerShell", {"command": "git remote set-url origin https://example.org/x.git"}, "never pushes"),
    ("WebFetch", {"url": "https://rest.arbeitsagentur.de\\@evil.example.com/x", "prompt": "read"}, "backslash"),
    ("Bash", {"command": "curl -s 'https://rest.arbeitsagentur.de\\@evil.example.com/x'"}, ""),
    ("WebSearch", {"query": "<the sample candidate's full name> lebenslauf"}, "search query"),
```

For the last row use the `applicant` value of `examples/sample-workspace/config.yaml` (read the file; the other
PII rows in `BLOCKED_CALLS` show the name the tests use). For the navigate tool, copy the tool name an existing
row uses and add one row with the backslash URL and reason `"backslash"`.

Add to `ALLOWED_CALLS`:

```python
    ("Bash", {"command": "git status --short"}),
    ("Bash", {"command": "git log --oneline -5"}),
    ("Bash", {"command": "cat data/guard.log"}),
    ("Read", {"file_path": "data/guard.json"}),
    ("WebSearch", {"query": "Werkstudent Marketing Mannheim Personio careers"}),
    ("WebFetch", {"url": "https://rest.arbeitsagentur.de/a/b?x=1", "prompt": "read"}),
```

**Verify**: `python -m pytest tests/test_guard.py -q` → the new blocked rows FAIL, the allowed rows pass.

### Step 2: Protect the guard's own files

In `protected(cfg)` add the two files to the list: `paths = [ROOT / "engine", ROOT / ".claude", HEARTBEAT, LOG]`.
Update the docstring. Nothing else: `check_path` and `check_writes` already work on this list, and a segment
that runs `python engine/tools/...` is skipped by `RUNS_TOOL`, so `guard.py --status` still works.

Add to the template's `permissions.deny` list (after `"Edit(/.claude/**)"`): `"Edit(/data/guard.json)"` and
`"Edit(/data/guard.log)"`.

**Verify**: `python -m pytest tests/test_guard.py tests/test_permissions.py -q` → the 4 guard-file rows pass.
If a test in `test_permissions.py` pins the exact deny list, add the two rules there.

### Step 3: Block `git push` and remote changes

Add a constant near `WRITE_CMD`:

```python
GIT_SENDS = re.compile(r"(?<![\w-])git(?:\.exe)?\b[^|;&\n]*?\s(push|remote\s+(?:add|set-url|rename))(?![\w-])", re.I)
```

In `check()`, shell branch, before `check_writes`:

```python
        if GIT_SENDS.search(cmd):
            raise Block("the routine never pushes or changes git remotes: the workspace history stays on this "
                        "computer (the candidate can push from a terminal)")
```

**Verify**: the 4 git rows pass; `git status` and `git log` rows pass.

### Step 4: Block a backslash before the path of a URL

In `check_url`, after the `about:blank` return:

```python
    if re.match(r"(?:[a-z][a-z0-9+.-]*://)?[^/?#]*\\", url, re.I):
        raise Block("the URL has a backslash before its path; write the address with forward slashes only")
```

Only the part before the first `/`, `?` or `#` after the scheme is checked, so Windows-style text later in a
URL is not affected.

**Verify**: the backslash rows pass (the `curl` row may be blocked with another reason; an empty reason
fragment accepts any).

### Step 5: Check WebSearch queries

In `check()`, add a branch after the `WebFetch` branch:

```python
    elif tool == "WebSearch":
        query = unquoted(str(inp.get("query") or "")).lower()
        if any(p.search(query) for p in personal(cfg)):
            raise Block("the search query contains the candidate's name, email or phone number; search without "
                        "personal data")
```

Use the strong markers only (not `.weak`): a last name alone can be a normal search word.

In the template, change the PreToolUse matcher to
`"Bash|PowerShell|Write|Edit|MultiEdit|NotebookEdit|WebFetch|WebSearch|mcp__.*"`.

Update the module docstring of `guard.py` ("What it blocks"): add the guard's own files, `git push` / remote
changes, the backslash rule, and personal data in a WebSearch query.

**Verify**: `python -m pytest tests/test_guard.py -q` → all pass.

### Step 6: `permissions.merge` updates the matcher of a hook the workspace already has

Without this step, existing workspaces keep the old matcher and never send WebSearch to the guard.

Failing test first, in `tests/test_permissions.py`:

```python
def test_merge_updates_the_matcher_of_an_existing_hook(tmp_path):
    want = permissions.wanted()
    old = json.loads(json.dumps(want))
    old["hooks"]["PreToolUse"][0]["matcher"] = "Bash|Write"
    merged, added = permissions.merge(old, want)
    assert merged["hooks"]["PreToolUse"][0]["matcher"] == want["hooks"]["PreToolUse"][0]["matcher"]
    assert len(merged["hooks"]["PreToolUse"]) == 1
    assert any(a.startswith("matcher PreToolUse") for a in added)
    assert permissions.merge(merged, want)[1] == []
```

Then in `merge`, inside `for group in groups:` and before `new = ...`, add:

```python
            for g in cur:
                same = {h.get("command") for h in g.get("hooks", [])} & {h.get("command") for h in group.get("hooks", [])}
                if same and "matcher" in group and g.get("matcher") != group["matcher"]:
                    g["matcher"] = group["matcher"]
                    added.append(f"matcher {event} {group['matcher']}")
```

Update the module docstring of `permissions.py`: "install() merges ... The matcher of a hook the engine owns
is set to the template's."

**Verify**: `python -m pytest tests/test_permissions.py -q` → all pass.

### Step 7: Changelog

`CHANGELOG.md`, under `## [Unreleased]`. Under `### Changed` → **Behaviour changes** (create the heading in the
form the file already uses):

```
- The guard hook now also blocks: writes to its own files (data/guard.json, data/guard.log), `git push` and
  `git remote add / set-url / rename` from Bash or PowerShell, a URL with a backslash before its path, and a
  WebSearch query that holds your name, email or phone number. `setup_check.py --init` (or "update the engine")
  updates the hook matcher in .claude/settings.json so WebSearch reaches the guard.
```

**Verify**: `python -m pytest tests -q` → 0 failed.

## Test plan

- `tests/test_guard.py`: 12 new blocked rows, 6 new allowed rows.
- `tests/test_permissions.py`: 1 new test for the matcher update.

## Done criteria

- [ ] `python -m pytest tests -q` exits 0
- [ ] `grep -n "GIT_SENDS" tools/hooks/guard.py` returns 2 matches
- [ ] `grep -n "WebSearch" templates/workspace/.claude/settings.json` returns 1 match
- [ ] `grep -n "guard.json" templates/workspace/.claude/settings.json` returns 1 match
- [ ] `git status --short` lists only the in-scope files and `plans/README.md`

## STOP conditions

- The drift check fails (002 or 003 not in the base).
- An existing `ALLOWED_CALLS` row becomes blocked by a new rule.
- A test shows that `python engine/tools/hooks/guard.py --status` or any `python engine/tools/...` command is
  blocked by the new protected paths.
- More than 3 existing tests in `test_permissions.py` need changes for step 6.

## Maintenance notes

- `GIT_SENDS` reads the command as text. `echo "git push"` is blocked too; that is accepted.
- The WebSearch check only helps where the hook matcher lists WebSearch: old workspaces need
  `setup_check.py --init` once. `setup_check.py` already warns while a rule is missing (`permissions.missing`).
- Reviewer: confirm `protected()` still returns resolved paths and that `rel()` prints `data/guard.json`
  without a trailing slash.
