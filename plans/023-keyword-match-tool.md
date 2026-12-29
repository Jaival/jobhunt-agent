# Plan 023: `keywords.py` matches the ad's terms against the CV, the letter and the candidate's files

> **Executor instructions**: as in plan 022.
>
> **Drift check (run first)**: `git diff --stat 49ef082..HEAD -- tools/build_application.py templates/workspace/.claude/agents/tailor.md career-ops-playbook.md tools/upgrade.py tools/setup_check.py`

## Status
- **Priority**: P1 · **Effort**: L · **Risk**: MEDIUM (new workspace file, tailor prompt change)
- **Depends on**: 022 · **Category**: feature · **Planned at**: `49ef082`, 2026-11-23

## Why
The tailor guesses keyword coverage by reading. A tool can count it exactly, every time, at no token cost, and
split the missing terms into "you have it, show it" and "we don't know, ask the candidate". The second group
becomes a question in the brief (plan 024), so the candidate answers once ("Agile: yes") instead of in a chat.

## New workspace file: `skills.md`
Template in `templates/workspace/skills.md`:

```markdown
# Skills I confirmed
The routine asks about terms from job ads that are not in my CV. My answers go here.
yes = I can show it (the note says where); learning = I know the basics; no = I don't have it.

| Skill | Status | Where / note | Aliases |
|---|---|---|---|
```

- `yes` rows are candidate facts: add `skills.md` to the files the builder's grounding check reads
  (`build_application.py`, the function that lists candidate files). A `yes` row needs a non-empty note
  (`keywords.py fact` refuses it otherwise).
- `learning` / `no` rows are not facts: the letter may name them only as things to learn.
- `tools/upgrade.py`: create `skills.md` from the template when it is missing (migration). `setup_check.py`:
  no TODO for it (empty is fine).
- `tools/hooks/guard.py`: `skills.md` stays writable (check it is not under a protected path).

## New tool: `tools/keywords.py`
```
python engine/tools/keywords.py check applications/<folder> [--json]
python engine/tools/keywords.py fact "<term>" yes|learning|no [--note "<where>"] [--alias "<a>,<b>"]
python engine/tools/keywords.py ask [--days 14]
```
- `check`: terms from `<folder>/ad.json` `keywords`. Old extract without them: print
  "no keywords in this extract (read before engine <version>)" and exit 0.
  Text sources: built CV (`.docx` in the folder, text with python-docx; the PDF if no docx), letter body from
  `application.md`, candidate files (master CV docx from config.yaml, CLAUDE.md, projects.md, skills.md `yes` rows).
  Matching: case-insensitive, whole-term (escape regex specials: `C++`, `.NET`, `CI/CD`, `Node.js`), aliases
  from `engine/keyword_aliases.yaml` (engine-owned; start with ~40 common pairs: k8s/Kubernetes, JS/JavaScript,
  ML/Machine Learning, CI/CD/"Continuous Integration", German/English pairs like Datenbanken/databases) plus the
  `Aliases` column of skills.md.
  Status per term: `cv` (in the built CV) · `letter` (letter only) · `addable` (in candidate files, not in the CV)
  · `learning` / `no` (skills.md) · `confirm` (nowhere).
  Score: weights critical 3, high 2, meaningful 1, preferred 0.5; `ATS match N%` = weight of `cv` terms / all.
  Also print `critical/high in CV: x/y`. Output: one table, then the summary line.
- `fact`: add or update one skills.md row (atomic write via `tools/atomic.py`). Never deletes rows.
- `ask`: the `confirm` terms across job folders tailored in the last N days, counted, most frequent first, max 5,
  each with the companies that asked: input for the brief (plan 024).

## Tailor (`templates/workspace/.claude/agents/tailor.md`) and playbook D
- Step 4, before writing: run `keywords.py check` (no CV built yet, so it reports `addable`/`confirm`). Use
  `addable` terms in the headline, section and skill order, and the letter. `confirm` terms: never in the CV or as
  experience in the letter.
- Step 6: run `check` again on the built folder; put its table in job.md "Keyword coverage" (replaces the
  hand-made list in playbook D; edit playbook D to say so) and its `ATS match` line in job.md.
- The reply block gets one line: `keywords: <ATS match N%>, critical/high x/y; confirm: <terms or ->`.
- ROUTINE.md step 5: keep the `keywords` line for the brief (next to the job's score).

## Tests (`tests/test_keywords.py`, through the `sample` / `tool` fixtures)
- Match: case, `C++`, `CI/CD`, alias, German/English alias, no partial word match ("Java" not in "JavaScript").
- Status split: cv / letter / addable / learning / no / confirm.
- Score weights; old extract message; `fact` refuses `yes` without a note; `fact` updates in place.
- Builder grounding accepts a term from a skills.md `yes` row and rejects one from a `learning` row.
- tests/test_prompt_commands.py passes with the new commands in the prompts.

## Verify
`python -m pytest tests/test_keywords.py -q`, `python -m pytest tests -q`, `python -m ruff check tools tests examples`.
CHANGELOG: **Behaviour changes** (tailor uses the tool; builder grounding reads skills.md) and **Migration** (skills.md).

## STOP conditions
- Grounding in `build_application.py` cannot take one more file without changing how other files are read.
- python-docx text of the built CV misses text the PDF has (tables, text boxes): report, don't work around.
