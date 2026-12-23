# Plan 017: One bad Arbeitnow page no longer drops the source; the watchlist parsers get tests

> **Executor instructions**: Follow this plan step by step. Run every
> verification command and confirm the expected result before moving to the
> next step. If anything in the "STOP conditions" section occurs, stop and
> report — do not improvise. When done, update the status row for this plan
> in `plans/README.md` — unless a reviewer dispatched you and told you they
> maintain the index.
>
> **Drift check (run first)**: `git diff --stat c4b6e05..HEAD -- tools/search_jobs.py tests/test_search_jobs.py`
> Plan 001 changes `main()` of `tools/search_jobs.py` and the `run()` helper of the test file; that is expected.
> If `arbeitnow()` or `watchlist()` changed, compare the excerpts below against the live code; on a mismatch, STOP.

## Status

- **Priority**: P2
- **Effort**: M
- **Risk**: LOW
- **Depends on**: none (independent of 001; expect a small merge conflict in `tests/test_search_jobs.py`)
- **Category**: bug / tests
- **Planned at**: commit `c4b6e05`, 2026-11-11

## Why this matters

`tools/search_jobs.py` fetches jobs from three API sources every run.

1. **Arbeitnow**: the function reads up to 7 pages. An HTTP error, a non-JSON answer or one item without
   `created_at` on any page raises. `main()` catches it and drops **all** Arbeitnow jobs of the run, also the
   pages already read. There is no `raise_for_status()`, so an error page shows up as a JSON error.
2. **Silent cap**: when page 7 still holds jobs inside the time window, older jobs are left out and nothing
   says so (the Arbeitsagentur search warns "page limit" in the same case).
3. **Watchlist parsers** (Personio XML, Ashby, Greenhouse, Lever) have no tests. A changed API field loses a
   company without a failing test.

## Current state

`tools/search_jobs.py`, lines 160-216:

```python
def arbeitnow(since, status):
    out, cutoff = [], dt.datetime.fromisoformat(since).timestamp()
    for page in range(1, 8):
        data = requests.get(ARBEITNOW, params={"page": page}, headers=UA, timeout=30).json().get("data", [])
        status["fetched"] = status.get("fetched", 0) + len(data)
        for x in data:
            if x["created_at"] < cutoff or not x["url"].startswith("https://www.arbeitnow.com/"):
                continue
            text = html.unescape(re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", x.get("description", ""))))
            out.append(dict(id=f"an-{x['slug']}", source="Arbeitnow", title=x["title"], company=x["company_name"],
                            location=x.get("location", ""), remote=x.get("remote"),
                            posted=f"{dt.date.fromtimestamp(x['created_at']):%Y-%m-%d}", url=x["url"], text=text))
        if not data or min(x["created_at"] for x in data) < cutoff:
            break
        time.sleep(1)
    return out
```

`watchlist(since, status)` reads `companies.md` table rows (`cells[1]` = company, `cells[4]` = endpoint URL),
and per URL kind builds jobs:

- Personio (`"personio" in url and url.endswith("/xml")`): XML `<position>` with `id`, `name`, `office`,
  `createdAt` → id `personio-<id>`, url `<endpoint without /xml>/job/<id>`.
- Ashby (`api.ashbyhq.com`): JSON `{"jobs": [{id, title, location, publishedAt, jobUrl}]}` → id `ashby-<id>`.
- Greenhouse (`greenhouse.io`): JSON `{"jobs": [{id, title, location: {name}, updated_at, absolute_url}]}` →
  id `gh-<id>`.
- Lever (`api.lever.co`): JSON list `[{id, text, categories: {location}, createdAt (ms), hostedUrl}]` → id
  `lever-<id>`.

One company's error sets `status[company] = f"error: {e}"` and the loop goes on. Jobs older than `since` are
dropped (`posted >= since`), jobs without a date are kept.

`main()` prints per source: every status key except `errors` and `page_limit` as `key value`, then
`, N errors` when `status["errors"]` is a non-empty list.

