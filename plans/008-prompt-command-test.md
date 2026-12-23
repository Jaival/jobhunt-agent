# Plan 008: A test checks every tool command in the prompts against the tools

> **Executor instructions**: Follow this plan step by step. Run every
> verification command and confirm the expected result before moving to the
> next step. If anything in the "STOP conditions" section occurs, stop and
> report — do not improvise. When done, update the status row for this plan
> in `plans/README.md` — unless a reviewer dispatched you and told you they
> maintain the index.
>
> **Drift check (run first)**: `git diff --stat c4b6e05..HEAD -- tests/ tools/`
> This plan only adds a test file. Changes elsewhere are fine; they are what the new test will check.

## Status

- **Priority**: P2
- **Effort**: S
- **Risk**: LOW (one new test file)
- **Depends on**: none
- **Category**: tests
- **Planned at**: commit `c4b6e05`, 2026-11-10

## Why this matters

This repo is an engine that a Claude Code agent runs unattended every day. Half of the product is prompts:
Markdown files that tell the agent which commands to run, for example
`python engine/tools/ledger.py set <url> --verdict applied --model <your model id>`. When someone renames a flag
or a subcommand in a tool and forgets one prompt, nothing fails: the agent just hits an argparse error in the
middle of a scheduled run, days later, on the user's machine. Today only a few hand-written string checks exist.
This plan adds one generic test: every `python engine/tools/<tool>.py ...` command in every prompt must name a
tool file that exists, a subcommand that tool defines, and only flags that tool defines.

## Current state

Prompt files (all Markdown, in the repo root unless a path is given):

- `ROUTINE.md`, `RULES.md`, `ONBOARDING.md`, `UPGRADING.md`, `career-ops-playbook.md`, `rubric.md`,
  `ats-checklist.md`, `SETUP.md`, `README.md`
- `templates/workspace/**/*.md` (includes `templates/workspace/CLAUDE.md`,
  `templates/workspace/.claude/agents/ad-reader.md`, `.../agents/tailor.md`, and
  `templates/workspace/.claude/skills/<name>/SKILL.md`)

In the prompts, engine tools are always written as `python engine/tools/<name>.py` (in a user's workspace the
repo is checked out as the folder `engine/`). Hooks are `python engine/tools/hooks/guard.py --status`. Commands
usually sit inside backticks. Arguments use placeholders in angle brackets and optional parts in square
brackets, for example:

```
`python engine/tools/add_applied.py applications/<folder> --date <the MAIL date> [--via Email when the MAIL line says via Email] --note "Added from the <via> confirmation of <date>"`
`python engine/tools/ledger.py set <url or key> --verdict screened|skipped|closed|tailored --score N --subscores skills=N seniority=N language=N location=N hours=N --model <your model id> --note "<reason>"`
`python engine/tools/archive.py archive <folder> --reason "..."`
`python engine/tools/playbook.py A B E F G`
`python engine/tools/decisions.py done <brief date> <action> <target>`
```

One line is a pattern, not a command, and must be ignored: `python engine/tools/<name>.py --help` (in `ROUTINE.md`).

Tools (`tools/*.py`, `tools/hooks/*.py`) define their options with `argparse` in `main()`. Flags appear in the
source as quoted strings: `ap.add_argument("--days", ...)`, `p.add_argument("--reason", required=True)`.
Subcommands appear as `sub.add_parser("auto")`. Some tools have no argparse and take positional words or
nothing (`tools/playbook.py`, `tools/tracker_to_md.py`); `tools/hooks/guard.py` compares `sys.argv[1:]` with
`["--status"]`. There is no importable "build the parser" function, so the test reads the tool's source text.

Facts from a dry run of this scan at commit `c4b6e05` (so you know what to expect):

- The scan finds 70 commands. No tool file is missing and no flag is missing.
- `tools/upgrade.py:739-744` declares some subcommands in a loop (`for name in (...): sub.add_parser(name)`), so
  a regex on `add_parser("...")` sees only `migrate` and `compare`. The prompts also use `finish` and `rollback`
  (`UPGRADING.md:100,107`), which are valid. This tool needs a hand-written entry (step 3, `SUBCOMMANDS`): read
  the loop at line 740 for the full list of names.
