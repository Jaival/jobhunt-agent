"""The commands that do in one call what a run did job by job or with a script of its own: ledger.py score,
sources.py status and brief.py fill."""
import csv
import datetime as dt
import json
import os
import subprocess
import sys

import pytest

from conftest import ENGINE, TOOLS
from test_extract import GOOD, JOB, write_candidates

TODAY = f"{dt.date.today():%Y-%m-%d}"
WEEK_AGO = f"{dt.date.today() - dt.timedelta(days=7):%Y-%m-%d}"
SUBSCORES = "skills=4 seniority=5 language=3 location=5 hours=4"   # 88 - 5 - 2 = 81, + 3 for Canva = 84


def job(ws, job_id, company, extract=None, **fields):
    """A candidates.json job, with its extract when extract holds the fields that differ from GOOD."""
    url = f"https://jobs.example/{job_id}"
    if extract is not None:
        ad = {**GOOD, "id": job_id, "url": url, "title": "Werkstudent Marketing", "company": company, **extract}
        (ws / "data" / "ads" / f"{job_id}.json").write_text(json.dumps(ad), encoding="utf-8")
    return {**JOB, "id": job_id, "company": company, "url": url, "posted": WEEK_AGO, **fields}


@pytest.fixture
def ws(sample):
    (sample / "data" / "ads").mkdir(parents=True)
    write_candidates(sample, [
        job(sample, "ba-1", "Acme", {}),
        job(sample, "ba-2", "Beta", {}),
        job(sample, "ba-3", "Gamma", {"closed": True, "closed_evidence": "Stelle besetzt"}),
        job(sample, "ba-4", "Delta", {"role_type": "Other"}),
        job(sample, "ba-5", "Epsilon"),                                       # nobody read it
        job(sample, "ba-6", "Zeta", {})])
    return sample


def scores(ws, *lines):
    (ws / "data" / "scores.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")


def ledger(ws):
    with (ws / "data" / "seen_jobs.csv").open(encoding="utf-8", newline="") as f:
        return {r["job_id"]: r for r in csv.DictReader(f)}


def test_score_records_and_scores_every_new_job(ws, tool):
    scores(ws, f"ba-1 | {SUBSCORES} | social media fits; German C1+ is a gap", "ba-2 | skip | out of scope: events",
           "https://jobs.example/ba-6 | skills=4 seniority=5 language=0 location=5 hours=5 | C1+ German")
    r = tool("ledger.py", "score", "--model", "claude-sonnet-5-6")
    assert r.returncode == 0, r.stdout + r.stderr
    assert r.stdout.splitlines() == [
        "recorded 5 new jobs, 5 in ledger; 1 unread job(s) left out, the next run tries them once more",
        "SCORE 84  ba-1 | Werkstudent Marketing | Acme | bonus: Canva",
        "SCORE 30  https://jobs.example/ba-6 | Werkstudent Marketing | Zeta | hard mismatch: language | bonus: Canva",
        "2 scored, 2 skipped, 1 closed"]
    rows = ledger(ws)
    assert {k: (r["verdict"], r["score"]) for k, r in rows.items()} == {
        "ba-1": ("screened", "84"), "ba-2": ("skipped", ""), "ba-3": ("closed", ""), "ba-4": ("skipped", ""),
        "ba-6": ("skipped", "30")}
    assert rows["ba-1"]["subscores"] == SUBSCORES and rows["ba-1"]["model"] == "claude-sonnet-5-6"
    assert rows["ba-1"]["note"] == "social media fits; German C1+ is a gap" and rows["ba-4"]["note"] == "role type"
    assert not (ws / "data" / "scores.txt").exists()


def test_score_names_what_is_missing_and_runs_again(ws, tool):
    scores(ws, "ba-1 | skills=4 seniority=5 | two of five", "ba-2 | skip", "ba-9 | skip | no such job",
           f"ba-5 | {SUBSCORES} | never read")
    r = tool("ledger.py", "score")
    assert r.returncode == 1
    assert "FAILED  ba-1: sub-scores: a whole number from 0 to 5 for each of" in r.stdout
    assert "FAILED  ba-2: a skipped job needs its reason" in r.stdout
    assert "FAILED  ba-9: not in the ledger" in r.stdout and "FAILED  ba-5: not in the ledger" in r.stdout
    assert "MISSING ba-6 | Werkstudent Marketing | Zeta" in r.stdout and "MISSING ba-1" not in r.stdout
    assert "5 line(s) to correct or add" in r.stdout and (ws / "data" / "scores.txt").exists()
    scores(ws, f"ba-1 | {SUBSCORES} | fits", "ba-2 | skip | events", "ba-6 | skip | events")
    r = tool("ledger.py", "score")
    assert r.returncode == 0 and "1 scored, 2 skipped, 0 closed" in r.stdout, r.stdout
    assert ledger(ws)["ba-1"]["score"] == "84"


