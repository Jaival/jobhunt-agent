# Review rules

## Worst failure (always Important)

A user's private data (name, email, address, CV, tracker, applications) leaves the machine or reaches this public repo. The routine runs unattended on real candidate data, so a leak is permanent and unseen. The guard blocks URLs carrying the candidate's markers and calls to hosts off the allowlist (`tools/hooks/guard.py:12-17`, `check_url` at `:316`), and blocks `git push` (`:20`); history stays local (`tools/history.py:7`). `.gitignore:2-5` keeps docx, pdf, csv and json out, but has no rule for `*.xlsx` or `*.md`, so examples and fixtures must hold invented data only. This is a pattern: the guard needed repeated bypass fixes (PR #129, commit 630abeb, PR #152). A new shell, quoting or tool path is a likely new bypass; ask for a `tests/test_guard.py` case that shows the block.

## Check these

- `tools/hooks/guard.py`: it fails open on its own errors (`:934`), by decision. A new check must not raise on odd input. Widening `API_HOSTS` needs a reason.
- `templates/workspace/.claude/settings.json`: allow and deny rules are the main control. Never allow a send tool or a broad `Bash(...)` rule.
- `tools/extract.py`: ads, pages and mail are untrusted. Reader output must pass `validate` and `problems` before it is stored.
- `templates/workspace/.claude/agents/`: reader and tailor tool lists. A new tool widens what untrusted text can trigger.
- `ROUTINE.md`, `RULES.md`: prompts are product code. A changed sentence changes the unattended run and needs a `CHANGELOG.md` line.
- `tools/history.py`: `git add -A` (`:95`) commits every workspace change, so `IGNORE` (`:27`) must keep private and engine paths out.

## Skip, formatting, nits

Skip `tests/evals/baselines/`, `tests/evals/ads/`, and what CI runs (pytest, `ruff check`). No test or formatter checks root Markdown style; `tests/test_prompt_commands.py:9-12` scans a fixed prompt list for `python engine/tools/` commands and does not include this file, so do not add such commands here. Nits (at most five): wording and ordering.
