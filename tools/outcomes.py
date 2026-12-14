"""What came of the sent applications, and which reviews are due. Reads only, writes nothing.

From the tracker (one row per sent application), the ledger and each application folder (ad.json, job.md):
- counts for all applications and per group (role type, source, German level asked, ad language, score, ad age when
  sent). Decided = the employer answered. A group with fewer than 10 decided applications prints "too few for a rate".
  What isn't known (no ad.json, no sent date) counts as "unknown".
- the newest `**Change:** <date>, <sentence>` line in reviews/*_outcome-review.md, with the numbers before and after
  it. One change at a time: the next one waits until 20 applications were sent after it.
- what is due: `REVIEW DUE <reason>` (since the newest outcome review 20 or more sent without an interview, or 10 or
  more rejections), `weekly review: due|not due`, `CV review: due|not due`.
Groups are patterns, not causes: ad age, competition and role type move together.

Usage (from the workspace folder):
    python engine/tools/outcomes.py
"""
import argparse
import datetime as dt
import json
import re
import statistics
import sys

import openpyxl

import appdirs
import ledger
from add_applied import german
from config import ROOT
from decisions import briefs
from scope import role_type
from tracker_to_md import XLSX, as_date, folder_of, read_job_md

REVIEWS = ROOT / "reviews"
MIN_DECIDED = 10     # fewer decided applications in a group: no rate
REVIEW_SENT = 20     # an outcome review after this many sent without an interview; also the wait between two changes
REVIEW_REJECTED = 10
CV_REVIEW_DAYS, CV_REVIEW_REJECTED = 13, 5
PLATFORMS = {"bundesagentur": "Arbeitsagentur", **{p.lower(): p for p in (
    "Arbeitsagentur", "Arbeitnow", "Indeed", "StepStone", "Stellenwerk", "EnglishJobs", "GermanTechJobs", "LinkedIn",
    "XING")}}
PLATFORM = re.compile("|".join(PLATFORMS), re.I)
POSTED = re.compile(r"posted\W{1,8}(\d{4}-\d{2}-\d{2}|\d{2}\.\d{2}\.\d{4})", re.I)
WEEKLY = re.compile(r"^#+\s+Weekly review", re.I | re.M)
CHANGE = re.compile(r"^\*\*Change:\*\*\s*(\d{4}-\d{2}-\d{2}),\s*(.+?)(?=\n\s*\n|\n#|\Z)", re.M | re.S)


# ---------- the applications ----------

def platform(text):
    """'Indeed connector; posted 21.10.2026' -> Indeed; a source without a known name: its first words."""
    known = PLATFORM.search(text)
    return PLATFORMS[known[0].lower()] if known else re.split(r"[;,(]", text)[0].strip() or "unknown"


def score_band(value):
    if not isinstance(value, (int, float)):
        return "unknown"
    return "80+" if value >= 80 else "70-79" if value >= 70 else "60-69" if value >= 60 else "under 60"


def age_band(posted, applied):
    if not posted or not applied or posted > applied:
        return "unknown"
    days = (applied - posted).days
    return "0-7 days" if days <= 7 else "8-14 days" if days <= 14 else "15+ days"


def application(row, folder, seen):
    """The facts about one tracker row. folder: its application folder or None; seen: its ledger row or {}."""
    job_md = folder / "job.md" if folder else None
    text = job_md.read_text(encoding="utf-8", errors="replace") if job_md and job_md.exists() else ""
    ad_json = folder / "ad.json" if folder else None
    ad = json.loads(ad_json.read_text(encoding="utf-8")) if ad_json and ad_json.exists() else {}
    status = str(row.get("Status") or "").strip().lower()
    applied, answered, interview = (as_date(row.get(k)) for k in ("Applied On", "Response Date", "Interview Date"))
    source = str(row.get("Source") or "")
    level = german(str(ad.get("german_required") or row.get("German Required") or ""))
    posted = POSTED.search(f"{seen.get('note', '')}\n{source}\n{text}")
    role = ad.get("role_type") or read_job_md(folder)["role_type"].split(" ")[0] or role_type(str(row.get("Title")))
    got_interview = status in ("interview", "offer") or interview is not None
    return {
        "applied": applied, "answered": answered, "drafted": as_date(row.get("Date")),
        "rejected": status == "rejected", "interview": got_interview, "offer": status == "offer",
        "decided": status == "rejected" or got_interview or answered is not None,
        "event": answered or interview or applied,
        "interviewed": interview or answered or applied,  # a rejection after it has its own, later date
        "Role type": "Junior" if role == "Other" else role,
        "Source": platform(source),
        "German level asked": "B2" if level == "b2" else level,  # add_applied.py writes b2
        "Ad language": ad.get("language") or "unknown",
        "Score": score_band(row.get("Fit Score")),
        "Ad age when sent": age_band(as_date(posted[1]) if posted else None, applied),
    }