`tests/test_search_jobs.py` runs `search_jobs.main()` in a subprocess with a `SCRIPT` string that stubs
`s.arbeitsagentur`, `s.arbeitnow`, `s.watchlist` and `s.requests.get`, in a copy of the sample workspace
(fixture `sample`). Read its top 50 lines for the pattern.

## Commands you will need

| Purpose | Command | Expected on success |
|---|---|---|
| Narrow | `python -m pytest tests/test_search_jobs.py tests/test_search_sources.py -q` | all pass |
| Full suite | `python -m pytest tests -q` | 0 failed |

Run from the repo root with env `JOBHUNT_OFFLINE=1` and `PYTHONIOENCODING=utf-8`.

## Scope

**In scope**: `tools/search_jobs.py` (`arbeitnow` only), new `tests/test_search_sources.py`, `CHANGELOG.md`.

**Out of scope**: `watchlist()` code (tests only; if a parser test finds a defect, report it, do not fix it);
`main()`; the Arbeitsagentur functions; more pages for Arbeitnow.

## Git workflow

- Branch `imp-017-search-sources` from `next`, PR into `next`.
- Commit message: `Keep the Arbeitnow pages already read when one page fails`.
- Do NOT push or open a PR unless the operator instructed it.

## Steps

### Step 1: A test harness for the source functions

`search_jobs.py` reads config at import (`JOBHUNT_ROOT`), so call the functions in a subprocess, like the
existing tests. Create `tests/test_search_sources.py`:

```python
"""search_jobs.py sources with requests stubbed: Arbeitnow paging and errors, the four watchlist parsers."""
import json
import os
import subprocess
import sys

from conftest import TOOLS

# argv: tools dir, function name, JSON {"since": "YYYY-MM-DD", "replies": {url fragment: reply}}; a reply is
# {"json": ...}, {"xml": "<...>"}, {"status": 500} or {"down": true}; for Arbeitnow the key is "page=<n>".
SCRIPT = r"""
import json, sys
sys.path.insert(0, sys.argv[1])
spec = json.loads(sys.argv[3])
sys.argv = ["search_jobs.py"]
import requests, search_jobs as s

class Resp:
    def __init__(self, r): self.r = r; self.content = (r.get("xml") or "").encode()
    def raise_for_status(self):
        if self.r.get("status", 200) >= 400: raise requests.HTTPError(f"{self.r['status']} Server Error")
    def json(self):
        if "json" not in self.r: raise ValueError("Expecting value: line 1 column 1 (char 0)")
        return self.r["json"]

def fake_get(url, params=None, **kw):
    key = f"page={params['page']}" if params and "page" in params else url
    r = next((v for k, v in spec["replies"].items() if k in key), {"status": 404})
    if r.get("down"): raise requests.ConnectionError("down")
    return Resp(r)
s.requests.get = fake_get
s.time.sleep = lambda _: None
status = {}
jobs = getattr(s, sys.argv[2])(spec["since"], status)
print(json.dumps({"jobs": jobs, "status": status}))
"""


def call(sample, fn, since, replies):
    env = {**os.environ, "JOBHUNT_ROOT": str(sample), "PYTHONIOENCODING": "utf-8", "JOBHUNT_OFFLINE": "1"}
    r = subprocess.run([sys.executable, "-c", SCRIPT, str(TOOLS), fn, json.dumps({"since": since, "replies": replies})],
                       cwd=sample, env=env, capture_output=True, text=True, encoding="utf-8")
    assert r.returncode == 0, r.stderr
    out = json.loads(r.stdout.strip().splitlines()[-1])
    return out["jobs"], out["status"]
```

Helper for Arbeitnow items (timestamps: `NEW = 4102444800` is 2100-01-01, `OLD = 946684800` is 2000-01-01; use
`since="2099-01-01"`):

```python
def an(slug, created):
    return {"slug": slug, "title": f"Werkstudent {slug}", "company_name": "Acme", "location": "Mannheim",
            "remote": False, "created_at": created, "url": f"https://www.arbeitnow.com/jobs/{slug}",
            "description": "<p>Text</p>"}
```

