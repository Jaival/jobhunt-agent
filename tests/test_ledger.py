"""Ledger matching: reposts count as seen, different jobs at the same company don't (S1-5)."""
import datetime as dt
import sys

import pytest


def index(ledger, *titles, company="Acme GmbH"):
    idx = ledger.Index([])
    for i, t in enumerate(titles):
        idx.add(company=company, title=t, url=f"https://example.org/{i}", verdict="screened")
    return idx


@pytest.mark.parametrize("seen, new", [
    ("Werkstudent SAP FI (m/w/d)", "Werkstudent SAP CO (m/w/d)"),
    ("Werkstudent HR", "Werkstudent IT"),
    ("Junior Marketing Manager", "Senior Marketing Manager"),
    ("Werkstudent Marketing", "Werkstudent Marketing und Kommunikation"),
    ("Praktikum Frontend Development", "Praktikum Backend Development"),
    ("Working Student Data Analyst", "Working Student Data Engineer"),
    ("Werkstudent Projektmanagement", "Werkstudent Produktmanagement"),
    ("Elektriker (m/w/d)", "Elektroniker (m/w/d)"),
    ("Logistik Werkstudent", "Logistiker Werkstudent"),
])
def test_different_jobs_stay_apart(ledger_mod, seen, new):
    assert index(ledger_mod, seen).find("Acme AG", new) is None


@pytest.mark.parametrize("seen, new", [
    ("Werkstudent SAP FI (m/w/d)", "Werkstudent:in SAP FI (w/m/d)"),          # gender suffixes
    ("Werkstudent Marketing (all genders)", "Werkstudent - Marketing"),         # punctuation
    ("Marketing Werkstudent", "Werkstudent Marketing"),                         # word order
    ("Werkstudent im Marketing", "Werkstudent Marketing"),                      # filler word
    ("Praktikant Online-Marketing", "Praktikantin Online Marketing"),           # feminine form
    ("Junior Projektmanager (m/w/d)", "Junior Projektmanagerin"),
    ("Industriekaufmann Vertrieb (m/w/d)", "Industriekauffrau Vertrieb (m/w/d)"),
    ("Kaufmann / Kauffrau für Büromanagement", "Kauffrau für Büromanagement"),
    ("Working Student E-Commerce", "Working Student eCommerce"),                # hyphenated word
    ("Werkstudent E-Commerce und Marketing", "Marketing Werkstudent eCommerce"),
])
def test_reposts_still_match(ledger_mod, seen, new):
    assert index(ledger_mod, seen).find("Acme AG", new) is not None


def test_words_that_only_look_feminine_stay(ledger_mod):
    assert ledger_mod.title_words("Werkstudent Berlin Medizin Admin") == {"werkstudent", "berlin", "medizin", "admin"}


def test_other_company_never_matches(ledger_mod):
    assert index(ledger_mod, "Werkstudent Marketing").find("Beta GmbH", "Werkstudent Marketing") is None


def test_picks_the_right_one_of_several(ledger_mod):
    idx = index(ledger_mod, "Werkstudent SAP FI", "Werkstudent SAP CO")
    assert idx.find("Acme", "SAP CO Werkstudent (m/w/d)")["title"] == "Werkstudent SAP CO"  # word path, not the key


def test_rows_from_an_older_ledger_match(ledger_mod):
    # Rows keep the key they were saved with; matching re-reads their title, so no migration is needed.
    row = dict.fromkeys(ledger_mod.FIELDS, "")
    row.update(key="acme|industriekauffrau vertrieb", company="Acme", title="Industriekauffrau Vertrieb")
    assert ledger_mod.Index([row]).find("Acme", "Industriekaufmann Vertrieb") is row


@pytest.mark.parametrize("a, b", [
    ("Werkstudent Marketing (m/w/divers)", "Werkstudent Marketing (m/w/d)"),
    ("Kaufmann/-frau für Büromanagement", "Kauffrau für Büromanagement"),
    ("Kauffrau/-mann Büromanagement", "Kaufmann Büromanagement"),
    ("Berater/in Vertrieb", "Berater Vertrieb"),
    ("Berater/-in Vertrieb", "Beraterin Vertrieb"),
    ("Entwickler*in Backend", "Entwickler Backend"),
    ("Manager:in Marketing", "Manager Marketing"),
    ("Praktikant_in Controlling", "Praktikant Controlling"),
])
def test_gender_forms_are_the_same_job(ledger_mod, a, b):
    idx = ledger_mod.Index([])
    idx.add(company="Acme GmbH", title=a, url="https://example.org/a")
    assert idx.match("Acme", b) is not None


@pytest.mark.parametrize("a, b", [
    ("Trainer Inhouse", "Trainer"),
    ("Sales Manager Inbound", "Sales Manager"),
    ("SAP FI Berater", "SAP CO Berater"),
])
def test_different_jobs_stay_different(ledger_mod, a, b):
    idx = ledger_mod.Index([])
    idx.add(company="Acme GmbH", title=a, url="https://example.org/a")
    assert idx.match("Acme", b) is None


def test_waiting_lists_good_jobs_without_a_draft_best_first(ledger_mod, monkeypatch, capsys):
    idx = ledger_mod.Index(ledger_mod.load())
    today = dt.date.today()
    for title, score, days, verdict in [("Marketing", 72, 0, "screened"), ("Sales", 88, 6, "screened"),
                                        ("Finance", 69, 0, "screened"), ("Logistics", 95, 7, "screened"),
                                        ("Support", 90, 1, "tailored"), ("Data", "", 0, "screened")]:
        idx.add(company="Acme GmbH", title=title, url=f"https://example.org/{title}", score=score, verdict=verdict,
                job_id=f"ba-{title}", subscores="skills=4 seniority=5 language=3 location=5 hours=4",
                first_seen=f"{today - dt.timedelta(days=days):%Y-%m-%d}")
    ledger_mod.save(idx.rows)

    def waiting(*args):
        monkeypatch.setattr(sys, "argv", ["ledger.py", "waiting", *args])
        assert ledger_mod.main() == 0
        rows = [line.split(" | ") for line in capsys.readouterr().out.splitlines() if " | " in line]
        assert all(r[1] == f"ba-{r[3]}" and r[6].startswith("skills=4 ") for r in rows)   # the tailor's task line
        return [r[3] for r in rows]

    assert waiting() == ["Sales", "Marketing"]   # 7 days: decisions.py drops an open job on the same day
    assert waiting("--min", "60", "--days", "8") == ["Logistics", "Sales", "Marketing", "Finance"]
    assert waiting("--min", "99") == []


def test_set_rejects_an_unknown_verdict(ledger_mod, monkeypatch, capsys):
    monkeypatch.setattr(sys, "argv", ["ledger.py", "set", "x", "--verdict", "tailord"])
    with pytest.raises(SystemExit) as e:
        ledger_mod.main()
    assert e.value.code == 2 and "tailord" in capsys.readouterr().err
