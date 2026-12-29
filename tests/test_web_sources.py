"""search_jobs.py's listing pages (search.web, search.web_careers) with obscura's link dump stubbed."""
import json
import os
import subprocess
import sys

import yaml

from conftest import TOOLS

# argv: tools dir, JSON {"since", "pages": {page URL: [[link, text], ...]}}; a page not listed fails like a timeout.
SCRIPT = r"""
import json, sys
sys.path.insert(0, sys.argv[1])
spec = json.loads(sys.argv[2])
sys.argv = ["search_jobs.py"]
import search_jobs as s

def dump(url):
    if url not in spec["pages"]:
        raise RuntimeError("obscura exit code 1")
    return spec["pages"][url]
s.dump_links = dump
s.time.sleep = lambda _: None
status = {}
jobs = s.web(spec["since"], status)
print(json.dumps({"jobs": jobs, "status": status}))
"""

STEPSTONE = "https://www.stepstone.de/jobs/werkstudent-marketing"
STELLENWERK = "https://www.stellenwerk.de/mainz?search=marketing"
GTJ = "https://germantechjobs.de/jobs/DevOps/all"
CAREERS = "https://careers.acme.example/jobs"
STEPSTONE_JOB = "https://www.stepstone.de/stellenangebote--Werkstudent-Marketing-Koeln-Acme-GmbH--14866475-inline.html"


def configure(root, **search):
    path = root / "config.yaml"
    cfg = yaml.safe_load(path.read_text(encoding="utf-8"))
    cfg["search"] = {**(cfg.get("search") or {}), **search}
    path.write_text(yaml.safe_dump(cfg, allow_unicode=True), encoding="utf-8")


def script(sample, code, *args):
    env = {**os.environ, "JOBHUNT_ROOT": str(sample), "PYTHONIOENCODING": "utf-8", "JOBHUNT_OFFLINE": "1"}
    r = subprocess.run([sys.executable, "-c", code, str(TOOLS), *args], cwd=sample, env=env, capture_output=True,
                       text=True, encoding="utf-8")
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout.strip().splitlines()[-1])


def listed(sample, pages, since="2000-01-01"):
    out = script(sample, SCRIPT, json.dumps({"since": since, "pages": pages}))
    return out["jobs"], out["status"]


def test_each_board_keeps_only_its_job_links(sample):
    configure(sample, web=[STEPSTONE, STELLENWERK, GTJ])
    jobs, status = listed(sample, {
        STEPSTONE: [["https://www.stepstone.de/candidate/register", "Login"],
                    [STEPSTONE_JOB + "?sid=1", "Werkstudent Marketing (m/w/d)"],
                    ["https://evil.example/stellenangebote--x--1-inline.html", "Werkstudent Marketing"]],
        STELLENWERK: [["https://www.stellenwerk.de/mainz/events", "Veranstaltungen"],
                      ["https://www.stellenwerk.de/mainz/werkstudent-marketing-261105-279554",
                       "Werkstudent Marketing (m/w/d)  Acme GmbH·Raum Mainz  vor 7 Tagen"]],
        GTJ: [["https://germantechjobs.de/jobs/Data/all", "Data"],
              ["https://germantechjobs.de/jobs/Acme-GmbH-Werkstudent-IT?utm_source=mygoogle_table_results",
               "Werkstudent IT"],
              ["https://germantechjobs.de/jobs/Acme-GmbH-Werkstudent-IT", "Acme GmbHSome Street 1, Worms"]],
    })
    assert [(j["source"], j["title"], j["company"], j["url"]) for j in jobs] == [
        ("StepStone", "Werkstudent Marketing (m/w/d)", "", STEPSTONE_JOB),
        ("Stellenwerk", "Werkstudent Marketing (m/w/d)", "Acme GmbH",
         "https://www.stellenwerk.de/mainz/werkstudent-marketing-261105-279554"),
        ("GermanTechJobs", "Werkstudent IT", "", "https://germantechjobs.de/jobs/Acme-GmbH-Werkstudent-IT"),
    ]
    assert jobs[1]["posted"] == "2026-11-05" and all(j["web"] and j["id"].startswith("web-") for j in jobs)
    assert status == {"StepStone": "1 jobs", "Stellenwerk": "1 jobs", "GermanTechJobs": "1 jobs"}


