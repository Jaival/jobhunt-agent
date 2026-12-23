"""Decision inbox (S4-6): the brief's Decisions checklist; decisions.py turns ticked boxes into actions for the
next run and carries open tailor and skill questions over for 7 days."""
import re

import pytest

from test_stamping import ENGINE

URL = "https://jobs.example/acme/1"
BRIEF = f"""engine 1.0.0 (a1b2c3d) · model m

## Decisions
- [x] Skip the draft 2026-10-20_Beta_Sales (10 days old) `skip 2026-10-20_Beta_Sales`
- [ ] Tailor Acme GmbH: Werkstudent Marketing (score 66) `tailor {URL}`
- [X] Mark as sent: 2026-10-30_Acme_Marketing `sent 2026-10-30_Acme_Marketing`
- [ ] Tailor Old AG: Praktikum (score 61) `tailor https://jobs.example/old` · since 2026-10-24

Done from your decisions:
- tailor https://jobs.example/x: tailored

## Apply today
- [ ] not a decision `skip nothing`
"""


def brief(sample, day, text):
    (sample / "daily").mkdir(exist_ok=True)
    (sample / "daily" / f"{day}.md").write_text(text, encoding="utf-8")


def test_ticked_boxes_become_actions_and_open_ones_carry_over(tool, sample):
    brief(sample, "2026-10-29", BRIEF.replace("[x] Skip", "[ ] Skip"))       # older: the newer brief wins
    brief(sample, "2026-10-30", BRIEF)
    brief(sample, "2026-10-31", "Setup needed: config.yaml is from an older engine version.")   # no section
    brief(sample, "2026-11-01", "## Decisions\n- [x] Mark as sent: x `sent x`\n")              # today: not read
    r = tool("decisions.py", "--today", "2026-11-01")
    assert r.returncode == 0, r.stderr
    assert r.stdout.splitlines() == [
        "from daily/2026-10-30.md",
        "DO       skip 2026-10-20_Beta_Sales",
        f"KEEP     - [ ] Tailor Acme GmbH: Werkstudent Marketing (score 66) `tailor {URL}` · since 2026-10-30",
        "DO       sent 2026-10-30_Acme_Marketing",
        "EXPIRED  tailor https://jobs.example/old (open since 2026-10-24)",
    ]


def test_an_open_draft_line_isnt_carried_over(tool, sample):
    """The drafts to send are picked again every day: a draft nobody ticked must not pile up in the list."""
    brief(sample, "2026-10-30", "## Decisions\n- [ ] Mark as sent: a `sent 2026-10-30_Acme_Marketing`\n"
          "- [ ] Skip the draft b `skip 2026-10-20_Beta_Sales`\n- [ ] Tailor c `tailor https://jobs.example/c`\n")
    out = tool("decisions.py", "--today", "2026-10-31").stdout.splitlines()
    assert out[1:] == ["KEEP     - [ ] Tailor c `tailor https://jobs.example/c` · since 2026-10-30"]


def test_weekend_keeps_ticked_tailor_items_for_monday(tool, sample):
    brief(sample, "2026-10-30", BRIEF.replace("[ ] Tailor Acme", "[x] Tailor Acme"))
    out = tool("decisions.py", "--no-tailor", "--today", "2026-10-31").stdout.splitlines()
    assert f"KEEP     - [x] Tailor Acme GmbH: Werkstudent Marketing (score 66) `tailor {URL}` · since 2026-10-30" in out
    assert "DO       skip 2026-10-20_Beta_Sales" in out


def test_a_logged_action_isnt_done_twice(tool, sample):
    """A run that acted but stopped before its brief: the next run sees DONE, not DO."""
    brief(sample, "2026-10-30", BRIEF)
    r = tool("decisions.py", "done", "2026-10-30", "sent", "2026-10-30_Acme_Marketing")
    assert r.returncode == 0 and r.stdout.startswith("logged: sent")
    out = tool("decisions.py", "--today", "2026-11-01").stdout.splitlines()
    assert "DONE     sent 2026-10-30_Acme_Marketing" in out and "DO       skip 2026-10-20_Beta_Sales" in out
    brief(sample, "2026-11-01", BRIEF)                     # the same tick in a later brief is a new decision
    assert "DO       sent 2026-10-30_Acme_Marketing" in tool("decisions.py", "--today", "2026-11-02").stdout


def test_unknown_action_stops_and_no_brief_is_no_decisions(tool, sample):
    assert tool("decisions.py").stdout.startswith("no decisions")
    brief(sample, "2026-10-30", "## Decisions\n- [x] Delete it `delete 2026-10-20_Beta_Sales`\n")
    r = tool("decisions.py", "--today", "2026-11-01")
    assert r.returncode == 1 and "unknown action 'delete'" in r.stderr