def applications():
    wb = openpyxl.load_workbook(XLSX, read_only=True, data_only=True)
    rows = wb["Applications"].iter_rows(values_only=True)
    header = [str(h).strip() if h else "" for h in next(rows)]
    sent = [dict(zip(header, r)) for r in rows if r and r[0]]
    wb.close()
    folders = {d.name: d for _, d in appdirs.iter_folders()}
    index = ledger.Index(ledger.load())
    return [application(r, folders.get(folder_of(r)),
                        index.match(r.get("Company"), r.get("Title"), r.get("Job URL")) or {}) for r in sent]


# ---------- the numbers ----------

def counts(apps):
    return (f"sent {len(apps)}, decided {sum(a['decided'] for a in apps)}, "
            f"interviews {sum(a['interview'] for a in apps)}")


def funnel(apps):
    n = {k: sum(a[k] for a in apps) for k in ("decided", "rejected", "interview", "offer")}
    days = [(a["answered"] - a["applied"]).days for a in apps if a["answered"] and a["applied"]]
    return (f"sent {len(apps)}, decided {n['decided']} (rejected {n['rejected']}, interview {n['interview']}, "
            f"offer {n['offer']}), no reply {len(apps) - n['decided']}, "
            + (f"median {statistics.median(days):g} days to an answer, " if days else "")
            + (f"interview rate {n['interview'] / n['decided']:.0%}" if n["decided"] >= MIN_DECIDED
               else "too few for a rate"))


def newest_review(kind):
    """The date of the newest reviews/<date>_<kind>.md, or None."""
    return max((d for f in REVIEWS.glob(f"*_{kind}.md") if (d := as_date(f.name[:10]))), default=None)


def change_lines(apps):
    found = [(dt.date.fromisoformat(day), " ".join(sentence.split())) for f in REVIEWS.glob("*_outcome-review.md")
             for day, sentence in CHANGE.findall(f.read_text(encoding="utf-8"))]
    if not found:
        return ["Change: none recorded in reviews/"]
    day, sentence = max(found)
    before = [a for a in apps if a["applied"] and a["applied"] < day]
    after = [a for a in apps if a["applied"] and a["applied"] >= day]
    old = sum(a["drafted"] is not None and a["drafted"] < day for a in after)
    state = (f"possible ({len(after)} sent)" if len(after) >= REVIEW_SENT
             else f"wait ({len(after)} of {REVIEW_SENT} sent)")
    return [f"Change {day}: {sentence}", f"  before: {counts(before)}",
            f"  after: {counts(after)}" + (f" ({old} drafted before the change)" if old else ""),
            f"  next change: {state}"]


# ---------- what is due ----------

def outcome_review(apps):
    since = newest_review("outcome-review")
    new = lambda day: since is None or (day is not None and day > since)
    sent = sum(new(a["applied"]) for a in apps)
    interviews = sum(a["interview"] and (new(a["applied"]) or new(a["interviewed"])) for a in apps)
    rejected = sum(a["rejected"] and new(a["event"]) for a in apps)
    start = since or "the first application"
    reasons = [f"{sent} sent and no interview"] if sent >= REVIEW_SENT and not interviews else []
    reasons += [f"{rejected} new rejections"] if rejected >= REVIEW_REJECTED else []
    if reasons:
        return f"REVIEW DUE {' and '.join(reasons)} since {start}"
    return (f"outcome review: not due (since {start}: {sent} of {REVIEW_SENT} sent, "
            f"{rejected} of {REVIEW_REJECTED} rejections)")


def regular_reviews(apps, today):
    """The weekly and the CV review lines. Nothing is due in a workspace's first week, except after 5 rejections."""
    days = {day: path for day, path in briefs() if day <= today}
    started = bool(days) and (today - min(days)).days >= 6
    week = [path for day, path in days.items() if (today - day).days < 7]
    weekly = started and not any(WEEKLY.search(p.read_text(encoding="utf-8")) for p in week)
    last = newest_review("master-cv-review")
    # only rejections since that review: the same five must not ask for another one every day
    rejected = sum(a["rejected"] and a["answered"] is not None and (today - a["answered"]).days < 7
                   and (last is None or a["answered"] > last) for a in apps)
    cv = (started and (last is None or (today - last).days > CV_REVIEW_DAYS)) or rejected >= CV_REVIEW_REJECTED
    return [f"weekly review: {'due' if weekly else 'not due'}", f"CV review: {'due' if cv else 'not due'}"]


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--today", type=dt.date.fromisoformat, default=dt.date.today(), help=argparse.SUPPRESS)
    today = ap.parse_args().today
    sys.stdout.reconfigure(encoding="utf-8")
    apps = applications()
    print(f"All: {funnel(apps)}")
    print(f"Last 7 days: {counts([a for a in apps if a['applied'] and (today - a['applied']).days < 7])}")
    undated = sum(a["applied"] is None for a in apps)
    if undated:
        print(f"{undated} without a sent date: not in the days, the ad age and the change")
    for part in ("Role type", "Source", "German level asked", "Ad language", "Score", "Ad age when sent"):
        print(f"\n{part}")
        for name in sorted({a[part] for a in apps}):
            print(f"  {name}: {funnel([a for a in apps if a[part] == name])}")
    print("", *change_lines(apps), "", outcome_review(apps), *regular_reviews(apps, today), sep="\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