### Step 2: Failing Arbeitnow tests

```python
def test_arbeitnow_stops_at_the_first_page_with_old_jobs(sample):
    jobs, status = call(sample, "arbeitnow", "2099-01-01",
                        {"page=1": {"json": {"data": [an("a", NEW), an("b", NEW)]}},
                         "page=2": {"json": {"data": [an("c", NEW), an("d", OLD)]}},
                         "page=3": {"json": {"data": [an("e", NEW)]}}})
    assert [j["id"] for j in jobs] == ["an-a", "an-b", "an-c"] and status["fetched"] == 4


def test_a_failed_arbeitnow_page_keeps_the_pages_already_read(sample):
    for bad in ({"status": 500}, {"down": True}, {"json": {"data": [{"slug": "x"}]}}, {"xml": "<html>"}):
        jobs, status = call(sample, "arbeitnow", "2099-01-01",
                            {"page=1": {"json": {"data": [an("a", NEW)]}}, "page=2": bad})
        assert [j["id"] for j in jobs] == ["an-a"], bad
        assert len(status["errors"]) == 1 and status["errors"][0].startswith("page 2:"), bad


def test_arbeitnow_says_when_the_page_cap_cut_the_window(sample):
    replies = {f"page={n}": {"json": {"data": [an(f"j{n}", NEW)]}} for n in range(1, 8)}
    jobs, status = call(sample, "arbeitnow", "2099-01-01", replies)
    assert len(jobs) == 7 and "7 pages" in status["warning"]
    jobs, status = call(sample, "arbeitnow", "2099-01-01", {"page=1": {"json": {"data": [an("a", NEW), an("b", OLD)]}}})
    assert "warning" not in status
```

**Verify**: `python -m pytest tests/test_search_sources.py -q` → the first test passes, the other two FAIL.

### Step 3: Fix `arbeitnow`

```python
ARBEITNOW_PAGES = 7


def arbeitnow(since, status):
    """Arbeitnow's job board, newest first, up to ARBEITNOW_PAGES pages. A page that fails (HTTP error, not
    JSON, an item without its fields) ends the search and keeps the pages already read; the error goes to
    status["errors"]. A full last page inside the window is reported as status["warning"]."""
    out, cutoff = [], dt.datetime.fromisoformat(since).timestamp()
    for page in range(1, ARBEITNOW_PAGES + 1):
        try:
            r = requests.get(ARBEITNOW, params={"page": page}, headers=UA, timeout=30)
            r.raise_for_status()
            data = r.json().get("data", [])
            found = []
            for x in data:
                if x["created_at"] < cutoff or not x["url"].startswith("https://www.arbeitnow.com/"):
                    continue
                text = html.unescape(re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", x.get("description", ""))))
                found.append(dict(id=f"an-{x['slug']}", source="Arbeitnow", title=x["title"], company=x["company_name"],
                                  location=x.get("location", ""), remote=x.get("remote"),
                                  posted=f"{dt.date.fromtimestamp(x['created_at']):%Y-%m-%d}", url=x["url"], text=text))
            done = not data or min(x["created_at"] for x in data) < cutoff
        except Exception as e:  # keep the pages already read; report in the status line
            status.setdefault("errors", []).append(f"page {page}: {type(e).__name__}: {e}")
            return out
        status["fetched"] = status.get("fetched", 0) + len(data)
        out += found
        if done:
            return out
        time.sleep(1)
    status["warning"] = f"stopped after {ARBEITNOW_PAGES} pages, older jobs in the window were left out: run more often"
    return out
```

`main()` needs no change: it prints `warning <text>` with the other status keys and `, 1 errors` for the list.

The stub `Resp` in the test has no `.json()` failure for `{"xml": ...}` other than `ValueError`: that is the
"not JSON" case.

