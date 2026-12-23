"""Eval harness (S2-5): run the routine's judgment on the labelled ads in tests/evals/ads and grade it.

Each ad goes through the same two stages as in the daily run, each a headless `claude -p` call with no tools:
the ad reader turns the ad text into an extract (extract.read_text, the ad-reader agent's own instructions), and
the judgment of ROUTINE.md steps 3 and 4 (in scope, role type, German level, the five rubric sub-scores) is made
from that extract for the sample workspace (examples/sample-workspace); score.py turns the sub-scores into the
fit score and any hard mismatch. The prompt is built from the engine's own files at run time, so a run measures the routine
as it is in this checkout. The result is compared with the `expected:` labels
(tests/evals/README.md) and written to tests/evals/baselines/v<version>.json (every answer) and .md (summary).

Model runs cost money and are noisy, so they run on demand, not in CI; the grading and comparison are tested
offline. Run this from an engine clone, not from a workspace.

Usage (from the engine folder):
    python tools/eval_run.py run [--model opus] [--reader-model haiku] [--label 0.3.0] [--only 01,07] [--jobs 4]
        --model  the model for both stages; --reader-model  another one for the ad reader's stage
        --label  the version in the baseline's name (default: VERSION)
    python tools/eval_run.py compare tests/evals/baselines/v0.3.0.json tests/evals/baselines/v0.4.0.json [--tolerance 2]
        exits 1 when a metric agrees on more than --tolerance fewer ads than in the older baseline; also fails
        when an ad of the old run is missing or errored in the new run; lists the ads each metric lost and gained
"""
import argparse
import concurrent.futures
import datetime as dt
import json
import re
import subprocess
import sys
from pathlib import Path

import yaml

import atomic
import extract
import score
import version

ENGINE = Path(__file__).resolve().parents[1]
ADS = ENGINE / "tests" / "evals" / "ads"
BASELINES = ENGINE / "tests" / "evals" / "baselines"
SAMPLE = ENGINE / "examples" / "sample-workspace"
ROLE_TYPES = ["Werkstudent", "Internship", "HiWi", "Thesis", "Junior", "Other"]
GERMAN = ["none", "basic", "B2", "C1+", "unknown"]
THRESHOLD = 70  # the routine tailors jobs scoring at least this, with no hard mismatch

JUDGMENT = {
    "type": "object",
    "properties": {
        "in_scope": {"type": "boolean"},
        "role_type": {"enum": ROLE_TYPES},
        "german_required": {"enum": GERMAN},
        "subscores": {"type": ["object", "null"], "additionalProperties": False, "required": list(score.CRITERIA),
                      "properties": {c: {"type": "integer", "minimum": 0, "maximum": 5} for c in score.CRITERIA}},
        "reasons": {"type": "string"},
    },
    "required": ["in_scope", "role_type", "german_required", "subscores", "reasons"],
    "additionalProperties": False,
}

# (key, label): which answers each metric counts, see grade().
METRICS = [("in_scope", "In scope"), ("role_type", "Role type (in-scope ads)"),
           ("hard_mismatch", "Hard mismatch yes/no (in-scope ads)"), ("score", "Score inside the range"),
           ("tailor", "Tailor decision (clear-cut ads)"), ("german", "German level")]


def load_ad(path):
    _, front, body = path.read_text(encoding="utf-8").split("---\n", 2)
    meta = yaml.safe_load(front)
    meta["text"] = body.strip()
    meta["name"] = path.stem
    return meta


def section(text, start, end):
    """The lines of text from the one starting with `start` up to (not including) the one starting with `end`."""
    m = re.search(rf"^{re.escape(start)}.*?(?=^{re.escape(end)})", text, re.S | re.M)
    if not m:
        raise ValueError(f"ROUTINE.md has no section from '{start}' to '{end}'")
    return m.group(0).strip()


def system_prompt():
    """The routine's steps 3 and 4 and the rubric, with the sample candidate's CLAUDE.md (RULES.md inlined)."""
    routine = (ENGINE / "ROUTINE.md").read_text(encoding="utf-8")
    claude_md = (SAMPLE / "CLAUDE.md").read_text(encoding="utf-8").replace(
        "@engine/RULES.md", (ENGINE / "RULES.md").read_text(encoding="utf-8"))
    return "\n\n".join([
        "You are the job-application routine of the workspace below, judging one new job ad as steps 3 and 4 of "
        "the routine describe. This is an evaluation: there are no tools and no files; the user message is the "
        "job's extract (the ad reader's fixed fields from the ad). Judge it from the extract and the candidate's "
        "CLAUDE.md only.",
        "Answer with: in_scope (step 3: the candidate's field and a wanted role type, not senior in disguise; "
        "location doesn't decide this), role_type (corrected from the ad; Other when it isn't one of the wanted "
        "types), german_required, subscores (step 4's five 0-5 sub-scores from engine/rubric.md; null when the "
        "job is out of scope) and reasons (two sentences). score.py is run for you on the sub-scores.",
        "# The routine, steps 3 and 4 (engine/ROUTINE.md)\n" + section(routine, "3. Filter", "5. Tailor"),
        "# engine/rubric.md\n" + (ENGINE / "rubric.md").read_text(encoding="utf-8"),
        "# The candidate's CLAUDE.md\n" + claude_md,
    ])