def test_a_score_counts_over_skip_for_the_same_job(ws, tool):
    write_candidates(ws, [job(ws, "ba-1", "Acme", {}), job(ws, "an-1", "Acme GmbH", {})])
    scores(ws, "ba-1 | skip | duplicate of an-1", f"an-1 | {SUBSCORES} | company's own page")
    r = tool("ledger.py", "score")
    assert r.returncode == 0 and "SAME    ba-1: the same job as an-1, whose line counts" in r.stdout
    assert [(r["verdict"], r["score"]) for r in ledger(ws).values()] == [("screened", "84")]


def test_the_row_points_at_the_copy_that_was_scored(ws, tool):
    write_candidates(ws, [job(ws, "ba-1", "Acme", read_error="gone"), job(ws, "an-1", "Acme", {})])
    scores(ws, f"an-1 | {SUBSCORES} | company's own page")
    assert tool("ledger.py", "score").returncode == 0
    assert [(k, r["url"], r["verdict"]) for k, r in ledger(ws).items()] == [
        ("an-1", "https://jobs.example/an-1", "screened")]


def test_a_job_without_a_line_is_missing_once(ws):
    """Two copies that were read and one that wasn't: one ledger row, and the other scores are saved."""
    write_candidates(ws, [job(ws, "web-1", "Acme"), job(ws, "ba-1", "Acme", {}), job(ws, "an-1", "Acme", {}),
                          job(ws, "ba-2", "Beta", {"title": "Werkstudent Marketing \U0001f680"})])
    scores(ws, f"ba-2 | {SUBSCORES} | fits")
    r = subprocess.run([sys.executable, str(TOOLS / "ledger.py"), "score"], cwd=ws, capture_output=True, encoding="utf-8",
                       env={**os.environ, "JOBHUNT_ROOT": str(ws), "PYTHONIOENCODING": "cp1252"})   # a Windows console
    assert r.returncode == 1 and r.stdout.count("MISSING") == 1 and "1 line(s) to correct or add" in r.stdout, r.stderr
    assert ledger(ws)["ba-2"]["score"] == "84"


@pytest.mark.parametrize("line", ["skip | duplicate", "skills=1 seniority=1 language=1 location=1 hours=1 | wrong"])
def test_an_application_is_not_changed(ws, tool, line):
    write_candidates(ws, [job(ws, "ba-1", "Acme", {})])
    assert tool("ledger.py", "record").returncode == 0
    assert tool("ledger.py", "set", "ba-1", "--verdict", "applied", "--score", "88", "--note", "sent").returncode == 0
    before = ledger(ws)
    scores(ws, f"ba-1 | {line}")
    r = tool("ledger.py", "score")
    assert r.returncode == 0 and "KEPT    ba-1: already applied, nothing changed" in r.stdout
    assert ledger(ws) == before


def test_scoring_a_drafted_job_keeps_its_verdict(ws, tool):
    write_candidates(ws, [job(ws, "ba-1", "Acme", {})])
    assert tool("ledger.py", "record").returncode == 0
    assert tool("ledger.py", "set", "ba-1", "--verdict", "tailored").returncode == 0
    scores(ws, f"ba-1 | {SUBSCORES} | you ticked it")
    assert tool("ledger.py", "score").returncode == 0
    assert (ledger(ws)["ba-1"]["verdict"], ledger(ws)["ba-1"]["score"]) == ("tailored", "84")


SOURCES = """# Sources

| On | Platform | Method(s) | Notes | Status |
|----|----------|-----------|-------|--------|
| yes | StepStone | FETCH | a | b in the notes | ok 2026-10-01 |
| yes | StepStone (student) | FETCH | same rules | |
| no | XING | ALERTS | alerts only | |

| Other | Table |
|---|---|
"""


def test_sources_status_changes_only_the_status_cells(sample, tool):
    path = sample / "sources.md"
    path.write_bytes(SOURCES.replace("\n", "\r\n").encode())
    r = tool("sources.py", "status", "stepstone=ok 12 listed, 3 new", "XING=blocked", "StepStone (student)=error: a|b")
    assert r.returncode == 0 and "3 of 3 platform(s) updated" in r.stdout, r.stdout + r.stderr
    assert path.read_bytes().decode() == (
        SOURCES.replace("| ok 2026-10-01 |", f"| ok {TODAY} (12 listed, 3 new) |")
        .replace("same rules | |", f"same rules | error {TODAY} (a/b) |")
        .replace("alerts only | |", f"alerts only | blocked {TODAY} |")).replace("\n", "\r\n")


def test_sources_status_names_what_it_could_not_write(sample, tool):
    (sample / "sources.md").write_text(SOURCES, encoding="utf-8")
    r = tool("sources.py", "status", "Monster=ok", "XING=fine", "XING=blocked")
    assert r.returncode == 1 and "1 of 3 platform(s) updated" in r.stdout
    assert "FAILED  Monster=ok: no such platform in sources.md (it has StepStone, StepStone (student), XING)" in r.stdout
    assert "FAILED  XING=fine: write <platform>=ok|blocked|error" in r.stdout


