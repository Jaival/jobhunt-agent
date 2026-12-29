"""Decision inbox: the "Decisions" checklist at the top of the daily brief.

Each brief (ROUTINE.md step 8) starts with a checklist of choices only the candidate can make. Each line ends
with its action in backticks, and may say since when it has been open:

    ## Decisions
    - [ ] Tailor Acme GmbH: Werkstudent Marketing (score 66) `tailor https://jobs.example/acme/1` · since 2026-10-28
    - [ ] Mark as sent: 2026-10-30_Acme_Marketing `sent 2026-10-30_Acme_Marketing`
    - [ ] Mark as sent: 2026-10-20_Beta_Sales `skip 2026-10-20_Beta_Sales`      (the candidate wrote skip for sent)
    - [ ] Do you know Agile? (asked by Acme GmbH) `skill Agile=?`

The candidate ticks a box ([x]) in the file. The next run reads the newest earlier brief that has a Decisions
section and prints one line per item:

    DO       <action> <target>   ticked: act through the same tools (ROUTINE.md step 1 says which)
    DONE     <action> <target>   ticked and already acted on (in the log below), or a skill question that skills.md
                                 answers by now: don't act again
    KEEP     <the line>          a `tailor` or skill question not ticked, open for less than 7 days: today's brief may
                                 ask it again (ROUTINE.md step 8 picks at most 5 items)
    EXPIRED  <action> <target>   the same, not ticked for 7 days: drop it (the brief's Details list it once)
    FIX      <the line> · <why>  a ticked skill question without a usable answer: copy it into today's brief

An unticked `sent` or `skip` line prints nothing: the run picks the drafts to send again every day, from the drafts
that still wait.

Actions: `tailor <url>` (tailor the job), `sent <folder>` (the candidate sent it: tracker row, folder to
_sent/), `skip <folder>` (archive the draft), `skill <term>=<answer>` (a question about a skill an ad asks
for: the candidate replaces `?` with `yes <where they used it>`, `learning` or `no` and ticks the box; DO prints
`skill <term>=<status> <where>` for keywords.py fact). A line with another action stops the tool with the reason.
With --no-tailor (weekend runs, which don't tailor) a ticked `tailor` comes back as a ticked KEEP line, so
Monday's run acts on it.

After each action the routine runs `done`, which adds "<brief date> <action> <target>" to data/decisions_done.txt.
A ticked item already in that log comes back as DONE (list it, don't act again), so a run that stopped before it
wrote the brief doesn't add a second tracker row the next time.

Usage (from the JobHunt folder):
    python engine/tools/decisions.py [--no-tailor]
    python engine/tools/decisions.py done <brief date> <action> <target>
"""
import argparse
import datetime as dt
import re
import sys

import keywords
from config import ROOT

DAILY = ROOT / "daily"
LOG = ROOT / "data" / "decisions_done.txt"
CARRY_DAYS = 7
ACTIONS = ("tailor", "sent", "skip", "skill")
HEAD = re.compile(r"^#+\s+Decisions\s*$", re.M)
ITEM = re.compile(r"^\s*[-*]\s*\[\s*([xX]?)\s*\]\s*.*`(\w+) ([^`\s]+)`.*$")
SKILL_ITEM = re.compile(r"^\s*[-*]\s*\[\s*([xX]?)\s*\]\s*.*`skill ([^`=]{1,40}?)\s*=\s*([^`]*)`.*$")
ANSWER = re.compile(r"(yes|learning|no)\b[\s:,-]*(.*)", re.I)
SINCE = re.compile(r"since (\d{4}-\d{2}-\d{2})")


class DecisionError(Exception):
    pass


def section(text):
    """The lines of the brief's Decisions section, or None when it has none."""
    head = HEAD.search(text)
    if not head:
        return None
    end = re.compile(r"^#|^<details", re.M).search(text, head.end())
    return text[head.end():end.start() if end else len(text)].splitlines()


def briefs(daily=DAILY):
    """(date, path) of every daily brief, newest first."""
    for f in sorted(daily.glob("[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9].md"), reverse=True):
        yield dt.date.fromisoformat(f.stem), f


def newest(today, daily=DAILY):
    """(date, lines) of the newest brief before today with a Decisions section, or None."""
    for day, f in briefs(daily):
        if day < today and (lines := section(f.read_text(encoding="utf-8"))) is not None:
            return day, lines
    return None