**Verify**: `python -m pytest tests/test_search_sources.py tests/test_search_jobs.py -q` → all pass.

### Step 4: Watchlist parser tests (no code change)

`watchlist` reads `<workspace>/companies.md`. In each test, overwrite the sample's `companies.md` with a table
whose rows have the endpoint in the 4th cell, in the same column layout as
`templates/workspace/companies.md` (read it first; `cells[1]` is the company and `cells[4]` the endpoint after
`line.split("|")`). Use `since="2026-01-01"`.

One test per parser, each with one new job, one old job (dropped) and, where the format allows a missing date,
one job without a date (kept):

- Personio: endpoint `https://acme.jobs.personio.de/xml`, reply
  `{"xml": "<workzag-jobs><position><id>7</id><name>Werkstudent A</name><office>Mannheim</office><createdAt>2026-05-01T10:00:00+00:00</createdAt></position>...</workzag-jobs>"}`.
  Expect id `personio-7`, url `https://acme.jobs.personio.de/job/7`, posted `2026-05-01`, `status["Acme"] == "ok"`.
- Ashby: endpoint `https://api.ashbyhq.com/posting-api/job-board/acme`, reply
  `{"json": {"jobs": [{"id": "a1", "title": "...", "location": "Berlin", "publishedAt": "2026-05-01T00:00:00Z", "jobUrl": "https://jobs.ashbyhq.com/acme/a1"}]}}`.
- Greenhouse: endpoint `https://boards-api.greenhouse.io/v1/boards/acme/jobs`, reply
  `{"json": {"jobs": [{"id": 5, "title": "...", "location": {"name": "Berlin"}, "updated_at": "2026-05-01T00:00:00Z", "absolute_url": "https://boards.greenhouse.io/acme/jobs/5"}]}}`.
- Lever: endpoint `https://api.lever.co/v0/postings/acme?mode=json`, reply
  `{"json": [{"id": "l1", "text": "...", "categories": {"location": "Berlin"}, "createdAt": 1777593600000, "hostedUrl": "https://jobs.lever.co/acme/l1"}]}`
  (1777593600000 ms = 2026-05-01 UTC; assert `posted` starts with `2026-0` to be safe against time zones).

One more test: two companies, the first endpoint replies `{"status": 500}`, the second is fine. Expect the
second company's job, `status[first].startswith("error")`, `status[second] == "ok"`.

**Verify**: `python -m pytest tests/test_search_sources.py -q` → all pass. If a parser test fails because the
parser is wrong (not the test), mark it `@pytest.mark.xfail(reason="...", strict=True)`, and report it.

### Step 5: Changelog

`CHANGELOG.md` under `## [Unreleased]` → `### Fixed`:

```
- One failed Arbeitnow page (an error page, a changed field) dropped every Arbeitnow job of the run. The pages
  already read are now kept and the error is counted in the source line. The search also says when its 7-page
  limit left out older jobs.
```

**Verify**: `python -m pytest tests -q` → 0 failed.

## Test plan

- New `tests/test_search_sources.py`: 3 Arbeitnow tests, 4 parser tests, 1 watchlist-error test.

## Done criteria

- [ ] `python -m pytest tests -q` exits 0
- [ ] `grep -n "raise_for_status" tools/search_jobs.py` → 3 matches (was 2)
- [ ] `grep -n "ARBEITNOW_PAGES" tools/search_jobs.py` → at least 3 matches
- [ ] `git status --short` lists only the in-scope files and `plans/README.md`

## STOP conditions

- `arbeitnow()` or `watchlist()` differ from the excerpts.
- The sample workspace's `companies.md` layout does not put the endpoint in `cells[4]`.
- A test of `tests/test_search_jobs.py` fails after step 3.

## Maintenance notes

- `watchlist()` has no `raise_for_status()` either; an error page becomes a JSON/XML parse error in
  `status[company]`. That is visible, so it was left.
- The parser tests pin field names of four external APIs as the code reads them today, not as the APIs are
  documented. When an API changes, update the fixture and the parser together.