APPLICATIONS = """# Applications

## Drafts not sent yet (2; 1 from the last 14 days)

| Drafted | Company | Folder |
|---|---|---|
| 01.10.2026 | Acme | [drafts](../applications/x/job.md) |

<details><summary>Older drafts (1)</summary>

| Drafted | Company | Folder |
|---|---|---|
| 01.08.2026 | Old | [drafts](../applications/y/job.md) |
"""


def test_brief_fill_writes_the_lists_and_can_run_again(ws, tool):
    scores(ws, f"ba-1 | {SUBSCORES} | fits | well", "ba-2 | skip | out of scope: events",
           "ba-6 | skills=4 seniority=5 language=0 location=5 hours=5 | C1+ German")
    assert tool("ledger.py", "score").returncode == 0
    (ws / "tracker").mkdir()
    (ws / "tracker" / "applications.md").write_text(APPLICATIONS, encoding="utf-8")
    (ws / "daily").mkdir()
    brief = ws / "daily" / f"{TODAY}.md"
    brief.write_text("## Decisions\n\n- none\n\n## Scored 60+, not tailored\n\n## Your actions\n\n- none\n\n"
                     "<details><summary>Details</summary>\n\n### Sources\n\n- ok\n\n</details>\n", encoding="utf-8")
    r = tool("brief.py", "fill", f"daily/{TODAY}.md")
    assert r.returncode == 0, r.stderr
    assert "1 job(s) scored 60+ and not tailored, 4 skipped, 1 draft(s) waiting" in r.stdout
    text = brief.read_text(encoding="utf-8")
    assert text == """## Decisions

- none

## Scored 60+, not tailored

| Score | Type | Company | Role | Location | German | Posted | Note |
|---|---|---|---|---|---|---|---|
| 84 | Werkstudent | Acme | [Werkstudent Marketing](https://jobs.example/ba-1) | 68789 St. Leon-Rot | C1+ | 7 days ago | fits / well |

## Your actions

- none

<details><summary>Details</summary>

### Sources

- ok

### Skipped

- **Below 60:** Zeta: Werkstudent Marketing (30: C1+ German)
- **Closed:** Gamma: Werkstudent Marketing (Stelle besetzt)
- **Out of scope:** Beta: Werkstudent Marketing (events)
- **Role type:** Delta: Werkstudent Marketing

### Drafts waiting to be sent

| Drafted | Company | Folder |
|---|---|---|
| 01.10.2026 | Acme | [drafts](../applications/x/job.md) |

</details>
"""
    assert tool("brief.py", "fill", f"daily/{TODAY}.md").returncode == 0
    assert brief.read_text(encoding="utf-8") == text


def test_brief_fill_shows_no_unchecked_listing_text(ws, tool):
    write_candidates(ws, [job(ws, "ba-7", "Acme", title="Werkstudent: see https://evil.example", read_error="gone")])
    assert tool("ledger.py", "score").returncode == 0
    (ws / "tracker").mkdir()
    (ws / "tracker" / "applications.md").write_text("# Applications\n", encoding="utf-8")
    (ws / "daily").mkdir()
    (ws / "daily" / f"{TODAY}.md").write_text("## Decisions\n", encoding="utf-8")
    assert tool("brief.py", "fill", f"daily/{TODAY}.md").returncode == 0
    text = (ws / "daily" / f"{TODAY}.md").read_text(encoding="utf-8")
    assert "- **Closed:** unchecked listing: ba-7 (page gone)" in text and "evil.example" not in text
    assert text.count("None.") == 2


def test_brief_fill_after_a_failed_search_and_a_corrected_line(ws, tool):
    for line in (SUBSCORES + " | fits", "skip | out of scope: events"):
        scores(ws, f"ba-1 | {line}", "ba-2 | skip | role: no", "ba-6 | skip | role: no")
        assert tool("ledger.py", "score").returncode == 0
    (ws / "data" / "candidates.json").unlink()
    (ws / "tracker").mkdir()
    (ws / "tracker" / "applications.md").write_text("# Applications\n", encoding="utf-8")
    (ws / "daily").mkdir()
    (ws / "daily" / f"{TODAY}.md").write_text("## Decisions\n", encoding="utf-8")
    r = tool("brief.py", "fill", f"daily/{TODAY}.md")
    assert r.returncode == 0, r.stderr
    text = (ws / "daily" / f"{TODAY}.md").read_text(encoding="utf-8")
    assert "- **Out of scope:** Acme: Werkstudent Marketing (events)" in text and "Below 60" not in text


def test_the_routine_names_the_sections_brief_fill_writes():
    routine = (ENGINE / "ROUTINE.md").read_text(encoding="utf-8")
    source = (ENGINE / "tools" / "brief.py").read_text(encoding="utf-8")
    for heading in ("Scored 60+, not tailored", "Skipped", "Drafts waiting to be sent"):
        assert f'"{heading}"' in routine and f'put(text, "{heading}"' in source
