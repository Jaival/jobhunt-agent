# Lead rejects on `extract.py save` - diagnosis and fix proposal (2026-12-10)

Read-only diagnosis. No engine code changed, nothing committed. Scripts: `audit/leads_2026-12-10.py` (counts from
transcripts), `audit/shortlinks_2026-12-10.py` (redirect test).

## Where leads are rejected

- `tools/extract.py:598-602` (`save_reply`): every lead goes through `lead_problems()`; any problem prints
  `FAILED  lead` and counts as bad, so the whole reply file is moved to `data/ads/failed/` and the routine resends
  the task once (`ROUTINE.md:31`).
- `tools/extract.py:221-224` `lead_problems()` -> `url_problems()`:
  - `tools/extract.py:179-180`: `url` must start with `https://`; an empty `url` fails here ("no link").
  - `tools/extract.py:184-185`: host `to.indeed.com` fails ("Indeed short link").
- Prompts that cannot be met: `templates/workspace/.claude/agents/ad-reader.md:57` and `mail-reader.md:32`
  ("always `viewjob?jk=`, never the to.indeed.com short links"). The Indeed connector returns only short links
  (confirmed again today: `search_jobs` gave `https://to.indeed.com/...` as the job URL).

## Counts (5 routine runs, 2026-11-23 to 2026-12-08, t3 worktree sessions of the workspace)

| | FAILED lines | lead records in reader replies | unique jobs (title + company) |
|---|---|---|---|
| Indeed short link (`to.indeed.com`) | 51 | 82 | 38 |
| no URL, source "Gmail alert" | 77 (both no-URL kinds) | 63 | 55 |
| no URL, source "Indeed" | (in the 77) | 14 | 14 |
| other lead FAILED (reason not captured) | 17 | - | - |
| not leads (extract, mail, unreadable) | 15 | - | - |
| **total** | **160** | 159 of 387 leads (41%) | 107 |

Records exceed unique jobs because of the resend and because alerts repeat across days.

## Fix idea tested on real data

- **Short links:** 10 unique short links, one `HEAD` without following redirects, no cookies, no login.
  8 of 10 have `jk=<16 hex>` in the first `Location` (`de.indeed.com/uie/clk?...jk=...`). The other 2 redirect
  without a jk (`ctk`, `e`, `from` only) and the next hop is 403 (bot wall): treat them as unresolved.
  Expected: about 80% of short-link jobs recovered (about 30 of 38 in these 5 runs).
- **No-URL Gmail-alert leads:** all 55 have a real title and company (no empty or "unknown" company); none is
  already in `candidates.json`; 15 titles are already in `seen_jobs.csv`. A lookup by "title company" in the Indeed
  connector found 1 of 5 samples (and returned a short link again). The alerts come from another board, so an
  Indeed lookup does not identify them; a web search per lead would cost a reader call each.

## Proposal

1. **Resolve short links on save** (`tools/extract.py`, new `resolve_short_link(url)`, used in `save_reply` before
   `lead_problems`): only for `https://to.indeed.com/<path>`; one `HEAD` with redirects off, timeout 10 s; read only
   the `Location` header; accept `jk` only if it matches `^[0-9a-f]{16}$`; rewrite `url` to
   `https://de.indeed.com/viewjob?jk=<jk>`. No body is read, so no untrusted text enters the run. Skipped when
   `JOBHUNT_OFFLINE=1`. About 15 lines.
2. **Skip instead of fail:** an unresolved short link or an empty `url` prints
   `SKIPPED lead: <reason> | <title> | <company>`, is not bad (no resend, reply not moved to `failed/`), and
   `ROUTINE.md` lists the count in the brief ("N alert leads without a link, not added"). About 10 lines plus one
   ROUTINE.md sentence (Behaviour change).
3. **Prompts:** drop the impossible "never the to.indeed.com short links" rule in `ad-reader.md:57` and
   `mail-reader.md:32`; tell the readers to copy the link as given and to leave `url` empty rather than invent one.
4. **No lookup for no-link leads** now (1 of 5 found). Revisit if the brief's skip count stays high: the better
   fix is upstream (find which alert sender gives no link and add it to the mail-reader's link rule), which needs
   one look at such a mail in a workspace session.

### Failing tests first (`tests/test_extract.py`)

```python
def test_save_resolves_an_indeed_short_link(ws, tool, monkeypatch):
    monkeypatch.setattr(tool.extract, "resolve_short_link",
                        lambda url: "https://de.indeed.com/viewjob?jk=0123456789abcdef")
    out = save(ws, tool, leads=[lead(url="https://to.indeed.com/aabbcc")])
    assert "LEAD    indeed-0123456789abcdef: NEW" in out and "FAILED" not in out


def test_save_skips_an_unresolved_short_link_without_failing(ws, tool, monkeypatch):
    monkeypatch.setattr(tool.extract, "resolve_short_link", lambda url: None)
    out, code = save_code(ws, tool, leads=[lead(url="https://to.indeed.com/aabbcc")])
    assert "SKIPPED lead: short link unresolved" in out and code == 0
    assert not (ws / "data/ads/failed").exists()


def test_save_skips_a_lead_without_a_link(ws, tool):
    out, code = save_code(ws, tool, leads=[lead(source="Gmail alert", url="")])
    assert "SKIPPED lead: no link" in out and code == 0


def test_resolve_short_link_takes_only_a_hex_jk(monkeypatch):
    # fake opener: Location ...?jk=<script> -> None; ...?jk=0123456789abcdef -> viewjob URL; non to.indeed host -> None
    ...
```

(`save`, `save_code`, `lead` are small helpers over the existing `ws` / `tool` fixtures, as in
`test_save_stores_extracts_leads_and_unreadable`.)

## Expected effect (same 5 runs)

- `FAILED` lines: 160 -> about 15-30 (the extract/mail errors, plus the 17 uncaptured lead fails if they are other
  causes). The 128 short-link / no-URL `FAILED` lines become `LEAD ... NEW` (about 80% of short links) or
  `SKIPPED` lines.
- Resends: the reader re-calls for these replies stop (82 short-link records for 38 jobs show the waste).
- Jobs gained: about 30 Indeed jobs over 5 runs (about 6 per run). The 55 no-link alert jobs stay lost but are
  counted in the brief.