- `ONBOARDING.md:88` ends a line with `python engine/tools/cv_map.py` and continues the command (`check`) on the
  next line. The scan sees an empty first word there. This needs one `NOT_A_COMMAND`-style exception (step 3).

Existing tests of this kind (for style): `tests/test_skills.py`, `tests/test_playbook.py`. `ENGINE` (the repo root
as a `Path`) is importable from `tests/conftest.py` (`from conftest import ENGINE`).

## Commands you will need

| Purpose | Command | Expected on success |
|---|---|---|
| New test | `python -m pytest tests/test_prompt_commands.py -q` | all pass |
| Full suite | `python -m pytest tests -q` | 0 failed |

Run from the repo root with `JOBHUNT_OFFLINE=1` and `PYTHONIOENCODING=utf-8` set.

## Scope

**In scope**:
- `tests/test_prompt_commands.py` (create)

**Out of scope** (do NOT touch):
- Every prompt file and every tool. If the new test finds a real mismatch, do not fix the prompt or the tool:
  see STOP conditions.
- `CHANGELOG.md` (a test-only change needs no entry), `docs/**`, `plans/**` and `CHANGELOG.md` are also not
  *scanned* by the test (they describe old releases and old commands).

## Git workflow

- Branch from `next`: `imp-008-prompt-command-test`.
- One commit. Suggested message: `Test that the prompts' tool commands exist in the tools`.
- Do NOT push or open a PR unless the operator instructed it.

## Steps

### Step 1: Collect the commands

Create `tests/test_prompt_commands.py`:

```python
"""Every `python engine/tools/<tool>.py ...` command in the prompts must exist in that tool: the file, the
subcommand and each --flag. A renamed flag would otherwise only fail inside a scheduled run."""
import re

import pytest

from conftest import ENGINE

PROMPTS = sorted(
    [ENGINE / n for n in ("ROUTINE.md", "RULES.md", "ONBOARDING.md", "UPGRADING.md", "career-ops-playbook.md",
                          "rubric.md", "ats-checklist.md", "SETUP.md", "README.md")]
    + list((ENGINE / "templates" / "workspace").rglob("*.md")))
COMMAND = re.compile(r"python engine/tools/((?:hooks/)?\w+\.py)([^`\n]*)")
FLAG = re.compile(r"(?<![\w-])--[a-z][\w-]*")


def commands():
    """(prompt file, line number, tool, the rest of the command) for every tool command in the prompts."""
    for path in PROMPTS:
        for no, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            for m in COMMAND.finditer(line):
                yield path.relative_to(ENGINE).as_posix(), no, m.group(1), m.group(2)


COMMANDS = list(commands())
```

`COMMAND` stops at a backtick or the line end, so a command inside backticks is captured exactly; a command
written without backticks is captured to the end of its line (prose after it can add false flags — handle those
in step 3 if any appear). The pattern `python engine/tools/<name>.py --help` does not match because `<` is not
a word character.

Add a first test so an empty scan cannot pass silently:

```python
def test_the_scan_finds_the_commands():
    assert len(COMMANDS) > 40                      # ROUTINE.md alone has dozens
    assert {c[2] for c in COMMANDS} >= {"search_jobs.py", "ledger.py", "extract.py", "hooks/guard.py"}
```

**Verify**: `python -m pytest tests/test_prompt_commands.py -q` → 1 passed. If `len(COMMANDS)` is 40 or less,
print the count, lower the bound to a value 10 below the real count, and note the real count in your report.

### Step 2: The tool file exists and defines each flag

```python
def source(tool):
    return (ENGINE / "tools" / tool).read_text(encoding="utf-8")


@pytest.mark.parametrize("where,no,tool,rest", COMMANDS, ids=lambda v: str(v)[:40])
def test_the_tool_and_its_flags_exist(where, no, tool, rest):
    assert (ENGINE / "tools" / tool).is_file(), f"{where}:{no} names tools/{tool}, which doesn't exist"
    text = source(tool)
    for flag in FLAG.findall(rest):
        assert f'"{flag}"' in text or f"'{flag}'" in text, f"{where}:{no}: tools/{tool} has no {flag}"
