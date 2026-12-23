"""The brief's lists that come straight from the data (routine step 8), so the run doesn't type them.

Usage (from the workspace folder, after tracker_to_md.py and after the brief is written):
    python engine/tools/brief.py fill daily/<date>.md
        Writes three sections into that day's brief:
        - "Scored 60+, not tailored": the ledger's jobs of that day with a score of 60 or more and no draft, best first;
        - "Skipped": that day's jobs below 60, closed or skipped, by reason;
        - "Drafts waiting to be sent": the table of recent drafts from tracker/applications.md.
        A section whose heading (## or ###) is already in the brief is written there, in place of what it holds. The
        others go to the end of Details. Running it again after more jobs were added updates all three.
"""
import argparse
import datetime as dt
import re
import sys

import atomic
import extract
import ledger
from config import ROOT
from tracker_to_md import OUT as APPLICATIONS
from tracker_to_md import cell


def facts(row):
    """The job's title and company, and its extract if it has one. Listing text the reader never checked is only
    used when it holds no link and no instruction."""
    if row["job_id"] and extract.has_extract(row["job_id"]):
        ad = extract.load(row["job_id"])
        return cell(ad["title"]).replace("[", "(").replace("]", ")"), cell(ad["company"]), ad
    if extract.text_problems({"title": row["title"], "company": row["company"]}):
        return row["job_id"], "unchecked listing", None
    return cell(row["title"]), cell(row["company"]), None


def age(day, posted):
    try:
        days = (dt.date.fromisoformat(day) - dt.date.fromisoformat(posted)).days
    except ValueError:  # the ad gives no date
        return "?"
    return f"{days} day{'' if days == 1 else 's'} ago"


def scored_table(rows, day):
    posted = {j["id"]: j.get("posted") or "" for j in extract.load_candidates()["jobs"]}
    out = ["| Score | Type | Company | Role | Location | German | Posted | Note |", "|---|---|---|---|---|---|---|---|"]
    for r in sorted(rows, key=lambda r: -int(r["score"])):
        title, company, ad = facts(r)
        role = f"[{title}]({ad['url']})" if ad else title
        out.append(f"| {r['score']} | {ad['role_type'] if ad else '?'} | {company} | {role} "
                   f"| {cell(ad['location']) if ad else '?'} | {ad['german_required'] if ad else '?'} "
                   f"| {age(day, posted.get(r['job_id'], ''))} | {cell(r['note'])} |")
    return "\n".join(out) if rows else "None."


def skipped_list(rows):
    groups = {}
    for r in rows:
        title, company, ad = facts(r)
        if r["verdict"] == "closed":
            reason, why = "Closed", (ad or {}).get("closed_evidence") or "page gone"
        elif r["score"].isdigit() and int(r["score"]) < ledger.SCREENED_FROM:
            reason, why = "Below 60", f"{r['score']}: {r['note']}"
        else:
            reason, _, why = r["note"].partition(":")
        why = cell(why)
        groups.setdefault(reason.strip().capitalize(), []).append(f"{company}: {title}" + (f" ({why})" if why else ""))
    return "\n".join(f"- **{reason}:** {'; '.join(jobs)}" for reason, jobs in sorted(groups.items())) or "None."


def drafts_table():
    """The table under "## Drafts not sent yet" (its links work from daily/ too: both folders are one level deep)."""
    section = re.search(r"^## Drafts not sent yet.*?(?=^## |^<details>|\Z)", APPLICATIONS.read_text(encoding="utf-8"),
                        re.M | re.S)
    lines = [line for line in (section[0].splitlines() if section else []) if line.startswith("|")]
    return "\n".join(lines) if len(lines) > 2 else "None."


def put(brief, heading, body):
    """The brief with body as the content of this section."""
    found = re.search(rf"^(#{{2,3}} {re.escape(heading)})[ \t]*$.*?(?=^#{{1,6}} |^</?details|\Z)", brief, re.M | re.S)
    if found:
        return f"{brief[:found.start()]}{found[1]}\n\n{body}\n\n{brief[found.end():]}"
    at = brief.rfind("</details>")
    head, tail = (brief[:at], brief[at:]) if at >= 0 else (brief, "")
    return f"{head.rstrip()}\n\n### {heading}\n\n{body}\n\n{tail}"


def cmd_fill(a):
    path = ROOT / a.brief
    day = path.stem
    rows = [r for r in ledger.load() if r["first_seen"] == day and r["verdict"] in ledger.EXPIRES]
    scored = [r for r in rows if r["verdict"] == "screened" and r["score"].isdigit()
              and int(r["score"]) >= ledger.SCREENED_FROM]
    skipped = [r for r in rows if r not in scored and (r["verdict"] != "screened" or r["score"])]
    drafts = drafts_table()
    text = path.read_text(encoding="utf-8")
    text = put(text, "Scored 60+, not tailored", scored_table(scored, day))
    text = put(text, "Skipped", skipped_list(skipped))
    text = put(text, "Drafts waiting to be sent", drafts)
    atomic.write_text(path, text)
    print(f"OK {a.brief}: {len(scored)} job(s) scored 60+ and not tailored, {len(skipped)} skipped, "
          f"{max(0, len(drafts.splitlines()) - 2)} draft(s) waiting")
    return 0


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("fill").add_argument("brief", help="daily/<date>.md")
    return cmd_fill(ap.parse_args())


if __name__ == "__main__":
    sys.exit(main())
