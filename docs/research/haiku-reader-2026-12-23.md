# Reading API ads on Haiku instead of Sonnet (2026-12-23)

**Question:** can `extract.py read` (headless `claude -p`, no tools) read the saved API ads on Haiku, instead of the
ad-reader subagent on Sonnet, without worse decisions?

**Answer:** yes. On the 33 labelled ads no metric loses more than one ad (the release gate allows two) and every
clear-cut tailor decision stays the same.

## Eval: same judge, two readers
`python tools/eval_run.py run --model sonnet` against `--model sonnet --reader-model haiku`, one run each, 33 ads.
Judge and first reader: `claude-sonnet-5-6`; second reader: `claude-haiku-5-5`.

| Metric | Read by Sonnet | Read by Haiku |
|---|---|---|
| In scope | 31/33 | 30/33 |
| Role type (in-scope ads) | 20/21 | 20/21 |
| Hard mismatch yes/no (in-scope ads) | 20/21 | 20/21 |
| Score inside the range | 20/21 | 19/21 |
| Tailor decision (clear-cut ads) | 30/30 | 30/30 |
| German level | 31/33 | 31/33 |
| Cost of the run, reading and judging | $2.47 | $1.17 |

Scores differ by 3.3 points on average (largest: 14), Haiku's 0.9 higher.

## The lists that scoring and tailoring use
- Requirements: 269 (Sonnet) and 253 (Haiku). Of Sonnet's 149 critical or high ones, 2 have no counterpart in Haiku's
  lists (matched by shared words, so a rough count). Haiku rates fewer as critical or high (107).
- Keywords: 584 and 543, 430 of them the same term. The ATS match of a draft can therefore differ a little from a
  Sonnet reading of the same ad.

## Not covered
- One run per reader: differences of one or two ads are noise.
- The ads are marketing and communication roles (the sample candidate's field). 40 live ads from another field were
  compared before on role type (40/40 as Sonnet) and German level (37/40) only.
- Pages, Indeed jobs and lists stay with the ad-reader subagent on Sonnet: they need a browser or a connector.
