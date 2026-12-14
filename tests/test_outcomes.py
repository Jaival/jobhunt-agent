"""tools/outcomes.py: what came of the applications, when a review is due, and the measured change. Also the search
window that follows the gap since the last brief (search_jobs.py --days auto)."""
import datetime as dt
import json
import os
import shutil
import subprocess
import sys

import openpyxl
import pytest

from conftest import ENGINE, TOOLS

TODAY = dt.date(2026, 6, 30)
TRACKER = "tracker/Job_Application_Tracker.xlsx"


def day(offset):
    return TODAY + dt.timedelta(days=offset)


@pytest.fixture
def ws(sample):
    """The sample workspace with the template tracker and no application folders."""
    (sample / "tracker").mkdir()
    shutil.copy2(ENGINE / "templates" / "workspace" / TRACKER, sample / TRACKER)
    shutil.rmtree(sample / "applications")
    (sample / "applications" / "_sent").mkdir(parents=True)
    return sample


def add(ws, n, sent=-30, answer=None, status="Applied", **cells):
    """n tracker rows; sent and answer are days from TODAY (None: the cell stays empty)."""
    wb = openpyxl.load_workbook(ws / TRACKER)
    sheet = wb["Applications"]
    col = {c.value: i + 1 for i, c in enumerate(sheet[1])}
    first = max(r for r in range(1, sheet.max_row + 1) if sheet.cell(r, 1).value) + 1
    row = {"Status": status, "Title": "Werkstudent Marketing", "Company": "Acme GmbH", "Source": "Indeed",
           "Applied On": sent, "Response Date": answer, **{k.replace("_", " "): v for k, v in cells.items()}}
    for r in range(first, first + n):
        for name, value in {"Job ID": f"job-{r}", **row}.items():
            dated = name in ("Applied On", "Response Date", "Interview Date", "Date") and value is not None
            sheet.cell(r, col[name]).value = dt.datetime.combine(day(value), dt.time()) if dated else value
    wb.save(ws / TRACKER)


def folder(ws, name, job_md="", **ad):
    path = ws / "applications" / "_sent" / name
    path.mkdir()
    (path / "job.md").write_text(f"# Job\n{job_md}", encoding="utf-8")
    if ad:
        (path / "ad.json").write_text(json.dumps(ad), encoding="utf-8")


def write(ws, path, text=""):
    (ws / path).parent.mkdir(exist_ok=True)
    (ws / path).write_text(text, encoding="utf-8")


def run(tool, today=TODAY):
    r = tool("outcomes.py", "--today", f"{today:%Y-%m-%d}")
    assert r.returncode == 0, r.stderr
    return r.stdout


def line(out, start):
    return next(x.strip() for x in out.splitlines() if x.strip().startswith(start))


# ---------- the numbers ----------

def test_the_funnel_counts_every_row(tool, ws):
    add(ws, 6, sent=-30, answer=-20, status="Rejected")
    add(ws, 3, sent=-30, answer=-26, status="Rejected", Interview_Date=-28)     # rejected after an interview
    add(ws, 1, sent=-30, answer=-10, status="Offer")
    add(ws, 4)
    add(ws, 1, sent=None, answer=-20, status="Rejected")                         # sent date unknown
    out = run(tool)
    assert line(out, "All:") == ("All: sent 15, decided 11 (rejected 10, interview 4, offer 1), no reply 4, "
                                 "median 10 days to an answer, interview rate 36%")
    assert "1 without a sent date" in out


def test_a_group_under_10_decided_gets_no_rate(tool, ws):
    add(ws, 10, answer=-20, status="Rejected")
    add(ws, 9, answer=-20, status="Rejected", Source="StepStone")
    out = run(tool)
    assert line(out, "Indeed:").endswith("interview rate 0%")
    assert line(out, "StepStone:").endswith("too few for a rate") and "decided 9" in line(out, "StepStone:")


def test_groups_come_from_the_tracker_the_ledger_and_the_folder(tool, ws):
    folder(ws, "2026-05-30_Acme_A", role_type="Internship", german_required="C1+", language="de")
    folder(ws, "2026-05-30_Acme_B", "- **Role type:** HiWi (12 h)\n- **Source:** board (posted 20.05.2026)\n")
    add(ws, 1, sent=-30, Job_ID="2026-05-30_Acme_A", CV_Doc="applications/2026-05-30_Acme_A/cv.docx", Fit_Score=81,
        Source="Bundesagentur für Arbeit API; drafted on request", Job_URL="https://jobs.example/a", German_Required="B2")
    add(ws, 1, sent=-30, CV_Doc="applications/_sent/2026-05-30_Acme_B/cv.docx", Fit_Score=65, German_Required="b2")
    write(ws, "data/seen_jobs.csv", "key,job_id,source,company,title,url,first_seen,verdict,score,note\n"
          "acme|a,x,Arbeitsagentur,Acme,A,https://jobs.example/a,2026-05-29,applied,81,posted 2026-05-28\n")
    out = run(tool)
    for start in ("Internship:", "HiWi:", "Arbeitsagentur:", "Indeed:", "C1+:", "B2:", "de:", "unknown:", "80+:",
                  "60-69:", "0-7 days:", "8-14 days:"):
        assert line(out, start).startswith(f"{start} sent 1,"), start