def items(day, lines):
    """(ticked, action, target, since, line, answer) for each checklist line (answer: the text after `=` of a skill
    question, else None); DecisionError on an unknown action."""
    out = []
    for line in lines:
        m, answer = SKILL_ITEM.match(line), None
        if m:
            answer = m[3].strip()
        else:
            m = ITEM.match(line)
            if not m:
                continue
            if m[2] not in ACTIONS or m[2] == "skill":
                raise DecisionError(f"unknown action '{m[2]}' in: {line.strip()} (use {', '.join(ACTIONS)}; "
                                    "a skill question is `skill <term>=<answer>`)")
        action, target = ("skill", m[2].strip()) if answer is not None else (m[2], m[3])
        since = SINCE.search(line)
        out.append((bool(m[1]), action, target, dt.date.fromisoformat(since[1]) if since else day, line.strip(),
                    answer))
    return out


def skill_answer(answer):
    """(status, where) from a skill question's answer, or (None, why it can't be used)."""
    m = ANSWER.fullmatch(answer.strip())
    if not m:
        return None, "write yes <where you used it>, learning or no after the = (instead of ?)"
    status, where = m[1].lower(), m[2].strip()
    if status == "yes" and not where:
        return None, "a yes needs where you used it (job, project, course): yes <where>"
    if "|" in where:
        return None, "no | in the answer"
    return status, where


def plan(today, no_tailor=False, daily=DAILY, log=LOG):
    """(brief date, [(kind, text)]) with kind DO, DONE, KEEP or EXPIRED; (None, []) when no brief has decisions."""
    found = newest(today, daily)
    if not found:
        return None, []
    day, lines = found
    done = set(log.read_text(encoding="utf-8").splitlines()) if log.exists() else set()
    rows = keywords.skill_rows()
    groups = keywords.alias_groups(rows)
    out = []
    for ticked, action, target, since, line, answer in items(day, lines):
        if not SINCE.search(line):
            line += f" · since {since:%Y-%m-%d}"
        if ticked and f"{day:%Y-%m-%d} {action} {target}" in done:
            out.append(("DONE", f"{action} {target}"))
        elif (action == "skill" and not (ticked and skill_answer(answer)[0])
              and (known := keywords.answered(target, rows, groups))):
            out.append(("DONE", f"skill {target} (skills.md says {known})"))
        elif ticked and action == "skill":
            status, where = skill_answer(answer)
            out.append(("DO", f"skill {target}={status} {where}".rstrip()) if status
                       else ("FIX", f"{line.split(' · why: ')[0]} · why: {where}"))
        elif ticked and not (no_tailor and action == "tailor"):
            out.append(("DO", f"{action} {target}"))
        elif not ticked and action in ("sent", "skip"):
            continue
        elif ticked or (today - since).days < CARRY_DAYS:
            out.append(("KEEP", line))
        else:
            out.append(("EXPIRED", f"{action} {target} (open since {since:%Y-%m-%d})"))
    return day, out


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    if sys.argv[1:2] == ["done"]:
        ap = argparse.ArgumentParser(prog="decisions.py done", description="log a decision as acted on")
        ap.add_argument("day", type=dt.date.fromisoformat)
        ap.add_argument("action", choices=ACTIONS)
        ap.add_argument("target")
        d = ap.parse_args(sys.argv[2:])
        LOG.parent.mkdir(exist_ok=True)
        with LOG.open("a", encoding="utf-8") as f:
            f.write(f"{d.day:%Y-%m-%d} {d.action} {d.target}\n")
        print(f"logged: {d.action} {d.target} (from the {d.day:%Y-%m-%d} brief)")
        return 0
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--no-tailor", action="store_true", help="weekend run: keep ticked tailor items for Monday")
    ap.add_argument("--today", type=dt.date.fromisoformat, default=dt.date.today(), help=argparse.SUPPRESS)
    a = ap.parse_args()
    try:
        day, out = plan(a.today, a.no_tailor)
    except DecisionError as e:
        print(f"STOPPED: {e}", file=sys.stderr)
        return 1
    if day is None:
        print("no decisions: no earlier brief has a Decisions section")
        return 0
    print(f"from daily/{day:%Y-%m-%d}.md")
    for kind, text in out:
        print(f"{kind:<8} {text}")
    if not out:
        print("no decisions: the section is empty")
    return 0


if __name__ == "__main__":
    sys.exit(main())
