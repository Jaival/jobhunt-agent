# Plan 028: Indeed short links are resolved on save; leads without a link are skipped, not failed

> **Executor instructions**: as in plan 022.
>
> **Drift check (run first)**: `git diff --stat b782d81..HEAD -- tools/extract.py ROUTINE.md templates/workspace/.claude/agents/ad-reader.md templates/workspace/.claude/agents/mail-reader.md tests/test_extract.py`

## Status
- **Priority**: P1 · **Effort**: S · **Risk**: LOW · **Depends on**: —
- **Category**: bug · **Planned at**: `b782d81` (`next`), 2026-12-10 · **Branch**: `fix/indeed-short-links` → `next`
- **Evidence**: `audit/lead-rejects-2026-12-10.md` (local, not in the repo)

## Why
About 40% of the leads the readers return fail on `extract.py save` (159 of 387 lead records, 5 runs
2026-11-23 to 2026-12-08). Each failure moves the whole reply to `data/ads/failed/` and the routine resends the task.
- 82 records (38 jobs): `to.indeed.com` short links, refused by `url_problems` (`tools/extract.py:184-185`). The
  Indeed connector returns only short links, so the reader rule "never the to.indeed.com short links"
  (`ad-reader.md:57`, `mail-reader.md:32`) cannot be met.
- 77 records (69 jobs): `url ""` (Gmail job alerts without a link, a few Indeed results), refused at
  `tools/extract.py:179-180`. An Indeed lookup by title and company found 1 of 5: the alerts come from another board.
- Redirect test: one `HEAD` on 10 short links gave `jk=<16 hex>` in the first `Location` for 8; the other 2 have no jk.

## Change
1. `tools/extract.py`: `resolve_short_link(url)` returns `https://de.indeed.com/viewjob?jk=<jk>` or `None`.
   - Only for host `to.indeed.com`; `None` when `JOBHUNT_OFFLINE` is set.
   - One `HEAD`, redirects off, timeout 10 s, no cookies; read only the `Location` header, never a body.
   - Accept `jk` (or `vjk`) only if it matches `^[0-9a-f]{16}$`. A network error gives `None`.
   - Network call in a small `short_link_location(url)` so tests replace it.
2. `save_reply` leads loop, before `lead_problems`:
   - a `to.indeed.com` url: replace with the resolved url; unresolved → `SKIPPED lead: short link unresolved | <title> | <company>`;
   - an empty url → `SKIPPED lead: no link | <title> | <company>`;
   - a SKIPPED lead is not bad: no resend, the reply is not set aside.
   - `url_problems` keeps refusing `to.indeed.com` (a lead must never be stored with one).
3. Prompts:
   - `ad-reader.md:57`, `mail-reader.md:32`: copy the job link as given (short links are fine; save resolves them);
     leave `url` empty when the source gives no link; never invent one.
   - `ROUTINE.md` (brief): one line "N leads without a usable link, not added" from the SKIPPED count.
4. `CHANGELOG.md` `[Unreleased]`, **Behaviour changes**: save resolves Indeed short links with one HEAD request;
   leads without a link are skipped and counted in the brief instead of failing the reply.

Not in scope: a lookup for no-link alert leads (1 of 5 found). Upstream fix later: find which alert sender sends no
link (one look at such a mail in a workspace session) and extend the mail-reader's link rule.

## Tests (failing first, `tests/test_extract.py`)
- `test_resolve_short_link_takes_only_a_hex_jk`: fake `short_link_location`; hex jk → viewjob URL; `jk=<script>`,
  no jk, other host → `None`.
- `test_resolve_short_link_makes_no_request_offline`.
- `test_save_skips_unresolved_short_links_and_leads_without_a_link`: offline subprocess save; exit 0, two
  SKIPPED lines, nothing in `data/ads/failed/`, the good lead in the same reply is still added.
- `test_indeed_short_links_are_refused` stays unchanged.
- `tests/test_prompt_commands.py` (prompt edits).

## Verify
`python -m pytest tests/test_extract.py -q`, then `python -m pytest tests -q`, then
`python -m ruff check tools tests examples` (`JOBHUNT_OFFLINE=1`, `PYTHONIOENCODING=utf-8`).

## Expected effect (same 5 runs)
FAILED lines 160 → about 15-30; about 30 Indeed jobs recovered (about 6 per run); the resends for these replies stop;
the 55 no-link alert jobs are counted in the brief.