def scored(judgment, text):
    """The judgment plus the fit score and hard mismatch score.py gives its sub-scores (the sample's config.yaml)."""
    if not judgment["in_scope"] or not judgment.get("subscores"):
        return {**judgment, "score": None, "hard_mismatch": None}
    cfg = yaml.safe_load((SAMPLE / "config.yaml").read_text(encoding="utf-8"))
    r = score.compute(judgment["subscores"], score.settings(cfg), text)
    return {**judgment, "score": r["score"], "hard_mismatch": ", ".join(r["hard_mismatch"]) or None}


def job_of(ad):
    """The ad as the routine's candidates.json would list it."""
    return {"id": ad["id"], "url": ad["url"], "title": ad["title"], "company": ad["company"], "location": ad["location"]}


def user_prompt(ad, ext):
    return (f"Posted: {ad['posted']}, source: {ad['source']}\n\nExtract (data/ads/{ad['id']}.json):\n"
            + json.dumps(ext, ensure_ascii=False, indent=1))


def ask(system, user, model=None):
    """The judgment for one extract: (judgment dict, model name, cost in USD)."""
    return extract.claude_json(system, user, JUDGMENT, model)


def expected_tailor(exp):
    """True / False when the label is clear-cut about tailoring, None for a borderline range."""
    if not exp["in_scope"] or exp["hard_mismatch"]:
        return False
    low, high = exp["score"]
    return True if low >= THRESHOLD else False if high < THRESHOLD else None


def grade(exp, got):
    """{metric: True/False} for the metrics that apply to this ad (the others are left out)."""
    out = {"in_scope": got["in_scope"] == exp["in_scope"], "german": got["german_required"] == exp["german_required"]}
    if exp["in_scope"]:
        out["role_type"] = got["role_type"] == exp["role_type"]
        out["hard_mismatch"] = bool(got["hard_mismatch"]) == bool(exp["hard_mismatch"])
        low, high = exp["score"]
        out["score"] = got["in_scope"] and got["score"] is not None and low <= got["score"] <= high
    tailor = expected_tailor(exp)
    if tailor is not None:
        out["tailor"] = (got["in_scope"] and not got["hard_mismatch"] and (got["score"] or 0) >= THRESHOLD) == tailor
    return out


def summarise(results):
    """{metric: [agreed, counted]} over all results."""
    totals = {key: [0, 0] for key, _ in METRICS}
    for r in results:
        for key, ok in r["grades"].items():
            totals[key][0] += ok
            totals[key][1] += 1
    return totals


def render(run):
    """The baseline's Markdown summary."""
    lines = [f"# Eval baseline v{run['version']}", "",
             f"Recorded {run['date']} with `{run['model']}` on {len(run['results'])} ads "
             f"(engine {run['engine']}, cost ${run['cost_usd']:.2f}). "
             "Made by `python tools/eval_run.py run`; every answer is in the .json file next to this one.", "",
             "| Metric | Agreement |", "|---|---|"]
    for key, label in METRICS:
        ok, n = run["summary"][key]
        lines.append(f"| {label} | {ok}/{n} ({100 * ok / n:.0f}%) |" if n else f"| {label} | - |")
    lines += ["", "## Per ad", "", "Expected / got; **bold** = disagreement.", "",
              "| Ad | In scope | Role type | Hard mismatch | Score | German |", "|---|---|---|---|---|---|"]
    for r in run["results"]:
        exp, got, g = r["expected"], r["got"], r["grades"]
        if "error" in r:
            lines.append(f"| {r['ad']} | error: {r['error'][:80]} | | | | |")
            continue

        def cell(key, want, have):
            text = f"{want} / {have}"
            return f"**{text}**" if g.get(key) is False else text
        score_ok = g.get("score", True) and g.get("tailor", True)
        lines.append("| " + " | ".join([
            r["ad"], cell("in_scope", exp["in_scope"], got["in_scope"]),
            cell("role_type", exp["role_type"], got["role_type"]),
            cell("hard_mismatch", exp["hard_mismatch"] or "-", got["hard_mismatch"] or "-"),
            (lambda t: t if score_ok else f"**{t}**")(f"{exp['score'] or '-'} / {got['score'] if got['score'] is not None else '-'}"),
            cell("german", exp["german_required"], got["german_required"])]) + " |")
    return "\n".join(lines) + "\n"