def test_a_blocked_or_failing_page_is_that_boards_error(sample):
    configure(sample, web=[STEPSTONE, STELLENWERK, GTJ])
    jobs, status = listed(sample, {
        STEPSTONE: [["https://www.stepstone.de/", "Just a moment..."]],  # a bot check: links, but no job
        GTJ: [["https://germantechjobs.de/jobs/A-GmbH-Werkstudent?utm_source=mygoogle_table_results", "Werkstudent"]],
    })
    assert [j["source"] for j in jobs] == ["GermanTechJobs"]
    assert status["StepStone"].startswith("error: blocked or empty")
    assert status["Stellenwerk"].startswith("error: obscura exit code")


def test_careers_pages_without_an_endpoint_keep_links_with_titles_in_scope(sample):
    configure(sample, web_careers=True)
    (sample / "companies.md").write_text(
        "| Company | Careers page | ATS | Endpoint | Last checked |\n|---|---|---|---|---|\n"
        "| Acme | careers.acme.example/jobs | | | 2026-01-01 |\n"
        "| DeepL | jobs.ashbyhq.com/deepl | Ashby | https://api.ashbyhq.com/posting-api/job-board/deepl | |\n"
        "| No page | | | | |\n", encoding="utf-8")
    jobs, status = listed(sample, {CAREERS: [
        [CAREERS, "Werkstudent Marketing"],
        ["https://careers.acme.example/about", "About us"],
        ["https://other.example/jobs/1", "Werkstudent Marketing"],
        ["https://careers.acme.example/jobs/view?id=7#apply", "Werkstudent Marketing"],
    ]})
    assert [(j["source"], j["company"], j["url"]) for j in jobs] == [
        ("Careers (Acme)", "Acme", "https://careers.acme.example/jobs/view?id=7")]
    assert status == {"Acme": "1 jobs"}


def refusal(sample, url):
    configure(sample, web=[url])
    return script(sample, "import json,sys; sys.path.insert(0, sys.argv[1]); import search_jobs as s\n"
                          "try: print(json.dumps([p[1] for p in s.web_pages()]))\n"
                          "except ValueError as e: print(json.dumps(str(e)))")


def test_a_page_that_is_no_known_board_is_refused(sample):
    r = refusal(sample, "https://www.linkedin.com/jobs/search?keywords=x")
    assert "linkedin.com" in r and "isn't an https page of" in r


def test_a_stepstone_query_that_robots_txt_disallows_is_refused(sample):
    assert "robots.txt" in refusal(sample, STEPSTONE + "?ag=age_7")
    allowed = "https://www.stepstone.de/jobs/werkstudent-marketing?q=marketing"
    assert refusal(sample, allowed) == [allowed]


def test_only_a_program_called_obscura_is_started(tmp_path):
    sys.path.insert(0, str(TOOLS))
    from scope import obscura_path
    for name in ("obscura.exe", "other.exe"):
        (tmp_path / name).write_text("", encoding="utf-8")
    assert obscura_path({"obscura": str(tmp_path / "obscura.exe")}).endswith("obscura.exe")
    for bad in (str(tmp_path / "other.exe"), "obscura.exe", str(tmp_path / "missing" / "obscura")):
        try:
            obscura_path({"obscura": bad})
        except ValueError:
            continue
        raise AssertionError(bad)


def test_a_board_job_already_in_the_ledger_shows_once_the_reader_names_the_company(sample, tool):
    (sample / "data").mkdir(exist_ok=True)
    assert tool("ledger.py", "set", "nothing", "--verdict", "applied").returncode != 0  # no row yet
    code = r"""
import json, sys
sys.path.insert(0, sys.argv[1])
import extract, ledger
idx = ledger.Index(ledger.load())
idx.add(company="Acme GmbH", title="Werkstudent Marketing", url="https://acme.example/1", verdict="applied")
idx.add(company="", title="Werkstudent Sales", url="https://acme.example/2", verdict="screened")
ledger.save(idx.rows)
job = dict(id="web-1", source="StepStone", title="Werkstudent Marketing (m/w/d)", company="", location="",
           posted="", url="https://www.stepstone.de/x", seen=False, web=True)
cands = {"jobs": [job]}
extract.ads_dir().mkdir(parents=True, exist_ok=True)
line = extract.store({"id": "web-1", "company": "Acme", "location": "Mainz", "role_type": "Werkstudent",
                      "german_required": "B2", "closed": False, "requirements": [], "injection_text": []}, cands)
again = ledger.Index(ledger.load()).find("", "Werkstudent Sales", "https://other.example/3")
print(json.dumps({"job": job, "line": line, "title_only": bool(again)}))
"""
    out = script(sample, code)
    assert out["job"]["seen"] and out["job"]["company"] == "Acme" and "already seen" in out["line"]
    assert out["title_only"] is False  # an equal title without a company is another job
