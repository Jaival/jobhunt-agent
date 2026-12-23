# Plan 016: The eval release gate fails when an ad was not judged, and names the ads a metric lost

> **Executor instructions**: Follow this plan step by step. Run every
> verification command and confirm the expected result before moving to the
> next step. If anything in the "STOP conditions" section occurs, stop and
> report — do not improvise. When done, update the status row for this plan
> in `plans/README.md` — unless a reviewer dispatched you and told you they
> maintain the index.
>
> **Drift check (run first)**: `git diff --stat c4b6e05..HEAD -- tools/eval_run.py tests/test_eval_run.py`
> If `tools/eval_run.py` changed, compare the "Current state" excerpt against the live code; on a mismatch, STOP.

## Status

- **Priority**: P2
- **Effort**: S
- **Risk**: LOW (developer tool; can fail a release gate that passed before)
- **Depends on**: none
- **Category**: bug
- **Planned at**: commit `c4b6e05`, 2026-11-11

## Why this matters

`python tools/eval_run.py compare <old.json> <new.json>` is the release gate for scoring quality
(`docs/RELEASING.md`): it exits 1 when a metric got worse by more than `--tolerance` ads. It compares only the
summary counts `[agreed, counted]` per metric. Two holes:

1. An ad that **errored or is missing** in the new run has no grades. It leaves both numbers. If that ad was
   one the old run got wrong, the counts look the same or better. A run with `--only 01,02` or with many
   errors can pass the gate.
2. The output shows counts only. The maintainer cannot see **which** ads changed without a manual diff of two
   JSON files.

## Current state

`tools/eval_run.py`, lines 224-241:

```python
def compare(old, new, tolerance):
    """Lines describing each metric's change, and whether any metric fell by more than tolerance ads."""
    lines, worse = [], False
    for key, label in METRICS:
        (o, on), (n, nn) = old["summary"][key], new["summary"][key]
        drop = o - n
        flag = " REGRESSION" if drop > tolerance else ""
        worse |= bool(flag)
        lines.append(f"{label}: {o}/{on} -> {n}/{nn}{flag}")
    return lines, worse


def cmd_compare(a):
    old, new = (json.loads(Path(p).read_text(encoding="utf-8")) for p in (a.old, a.new))
    print(f"v{old['version']} ({old['model']}) -> v{new['version']} ({new['model']}), tolerance {a.tolerance} ads")
    lines, worse = compare(old, new, a.tolerance)
    print("\n".join(lines))
    return 1 if worse else 0
```

A run file has `"results"`: a list of `{"ad": "<name>", "expected": ..., "got": ..., "grades": {metric: bool}}`.
An ad that errored has `"error": "<text>"`, `"got": {}` and `"grades": {}`. `METRICS` is a list of
`(key, label)` pairs; `summarise(results)` builds `{key: [agreed, counted]}`.

`tests/test_eval_run.py` has helpers `run_of(results, version)`, `result(exp, got, ad)`, `judgment(**kw)`,
fixtures `EXP_GOOD`, `EXP_FAR`, `EXP_OUT`, and this test, which must keep passing unchanged:

```python
def test_compare_flags_a_drop_beyond_tolerance():
    good = [result(EXP_GOOD, judgment(), f"{i:02}") for i in range(5)]
    worse = good[:2] + [result(EXP_GOOD, judgment(score=50), f"{i:02}") for i in range(2, 5)]
    lines, regressed = eval_run.compare(run_of(good), run_of(worse, "0.4.0"), tolerance=2)
    assert regressed and "Score inside the range: 5/5 -> 2/5 REGRESSION" in lines
    assert not eval_run.compare(run_of(good), run_of(worse, "0.4.0"), tolerance=3)[1]
```

Checked-in baselines: `tests/evals/baselines/v*.json` (5 files).

## Commands you will need

| Purpose | Command | Expected on success |
|---|---|---|
| Narrow | `python -m pytest tests/test_eval_run.py -q` | all pass |
| Full suite | `python -m pytest tests -q` | 0 failed |
| Real data | `python tools/eval_run.py compare tests/evals/baselines/v1.0.0.json tests/evals/baselines/v1.1.0.json` | prints the lines; note the exit code |

Run from the repo root with env `JOBHUNT_OFFLINE=1` and `PYTHONIOENCODING=utf-8`.

## Scope

**In scope**: `tools/eval_run.py` (`compare`, its docstring/usage text), `tests/test_eval_run.py`,
`CHANGELOG.md`, `docs/RELEASING.md` (one sentence, only if it describes the gate rule).