```

`--help` is built into argparse and never appears as a quoted string. Skip it: `if flag == "--help": continue`,
but only for tools whose source contains `argparse` (for a tool without argparse, `--help` is a real mismatch).

**Verify**: `python -m pytest tests/test_prompt_commands.py -q` → all pass. For every failure, open the cited
prompt line and the tool:
- The flag exists but is declared in a form the check misses (for example built in a loop): add the pair to a
  small table `DECLARED_ELSEWHERE = {("tool.py", "--flag"): "why"}` and skip those pairs in the test.
- Prose after an unquoted command was read as a flag: add the exact `(where, flag)` to a table
  `NOT_A_COMMAND = {...}` with a comment quoting the line.
- The flag really does not exist in the tool: that is a real bug in the prompts → STOP condition.

### Step 3: The subcommand exists

```python
SUBCOMMAND = re.compile(r"""add_parser\(\s*["']([\w-]+)["']""")


@pytest.mark.parametrize("where,no,tool,rest", COMMANDS, ids=lambda v: str(v)[:40])
def test_the_subcommand_exists(where, no, tool, rest):
    names = set(SUBCOMMAND.findall(source(tool)))
    if not names:
        pytest.skip("the tool has no subcommands")
    word = rest.split()[0] if rest.split() else ""
    assert word in names, f"{where}:{no}: tools/{tool} has no subcommand '{word}' (it has {sorted(names)})"
```

Check each tool that uses `add_subparsers` (`grep -ln "add_subparsers" tools/*.py tools/hooks/*.py`): if one
declares its subcommands in a way `SUBCOMMAND` cannot see (a loop over names, `sub.add_parser(name)`), the regex
finds nothing or too few. For such a tool add its names by hand to a table
`SUBCOMMANDS = {"tool.py": {"a", "b"}}` that the test prefers over the regex result, with a comment pointing to
the source lines. A command whose first word is a placeholder or an optional part (starts with `<` or `[`) for a
tool with subcommands is a mismatch only if the tool requires a subcommand; check the tool and, if a bare call
is valid, skip words that start with `<`, `[` or `-`.

**Verify**: `python -m pytest tests/test_prompt_commands.py -q` → all pass (skips are fine).

### Step 4: Prove the test can fail

Do not commit this step's edit. Temporarily change one flag in a prompt (for example in `ROUTINE.md` replace the
first `--verdict` with `--verdikt`), run `python -m pytest tests/test_prompt_commands.py -q`, and confirm a
failure that names `ROUTINE.md`, the line and `--verdikt`. Then restore the file:
`git checkout -- ROUTINE.md`.

**Verify**: `git status --short` shows only `tests/test_prompt_commands.py` (and `plans/README.md`);
`python -m pytest tests -q` → 0 failed.

## Test plan

This plan is the test: `tests/test_prompt_commands.py` with 3 test functions (one plain, two parametrised over
every command found).

## Done criteria

- [ ] `python -m pytest tests/test_prompt_commands.py -q` exits 0 with at least 100 passed (two parametrised tests over about 70 commands; skipped cases don't count)
- [ ] `python -m pytest tests -q` exits 0
- [ ] The tables `DECLARED_ELSEWHERE`, `NOT_A_COMMAND` and `SUBCOMMANDS`, if present, have a comment per entry and fewer than 10 entries in total
- [ ] `git status --short` lists only `tests/test_prompt_commands.py` and `plans/README.md`

## STOP conditions

- The test finds a flag or subcommand in a prompt that the tool really does not have. Do not edit the prompt or
  the tool. Report each one as `file:line — tool — flag/subcommand`, mark the matching test case with
  `pytest.param(..., marks=pytest.mark.xfail(strict=True, reason="<file:line>: real mismatch, reported"))` only if
  the operator tells you to; otherwise leave the test failing and stop.
- The exception tables would need 10 or more entries: the text-matching approach is then too weak; report that.
- A prompt file in the `PROMPTS` list does not exist.

## Maintenance notes

- A new tool, flag or subcommand needs no change here. A new prompt file outside `templates/workspace/` must be
  added to `PROMPTS`.
- The test checks names only, not required arguments or value choices. If that proves too weak, the next step
  is to give each tool a `build_parser()` function and parse the commands for real.
- Known wrong claim, not caught by this test: `ROUTINE.md` says every tool shows usage with `--help`, but
  `tools/tracker_to_md.py` and `tools/playbook.py` have no argparse. Plan 009 rewords that sentence.
- Reviewer: skim the exception tables; each entry is a place where the check is blind.
