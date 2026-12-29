# Plan 001: A job added with `extract.py add` survives the next search

> **Executor instructions**: Follow this plan step by step. Run every
> verification command and confirm the expected result before moving to the
> next step. If anything in the "STOP conditions" section occurs, stop and
> report — do not improvise. When done, update the status row for this plan
> in `plans/README.md` — unless a reviewer dispatched you and told you they
> maintain the index.
>
> **Drift check (run first)**: `git diff --stat c4b6e05..HEAD -- tools/search_jobs.py tools/extract.py tests/test_search_jobs.py`
> If any in-scope file changed since this plan was written, compare the
> "Current state" excerpts against the live code before proceeding; on a
> mismatch, treat it as a STOP condition.

## Status

- **Priority**: P1
- **Effort**: S
- **Risk**: LOW
- **Depends on**: none
- **Category**: bug
- **Planned at**: commit `c4b6e05`, 2026-11-10

## Why this matters

The daily routine (`ROUTINE.md`) lets the candidate tick a box "tailor this job" in yesterday's brief.
In step 1 of the next run the model runs `python engine/tools/extract.py add <url>`, which appends the job
to `data/candidates.json` with `source: "manual"`. In step 2 the model runs `python engine/tools/search_jobs.py`,
which writes `data/candidates.json` from scratch with only the jobs the search found. The manual job is gone:
`extract.py pending` never lists it, the ad reader never reads it, `ledger.py record` never records it, and the
job the candidate explicitly asked for is not tailored. After this plan, `search_jobs.py` carries manual jobs
over until the ledger knows them.

## Current state

- `tools/search_jobs.py` — the API search. `main()` builds `jobs` only from this run's results and calls `write()`.
- `tools/extract.py` — `cmd_add` appends a manual job to `data/candidates.json`; `load_candidates()` reads the file.
- `tools/ledger.py` — `Index` has dicts `by_url` and `by_id` (ledger rows by job URL and by job id).
- `tests/test_search_jobs.py` — runs `search_jobs.main()` in a subprocess with the sources stubbed.

`tools/search_jobs.py:150-157` (the writer; replaces the whole file):

```python
def write(jobs, status, since):
    for j in jobs:  # ad texts to data/ads/<id>.txt, so reading candidates.json never shows one
        if "text" in j:
            path = ROOT / "data" / "ads" / f"{extract.file_stem(j['id'])}.txt"
            atomic.write_text(path, j.pop("text"))
            j["ad_file"] = path.relative_to(ROOT).as_posix()
    atomic.write_text(OUT, json.dumps({"generated": dt.datetime.now().isoformat(timespec="minutes"), "since": since,
                                       "status": status, "jobs": jobs}, ensure_ascii=False, indent=1))
```

