"""tools/playbook.py: print chosen playbook sections, and the sections the routine and the tailor print."""
import re

import permissions
import playbook
from conftest import ENGINE

DAILY, REVIEWS, TAILOR = set("ABEFG"), set("HI"), set("BCD")


def test_all_sections_together_are_the_whole_file(capsys):
    assert playbook.main(list("ABCDEFGHI")) == 0
    assert capsys.readouterr().out == playbook.PLAYBOOK.read_text(encoding="utf-8")


def test_sections_keep_the_opening_lines_and_the_file_order(capsys):
    assert playbook.main(["f", "B"]) == 0
    out = capsys.readouterr().out
    assert out.startswith("# Career-ops playbook") and "nothing here\nallows sending" in out
    assert out.index("## B. ") < out.index("## F. ") and "## A. " not in out and "## G. " not in out


def test_an_unknown_letter_fails(capsys):
    assert playbook.main(["A", "Z"]) == 1
    assert "no playbook section Z" in capsys.readouterr().err


def test_no_letters_lists_the_headings(capsys):
    assert playbook.main([]) == 0
    assert capsys.readouterr().out.splitlines()[0].startswith("## A. ")


def test_the_routine_prints_every_section_it_points_to():
    routine = (ENGINE / "ROUTINE.md").read_text(encoding="utf-8")
    assert "`python engine/tools/playbook.py A B F G`" in routine
    assert "`python engine/tools/playbook.py E`" in routine     # E only when a job needs outreach (step 5)
    for letter in REVIEWS:                                      # H and I only when outcomes.py says a review is due
        assert f"`python engine/tools/playbook.py {letter}`" in routine[routine.index("\n9. "):]
    assert set(re.findall(r"playbook ([A-I])\b", routine)) <= DAILY | REVIEWS
    assert set(playbook.sections(playbook.PLAYBOOK.read_text(encoding="utf-8"))[1]) >= DAILY | REVIEWS | TAILOR


def test_the_tailor_prints_its_sections():
    tailor = (permissions.TEMPLATE.parent / "agents" / "tailor.md").read_text(encoding="utf-8")
    assert "playbook.py B C D" in tailor and "career-ops-playbook.md" not in tailor
    assert set(re.findall(r"playbook ([A-I])\b", tailor)) <= TAILOR
