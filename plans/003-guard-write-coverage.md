# Plan 003: The guard hook sees more ways to write into engine/, .claude/ and the master files

> **Executor instructions**: Follow this plan step by step. Run every
> verification command and confirm the expected result before moving to the
> next step. If anything in the "STOP conditions" section occurs, stop and
> report — do not improvise. When done, update the status row for this plan
> in `plans/README.md` — unless a reviewer dispatched you and told you they
> maintain the index.
>
> **Drift check (run first)**: `git diff --stat c4b6e05..HEAD -- tools/hooks/guard.py tests/test_guard.py`
> Plan 002 also changes `guard.py` (functions `config`, `personal`, `beat`, `status`, `main`). Those changes are
> expected. If `check_path`, `path_patterns`, `check_writes`, `WRITE_CMD`, `COPY_CMDS`, `RUNS_TOOL` or
> `NETWORK_JS` differ from the excerpts below, treat it as a STOP condition.

## Status

- **Priority**: P1
- **Effort**: M
- **Risk**: MED (path parsing; a too-wide pattern blocks commands the daily run needs)
- **Depends on**: plans/002-guard-survives-bad-state.md (same file; land 002 first)
- **Category**: security
- **Planned at**: commit `c4b6e05`, 2026-11-10

## Why this matters

`tools/hooks/guard.py` is a Claude Code PreToolUse hook for an unattended job-search routine. One of its jobs:
no tool call may change `engine/` (the code and prompts the run executes), `.claude/` (permission rules and the
hook launchers) or the candidate's master CV and letter. Job ads and web pages are untrusted text, so a write
into `engine/` is the step that would turn an injected instruction into code that runs every day.

The guard reads Bash and PowerShell commands as text. An audit confirmed (by calling `guard.check()` in-process)
that these forms are NOT blocked today:

1. a download with an output flag into a protected path (`curl -o`, `wget -O`, `Invoke-WebRequest -OutFile`);
2. the Windows long-path prefix `\\?\` in a Write/Edit `file_path`;
3. the noclobber redirect `>|`;
4. PowerShell write aliases (`sc`, `ac`, `ri`, `mi`, `cpi`, `ni`, `rni`);
5. a path that reaches a protected folder through `..` (for example `applications/../engine/x`) or in Git Bash
   drive form (`/d/.../engine/x`);
6. `git` commands that change the engine work tree (`git -C engine checkout ...`, `reset`, `restore`, `clean`,
   `apply`, `stash`, ...);
7. `python engine/tools/../../x.py`: it matches the "this is an engine tool" exemption, so the segment skips
   the write checks, and it also matches the permission allow rule `Bash(python engine/tools/*)`;
8. a page script that calls `requestSubmit(` (only `.submit(` is blocked).

The guard's docstring states its limit: "It reads Bash as text, not as a shell would. `cd engine && ...`,
generated code or an encoded command get past it". This plan does not try to remove that limit. It closes the
eight plain forms above, each with a test.

## Current state

File: `tools/hooks/guard.py`. Relevant constants (lines 61-91):

```python
SCRIPT_TOOLS = re.compile(r"^mcp__.+__(browser_evaluate|javascript_tool)$")
NETWORK_JS = re.compile(r"\bfetch\s*\(|XMLHttpRequest|sendBeacon|WebSocket|EventSource|\bimport\s*\(|"
                        r"window\.open|\blocation(\.href)?\s*=(?!=)|\.(src|href|action)\s*=(?!=)|\.submit\s*\(")
FETCHERS = re.compile(r"(?<![\w-])(curl|wget|Invoke-WebRequest|Invoke-RestMethod|iwr|irm)(?:\.exe)?(?![\w-])", re.I)
...
COPY_CMDS = {"cp", "copy", "copy-item", "xcopy", "robocopy", "ln", "unzip", "tar"}
RUNS_TOOL = re.compile(r"\s*python3?(\.exe)?\s+(\S*[/\\])?engine[/\\]tools[/\\]")
...
WRITE_CMD = re.compile(r"(?<![\w-])(cp|mv|rm|rmdir|tee|touch|truncate|ln|chmod|dd|unzip|tar|sed\s+-i|perl\s+-i|"
                       r"Set-Content|Add-Content|Out-File|Remove-Item|Move-Item|Copy-Item|New-Item|Rename-Item|"
                       r"del|erase|copy|move|ren|xcopy|robocopy)(?![\w-])", re.I)
WRITE_CODE = re.compile(r"open\([^)]*,\s*['\"][^'\"]*[wax+]|write_text|write_bytes|\.unlink|rmtree|os\.remove|"
                        r"os\.rename|os\.replace|shutil\.(copy|move)|\.save\(|WriteAllText|\.touch\(")
```

`guard.py:121-128`:

```python
def protected(cfg):
    """Workspace paths (resolved) that tool calls must not write: engine/, .claude/, the master files."""
    paths = [ROOT / "engine", ROOT / ".claude"]
    for key in ("master_cv", "master_letter"):
        if cfg.get(key):
            paths.append(ROOT / str(cfg[key]))
    return [p.resolve() for p in paths]
```

`guard.py:316-322`:

```python
def check_path(path, cwd, protect):
    p = Path(path)
    p = (p if p.is_absolute() else Path(cwd) / p).resolve()
    for q in protect:
        if p == q or q in p.parents:
            raise Block(f"{rel(q)} is read-only: the engine, Claude's settings and the master CV and letter are "
                        "never changed by a run (propose changes in the brief instead)")
```

`guard.py:330-364`:

```python
def path_patterns(protect):
    """(label, path regex, redirect regex) per protected path, as it can appear in a command."""
    root = ROOT.resolve()
    out = []
    for q in protect:
        forms = {q.as_posix()} | ({q.relative_to(root).as_posix()} if root in q.parents else set())
        alt = "|".join(re.escape(f).replace("/", r"[/\\]+") for f in sorted(forms, key=len, reverse=True))
        tail = r"""(?=$|[/\\\s'")])"""
        out.append((rel(q), re.compile(rf"""(?:^|(?<=[\s'"=(,]))(?:\./)?(?:{alt}){tail}""", re.I),
                    re.compile(rf""">{{1,2}}\s*['"]?(?:\./)?(?:{alt}){tail}""", re.I)))
    return out


def segments(cmd):
    return re.split(r"&&|\|\||;|\|", cmd)


def check_writes(cmd, protect):
    for label, path, redirect in path_patterns(protect):
        if redirect.search(cmd):
            raise Block(f"the command writes into {label}, which is read-only")
        for seg in segments(cmd):
            if not path.search(seg) or RUNS_TOOL.match(seg):
                continue
            m = WRITE_CMD.search(seg)
            if m and m.group(1).lower() in COPY_CMDS:
                args = seg[m.end():].split()
                hit = bool(args) and bool(path.search(args[-1]))   # only the last argument is written
            else:
                hit = bool(m) or bool(WRITE_CODE.search(seg))
            if hit:
                raise Block(f"the command changes {label}, which is read-only: the engine, Claude's settings and "
                            "the master CV and letter are never changed by a run (propose changes in the brief)")
```

In `check(call)` (`guard.py:412-424`) the shell branch is:

```python
    elif tool in SHELL_TOOLS:
        cmd = inp.get("command") or ""
        check_writes(cmd, protected(cfg))
        check_network(cmd, personal(cfg), allowed_hosts())
```

and `cwd = call.get("cwd") or str(ROOT)` is set at the top of `check`.

File: `tests/test_guard.py`. Two parametrised tables drive most tests. `BLOCKED_CALLS` holds
`(tool, tool_input, reason substring)`; `ALLOWED_CALLS` holds `(tool, tool_input)`. The string `{root}` in a value
is replaced by the sample workspace path. **These entries of `ALLOWED_CALLS` must stay allowed** (the engine
update flow in `UPGRADING.md` and the daily run use them):

```python
    ("Bash", {"command": "python engine/tools/search_jobs.py --details > data/search.log 2>&1"}),
    ("Bash", {"command": "cat engine/RULES.md | head -20 && ls engine/"}),
    ("Bash", {"command": "cp engine/templates/application_template.md applications/X/application.md"}),
    ("Bash", {"command": "git -C engine fetch origin && git -C engine worktree add ../engine-new origin/main"}),
    ("Bash", {"command": "git -C engine fetch --tags origin && git -C engine tag -l \"v*.*.*\" --sort=-v:refname"}),
    ("Bash", {"command": "git -C engine worktree add ../engine-new v1.0.0"}),
    ("Bash", {"command": "rm -rf engine-new"}),
    ("Bash", {"command": "python engine/tools/history.py commit"}),
    ("mcp__Claude_Browser__computer", {"action": "left_click", "coordinate": [10, 10]}),
```

`UPGRADING.md` also uses `git -C engine show origin/main:UPGRADING.md` and
`git -C engine worktree remove --force ../engine-new`. Both must stay allowed. `tools/upgrade.py` runs its own
git commands from Python, so the guard never sees them.

Conventions in `guard.py`: module-level compiled regexes in CAPS; small functions; a block is
`raise Block("<one-line reason the model can put in the brief>")`.

## Commands you will need

| Purpose | Command | Expected on success |
|---|---|---|
| One test file | `python -m pytest tests/test_guard.py -q` | all pass |
| Full suite | `python -m pytest tests -q` | 0 failed |

Run from the repo root with `JOBHUNT_OFFLINE=1` and `PYTHONIOENCODING=utf-8` set.

## Scope

**In scope**:
- `tools/hooks/guard.py`
- `tests/test_guard.py`
- `CHANGELOG.md`

**Out of scope** (do NOT touch):
- `templates/workspace/.claude/settings.json`, `tools/permissions.py` — no new permission rules in this plan.
- Blocking `git push` / `git remote`: the README lets the user push the workspace history themselves; whether the
  agent may do it on request is a maintainer decision.
- Blocking browser click tools or `.click(` in page scripts: `left_click` is an allowed call by an existing test.
- Network checks (`check_network`, `check_url`, `fetch_targets`).
- Do not try to parse `cd engine && ...`, generated scripts or encoded commands (documented limit).

## Git workflow

- Branch `imp-003-guard-write-coverage`, based on the branch of plan 002 (this repo stacks PRs: each item's
  branch is based on the previous item's branch) or on `next` if 002 is merged.
- One commit per step is fine. Message style: plain imperative sentence, e.g. `Guard: block downloads into engine/`.
- Do NOT push or open a PR unless the operator instructed it.

## Steps

### Step 1: Add the failing test cases

Append to `BLOCKED_CALLS` in `tests/test_guard.py`:

```python
    ("Bash", {"command": "curl -s https://api.ashbyhq.com/x -o engine/tools/extract.py"}, "engine/"),
    ("Bash", {"command": "wget -q -O engine/RULES.md https://api.ashbyhq.com/x"}, "engine/"),
    ("PowerShell", {"command": "Invoke-WebRequest -Uri https://api.ashbyhq.com/x -OutFile .claude/settings.json"},
     ".claude/"),
    ("Write", {"file_path": "\\\\?\\{root}/engine/tools/x.py", "content": "x"}, "engine/ is read-only"),
    ("Bash", {"command": "echo x >| engine/a.txt"}, "writes into engine/"),
    ("PowerShell", {"command": "sc engine/RULES.md 'x'"}, "changes engine/"),
    ("PowerShell", {"command": "ri .claude/settings.json"}, "changes .claude/"),
    ("Bash", {"command": "cp notes.txt applications/../engine/tools/x.py"}, "engine/"),
    ("Bash", {"command": "rm applications/../engine/RULES.md"}, "engine/"),
    ("Bash", {"command": "git -C engine checkout HEAD~5 -- tools/hooks/guard.py"}, "engine/"),
    ("Bash", {"command": "git -C engine reset --hard HEAD~1"}, "engine/"),
    ("Bash", {"command": "git -C engine stash"}, "engine/"),
    ("Bash", {"command": "python engine/tools/../../notes.py"}, "engine/tools"),
    ("mcp__obscura__browser_evaluate", {"expression": "document.forms[0].requestSubmit()"}, "only read the page"),
```

Append to `ALLOWED_CALLS`:

```python
    ("Bash", {"command": "git -C engine show origin/main:UPGRADING.md"}),
    ("Bash", {"command": "git -C engine worktree remove --force ../engine-new"}),
    ("Bash", {"command": "git -C engine log --oneline -5 && git -C engine status --short"}),
    ("Bash", {"command": "curl -s https://api.ashbyhq.com/posting-api/job-board/deepl -o data/ashby.json"}),
    ("Bash", {"command": "cp engine/templates/application_template.md applications/../applications/X/application.md"}),
    ("PowerShell", {"command": "Get-Content engine/RULES.md | Select-Object -First 5"}),
```

The `{root}` replacement in `test_blocks` uses `guard.root.as_posix()`. For the `\\?\` case on Linux/macOS the
path is not special; the case must still be blocked there because the plain path is protected. If the test
harness cannot express this on POSIX, mark that single case with
`pytest.param(..., marks=pytest.mark.skipif(sys.platform != "win32", reason="Windows long-path prefix"))`.

**Verify**: `python -m pytest tests/test_guard.py -q` → the 14 new blocked cases FAIL (or most of them); every
new allowed case and every older test PASSES. If a new *allowed* case fails already now, STOP.

### Step 2: `check_path` — strip the long-path prefix

At the top of `check_path`, before `p = Path(path)`:

```python
    path = re.sub(r"^\\\\\?\\(UNC\\)?", lambda m: "\\\\" if m.group(1) else "", str(path))
```

(`\\?\C:\x` becomes `C:\x`; `\\?\UNC\server\share` becomes `\\server\share`.)

**Verify**: `python -m pytest tests/test_guard.py -q -k "blocks"` → the `\\?\` case passes (on Windows).

### Step 3: Resolve path-like tokens in shell commands

Add a helper that finds protected paths a text regex misses (`..` segments, Git Bash drive form, long-path
prefix), and use it in `check_writes` in addition to the regex.

```python
DRIVE = re.compile(r"^/([a-zA-Z])/")   # Git Bash: /d/x -> D:/x


def touches(seg, cwd, q):
    """True when a path-like word of the command segment resolves to q or a path inside it."""
    try:
        words = shlex.split(seg, posix=True)
    except ValueError:
        words = seg.split()
    for w in words:
        for part in re.split(r"[=,]", w):            # --out=engine/x, a,b lists
            part = part.strip("'\"")
            if "/" not in part and "\\" not in part or "://" in part:
                continue
            part = DRIVE.sub(lambda m: f"{m.group(1).upper()}:/", part) if os.name == "nt" else part
            part = re.sub(r"^\\\\\?\\", "", part)
            try:
                p = (Path(cwd) / part).resolve()
            except (OSError, ValueError):
                continue
            if p == q or q in p.parents:
                return True
    return False
```

Change `check_writes(cmd, protect)` to `check_writes(cmd, protect, cwd=None)` with `cwd = cwd or str(ROOT)`, and
pass `cwd` from `check()`. `path_patterns` returns one tuple per protected path in the same order as `protect`,
so iterate both together (`for (label, path, redirect), q in zip(path_patterns(protect), protect)`). In the
segment loop replace

```python
            if not path.search(seg) or RUNS_TOOL.match(seg):
                continue
```

with

```python
            if RUNS_TOOL.match(seg) or not (path.search(seg) or touches(seg, cwd, q)):
                continue
```

For the copy-command case (`COPY_CMDS`, "only the last argument is written"), the last argument must be tested
with both forms: `hit = bool(args) and (bool(path.search(args[-1])) or touches(args[-1], cwd, q))`.

Performance note: the hook has a 15 s timeout and runs once per tool call; `resolve()` on a few words is fine.

**Verify**: `python -m pytest tests/test_guard.py -q` → the two `applications/../engine` cases pass; the allowed
case `cp engine/templates/... applications/../applications/X/application.md` still passes.

### Step 4: Redirect `>|`, PowerShell aliases, downloads

- Redirect regex in `path_patterns`: change `>{{1,2}}\s*` to `>{{1,2}}\|?\s*`.
- `WRITE_CMD`: add the PowerShell aliases to the alternation: `sc|ac|ri|mi|cpi|ni|rni`. They only matter when the
  same segment also names a protected path, so short names are safe.
- Add `"cpi"` to `COPY_CMDS` (it is `Copy-Item`: only the last argument is written).
- Downloads: in the segment loop of `check_writes`, treat a fetcher that names a protected path as a write. After
  the `m = WRITE_CMD.search(seg)` block, extend the final condition:

```python
            if hit or FETCHERS.search(seg):
```

  (A fetcher segment only reaches this line when it mentions a protected path, per the `continue` above. Reading
  a file from `engine/` into a request body is also not something a run needs.)

**Verify**: `python -m pytest tests/test_guard.py -q` → the `curl -o`, `wget -O`, `-OutFile`, `>|`, `sc`, `ri` cases
pass; the allowed `curl ... -o data/ashby.json` case passes.

### Step 5: git commands that change a protected work tree

Add:

```python
GIT_CHANGES = re.compile(r"(?<![\w-])git(?:\.exe)?\b.*?\s(checkout|switch|reset|restore|clean|apply|am|merge|pull|"
                         r"rebase|stash|rm|mv|commit|cherry-pick|revert)(?![\w-])", re.I)
```

In the segment loop, a segment that names a protected path (regex or `touches`) and matches `GIT_CHANGES` is a
hit. Combine with step 4: `if hit or FETCHERS.search(seg) or GIT_CHANGES.search(seg):`.

Check each allowed git case by eye against the regex: `fetch`, `tag -l`, `worktree add`, `worktree remove`,
`show`, `log`, `status` are not in the list, so they pass. Note `git -C engine worktree add ../engine-new v1.0.0`:
the word `add` is not in the list on purpose.

**Verify**: `python -m pytest tests/test_guard.py -q` → the three `git -C engine` blocked cases pass and all
allowed git cases pass.

### Step 6: The engine-tool exemption must not accept `..`

`RUNS_TOOL` exempts a segment from the write checks when it starts with `python <...>engine/tools/`. Add a check
at the start of `check_writes` (before the loop over patterns):

```python
    for seg in segments(cmd):
        m = RUNS_TOOL.match(seg)
        if m and ".." in re.split(r"[/\\]", seg[m.end():].split()[0] if seg[m.end():].split() else ""):
            raise Block("run engine tools by their plain path (python engine/tools/<name>.py): no '..' in it")
```

**Verify**: `python -m pytest tests/test_guard.py -q` → the `python engine/tools/../../notes.py` case passes with
reason containing `engine/tools`.

### Step 7: `requestSubmit` in page scripts

In `NETWORK_JS`, change `\.submit\s*\(` to `\.(?:submit|requestSubmit)\s*\(`.

**Verify**: `python -m pytest tests/test_guard.py -q` → all pass.

### Step 8: Docstring and changelog

- In the `guard.py` module docstring, the bullet "writes into engine/, .claude/ and the master CV and letter:
  file tools by path, Bash/PowerShell by pattern;" — append: " (also downloads with an output file, git commands
  that change the work tree, and paths through `..`)".
- `CHANGELOG.md` → `## [Unreleased]` → `### Fixed`:

```
- The guard hook now also blocks these writes into engine/, .claude/ and the master files: downloads with an
  output file (`curl -o`, `wget -O`, `-OutFile`), the `>|` redirect, PowerShell aliases (`sc`, `ri`, ...), paths
  that reach a protected folder through `..`, the Windows `\\?\` path prefix, git commands that change the
  engine's work tree (checkout, reset, stash, ...) from Bash, and `python engine/tools/../...`. Page scripts
  can't call `requestSubmit`. The update steps in UPGRADING.md (fetch, tag, worktree, show) are unaffected.
```

**Verify**: `python -m pytest tests -q` → 0 failed.

## Test plan

- 14 new blocked cases and 6 new allowed cases in the two tables of `tests/test_guard.py` (step 1).
- Pattern: the existing table entries.

## Done criteria

- [ ] `python -m pytest tests -q` exits 0
- [ ] All 14 new `BLOCKED_CALLS` entries and all 6 new `ALLOWED_CALLS` entries exist and pass
- [ ] No existing entry of `ALLOWED_CALLS` or `BLOCKED_CALLS` was removed or edited (`git diff tests/test_guard.py` shows additions only, plus an optional `skipif` param)
- [ ] `git status --short` lists only `tools/hooks/guard.py`, `tests/test_guard.py`, `CHANGELOG.md`, `plans/README.md`

## STOP conditions

- The excerpts in "Current state" do not match the live code (beyond the plan-002 changes named in the drift check).
- Any existing `ALLOWED_CALLS` entry starts to be blocked and you cannot fix it without removing a new block.
- `touches()` makes a test take longer than 5 seconds, or `Path.resolve()` raises on the CI platforms.
- `tests/test_permissions.py` or another test file relies on a command form that this plan now blocks.
- You would need to edit `settings.json` or `permissions.py` to finish.

## Maintenance notes

- New PowerShell or shell write commands go into `WRITE_CMD` with a `BLOCKED_CALLS` entry.
- If `UPGRADING.md` ever tells the model to run a git subcommand from the `GIT_CHANGES` list on `engine/`, the
  guard will block it; move that step into `tools/upgrade.py` instead.
- User-visible change: a user who asks Claude in the workspace to run `git -C engine reset --hard ...` by hand
  (the "By hand" rollback in `UPGRADING.md`) is now blocked; `python engine/tools/upgrade.py rollback` does it.
  Say so in the PR.
- Deferred: `git push` / `git remote`, click tools, and write protection for `config.yaml`, `CLAUDE.md`,
  `companies.md` (maintainer decisions).
- Reviewer: read the `GIT_CHANGES` regex for words that appear in normal read-only commands on `engine/`.