**Out of scope**: `run`, grading, the baselines, the tolerance rule for judged ads (net drop per metric stays).

## Git workflow

- Branch `imp-016-eval-compare` from `next`, PR into `next`.
- Commit message: `Eval gate fails when an ad was not judged`.
- Do NOT push or open a PR unless the operator instructed it.

## Steps

### Step 1: Failing tests

Add to `tests/test_eval_run.py`:

```python
def test_compare_fails_when_an_ad_was_not_judged():
    old = [result(EXP_GOOD, judgment(), f"{i:02}") for i in range(4)]
    errored = old[:3] + [{"ad": "03", "expected": EXP_GOOD, "error": "timeout", "got": {}, "grades": {}}]
    lines, regressed = eval_run.compare(run_of(old), run_of(errored, "0.4.0"), tolerance=2)
    assert regressed and "NOT JUDGED in the new run: 03 REGRESSION" in lines
    lines, regressed = eval_run.compare(run_of(old), run_of(old[:2], "0.4.0"), tolerance=2)
    assert regressed and "NOT JUDGED in the new run: 02, 03 REGRESSION" in lines


def test_compare_names_the_ads_a_metric_lost_and_gained():
    old = [result(EXP_GOOD, judgment(score=50), "00"), result(EXP_GOOD, judgment(), "01")]
    new = [result(EXP_GOOD, judgment(), "00"), result(EXP_GOOD, judgment(score=50), "01")]
    lines, regressed = eval_run.compare(run_of(old), run_of(new, "0.4.0"), tolerance=2)
    assert not regressed
    assert "Score inside the range: 1/2 -> 1/2 (lost: 01; gained: 00)" in lines


def test_compare_ignores_ads_only_the_new_run_has():
    old = [result(EXP_GOOD, judgment(), "00")]
    new = old + [result(EXP_GOOD, judgment(), "01")]
    assert not eval_run.compare(run_of(old), run_of(new, "0.4.0"), tolerance=0)[1]
```

**Verify**: `python -m pytest tests/test_eval_run.py -q` → the 3 new tests FAIL.

### Step 2: Compare by ad

Replace `compare`:

```python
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
```

The existing test asserts the exact string `"Score inside the range: 5/5 -> 2/5 REGRESSION"` is in `lines`.
With the new detail suffix that line becomes `... REGRESSION (lost: 02, 03, 04)` and the old assertion fails.
Keep the old test's meaning: change only that assertion to
`"Score inside the range: 5/5 -> 2/5 REGRESSION (lost: 02, 03, 04)" in lines`.

Update the `compare` entry in the module docstring (usage text at the top of the file): add "also fails when an
ad of the old run is missing or errored in the new run; lists the ads each metric lost and gained".

**Verify**: `python -m pytest tests/test_eval_run.py -q` → all pass.

### Step 3: Run it on the checked-in baselines

Run the "Real data" command for each pair of neighbouring baselines (v0.3.0→v0.4.0, ..., v1.0.0→v1.1.0).
Every command must finish without a traceback. Put the exit codes in your report. An exit code 1 on old
baselines is information, not a failure of this plan.

### Step 4: Docs and changelog

- `docs/RELEASING.md`: `grep -n "eval_run.py compare" docs/RELEASING.md`. If a sentence states what makes the
  gate fail, add: "It also fails when an ad of the old baseline was not judged in the new run."
- `CHANGELOG.md` under `## [Unreleased]` → `### Fixed`:

```
- `eval_run.py compare` (the release gate) passed when the new run had lost or errored ads. It now fails for
  any ad of the old run that the new run didn't judge, and lists the ads each metric lost and gained.
```

**Verify**: `python -m pytest tests -q` → 0 failed.

## Test plan

- `tests/test_eval_run.py`: 3 new tests, 1 changed assertion.

## Done criteria

- [ ] `python -m pytest tests -q` exits 0
- [ ] `grep -n "NOT JUDGED" tools/eval_run.py` → 1 match
- [ ] The 4 baseline comparisons of step 3 run without a traceback
- [ ] `git status --short` lists only the in-scope files and `plans/README.md`

## STOP conditions

- The "Current state" excerpt does not match the live code.
- A checked-in baseline has a result without `"ad"` or `"grades"` (traceback in step 3). Report the file.

## Maintenance notes

- The tolerance still applies to the net drop per metric. "lost" and "gained" lists are information only.
- Ads that only the new run has (a grown seed set) do not fail the gate.