def test_a_missing_folder_or_ad_json_counts_as_unknown(tool, ws):
    add(ws, 2, Source=None, Title="Marketing Specialist")
    out = run(tool)
    for part in ("German level asked", "Ad language", "Score", "Ad age when sent", "Source"):
        assert f"{part}\n  unknown: sent 2," in out, part
    assert "Role type\n  Junior: sent 2," in out     # a title without a role word counts as Junior (scope.py)


def test_an_empty_tracker_prints_zeros(tool, ws):
    out = run(tool)
    assert line(out, "All:").startswith("All: sent 0, decided 0")
    assert "REVIEW DUE" not in out


def test_it_writes_nothing(tool, ws):
    add(ws, 3)
    files = lambda: {p: p.stat().st_mtime_ns for p in ws.rglob("*")}
    before = files()
    run(tool)
    assert files() == before


# ---------- the outcome review ----------

def test_review_due_at_20_sent_without_an_interview(tool, ws):
    add(ws, 19)
    assert line(run(tool), "outcome review: not due")
    add(ws, 1)
    assert line(run(tool), "REVIEW DUE") == "REVIEW DUE 20 sent and no interview since the first application"
    add(ws, 1, sent=-40, Interview_Date=-3, status="Interview")
    assert "REVIEW DUE" not in run(tool)


def test_a_fresh_review_starts_the_count_again(tool, ws):
    add(ws, 25, answer=-12, status="Rejected")
    write(ws, "reviews/2026-06-20_outcome-review.md", "# Review\n")
    write(ws, "reviews/2026-06-29_master-cv-review.md", "# Another kind of review\n")
    assert line(run(tool), "outcome review: not due") == (
        "outcome review: not due (since 2026-06-20: 0 of 20 sent, 0 of 10 rejections)")
    add(ws, 10, sent=-30, answer=-2, status="Rejected")
    assert line(run(tool), "REVIEW DUE") == "REVIEW DUE 10 new rejections since 2026-06-20"


def test_a_rejection_after_the_review_doesnt_make_an_old_interview_new(tool, ws):
    write(ws, "reviews/2026-06-20_outcome-review.md", "# Review\n")
    add(ws, 1, sent=-40, Interview_Date=-20, answer=-5, status="Rejected")     # interview before the review
    add(ws, 20, sent=-5)
    assert line(run(tool), "REVIEW DUE") == "REVIEW DUE 20 sent and no interview since 2026-06-20"
    add(ws, 1, sent=-40, Interview_Date=-4, answer=-3, status="Rejected")      # interview after it
    assert "REVIEW DUE" not in run(tool)


# ---------- one change at a time ----------

CHANGE = """# Review

Not this one: **Change:** 2026-06-25, in running text.

## Change
**Change:** 2026-06-20, letters name one gap;
student roles first.

Check it after 20 applications.
"""


def test_before_and_after_the_newest_change(tool, ws):
    write(ws, "reviews/2026-06-01_outcome-review.md", "**Change:** 2026-06-01, an older change\n")
    write(ws, "reviews/2026-06-20_outcome-review.md", CHANGE)
    add(ws, 12, sent=-30, answer=-20, status="Rejected")
    add(ws, 1, sent=-11, Date=-12)
    add(ws, 1, sent=-10, Date=-12)                     # the day of the change, with a draft from before it
    add(ws, 18, sent=-5, Date=-5)
    out = run(tool)
    assert line(out, "Change 2026-06-20:") == "Change 2026-06-20: letters name one gap; student roles first."
    assert line(out, "before:") == "before: sent 13, decided 12, interviews 0"
    assert line(out, "after:") == "after: sent 19, decided 0, interviews 0 (1 drafted before the change)"
    assert line(out, "next change:") == "next change: wait (19 of 20 sent)"
    add(ws, 1, sent=-5, Date=-5)
    assert line(run(tool), "next change:") == "next change: possible (20 sent)"


def test_no_change_recorded(tool, ws):
    write(ws, "reviews/2026-06-20_outcome-review.md", "**Proposed change:** letters name one gap\n")
    assert line(run(tool), "Change:") == "Change: none recorded in reviews/"


# ---------- the weekly and the CV review ----------

def briefs(ws, first, last, weekly=()):
    for n in range(first, last + 1):
        write(ws, f"daily/{day(n)}.md", "No weekly review today.\n" + ("## Weekly review (KW 26)\n" if n in weekly else ""))


