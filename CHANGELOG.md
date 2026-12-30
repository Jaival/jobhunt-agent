# Changelog

What each engine release changes, with the setting to use. "update the engine" reads this to match the wishes in
your custom.md. The layout follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the version numbers
follow [docs/RELEASING.md](docs/RELEASING.md). Each release lists:

- **Added / Changed / Fixed:** new features and settings, changes to existing ones, bug fixes.
- **Behaviour changes:** anything that changes, for a workspace you haven't touched, which jobs are found or kept,
  their scores, or what the documents say. Read these before updating.
- **Migration:** what "update the engine" changes in your workspace files. Config version = the `config_version`
  in config.yaml that the engine reads (`upgrade.py migrate` updates older files).

## [Unreleased]

## [2.1.1] - 2026-12-30: reader security hardening and mail-reader fix

### Fixed
- **Untrusted link and ID hardening:** `extract.py` now rejects job URLs with brace characters (`{`, `}`) or `&`
  outside `key=value` query parameters, accepts Indeed job IDs (`indeed-<jk>`) only for 16-character hex keys on real
  `indeed.com` hosts, checks listing titles, companies and URLs before `extract.py pending` prints them, and never
  echoes refused values or unknown field names when `extract.py save` rejects a reply.
- **Safer routine commands and Auto-mode warning:** `ROUTINE.md` now passes job IDs (`ledger.py set <id>`) instead of
  raw URLs after tailoring, single-quotes URLs in shell commands, and notes that Claude Code's Auto-mode `UNREVIEWED`
  warning on a `saved (N characters)` reader reply is expected because the hook replaces the report text.
- **Mail reader and ad reader replies:** replies no longer fail when the model adds an extra top-level key (such as
  `note`) or copies a tracking link over 500 characters: `extract.py save` drops unknown top-level keys silently when
  valid reply keys are present, skips leads with >500-character `http(s)` links like missing links, and the reader
  prompts explicitly forbid extra keys and long tracking links.

## [2.1.0] - 2026-12-29: cheaper runs, fewer lost jobs

### Behaviour changes
- The daily run has no limit on drafts: a weekday run tailors every job with a score of 70 or more and no hard
  mismatch. Before, it tailored up to 6 per run, and 3 while more than 10 drafts waited to be sent. To set a limit
  of your own, write it in your CLAUDE.md. A good job that a run didn't get to stays a candidate for 7 days: the new
  command `ledger.py waiting` lists the jobs with a score of 70 or more and no draft yet.
- The brief's Decisions list has at most 5 open items: first up to 3 drafts to send today, then jobs to tailor, then
  one skill question. Before, every new item was added and the open ones stayed for 7 days, so the list grew to about
  30 lines. "Skip the draft" lines are gone (write `skip` instead of `sent` in a draft's line; unsent drafts are
  still archived after 14 days), and `decisions.py` no longer carries over an unticked `sent` or `skip` line.
- The brief's "Apply today" table holds the 3 best drafts that wait, not only the ones built that day.
- The daily run scores and records its jobs with one command, `ledger.py score`: it writes one line per job to
  data/scores.txt, and the command computes the fit scores, saves everything to the ledger and names each job that
  still has no line. A scored job below 60 is saved as `skipped` (before, the run chose the verdict). Before, a run
  called `score.py` and `ledger.py set` for every job or wrote a script for it.
- The brief's lists "Skipped" and "Drafts waiting to be sent" come from the ledger and the tracker view: the new
  `brief.py fill` writes them into the brief. "Student roles" and "Also worth a look" are now one table, "Scored 60+,
  not tailored", with score, type, location, German level, posted age and note.