`tools/search_jobs.py:239-257` (inside `main()`; `found` is the list of this run's API results):

```python
    idx = ledger.Index(ledger.load())
    seen_keys, jobs = set(), []
    for j in found:
        if not in_scope(j["title"]) or not REGION.keep(j):
            continue
        key = ledger.make_key(j["company"], j["title"])
        if key in seen_keys:  # same job on several sources this run
            continue
        seen_keys.add(key)
        hit = idx.find(j["company"], j["title"], j["url"], j["id"])
        j.update(role_type=role_type(j["title"]), key=key,
                 seen=bool(hit), seen_as=f"{hit['first_seen']} {hit['verdict']} {hit['score']}".strip() if hit else "")
        jobs.append(j)

    new = [j for j in jobs if not j["seen"]]
    write(jobs, status, since)  # before the details, so a crash there can't lose the search
    if a.details:
        fetch_details(new, status["Arbeitsagentur"])
        write(jobs, status, since)
```

`tools/extract.py:326-329` (how a manual job looks when `cmd_add` creates it):

```python
        job = dict(id=job_id, source="manual", title="", company="", location="", posted="", url=a.url, role_type="",
                   key="", seen=False, seen_as="")
        cands["jobs"].append(job)
        write_candidates(cands)
```

`tools/extract.py:218-222`:

```python
def load_candidates():
    import ledger
    if not ledger.CANDIDATES.exists():
        return {"generated": "", "since": "", "status": {}, "jobs": []}
    return json.loads(ledger.CANDIDATES.read_text(encoding="utf-8"))
```

Conventions: short functions, a one-line comment only where the reason is not obvious, no new try/except.
`search_jobs.py` already imports `extract` and `ledger`.

## Commands you will need

| Purpose | Command | Expected on success |
|---|---|---|
| Install (once) | `python -m pip install -r requirements-dev.txt` | exit 0 |
| One test file | `python -m pytest tests/test_search_jobs.py -q` | all pass |
| Full suite | `python -m pytest tests -q` | 584 passed, 1 skipped, plus the new tests; about 2 minutes |

Run all commands from the repo root. Set `JOBHUNT_OFFLINE=1` and `PYTHONIOENCODING=utf-8` in the environment first.

## Scope

**In scope** (the only files you should modify):
- `tools/search_jobs.py`
- `tests/test_search_jobs.py`
- `CHANGELOG.md` (one line under `## [Unreleased]`)

**Out of scope** (do NOT touch):
- `tools/extract.py` — `cmd_add` is correct; the loss happens in `search_jobs.py`.
- `ROUTINE.md` — do not change the order of the steps to work around the bug.
- Jobs with any other `source` (leads from `extract.py save`): they are re-listed by the ad reader each run.

## Git workflow

- Branch from `next`: `imp-001-keep-manual-candidates`.
- One commit. Message style of this repo is a plain imperative sentence, for example
  `Read replies to applications through the ad reader`. Suggested: `Search keeps jobs added with extract.py add`.
- Do NOT push or open a PR unless the operator instructed it.

## Steps

### Step 1: Write the failing test

In `tests/test_search_jobs.py`, add a test after `test_details_failure_keeps_candidates`. It must:

1. Run `extract.py add` for a URL with the `runner` helper from `conftest.py`
   (`from conftest import TOOLS, runner`, then `runner(sample)("extract.py", "add", URL)`), with
   `URL = "https://jobs.example/acme/manual-job"`. Assert return code 0.
2. Call the existing `run(sample, {"1": "ok"})` helper of this test file (it runs the stubbed search).
3. Read `sample / "data" / "candidates.json"` and assert that a job with `"source": "manual"` and `"url": URL`
   is in `jobs`, and that the search's own job (`ref` "1") is also there.

Note: the existing `run()` helper returns `{j["ref"]: j for j in data["jobs"]}`, and a manual job has no `ref`
key. Do not use that return value for the manual job; read the JSON file directly in the new test. Change the
helper's dict to `{j.get("ref", j["id"]): j for j in data["jobs"]}` so it does not raise `KeyError`.

Add a second test: after the manual job is in the ledger, the search drops it. Steps: `extract.py add URL`;
write the ledger row with `runner(sample)("ledger.py", "record", "--model", "m")` (this records every job in
`candidates.json`); run the stubbed search; assert no job with `url == URL` is left in `candidates.json`.

**Verify**: `python -m pytest tests/test_search_jobs.py -q` → the first new test FAILS (manual job missing), the
second passes or fails; all older tests pass.

### Step 2: Carry manual jobs over in `search_jobs.py`

In `main()`, directly after the `for j in found:` loop and before `new = [j for j in jobs if not j["seen"]]`, add:

```python
    # jobs the candidate added by link (extract.py add) stay until the ledger has them
    have = {j["id"] for j in jobs} | {j["url"] for j in jobs}
    for j in extract.load_candidates()["jobs"]:
        if (j.get("source") == "manual" and j["id"] not in have and j["url"] not in have
                and j["url"] not in idx.by_url and j["id"] not in idx.by_id):
            j.pop("read_error", None)   # like a searched job, it is tried again each run
            jobs.append(j)
```

Do not change `write()`. Do not change the `In scope: N (...)` print line.

**Verify**: `python -m pytest tests/test_search_jobs.py -q` → all pass, including both new tests.

### Step 3: Changelog line

In `CHANGELOG.md`, under `## [Unreleased]`, add a `### Fixed` heading after the existing
`### Behaviour changes` block (if `### Fixed` is not there yet) with this entry:

```
- A job you ticked as "tailor" in the brief (or added with `extract.py add`) was dropped from
  data/candidates.json by the next search, so it was never read or tailored. The search now keeps such jobs
  until the ledger has them.
```

**Verify**: `python -m pytest tests -q` → 0 failed.

## Test plan

- 2 new tests in `tests/test_search_jobs.py` (step 1): manual job survives a search; manual job leaves once the
  ledger has it.
- Pattern: `test_details_failure_keeps_candidates` in the same file.

## Done criteria

- [ ] `python -m pytest tests -q` exits 0; 2 new tests in `tests/test_search_jobs.py` pass
- [ ] `grep -n "source\") == \"manual\"" tools/search_jobs.py` returns 1 match
- [ ] `git status --short` lists only `tools/search_jobs.py`, `tests/test_search_jobs.py`, `CHANGELOG.md`, `plans/README.md`
- [ ] `plans/README.md` status row updated

## STOP conditions

- The code at `tools/search_jobs.py:239-257` or `tools/extract.py:326-329` does not match the excerpts.
- `ledger.Index` has no `by_url` or `by_id` attribute.
- `ledger.py record` does not add the manual job (second test cannot be set up as described).
- A verification fails twice after a reasonable fix attempt.

## Maintenance notes

- A manual job whose ad can never be read stays in `candidates.json` and is retried every run. This is the same
  behaviour as an unreadable searched job. If it becomes noise, add an age limit; this plan does not.
- If `extract.py add` ever changes the `source` value, this carry-over stops working: the test in step 1 catches it.
- Reviewer: check that searched jobs still win over a manual entry with the same id or URL.