@pytest.mark.parametrize("weekly,due", [((-6,), "not due"), ((-7,), "due"), ((-14,), "due"), ((0,), "not due")])
def test_weekly_review_follows_the_briefs(tool, ws, weekly, due):
    """Reviewed 6 days ago: a normal week. 7 days: due again. 14: the last one was missed. 0: a repeat run."""
    briefs(ws, -20, 0, weekly)
    assert line(run(tool), "weekly review:") == f"weekly review: {due}"


def test_a_new_workspace_has_its_first_reviews_after_a_week(tool, ws):
    assert line(run(tool), "weekly review:") == "weekly review: not due"
    briefs(ws, -5, 0)
    out = run(tool)
    assert line(out, "weekly review:") == "weekly review: not due" and line(out, "CV review:") == "CV review: not due"
    briefs(ws, -6, 0)
    out = run(tool)
    assert line(out, "weekly review:") == "weekly review: due" and line(out, "CV review:") == "CV review: due"


def test_cv_review_after_13_days_or_5_rejections(tool, ws):
    briefs(ws, -20, 0)
    write(ws, "reviews/2026-06-29_outcome-review.md")             # not a CV review
    write(ws, f"reviews/{day(-13)}_master-cv-review.md")
    assert line(run(tool), "CV review:") == "CV review: not due"
    assert line(run(tool, day(1)), "CV review:") == "CV review: due"
    add(ws, 4, answer=-6, status="Rejected")
    add(ws, 1, answer=-7, status="Rejected")
    assert line(run(tool), "CV review:") == "CV review: not due"
    add(ws, 1, answer=0, status="Rejected")
    assert line(run(tool), "CV review:") == "CV review: due"
    write(ws, f"reviews/{day(0)}_master-cv-review.md")            # reviewed: the same rejections don't ask again
    assert line(run(tool, day(1)), "CV review:") == "CV review: not due"


# ---------- search_jobs.py --days auto ----------

SEARCH = r"""
import sys
sys.path.insert(0, sys.argv[1])
sys.argv = ["search_jobs.py", "--days", sys.argv[2]]
import search_jobs as s

class Resp:
    def raise_for_status(self): pass
    def json(self): return {}

def fake_get(url, params, **kw):
    print("API", params["veroeffentlichtseit"])
    return Resp()
s.requests.get = fake_get
s.search_terms = lambda: ["a"]
s.search_areas = lambda search: [{}]
s.arbeitnow = lambda since, status: []
s.watchlist = lambda since, status: []
s.time.sleep = lambda _: None
sys.exit(s.main())
"""


def search(ws, days):
    env = {**os.environ, "JOBHUNT_ROOT": str(ws), "PYTHONIOENCODING": "utf-8", "JOBHUNT_OFFLINE": "1"}
    r = subprocess.run([sys.executable, "-c", SEARCH, str(TOOLS), str(days)], cwd=ws, env=env, capture_output=True,
                       text=True, encoding="utf-8")
    assert r.returncode == 0, r.stderr
    return r.stdout


@pytest.mark.parametrize("gap,days", [(None, 3), (0, 3), (1, 3), (4, 5), (10, 11), (30, 14)])
def test_days_auto_covers_the_gap_since_the_last_full_brief(ws, gap, days):
    today = dt.date.today()
    if gap is not None:
        write(ws, f"daily/{today - dt.timedelta(days=gap)}.md", "engine 1.0.0\n\n## Decisions\n")
        write(ws, f"daily/{today}.md", "engine 1.0.0\n")
    assert f"Window: the last {days} days (since {today - dt.timedelta(days=days)})" in search(ws, "auto")


def test_days_auto_skips_a_brief_that_searched_nothing(ws):
    today = dt.date.today()
    write(ws, f"daily/{today - dt.timedelta(days=8)}.md", "engine 1.0.0\n\n## Decisions\n")
    write(ws, f"daily/{today - dt.timedelta(days=1)}.md", "# Setup needed\n")
    assert "Window: the last 9 days" in search(ws, "auto")


@pytest.mark.parametrize("days,asked", [(1, 1), (3, 7), (7, 7), (11, 14), (20, 28)])
def test_the_arbeitsagentur_gets_a_window_it_accepts(ws, days, asked):
    """Its API filters by 1, 7, 14 or 28 days and silently ignores every other number."""
    assert f"API {asked}\n" in search(ws, days)


# ---------- the prompts ----------

def test_the_routine_follows_the_tool_not_the_weekday():
    routine = (ENGINE / "ROUTINE.md").read_text(encoding="utf-8")
    step9 = routine[routine.index("\n9. "):]
    assert "`python engine/tools/outcomes.py`" in step9
    assert all(x in step9 for x in ("`weekly review: due`", "`REVIEW DUE", "`CV review: due`", "`## Weekly review`"))
    assert "Friday" not in routine and "search_jobs.py --days auto" in routine


def test_weekend_mode_runs_the_reviews_too():
    routine = (ENGINE / "ROUTINE.md").read_text(encoding="utf-8")
    weekend = next(x for x in routine.splitlines() if x.startswith("- **Weekend mode"))
    assert "step 9" in weekend