def test_routine_line_forms_parse(tool, sample):
    """The line forms ROUTINE.md step 8 asks for are the ones decisions.py reads."""
    routine = (ENGINE / "ROUTINE.md").read_text(encoding="utf-8")
    forms = re.findall(r"^  \d\. .*?`` (- \[ \] .*?) ``", routine, re.M)
    assert len(forms) == 3
    brief(sample, "2026-10-31", "## Decisions\n" + "\n".join(f.replace("[ ]", "[x]") for f in forms) + "\n")
    out = tool("decisions.py", "--today", "2026-11-01").stdout.splitlines()
    assert out[1:3] == ["DO       sent <folder>", "DO       tailor <url>"]
    assert out[3].startswith("FIX      - [x] Do you know <term>?")
    assert "python engine/tools/decisions.py" in routine and "--no-tailor" in routine


@pytest.mark.parametrize("box, kind", [
    ("- [x ]", "DO"), ("- [ x]", "DO"), ("-[x]", "DO"), ("- [X]", "DO"), ("*  [x]", "DO"),
    ("- []", "KEEP"), ("- [  ]", "KEEP"),
])
def test_odd_checkbox_spacing(tool, sample, box, kind):
    brief(sample, "2026-10-31", f"## Decisions\n{box} Tailor Acme GmbH `tailor {URL}`\n")
    out = tool("decisions.py", "--today", "2026-11-01").stdout.splitlines()
    assert out[1].startswith(kind) and (kind == "KEEP" or out[1] == f"DO       tailor {URL}")


SKILLS = """## Decisions
- [x] Do you know Agile? (asked by Acme GmbH) `skill Agile=yes Scrum sprints at Example Media`
- [x] Do you know Google Analytics? (asked by Beta) `skill Google Analytics = learning`
- [X] Do you know Python? (asked by Beta) `skill Python=no`
- [x] Do you know SQL? (asked by Beta) `skill SQL=?`
- [x] Do you know Jira? (asked by Acme GmbH) `skill Jira=yes`
- [ ] Do you know Excel? (asked by Beta) `skill Excel=?`
"""


def test_skill_questions(tool, sample):
    brief(sample, "2026-10-30", SKILLS)
    tool("decisions.py", "done", "2026-10-30", "skill", "Python")
    r = tool("decisions.py", "--today", "2026-11-01")
    assert r.returncode == 0, r.stderr
    assert r.stdout.splitlines() == [
        "from daily/2026-10-30.md",
        "DO       skill Agile=yes Scrum sprints at Example Media",
        "DO       skill Google Analytics=learning",
        "DONE     skill Python",
        "FIX      - [x] Do you know SQL? (asked by Beta) `skill SQL=?` · since 2026-10-30 · why: write yes <where you "
        "used it>, learning or no after the = (instead of ?)",
        "FIX      - [x] Do you know Jira? (asked by Acme GmbH) `skill Jira=yes` · since 2026-10-30 · why: a yes needs "
        "where you used it (job, project, course): yes <where>",
        "KEEP     - [ ] Do you know Excel? (asked by Beta) `skill Excel=?` · since 2026-10-30",
    ]


def test_a_skill_question_that_skills_md_answers_isnt_asked_again(tool, sample):
    (sample / "skills.md").write_text("| Skill | Status | Where | Aliases |\n|---|---|---|---|\n"
                                      "| MS Excel | yes | coursework | Excel |\n| SQL | no | | |\n"
                                      "| Agile | learning | | |\n", encoding="utf-8")
    brief(sample, "2026-10-30", SKILLS)
    out = tool("decisions.py", "--today", "2026-11-01").stdout.splitlines()
    assert "DONE     skill Excel (skills.md says yes)" in out    # unticked, answered under its other name
    assert "DONE     skill SQL (skills.md says no)" in out       # ticked with ?
    assert "DO       skill Agile=yes Scrum sprints at Example Media" in out   # a new answer still counts


def test_a_fix_line_carried_into_the_next_brief_gets_one_reason(tool, sample):
    brief(sample, "2026-10-30", SKILLS)
    fix = [line[9:] for line in tool("decisions.py", "--today", "2026-11-01").stdout.splitlines()
           if line.startswith("FIX")]
    brief(sample, "2026-11-01", "## Decisions\n" + "\n".join(fix) + "\n")
    again = [line for line in tool("decisions.py", "--today", "2026-11-02").stdout.splitlines() if "SQL" in line]
    assert len(again) == 1 and again[0].count("· why:") == 1