- A site whose ads could not be read on 3 run days in a row (the Indeed connector, LinkedIn's job pages) is left out
  for a week: `extract.py pending` prints `SKIPPED <site>: N job(s) until <date>` instead of its task lines. After
  the week it hands out 3 of them, and the rest as soon as one is read. A job you name yourself
  (`tailor <url>`) is always tried. Before, every run asked for every such ad and failed.
- The guard also checks script files: `python x.py`, `bash x.sh`, `./x.sh`, `node x.js` and `& x.ps1` get the checks
  that inline code already had. Before, a script could write into engine/ or send CLAUDE.md to any site. A Python script
  is judged by what it writes, runs and fetches, so a script that only runs the engine's tools or mentions "engine" in a
  text passes. If a script of your own calls a site, add the site to sources.md. A script that opens a raw connection
  (`socket`, `smtplib`, `http.client`) or is larger than 100 KB is blocked. Scripts in engine/, engine-new/ and
  .claude/ aren't checked: a run can't change them. That is new for engine-new/ (the next engine during an update): only
  the update's own commands add and remove it.
- The daily run has the saved API ads (Arbeitsagentur, Arbeitnow, watchlist companies) read by `extract.py read`:
  headless `claude -p` calls without tools, 8 at a time, on Haiku. Before, the ad-reader subagent read them on Sonnet. It still
  reads pages and Indeed jobs, and every ad that `read` couldn't extract (no `claude` command on PATH, a usage limit).
  `extract.py read --model sonnet` reads them on Sonnet as before. The comparison is in
  docs/research/haiku-reader-2026-12-23.md.
- The readers' replies stay out of the daily run's own session: the reader-reply hook saves each one and the session
  gets the word "saved". The run then reads the jobs with the new `extract.py show`, which prints what scoring needs
  in about a fifth of the size. The hook now also runs on the SubagentHandback tool (Auto mode); "update the engine"
  adds that entry to `.claude/settings.json`. Without the entry, or when a reply can't be saved, the session gets the
  whole reply as before.
- A job that a run didn't read (its page was blocked, or the run never got to it) comes back in the next run, also
  when it came from a job alert, Indeed or a listing page. Before, only API jobs still inside the search window came
  back; the others were lost, although the brief said the next run would try them. After a second run without a
  result the job is dropped, and the brief's Sources line says how many. Expect more reader tasks on the first run
  after the update.
- An open "Do you know ...?" question leaves the Decisions list when skills.md answers it, under this name or an
  alias. Before, it stayed for 7 days unless you ticked it.
- A run that a scheduler starts in a git worktree of the workspace now works on the workspace itself, with the guard
  on. Before, the guard was off in a worktree without `engine/`, and the readers' replies, and sometimes the whole
  run's results, stayed in the worktree. When the workspace has worktrees, `setup_check.py --init` writes
  `JOBHUNT_ROOT` and an additional directory into `.claude/settings.json`; you commit and push that file. Workspaces
  without worktrees don't change.
- `setup_check.py` stops when `JOBHUNT_ROOT` names a folder without a workspace (it was moved), instead of starting
  the setup interview there.
- Indeed short links (`to.indeed.com`) from the readers are no longer refused: `extract.py save` resolves each
  one with a single HEAD request to Indeed (only the redirect's job key is used, no page is read) and adds the
  job. A lead without a usable link (a job alert that gives none, or a short link that doesn't resolve) prints
  `SKIPPED lead` instead of `FAILED`: the reply is no longer set aside and the reader task is not sent again.
  The brief's Sources line counts these leads. With `JOBHUNT_OFFLINE=1` no request is made.
- The daily run no longer ends early to report progress or ask a question: ROUTINE.md tells it that nobody reads
  its messages until it ends and that a message with no tool call ends the run. Before the final summary it checks
  that every step is done or skipped by its own rule and that no tailor subagent is still running. An action that
  RULES.md says needs your yes is skipped and listed under "Your actions", as before.
- The daily run and the tailor no longer read CLAUDE.md again: Claude Code loads it (with RULES.md) at the start of
  the session, so ROUTINE.md and the tailor read it only when it is missing from their context.
- Jobs built that day which are not in the brief's "Apply today" table are listed under "Drafts waiting to be sent"
  with their personalise sentence and ATS match (ROUTINE.md step 5 and step 8 said different things).
- The guard now lets the ad reader call only what it needs: reading files, web search and fetch, the Indeed job
  tools and obscura's `browser_navigate`, `browser_markdown`, `browser_evaluate`, `browser_links` and
  `browser_close`. Another browser or MCP server (for example the T3 Code one) is blocked and listed in the brief.
  Both readers also no longer get the T3 Code tools. The reader's agent files are yours once installed: the guard
  part applies to every workspace, the agent part when "update the engine" refreshes them.
- The guard's leak check reads a hyphenated URL slug with words up to 40 characters (before: 30), so job links
  with long German words are no longer blocked.
- A ledger match by company and title now needs a company. A job without one matches by link or id only.
- The brief's Sources line says whether the run had the obscura browser or WebFetch only.
- LinkedIn and XING in the sources.md template: single job pages from alert emails, no search crawling. Your own
  sources.md is not changed.
- StepStone in the sources.md template: search pages without a ?... part, which its robots.txt disallows. The
  search is no longer narrowed to the last 7 days, IT or English ads by the URL.
- EnglishJobs.de is off in the sources.md template: its job pages mostly can't be read (bot checks, empty pages).
- When git is set to sign commits and can't (nobody there to enter the PIN), the daily run lists the uncommitted run
  under "Your actions" with the command to run. The engine never turns signing off; the next run's commit includes
  the changes anyway.
- The reviews follow the state, not the weekday: every run (weekends too) asks `outcomes.py` what is due. The weekly
  review comes when the briefs of the last 7 days have none, so a missed Friday is made up at the next run. The CV
  review comes when the last one is more than 13 days old, or after 5 rejections in 7 days that it didn't cover.
  A new workspace gets its first reviews after a week.
- New outcome review: after 20 applications sent without an interview, or 10 new rejections, the run writes
  `reviews/<date>_outcome-review.md` and proposes one change under "Your actions". Nothing changes without your yes.
- The daily search covers the days since the last full brief (3 to 14) instead of always 3, so a gap loses no ads.
- The Arbeitsagentur search asks for 7, 14 or 28 days and drops the older ads itself. The API ignores other numbers,
  so the old 3-day search got ads of every age and reached the page limit sooner. Expect a few more new jobs.

### Changed
- The release eval judges on Sonnet, the model the daily run usually uses, and reads the ads on Haiku
  (`eval_run.py run --model sonnet --reader-model haiku`); compare only baselines recorded on the same models
  (docs/RELEASING.md).
- `extract.py read` prints the model and the total cost of its `claude -p` calls.
- The `status` skill no longer caps its reply at 15 lines; it gives a short at-a-glance summary.
- Playbook section F's heading no longer refers to an earlier follow-up rule.

### Added
- `eval_run.py run --reader-model`: another model for reading the ads than for judging them.
- `sources.py status "<platform>=ok <counts>" ...` updates the Status column of several sources.md platforms in one
  call. The daily run uses it.
- Job boards without an API can be listed in code instead of by a model: `search.web` in config.yaml takes search
  pages of StepStone (without a query string that its robots.txt disallows), GermanTechJobs and Stellenwerk, and
  `search.web_careers: true` adds the
  companies.md careers pages without an API endpoint. Both need the obscura browser (`search.obscura` when it
  isn't on PATH) and are off until you set them. New jobs go to the ad reader by their link; listing pages use no
  tokens. A page behind a bot check is reported as an error and left alone.
- `outcomes.py` (reads only) counts what came of the sent applications: sent, rejected, interview, offer, no reply and
  the days to an answer, for all and by role type, source, German level, ad language, score and ad age. Groups with
  fewer than 10 answers get no rate. A line `**Change:** <date>, <sentence>` in an outcome review is measured: the
  numbers before and after it. The next change waits until 20 applications were sent after it.
- `search_jobs.py --days auto`: the days since the last full brief plus one, between 3 and 14.
- `extract.py repair [--dry-run]` restores umlauts that earlier engines damaged on Windows in the saved ad extracts
  and the ledger. A row whose repaired key another row already has is listed and left alone.

### Fixed
- The guard no longer fails on a command with a URL pattern such as `https://[^ ]+`. The error let the whole command
  through unchecked.
- In Auto mode a closing text after the ad reader's report is no longer saved in place of the report.
- On Windows, umlauts and other special characters in the readers' replies are stored correctly (before: "Ã¼" for
  "ü"), so titles, keywords and ledger matches of German ads are right. A reply with certain characters, such as a
  closing quotation mark, is no longer lost.
- In Claude Code's Auto mode the readers' replies are saved by the hook too. Before, the hook found no reply there and
  the daily run had to write each one out itself.
- `history.py commit` prints `not committed: git could not sign (...)` and ends with exit code 1 when git can't sign
  the commit, instead of a stack trace.
- In the Claude app the guard no longer blocks the mail reader's Gmail searches. The app names the Gmail connector by
  an id (`mcp__7d0bd227-...__search_threads`), and the guard looked for "gmail" in the name, so no mail was read.
- The guard no longer blocks a tailor's `cat > job.md <<EOF` when the text names `engine/tools` in a `$(...)` and
  contains a word like "M.Sc." (read as the PowerShell command `sc`). When the line is only
  `cat > <file>.md|.txt|.csv|.json <<EOF` (or `<<'EOF'`), the heredoc's text is no longer checked as a command;
  its `$(...)` and backticks still are. Any other heredoc is checked as code, as before. A variable set from `$(...)` is no longer
  replaced by a cut-off part of it.

### Migration
- "update the engine" runs `extract.py repair` once, as a dry run first, and repairs after your yes.
- Only when your scheduler uses git worktrees: after the update commit `.claude/`, and push it when the worktrees
  start from a remote branch (SETUP.md, "Schedulers that use git worktrees").

## [2.0.1] - 2026-12-04: upgrade guide

### Added
- An upgrade guide for v1.1.0 to v2.0.0 ([docs/upgrading/v2.0.0.md](docs/upgrading/v2.0.0.md)): what "update
  the engine" installs, the steps to do yourself (the Portal answers section, the scheduled task text), the build
  checks that can fail now, and what changes in the daily run. Docs only: no tool, prompt or document changes.

## [2.0.0] - 2026-11-24: keywords & leaner runs

### Added
- Ad extracts hold the ad's key terms (`keywords`: up to 20, each with its importance and where the ad names
  it), the words an applicant tracking system searches a CV for. The ad reader fills them in; `extract.py save`
  drops a bad term instead of the whole extract. Extracts saved before this have none and stay valid.
- `keywords.py check <folder>` matches the ad's key terms against the CV, the letter and your files and gives an
  ATS match (the weighted share of the terms your CV shows). Each term is `cv`, `letter`, `addable` (you have it,
  the CV doesn't show it yet), `learning`, `no` or `confirm` (nobody knows yet). Aliases (k8s = Kubernetes,
  Datenbanken = databases) come from `engine/templates/keyword_aliases.yaml` and your skills.md.
- skills.md keeps your answers about skills ads ask for: `keywords.py fact "<skill>" yes|learning|no --note
  "<where>"`. A `yes` row (it needs a note) counts as your own fact in the builder's grounding check.
- Skill questions in the brief: on weekdays the Decisions list asks about up to 5 terms recent ads wanted that
  none of your files mention: `` - [ ] Do you know Agile? (asked by Acme) `skill Agile=?` ``. Replace `?` with
  `yes <where you used it>`, `learning` or `no` and tick it; the next run writes it to skills.md. Or tell Claude in
  the workspace ("I know Agile from Maven"): the new `skills` skill records it.
- `revise <folder>: <change>` (new `revise` skill): the tailor subagent edits and rebuilds a draft in a fresh
  context, instead of a long chat in your session. A chat after the daily run was the biggest token cost measured
  (docs/research/token-usage-2026-11-08.md); a revise costs about what one tailoring does.
- Each draft gets portal-answers.md: the answers application portals ask before anyone reads the CV (start date,
  hours, work permit, salary, languages, notice period, relocation, driving licence), from a new "Portal answers"
  section in CLAUDE.md. Empty values say "ask the candidate". Onboarding asks for them; setup_check warns when
  the section is missing (add it from engine/templates/workspace/CLAUDE.md).

### Changed
- The daily run keeps its context smaller: `setup_check.py --quiet` (new option) prints only the version, TODO and
  warn lines and the verdict; the outreach section of the playbook (E) is printed only when a job needs outreach;
  and ROUTINE.md tells the run to print only what a step names. Every output stays in the run's context and is paid
  for again on each later call (13 Nov run: 53k → 155k tokens).
- The daily run calls the ad reader and the tailor in the foreground (`run_in_background: false`): the reply
  comes back as the call's result, so the run no longer spends turns waiting with `sleep` or empty turns
  (51 such calls, 5.4M tokens in 10 runs; docs/research/token-usage-2026-11-08.md). The ad reader also drops
  the Desktop tools it never uses (file sending, plugin search, the Claude browser), whose schemas loaded on
  every call.
- The ad reader puts a job under `unreadable` with the reason `connector error` when Indeed's `get_job_details`
  fails, instead of retrying. The tailor stops at once on a guard block or permission refusal.
- The workspace permission template denies Desktop tools that no run or session in a workspace has used (plugin
  install and search, worktrees, the terminal, session, sidebar, window and connector tools, the Chrome
  extension), so their schemas no longer load on every call. Tools you use yourself in the workspace (the Claude
  browser, file sending, widgets, scheduled tasks) stay. Migration: `setup_check.py --init` or "update the engine"
  adds the rules to `.claude/settings.json`.
- The ad reader's replies are saved by a hook (`.claude/hooks/reader_reply.py`, SubagentStop) to
  `data/ads/incoming/`, and `extract.py save data/ads/incoming/` stores all of them; a reply that saved cleanly is
  deleted, a failed one stays. The daily run and the `tailor <url>` command no longer copy each reply into
  incoming.json themselves (397k characters re-typed in 10 runs). Without the hook they fall back to the old way
  and say so. Migration: `setup_check.py --init` or "update the engine" installs the hook.
- The daily run and the tailor print only the playbook sections they use (`python engine/tools/playbook.py A B E F
  G`, Fridays also H and I; the tailor B C D) instead of reading the whole career-ops-playbook.md: about half
  the text in every later call of the run. New tool: `playbook.py`. If your scheduled task's instructions tell it
  to read engine/career-ops-playbook.md, drop that part: ROUTINE.md says which sections to print.
- Rejections and interview invitations are recorded with a tool: `python engine/tools/tracker.py status <folder>
  --status Rejected|Interview|Offer [--response-date ...] [--interview-date ...]`, with the same backup and
  Excel-open check as `add_applied.py`. The daily run no longer edits the Excel file itself.
- The builder warns when application.md sets a recipient, subject or date that cv/layout.yaml doesn't map
  (the master letter's own text would stay), and lists numbers that come from the ad only.
- ROUTINE.md: the daily run reads the master CV with `cv_map.py outline` (it had no allowed way to read a
  .docx), names failed sources and goes on, skips steps 3 to 5 when nothing is new, and writes the "Setup
  needed" brief when a scheduled run finds the setup unfinished.
- For contributors: CI runs `ruff check` (syntax errors and pyflakes only), and CLAUDE.md in the repo root
  lists the checks and the branch and changelog rules.
- The README now says who the engine is for (student and first-job roles in Germany, any field), who it is not
  for yet (experienced professionals, apprenticeships, freelance) and what it needs.

### Fixed
- `extract.py save` no longer stops with a traceback on a reader reply that isn't UTF-8 or can't be read. It
  prints FAILED for that file, sets it aside in `data/ads/failed/` and saves the other replies.
- `search_jobs.py` prints API titles, companies and locations without control characters and cut to 200
  characters. A new job whose title, company or location holds a link or an instruction, or whose link has
  shell characters, prints as `NEW ... SUSPICIOUS (reader will check)` without that text; the ad reader still
  reads it.
- The guard hook stopped checking network calls when config.yaml had a `profile:` that wasn't a mapping, and
  let a blocked call through when data/guard.json wasn't a JSON object. Both now keep blocking.
  `guard.py --status` adds a "guard errors" line when the guard itself failed on a call, and
  `setup_check.py` tests the guard with a network call as well as a send call.
- The guard hook now also blocks these writes into engine/, .claude/ and the master files: downloads with an
  output file (`curl -o`, `wget -O`, `-OutFile`), the `>|` redirect, PowerShell aliases (`sc`, `ri`, ...), paths
  that reach a protected folder through `..`, the Windows `\\?\` path prefix, git commands that change the
  engine's work tree (checkout, reset, stash, ...) from Bash, and `python engine/tools/../...`. Page scripts
  can't call `requestSubmit`. The update steps in UPGRADING.md (fetch, tag, worktree, show) are unaffected.
- A job you ticked as "tailor" in the brief (or added with `extract.py add`) was dropped from
  data/candidates.json by the next search, so it was never read or tailored. The search now keeps such jobs
  until the ledger has them.
- The tracker is saved to a temp file and swapped in, so a run that is cut off can't leave a half-written
  Excel file.
- `add_applied.py` treated a folder as "already in the tracker" when its name was the start of another
  folder's name (`..._Acme_Data` vs `..._Acme_Data-Engineer`) and moved it to _sent/ without a row.
- An application confirmed by email now also gets the ledger verdict `applied`.
- The docs promised a tracker/pending_rows.csv fallback that never existed; when the tracker is open in
  Excel the brief now lists what to run again.
- A CV over 2 pages or a letter over 1 page stayed in the folder under its final name although the build
  failed: the page check ran after the files were renamed. The builder now exports and checks the temp files
  and writes the final .docx and PDF only when every check passed.
- A date in application.md that isn't YYYY-MM-DD, or a crash of Word / LibreOffice during the PDF export, gave
  a traceback and left ~build_ files behind. Both are reported as normal build messages now, and temp files
  are always removed.
- Student letters: the builder required a phrase like "as soon as possible" even when your CLAUDE.md gives a
  start date. A date in the letter ("from 1 March 2027", "ab 01.03.2027") now counts as the start.
- A reader reply with an invalid item stayed in data/ads/incoming/ and was read again on every run, which
  repeated its FAILED lines and could mark a live job as closed. It now moves to data/ads/failed/ after its
  valid items are saved.
- Reader output: line breaks and other control characters are removed from every field, and a job link with a
  space, quote, backtick, `$`, backslash, `<`, `>`, `|` or `;` is rejected (also by `extract.py add`).
- `ledger.py record` recorded jobs that were never read (no extract, no read error) as "screened", so they
  didn't come back. They now stay out of the ledger until the reader has read them.
- `ledger.py set --verdict` accepts only screened, skipped, closed, tailored, applied, rejected, interview or
  offer; a typo stops with an error.
- The same job with another gender form ("(m/w/divers)", "Kaufmann/-frau", "Berater/in", "Entwickler*in",
  "Manager:in") counts as seen.
- "update the engine": `upgrade.py apply` put local engine edits aside before it knew there was an update, and
  lost track of them when there was none. `upgrade.py rollback` stopped before it restored config.yaml when the
  local edits didn't apply cleanly. `migrate` deleted the comment lines after a config key it removed. A damaged
  upgrade.json now gives a message instead of a traceback.
- `eval_run.py compare` (the release gate) passed when the new run had lost or errored ads. It now fails for
  any ad of the old run that the new run didn't judge, and lists the ads each metric lost and gained.
- One failed Arbeitnow page (an error page, a changed field) dropped every Arbeitnow job of the run. The pages
  already read are now kept and the error is counted in the source line. The search also says when its 7-page
  limit left out older jobs.
- In a workspace that already was a git repo before setup, the daily commit added engine/, backups/ and Office
  lock files. The ignore lines now go to .git/info/exclude; your .gitignore is not changed. Files such a repo
  already tracks stay tracked: `git rm -r --cached engine backups` removes them from the history going forward.
- `setup_check.py` said "engine is up to date" when it couldn't reach GitHub; it now says the check didn't run.
- `setup_check.py` warns when `university` in config.yaml is empty or isn't the one in your CLAUDE.md.
- A ticked decision written as `[x ]`, `[ x]` or `-[x]` is now read as ticked.
- `setup_check.py --init` and "update the engine" save a changed file under .claude/ (an agent or skill you
  edited) to backups/claude-files-<date>/ before they replace it.
- The archive reason for a cold application says "2 follow-ups drafted": the engine doesn't know if you sent them.

### Behaviour changes
- The ad reader also returns the ad's key terms (`keywords` in data/ads/<id>.json).
- The tailor runs `keywords.py check` before writing (to show the terms you have) and after the build: job.md's
  "Keyword coverage" is the tool's table, the tailor's reply has a `keywords` line, and the brief's "Apply today"
  table shows the ATS match.
- The builder's grounding check also accepts terms from skills.md rows marked yes.
- The guard stops the tailor subagent from writing CLAUDE.md, projects.md and skills.md (any tool, and
  `keywords.py fact`): those files are what the build's grounding check trusts, so a tailor must not add a fact
  to pass it. The daily run itself and the `skills` / `revise` skills still write skills.md.
- An ad keyword with `=`, a backtick or `|` is dropped: it could otherwise pre-fill a brief's skill question
  (`skill Go=yes at Acme=?`) or break the skills.md table. setup_check warns when skills.md is missing.
- Apply early: among jobs within 5 points of each other, the daily run tailors the newer ad first, and the brief
  shows each job's posted age.
- The tailor, ad reader and mail reader run on Sonnet (`model: sonnet` in their files), also when your own session
  runs a bigger model. They ran on Sonnet in every measured run; the pin keeps it that way.
- Untrusted pages, ads and mail have less say over what the daily run does:
  - Watchlist endpoints are found by the ad reader, not the run itself: `extract.py pending` hands out an
    `endpoint | <company> | <careers page>` task for each companies.md row without an Endpoint (again after 30
    days when none was found), and `extract.py save` writes the endpoint into companies.md only in the
    Personio, Ashby, Greenhouse or Lever API form. The run no longer opens career pages itself. New command for
    an endpoint you found: `python engine/tools/extract.py endpoint "<company>" <url>`.
  - `search_jobs.py` reads a watchlist endpoint only when its host is the ATS's exact API host (before,
    `https://evil.example/api.ashbyhq.com/...` counted as Ashby); another endpoint, such as Workday or
    SmartRecruiters, is listed as `skipped` in the Watchlist status line.
  - The guard's host allowlist takes only the Careers page column of companies.md, plus every host in
    sources.md and the job APIs as before. Hosts written elsewhere in companies.md no longer allow curl or
    WebFetch.
  - `extract.py pending` and `add` record the tasks they hand out in data/ads/tasks.json. A reader reply may
    save an extract, or mark an ad unreadable or gone, only for a job handed out that day; for another job in
    candidates.json `save` prints FAILED, so a page can't hide other jobs.
  - The mail reader also returns the sender's domain. A `sent` confirmation from a sender that is neither a
    known application portal nor the site of a draft's job link prints `MAIL sent UNVERIFIED`; the run then
    doesn't add the tracker row but puts a `sent <folder>` item in the brief's Decisions for you to tick.
  - Migration: `setup_check.py --init` or "update the engine" copies the new ad-reader.md and mail-reader.md
    into `.claude/agents/`. Until then no endpoint is found and every `sent` mail prints UNVERIFIED.
- The guard hook reads Bash and PowerShell more like a shell does, and blocks more:
  - A multi-line command is split into its lines, outside quotes and heredoc bodies. Before, a file write on one
    line and `python engine/tools/...` on the next counted as one part and was blocked as a write into engine/.
    Code in `python -c "..."` or a heredoc is checked as one part, so a script that names an engine/ path in one
    statement and writes to it in another is blocked. Comments are skipped; `<<` in `$((...))` isn't a heredoc;
    a heredoc word with quotes in it (`<<E"O"F`) ends where Bash ends it.
  - An engine tool call is exempt from the write checks only when it runs nothing else: one with `$(...)`,
    backticks, `<(...)` or a second line is checked like any command.
  - Shell variables set in the same command (`p=engine/x; rm $p`, PowerShell `$p = '...'`) are replaced by their
    value before the checks, for the read-only paths and for the allowed hosts. Bash names are case-sensitive;
    `name=` inside a quoted string isn't an assignment.
  - `cd`, `pushd`, `popd` and `Set-Location` are followed, so `cd engine && rm RULES.md` is blocked. A write after a
    cd the guard can't follow (a variable, `cd -`, a substitution) is blocked.
  - curl, wget and Invoke-WebRequest/RestMethod must have their URL written out: `$(...)`, backticks, a variable
    the guard can't read, no URL at all (`xargs curl`), config or URL-list files (`-K`, `--config`, `-i`, `-e`)
    and `@file` / `-InFile` bodies are blocked.
- Replies to your applications (confirmations, rejections, interview invitations) are read by the ad reader, as a
  new `list mail | <since>` task, instead of the daily run opening Gmail itself. The reader returns names and
  dates only; `extract.py save` checks them like leads (no links, addresses or instructions) and prints a `MAIL`
  line each, which step 7 matches to your folders. The main run no longer reads mail text (RULES.md rule 7).
- The guard hook now also blocks: writes to its own files (data/guard.json, data/guard.log), `git push` and
  `git remote add / set-url / rename` from Bash or PowerShell, a URL with a backslash before its path, and a
  WebSearch query that holds your name, email or phone number. `setup_check.py --init` (or "update the engine")
  updates the hook matcher in .claude/settings.json so WebSearch reaches the guard.
- The builder's placeholder, banned-phrase and `never_write` checks now read the whole document, including
  headers, footers, text boxes and tables inside tables. A master CV or letter with `[`, `]` or a banned phrase
  in such a place now fails the build until it is fixed.
- Angle-bracket placeholders (`<role at company>`), TBD, TODO, XXX and "lorem ipsum" fail the build like
  square brackets do.
- Numbers with a unit ("10k", "2.5M", "3 Mio" written as "3mio") are checked against your files and the ad;
  before, they were skipped.
- Jobs whose ad the reader classes as role type Other (experienced, freelance, apprenticeship) are skipped with
  the reason "role type". Outreach drafts are written for jobs with a score of 70 or more only (playbook E
  already said so). On Mondays, weekend jobs that scored 70 or more are tailored first. RULES.md rule 3 now
  says what the rubric already did: C1/C2 German is a hard mismatch for junior roles; for student roles it
  lowers the language sub-score.
- Mail is read by a new `mail-reader` subagent (.claude/agents/mail-reader.md) that has Gmail read tools only;
  the ad reader no longer has mail tasks. An instruction hidden in an ad or an email can no longer combine
  reading mail with opening web pages. The guard hook enforces the split. Costs one more subagent call per run.
  `setup_check.py --init` (or "update the engine") installs the new agent file and updates the reply hook.

### Migration
- "update the engine" (`setup_check.py --init`) adds an empty skills.md to the workspace.

## [1.1.0] - 2026-11-08: your own design

### Added
- `font: keep` in config.yaml: the builder keeps the master CV's and letter's own fonts instead of setting every
  font to one family, so a two-font design (for example a sans text font and a mono font for headings and dates)
  survives tailoring, and the PDF export and page check can stay on. `fallback_font` may now be a map from font
  to substitute (`{Inter: Arial, JetBrains Mono: Consolas}`); a single name still applies to every font.
- `never_write:` in config.yaml: phrases or regexes that must never appear in a CV or letter (for example a
  fact your CLAUDE.md forbids); a match fails the build. (#88)
- The grounding check also reads numbers written as words ("three", "twenty-five", "zwölf"; not "one"/"ein").
  One that isn't in your files or the ad is a warning; `grounding_number_words: fail` makes it an error. (#88)
- The letter's tagline line can be tailored: map it as `letter: headline:` in cv/layout.yaml; the builder fills it
  from `letter_headline:` in application.md (one text or `{de: ..., en: ...}`), else from `cv.headline`. A set
  `letter_headline` is grounded like the CV headline. (#90)
- Project pool: a section in cv/layout.yaml with `max: N` and `further: {starts_with: "..."}` keeps the first N
  items in the job's order as full blocks and names the others at the front of the list after ': ' on the
  further line, so the master can hold more projects than fit on 2 pages. (#91)

### Fixed
- One stale cv/variants.yaml entry (its master text no longer in the master CV) stopped every build. Now only
  builds that pick or reorder it stop; the others print a warning, and `cv_map.py check` lists stale entries. (#89)

### Migration
- Config version 2, unchanged. The new settings (`font: keep`, `never_write`, `grounding_number_words`,
  `letter_headline`, a project pool) are all optional: without them the documents stay the same
  (`upgrade.py compare`: SAME DOCUMENTS on both sample workspaces).
- `upgrade.py migrate` updates `.claude/agents/tailor.md` (it orders a project pool).

## [1.0.0] - 2026-11-01: versioned & interactive

### Added
- Release channels: `engine_channel: stable` (the default) in config.yaml updates the engine to the newest release
  tag only; `engine_channel: next` follows the `next` branch, for testers. `upgrade.py status` shows the channel and
  the update it would get, and `setup_check.py` (so the daily brief) says "engine update available (release
  vX.Y.Z)" only for a newer release on stable.
- Version stamps: the daily brief starts with `engine X.Y.Z (commit) · model <id>`, each job.md has an
  `- **Engine:**` line, and `ledger.py record --model <id>` stamps the engine version and model on every row it
  adds (as `set` already did). Your CV and letter files stay free of them: their metadata names only you.
- Commands you can type in Claude Code, as skills in `.claude/skills/` (README "Commands"): `tailor <url>`
  reads, scores and tailors one job you name; `why <job>` explains a score from its sub-scores; `sent <folder>`
  adds the tracker row, moves the folder to `_sent/` and marks the job applied; `status` (or `/job-status`; Claude
  Code's own `/status` is something else) shows drafts, follow-ups due and open actions. They use the daily run's
  tools and checks. New tool commands for them: `extract.py add <url>` and `ledger.py show <job>`.
- Decision inbox: the daily brief starts with a "Decisions" checklist (tailor a job that scored 60-69, mark
  today's drafts as sent, skip a draft 7-14 days old). Tick a box in the brief and the next run acts on it with the
  same tools and confirms it under "Done from your decisions"; unticked boxes stay on the list for 7 days. New
  tool: `decisions.py` reads the ticked boxes and logs each one it acted on in `data/decisions_done.txt`, so a
  run that stops halfway never acts on the same box twice.
- Workspace history: `setup_check.py --init` makes the workspace folder a local git repo (unless it is one already)
  with a `.gitignore` that leaves out `engine/`, `backups/` and Office temp files. Each daily run ends with
  `history.py commit` ("daily run 2026-12-14, engine v1.0.0"), so you can see or undo what a run changed. It never
  adds a remote or pushes.

### Changed
- "update the engine" on the stable channel checks out the release tag (engine/ is then on a tag, not on the
  `main` branch) instead of pulling `main`. An engine that is ahead of the newest release, for example after
  testing on next, stays where it is until a newer release comes out.
- The engine line of the daily brief moved from the Sources line in Details to the brief's first line.

### Behaviour changes
- Title filter (`profile.exclude_titles`): the seniority words `manager`, `staff`, `leiter` and `lead` now drop
  only Junior and unlabelled titles, so "Werkstudent Produktmanagement" or "Praktikum Leiterplattendesign" is
  kept. They still match inside a word ("Teamleiter", "Projektmanager"). Every other exclude word now matches at
  the start of a word only: `art` drops "Art Direction" but no longer "Startup Marketing". On the 33 labelled
  ads, no title changes result for either sample profile. `upgrade.py compare` lists the titles in your ledger
  that the new filter treats differently.

### Migration
- `upgrade.py migrate` adds `engine_channel: stable` to config.yaml when it has no channel.
- `upgrade.py migrate` (and `setup_check.py --init`) copies the four command skills into `.claude/skills/`, and
  the updated tailor subagent.
- "update the engine" runs `setup_check.py --init`, which starts the workspace history in an existing workspace.

## [0.5.0] - 2026-10-30: grounded & modular

### Added
- Grounding check in `build_application.py`: every number and every skill or tool term (the shipped list in
  `tools/skills.txt` plus your `profile.score_bonus`) in a letter or the CV headline must appear in your master
  CV, CLAUDE.md (not its "Gaps" section), projects.md, cv/variants.yaml or the job's `ad.json`, or the build fails
  with the list. A percentage needs the same percentage; "1,200" and "1.200" are the same number. Terms only the
  ad has pass with a "from the ad only" line. `grounding_ok: [term]` in application.md lets reviewed exceptions
  through.
- Tailor subagent: `.claude/agents/tailor.md` tailors one job in a fresh context (Read, Write, Edit, Glob, Grep
  and Bash only: no web, mail, browser or agent tools). It attaches the extract, writes job.md and
  application.md, builds the documents and replies with a fixed block (folder, build, pdfs, personalise,
  grounding, actions) that the routine copies into the brief.
- Skills for the on-request workflows in `.claude/skills/`: `ats-review` ("run the ATS review", "check my CV"),
  `update-engine` ("update the engine"), `remap-cv` ("remap my CV") and `onboarding` (the setup interview). The
  same phrases work as before; RULES.md lists them, so they also work before the skills are installed.
- Ledger columns `subscores` (the five rubric sub-scores), `engine_version` and `model`: `ledger.py set
  --subscores skills=4 seniority=5 language=3 location=5 hours=4 --model <id>` stores them and every `set` stamps
  the engine version. `data/seen_jobs.meta.json` holds `ledger_version: 2`. The Friday review (playbook H) compares
  sub-scores and engine versions against outcomes.
- config.yaml `university` accepts a list of names (`[Universität Mannheim, University of Mannheim]`); a student
  letter passes when it names any of them.

### Changed
- ROUTINE.md holds only the daily run; the on-request workflows moved to the skills and RULES.md "On request".
- `config.py` raises `ConfigError` instead of exiting, so code that imports a tool can catch a missing or
  incomplete config.yaml. Running a tool prints the same message as before and exits with 1.

### Behaviour changes
- **Major:** letters that passed before can fail the build: an invented metric ("increased traffic by 40%"),
  a number from nowhere, or a tool the candidate only lists under Gaps. The routine corrects the letter and
  rebuilds; it never adds facts to your files to make a letter pass.
- Each tailored job is written by its own `tailor` subagent, one after the other, so no job's ad, letter or
  build errors carry over into the next one. The brief's format stays the same; outreach notes and the ledger
  are still written by the main run.
- Scoring is unchanged: on the 33 labelled ads `tests/evals/baselines/v0.5.0.md` agrees with `v0.4.0.md` on every
  metric (in scope 29, role type 20, hard mismatch 20, score inside the range 19, tailor decision 30, German 31).

### Fixed
- `guard.py --status` cut long paths in its "refused" lines after 80 characters, so in a workspace with a long path
  the file name was lost (`...\e`). A long path now keeps its end, with `...` in front.
- "update the engine" builds your recent applications with each job's `ad.json`, so the grounding check no longer
  reports a letter as failing with the new engine because it names a term from the ad.

### Migration
- `upgrade.py migrate` (and `setup_check.py --init`) copies `.claude/agents/tailor.md` and the four skills
  in `.claude/skills/` into the workspace.
- The seen-jobs ledger gets three new columns on its next save; older rows keep them blank. Nothing to do.

## [0.4.0] - 2026-10-29: measurable judgment

### Added
- Eval harness: `python tools/eval_run.py run` judges the 33 labelled ads in `tests/evals/ads/` the way the daily
  run judges a new job (one headless `claude -p` call per ad, no tools) and writes
  `tests/evals/baselines/v<version>.md` and `.json`: agreement with the labels per metric, the model used, the
  cost. `eval_run.py compare` shows what changed between two baselines and fails when a metric drops by more than
  2 ads. The `v0.3.0` baseline (recorded before this sprint changed the scoring) and the `v0.4.0` one are checked in; the release
  checklist runs the eval before each release. For engine development only; the daily run doesn't use it.
- Ad extracts: `templates/ad_extract.schema.json` (`ad_extract_version: 1`) lists the facts the routine takes
  from a job ad: title, company, location, remote, language, role type, closed flag with the words that show it,
  German level, hours per week, start, duration, years of experience, enrolment, Pflichtpraktikum, up to 12
  requirements with their importance (playbook C) and the ad's wording, tasks, and `injection_text` for any
  instructions found in the ad. `python engine/tools/extract.py check <file or folder>` validates extracts and
  refuses links, email addresses and AI instructions in any field other than `url` and `injection_text`.
- Rubric scoring: `engine/rubric.md` holds written anchors (0-5) for five criteria (skills, seniority, language,
  location, hours/eligibility), and `python engine/tools/score.py skills=4 seniority=5 language=3 location=5 hours=4`
  turns them into the fit score with its reasons: skills sets the base (5 -> 95, 4 -> 88, 3 -> 70, 2 -> 58),
  each other criterion below 5 takes points off (4 -> 2, 3 -> 5, 2 -> 8, 1 -> 20), the `score_bonus` skills add 3
  points each (at most two) and a hard mismatch (a 0 for seniority, language, location or hours) halves the
  total. The levels were set against the labelled eval ads; config.yaml `scoring:` can change the weights of the
  deductions, which criteria are blockers, and the bonus points.
- Quarantined ad reader: the `ad-reader` subagent (`.claude/agents/ad-reader.md`) reads every ad, Indeed job,
  Gmail job alert and careers page and returns only extracts and leads as JSON. It has no write, shell or agent
  tools and doesn't load CLAUDE.md, so it knows nothing about the candidate. `python engine/tools/extract.py
  pending` lists the ads without an extract as reader tasks, `extract.py save <reply>` validates the reader's
  reply and writes `data/ads/<id>.json` (leads go through the title filter and the ledger), `extract.py read`
  is the fallback through headless `claude -p` and `extract.py attach <id> <folder>` copies the extract and the
  ad text into the job folder. `search_jobs.py` writes full ad texts to `data/ads/<id>.txt` instead of
  candidates.json.
- Ledger expiry: config.yaml `ledger_expiry_days` (default 90, 0 = never). A job the ledger has as screened,
  skipped or closed for longer than that counts as new again; `ledger.py record` reuses its row (new date, the
  old date and verdict in the note) and `ledger.py check` prints `NEW (seen <date> <verdict>, expired)`.
  Tailored, applied, rejected and interview rows never expire.

### Behaviour changes
- Fit scores come from the rubric: the routine gives five 0-5 sub-scores and score.py computes the total,
  instead of the model choosing a 0-100 number. The same judgment now always gives the same score, but scores
  can move by several points against older runs, and a hard mismatch always lands below 60 (usually
  below 40). On the 33 labelled ads (`tests/evals/baselines/v0.4.0.md` against `v0.3.0.md`): German level
  24 -> 31 agree, scores inside the labelled range 20 -> 19 (ad 02 scores 89 against [70, 88]; ad 19's location
  is judged a hard mismatch, which now pulls its score to 16), every other metric unchanged. The same ad scored
  twice stayed within 3 points.
- The routine never reads ad text itself: it judges, scores and tailors from the extract, so instructions hidden
  in an ad can't reach the context that holds the CV and the tools. job.md links `ad.json` and `ad.txt` instead of
  holding the ad text. Injection attempts in the brief come from the extract's `injection_text`.
- Jobs skipped or screened more than 90 days ago show up as new again when they're reposted or still online.

### Migration
- `upgrade.py migrate` (and `setup_check.py --init`) copies `.claude/agents/ad-reader.md` into the workspace;
  `setup_check.py` warns while it's missing. Config version stays 2.

### Fixed
- `upgrade.py migrate` no longer lists `scoring:` in config.yaml as an unknown setting.
- A deny rule for the `Agent` tool in `.claude/settings.json` kept the daily run from calling the ad reader, and
  setup_check didn't notice. `upgrade.py migrate` and `setup_check.py --init` now remove it (and print
  `removed deny Agent`) after saving the file as `.claude/settings.json.bak-<date>`; until then setup_check warns.
- A job whose ad the reader couldn't read (bot check, empty page) is no longer recorded in the ledger as screened,
  so the next run tries it again instead of never showing it. A job whose page is gone (404, 410) is recorded as
  closed and listed under "Skipped: closed".

## [0.3.0] - 2026-10-25: safe & lossless

### Added
- `VERSION` file and `engine/tools/version.py`: the engine has a version number (`0.3.0-dev` until the 0.3.0
  release). `setup_check.py` prints it on its first line (`engine_version` in `--json`), the daily brief shows
  it under Sources (weekend briefs too) and `upgrade.py status` shows the installed version and the one on GitHub.
- Releases are git tags `vX.Y.Z` on `main`; [docs/RELEASING.md](docs/RELEASING.md) explains the branches, what
  each number means and the release checklist. Earlier releases are tagged retroactively (`v0.1.0`, `v0.2.0`).
- Permission rules for the unattended run: `templates/workspace/.claude/settings.json` denies the tools that send
  or type data (Gmail send / reply / forward / drafts / trash / spam, under every connector name; browser typing,
  form filling and cookies; Drive sharing) and edits of `engine/` and `.claude/`. `setup_check.py --init` merges it
  into the workspace's `.claude/settings.json` and also makes the master CV and letter from config.yaml read-only;
  `setup_check.py` warns while rules are missing. Deny rules hold in every permission mode, auto included. They
  apply to a local Code-tab task only, not to cloud or Cowork tasks ([spike](docs/spike-scheduled-tasks.md)).
- A guard hook, `tools/hooks/guard.py`, checks tool calls before they run (defence in depth on top of the
  permission rules). It blocks writes into `engine/`, `.claude/` and the master files (also through Bash and
  PowerShell), curl / wget / WebFetch / inline Python HTTP to hosts other than the job APIs and the hosts in
  companies.md and sources.md (to.indeed.com only as the redirect lookup), URLs carrying the candidate's name,
  email, phone, address, birth date or last name (also as base64, base32, hex or double URL-encoded text in any
  path segment or query value) or a long encoded value, IP addresses and odd ports, and page scripts that make
  network calls. Browser navigation to a host outside companies.md and sources.md also refuses a shorter value
  that decodes to text or looks random; plain words in a query (`?cv=SAP+FI+5+years`) still pass.
  Every block prints a reason. `guard.py --status` says whether the guard ran this session and also lists the
  calls the permission rules refused (they never reach the hook; read from the session transcript); the brief
  shows it under Sources and lists what was blocked or refused. `setup_check.py` starts the hook once to prove it
  blocks.
- Eval seed: 33 real public ads in `tests/evals/ads/` with the labels the routine should give them for the sample
  workspace (in scope, role type, hard mismatch, score range, German level), contact data removed. Sprint 2
  records a scoring baseline against them; a test keeps the labels well-formed and the title-filter label in step
  with `scope.py`.
- Upgrade guides per release in `docs/upgrading/` ([v0.2.0 to v0.3.0](docs/upgrading/v0.3.0.md),
  [v0.1.0 to v0.2.0](docs/upgrading/v0.2.0.md)), linked from UPGRADING.md: what each update shows step by
  step, what changes in the daily run and how to check it worked.

### Changed
- This changelog uses the Keep a Changelog layout with a "Behaviour changes" heading.
- `search_jobs.py` identifies itself to the job sources as `jobhunt-agent/<version> (+repo URL)` instead of
  posing as a browser (`Mozilla/5.0`). The Arbeitsagentur and Arbeitnow APIs accept it.
- SETUP.md and the setup guide: the task must be a **Code**-tab task with "Only on this computer" and permission
  mode Auto (cloud and Cowork tasks run without the safety rules); step 5 no longer says to "always allow"
  bash, curl and python, since the rules are installed by `setup_check.py --init`.

### Behaviour changes
- When an Arbeitsagentur ad text can't be fetched, the routine tries again or opens the job page, and the brief
  says which ads couldn't be read (before, the whole search was lost).
- Which jobs count as already seen: a job at the same company now matches an earlier one only with the same
  title words (in any order, ignoring gender forms, punctuation and filler words). Jobs the old similarity check
  hid ("SAP CO" behind "SAP FI", "Senior" behind "Junior") show up as new once; reposts with reordered words or
  the other gender form (Kauffrau / Kaufmann) now count as seen.
- The daily run can no longer send or draft email, type into web pages, or change engine/, .claude/ or the master
  CV and letter: those tool calls are refused with "denied by your permission settings". Nothing in the routine
  needs them.
- curl and WebFetch only reach the job APIs and the hosts in companies.md and sources.md; other web pages are
  read with the browser. The brief gets a "guard active" line and a "Blocked by the guard" list.
- Arbeitsagentur searches follow the result pages (up to 3 of 100) instead of stopping after the first 100, so a
  broad term can bring in more jobs. A search with even more results is named in a "page limit" warning, and the
  brief suggests narrowing it.

### Migration
- `upgrade.py migrate` adds the missing permission rules and the guard hook to `.claude/settings.json`, keeping
  every rule and hook already there (`--dry-run` lists them), and copies `.claude/hooks/jobhunt_guard.py`.
  `settings.local.json` isn't touched. Config version stays 2.

### Fixed
- `search_jobs.py --details` no longer crashes when an Arbeitsagentur ad can't be fetched: candidates.json is
  written before the details (atomically), a job without its text gets `detail_error`, the status line counts
  the failures, and after 3 failures in a row the remaining ads are skipped instead of each waiting 30 s.
- The seen-jobs ledger no longer treats different jobs at one company as the same job, so they're screened
  instead of skipped as already seen. No migration: existing rows are matched by their titles.
- The seen-jobs ledger is saved through a temp file, so a run stopped while saving keeps the old ledger instead
  of a half-written one.

## [0.2.0] - 2026-10-24: smoother updates, German letters

Config version 2.

### Added
- `update the engine` / UPGRADING.md and `engine/tools/upgrade.py`: backup, local edits kept, config migrated,
  documents compared old against new, rollback.
- The daily brief says when an engine update is available; setup_check warns about edits inside engine/.
- custom.md: a wish list for things the engine can't do yet.
- cv/layout.yaml `cv.date`: a "City, DD.MM.YYYY" line on the CV follows the letter date.
- cv/layout.yaml item rule `not_list` (projects whose bullets are Word list items) and list-valued `name_split`.
- config.yaml `letter_languages` / application.md `languages: [de, en]`: one letter per language, with German
  checks ("ab sofort", "Stunden pro Woche", German phrases to avoid).
- config.yaml `name_in_master`: the name as your master files spell it, replaced by `applicant`.
- config.yaml `search.areas` (search these places instead of nationwide) and `search.regions` / `region_plz` /
  `region_places` (keep only jobs in these federal states, e.g. Bayern).

### Changed
- cv/layout.yaml `letter.closing`: the letter body ends at the closing line, also without an empty line before it.
- cv/layout.yaml `letter.recipient`: the whole address block (several lines) is replaced; application.md
  `recipient:` can be a list of lines.

## [0.1.0] - 2026-10-23: any field

Config version 2.

### Added
- ATS review of your CV and letter ("run the ATS review"); `pdf_engine` (Word or LibreOffice);
  `internship_duration`.

### Changed
- config.yaml `profile:` replaces the job-title filter that was hardcoded for IT roles.
- cv/layout.yaml (the CV map): the builder works with your own CV design instead of one fixed two-column table.

### Behaviour changes
- Which job titles are kept now comes from your `profile:` block instead of a fixed list of IT titles.

### Migration
- config.yaml moves to config version 2 (`profile:` and the CV map). Workspaces from before 0.1.0: say "update
  the engine" (0.2.0's `upgrade.py migrate` does it).

## Before 0.1.0

Config version 1.

- IT job titles only (search_jobs.py), one fixed two-column table CV, Word on Windows for PDFs.

[Unreleased]: https://github.com/Jaival/jobhunt-agent/compare/v2.1.1...next
[2.1.1]: https://github.com/Jaival/jobhunt-agent/compare/v2.1.0...v2.1.1
[2.1.0]: https://github.com/Jaival/jobhunt-agent/compare/v2.0.1...v2.1.0
[2.0.1]: https://github.com/Jaival/jobhunt-agent/compare/v2.0.0...v2.0.1
[2.0.0]: https://github.com/Jaival/jobhunt-agent/compare/v1.1.0...v2.0.0
[1.1.0]: https://github.com/Jaival/jobhunt-agent/compare/v1.0.0...v1.1.0
[1.0.0]: https://github.com/Jaival/jobhunt-agent/compare/v0.5.0...v1.0.0
[0.5.0]: https://github.com/Jaival/jobhunt-agent/compare/v0.4.0...v0.5.0
[0.4.0]: https://github.com/Jaival/jobhunt-agent/compare/v0.3.0...v0.4.0
[0.3.0]: https://github.com/Jaival/jobhunt-agent/compare/v0.2.0...v0.3.0
[0.2.0]: https://github.com/Jaival/jobhunt-agent/compare/v0.1.0...v0.2.0
[0.1.0]: https://github.com/Jaival/jobhunt-agent/releases/tag/v0.1.0