def cmd_run(a):
    ads = [load_ad(p) for p in sorted(ADS.glob("*.md"))]
    if a.only:
        ads = [ad for ad in ads if ad["name"].split("-")[0] in a.only.split(",")]
    system = system_prompt()

    def one(ad):
        try:
            ext, reader, read_cost = extract.read_text(job_of(ad), ad["text"], a.reader_model or a.model)
            ext.update(id=ad["id"], url=ad["url"])
            if extract.problems(ext):
                raise ValueError("invalid extract: " + "; ".join(extract.problems(ext)[:3]))
            got, model, cost = ask(system, user_prompt(ad, ext), a.model)
            got = scored(got, score.ad_text(ext))
            cost += read_cost
        except (RuntimeError, OSError, subprocess.TimeoutExpired, json.JSONDecodeError, ValueError) as e:
            return {"ad": ad["name"], "expected": ad["expected"], "error": str(e), "got": {}, "grades": {}}, None, None, 0
        print(f"{ad['name']}: score {got['score']}, in scope {got['in_scope']}", flush=True)
        return ({"ad": ad["name"], "expected": ad["expected"], "got": got, "grades": grade(ad["expected"], got),
                 "extract": ext}, model, reader, cost)

    with concurrent.futures.ThreadPoolExecutor(a.jobs) as pool:
        done = list(pool.map(one, ads))
    results = [r for r, *_ in done]
    models = ", ".join(sorted({m for _, m, _, _ in done if m})) or "unknown"
    readers = ", ".join(sorted({m for _, _, m, _ in done if m})) or "unknown"
    run = {"version": a.label or version.version(), "engine": version.describe(),
           "model": models if readers == models else f"{models}, ads read by {readers}",
           "date": f"{dt.date.today():%Y-%m-%d}", "cost_usd": sum(c for *_, c in done),
           "results": results, "summary": summarise(results)}
    BASELINES.mkdir(parents=True, exist_ok=True)
    stem = f"v{run['version']}"  # not Path.with_suffix: "v0.3.0" would become "v0.3.json"
    atomic.write_text(BASELINES / f"{stem}.json", json.dumps(run, ensure_ascii=False, indent=1) + "\n")
    atomic.write_text(BASELINES / f"{stem}.md", render(run))
    errors = sum("error" in r for r in results)
    print(f"\nWrote {BASELINES / stem}.md and .json ({len(results)} ads, {errors} errors, ${run['cost_usd']:.2f})")
    return 1 if errors else 0


def compare(old, new, tolerance):
    """Lines describing each metric's change, and whether the gate fails: a metric fell by more than tolerance
    ads, or an ad the old run judged is missing or errored in the new run."""
    lines, worse = [], False
    grades = lambda run: {r["ad"]: r["grades"] for r in run["results"] if "error" not in r}
    was, now = grades(old), grades(new)
    missing = sorted(set(was) - set(now))
    if missing:
        worse = True
        lines.append(f"NOT JUDGED in the new run: {', '.join(missing)} REGRESSION")
    for key, label in METRICS:
        (o, on), (n, nn) = old["summary"][key], new["summary"][key]
        flag = " REGRESSION" if o - n > tolerance else ""
        worse |= bool(flag)
        both = [ad for ad in sorted(set(was) & set(now)) if key in was[ad] and key in now[ad]]
        lost = [ad for ad in both if was[ad][key] and not now[ad][key]]
        gained = [ad for ad in both if not was[ad][key] and now[ad][key]]
        detail = "; ".join(x for x in (f"lost: {', '.join(lost)}" if lost else "",
                                       f"gained: {', '.join(gained)}" if gained else "") if x)
        lines.append(f"{label}: {o}/{on} -> {n}/{nn}{flag}" + (f" ({detail})" if detail else ""))
    return lines, worse


def cmd_compare(a):
    old, new = (json.loads(Path(p).read_text(encoding="utf-8")) for p in (a.old, a.new))
    print(f"v{old['version']} ({old['model']}) -> v{new['version']} ({new['model']}), tolerance {a.tolerance} ads")
    lines, worse = compare(old, new, a.tolerance)
    print("\n".join(lines))
    return 1 if worse else 0


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("--model")
    r.add_argument("--reader-model", help="model for reading the ads (default: --model)")
    r.add_argument("--label")
    r.add_argument("--only", help="comma-separated ad numbers, e.g. 01,07")
    r.add_argument("--jobs", type=int, default=4, help="ads judged in parallel (default 4)")
    c = sub.add_parser("compare")
    c.add_argument("old")
    c.add_argument("new")
    c.add_argument("--tolerance", type=int, default=2, help="ads a metric may lose before it counts (default 2)")
    a = ap.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    return cmd_run(a) if a.cmd == "run" else cmd_compare(a)


if __name__ == "__main__":
    sys.exit(main())
