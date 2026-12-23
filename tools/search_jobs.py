"""Search the API sources, filter titles, mark what is new against the seen-jobs ledger.

Sources: Arbeitsagentur API (search terms from sources.md; the home area from config.yaml, then search.areas or
one nationwide pass),
Arbeitnow API (German site only), and the Personio / Ashby / Greenhouse / Lever endpoints listed in
companies.md. Indeed (connector) and Gmail alerts stay manual tool calls in the routine.

Optional, off until config.yaml asks for it: job boards without an API (search.web, the boards in BOARDS) and the
careers pages of companies.md rows without an API endpoint (search.web_careers) are listed with the obscura
browser (`obscura fetch --dump links`, never in stealth mode), so no model reads a listing page. These jobs have no
ad text here: the ad reader reads each new one by its link.

Titles are filtered by the profile: block in config.yaml (role types, include / exclude words; scope.py), and
locations by search.regions when it is set (for example [Bayern]; scope.Region).
Writes data/candidates.json (all in-scope jobs, each marked new / seen) and prints the new ones. Ad texts go to
data/ads/<id>.txt (the job's `ad_file`), never into candidates.json: they are untrusted, and only the ad reader
reads them (extract.py).
It does not change the ledger: after scoring, run `python engine/tools/ledger.py record`.

Usage (from the JobHunt folder):
    python engine/tools/search_jobs.py [--days 3|auto] [--details]
      --days     posted within the last N days; auto = the days since the last full brief in daily/ plus one,
                 between 3 and 14, so a gap between runs loses no ads
      --details  also fetch the full ad text of new Arbeitsagentur jobs into data/ads/ (candidates.json is
                 written first, so a failed fetch loses no jobs; jobs whose text couldn't be fetched get detail_error)
"""
import argparse
import base64
import datetime as dt
import html
import json
import os
import re
import subprocess
import sys
import time
import xml.etree.ElementTree as ET
from pathlib import Path
from urllib.parse import urlsplit

import requests

sys.path.insert(0, str(Path(__file__).resolve().parent))
import atomic  # noqa: E402
import extract  # noqa: E402
import ledger  # noqa: E402
import version  # noqa: E402
from decisions import briefs  # noqa: E402
from config import CFG, ConfigError  # noqa: E402
from scope import Region, Scope, obscura_path, role_type, search_areas  # noqa: E402

ROOT = ledger.ROOT
OUT = ROOT / "data" / "candidates.json"
BA_SEARCH = "https://rest.arbeitsagentur.de/jobboerse/jobsuche-service/pc/v6/jobs"
BA_DETAIL = "https://rest.arbeitsagentur.de/jobboerse/jobsuche-service/pc/v4/jobdetails/"
# Say who we are instead of posing as a browser, so a source can see the traffic and contact the project.
UA = {"User-Agent": f"jobhunt-agent/{version.version()} (+https://github.com/Jaival/jobhunt-agent)"}
BA_HEADERS = {"X-API-Key": "jobboerse-jobsuche", **UA}
BA_DAYS = (1, 7, 14, 28)  # the only values its date filter knows; with any other it returns ads of every age
BA_SIZE, BA_PAGES = 100, 3  # results per page, pages per search (a search hitting the limit is warned about)
ARBEITNOW = "https://www.arbeitnow.com/api/job-board-api"
GIVE_UP = 3  # detail fetches failing in a row before the rest are skipped
MAX_FIELD = 200  # characters kept of an API title, company, location or date
DATE_ONLY = re.compile(r"\d{4}-\d{2}-\d{2}|-")
# The boards search.web may list: host -> (name, the path of a job link there). Anything else on the page is skipped.
BOARDS = {
    "www.stepstone.de": ("StepStone", re.compile(r"/stellenangebote--[^/]+--\d+-inline\.html")),
    "germantechjobs.de": ("GermanTechJobs", re.compile(r"/jobs/[^/]+-[^/]+")),
    "www.stellenwerk.de": ("Stellenwerk", re.compile(r"/[^/]+/[^/]+-(?P<posted>\d{6})-\d+")),
}
WEB_PAGES = 10  # pages per board and run (sources.md etiquette)

# Title filter (routine step 3): built from the profile: block in config.yaml, see scope.py.
try:
    SCOPE = Scope(CFG.get("profile"))
except ValueError as e:
    raise ConfigError(str(e)) from None
in_scope = SCOPE.in_scope
REGION = Region(CFG.get("search"))


def search_terms():
    text = (ROOT / "sources.md").read_text(encoding="utf-8")
    block = text.split("## Search terms", 1)[1].split("\n## ", 1)[0].split("Locations:", 1)[0]
    return list(dict.fromkeys(l[2:].strip() for l in block.splitlines() if l.startswith("- ")))


# ---------- sources ----------

def ba_search(term, where, days, status):
    """One Arbeitsagentur search, following `page` up to BA_PAGES. A search with more results than that is listed
    under status["page_limit"]; an error keeps the pages already read."""
    out = []
    window = next((d for d in BA_DAYS if d >= days), BA_DAYS[-1])  # arbeitsagentur() drops the older ones
    for page in range(1, BA_PAGES + 1):
        try:
            r = requests.get(BA_SEARCH, headers=BA_HEADERS, timeout=30,
                             params={"was": term, "size": BA_SIZE, "page": page, "veroeffentlichtseit": window, **where})
            r.raise_for_status()
            data = r.json()
        except Exception as e:  # keep going; report in the status line
            status.setdefault("errors", []).append(f"{term} page {page}: {e}")
            return out
        items = data.get("ergebnisliste") or data.get("stellenangebote") or []
        out += items
        total = int(data.get("maxErgebnisse") or 0)
        time.sleep(0.3)
        if len(items) < BA_SIZE or page * BA_SIZE >= total:
            return out
    area = where.get("wo") or "nationwide"
    status.setdefault("page_limit", []).append(f"{term} ({area}): {BA_PAGES * BA_SIZE} of {total}")
    return out


def arbeitsagentur(since, days, status):
    jobs = {}
    for term in search_terms():
        for where in search_areas(CFG.get("search")):
            for x in ba_search(term, where, days, status):
                ref = x.get("referenznummer") or x.get("refnr")
                if ref:
                    jobs[ref] = x
    status["fetched"] = len(jobs)
    out = []
    for ref, x in jobs.items():
        posted = x.get("datumErsteVeroeffentlichung", "")
        if posted < since:
            continue
        loc = (x.get("stellenlokationen") or [{}])[0].get("adresse", {}) or x.get("arbeitsort") or {}
        out.append(dict(id=f"ba-{ref}", source="Arbeitsagentur", title=x.get("stellenangebotsTitel", ""),
                        company=x.get("firma", ""), location=loc.get("ort", ""), posted=posted,
                        region=loc.get("region", ""), plz=str(loc.get("plz") or ""),
                        url=f"https://www.arbeitsagentur.de/jobsuche/jobdetail/{ref}", ref=ref))
    return out


def ba_detail(ref):
    r = requests.get(BA_DETAIL + base64.b64encode(ref.encode()).decode(), headers=BA_HEADERS, timeout=30)
    r.raise_for_status()
    j = r.json()
    return j.get("stellenangebotsBeschreibung") or "", j.get("externeURL") or ""


def fetch_details(jobs, status):
    """Full ad text for the Arbeitsagentur jobs. A job whose text couldn't be read gets detail_error and stays in
    candidates.json; after GIVE_UP failures in a row (endpoint down) the rest are skipped, not each timed out."""
    ok = failed = in_a_row = 0
    todo = [j for j in jobs if j.get("ref")]
    for i, j in enumerate(todo):
        if in_a_row >= GIVE_UP:
            j["detail_error"] = f"skipped: the detail endpoint failed {GIVE_UP} times in a row"
            failed += 1
            continue
        if i:
            time.sleep(0.3)
        try:
            j["text"], j["external_url"] = ba_detail(j["ref"])
            if not j["text"].strip():
                raise ValueError("no ad text in the response" + (" (the ad is on external_url)" if j["external_url"] else ""))
            ok += 1
            in_a_row = 0
        except Exception as e:  # keep going; the job stays in candidates.json without its text
            j["detail_error"] = f"{type(e).__name__}: {e}"
            j.pop("text", None)  # an empty text isn't an ad file
            failed += 1
            in_a_row += 1
    if todo:
        status["details"] = f"{ok} ok" + (f", {failed} failed" if failed else "")


def write(jobs, status, since):
    for j in jobs:  # ad texts to data/ads/<id>.txt, so reading candidates.json never shows one
        if "text" in j:
            path = ROOT / "data" / "ads" / f"{extract.file_stem(j['id'])}.txt"
            atomic.write_text(path, j.pop("text"))
            j["ad_file"] = path.relative_to(ROOT).as_posix()
    atomic.write_text(OUT, json.dumps({"generated": dt.datetime.now().isoformat(timespec="minutes"), "since": since,
                                       "status": status, "jobs": jobs}, ensure_ascii=False, indent=1))


ARBEITNOW_PAGES = 7


def arbeitnow(since, status):
    """Arbeitnow's job board, newest first, up to ARBEITNOW_PAGES pages. A page that fails (HTTP error, not
    JSON, an item without its fields) ends the search and keeps the pages already read; the error goes to
    status["errors"]. A full last page inside the window is reported as status["warning"]."""
    out, cutoff = [], dt.datetime.fromisoformat(since).timestamp()
    for page in range(1, ARBEITNOW_PAGES + 1):
        try:
            r = requests.get(ARBEITNOW, params={"page": page}, headers=UA, timeout=30)
            r.raise_for_status()
            data = r.json().get("data", [])
            found = []
            for x in data:
                if x["created_at"] < cutoff or not x["url"].startswith("https://www.arbeitnow.com/"):
                    continue
                text = html.unescape(re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", x.get("description", ""))))
                found.append(dict(id=f"an-{x['slug']}", source="Arbeitnow", title=x["title"], company=x["company_name"],
                                  location=x.get("location", ""), remote=x.get("remote"),
                                  posted=f"{dt.date.fromtimestamp(x['created_at']):%Y-%m-%d}", url=x["url"], text=text))
            done = not data or min(x["created_at"] for x in data) < cutoff
        except Exception as e:  # keep the pages already read; report in the status line
            status.setdefault("errors", []).append(f"page {page}: {type(e).__name__}: {e}")
            return out
        status["fetched"] = status.get("fetched", 0) + len(data)
        out += found
        if done:
            return out
        time.sleep(1)
    status["warning"] = f"stopped after {ARBEITNOW_PAGES} pages, older jobs in the window were left out: run more often"
    return out


def watchlist(since, status):
    """Personio / Ashby / Greenhouse / Lever endpoints from the companies.md table, by their exact API form
    (extract.ATS_FORMS); another endpoint is reported as skipped."""
    out = []
    for line in (ROOT / "companies.md").read_text(encoding="utf-8").splitlines():
        cells = [c.strip() for c in line.split("|")]
        if len(cells) < 6 or not cells[4].startswith("https://"):
            continue
        company, url = cells[1], cells[4].split()[0]
        ats = extract.endpoint_ats(url)
        if not ats:
            status[company] = "skipped: not a Personio, Ashby, Greenhouse or Lever API endpoint"
            continue
        try:
            if ats == "Personio":
                root = ET.fromstring(requests.get(url, headers=UA, timeout=30).content)
                for p in root.iter("position"):
                    created = (p.findtext("createdAt") or "")[:10]
                    jid = p.findtext("id")
                    out.append(dict(id=f"personio-{jid}", source=f"Watchlist ({company})", title=p.findtext("name") or "",
                                    company=company, location=p.findtext("office") or "", posted=created,
                                    url=url.replace("/xml", f"/job/{jid}")))
            elif ats == "Ashby":
                for j in requests.get(url, headers=UA, timeout=30).json().get("jobs", []):
                    out.append(dict(id=f"ashby-{j['id']}", source=f"Watchlist ({company})", title=j["title"],
                                    company=company, location=j.get("location", ""),
                                    posted=(j.get("publishedAt") or "")[:10], url=j.get("jobUrl", "")))
            elif ats == "Greenhouse":
                for j in requests.get(url, headers=UA, timeout=30).json().get("jobs", []):
                    out.append(dict(id=f"gh-{j['id']}", source=f"Watchlist ({company})", title=j["title"],
                                    company=company, location=(j.get("location") or {}).get("name", ""),
                                    posted=(j.get("updated_at") or "")[:10], url=j.get("absolute_url", "")))
            else:
                for j in requests.get(url, headers=UA, timeout=30).json():
                    out.append(dict(id=f"lever-{j['id']}", source=f"Watchlist ({company})", title=j["text"],
                                    company=company, location=(j.get("categories") or {}).get("location", ""),
                                    posted=f"{dt.date.fromtimestamp(j['createdAt'] / 1000):%Y-%m-%d}",
                                    url=j.get("hostedUrl", "")))
            status[company] = "ok"
        except Exception as e:
            status[company] = f"error: {e}"
    return [j for j in out if not j["posted"] or j["posted"] >= since]


def dump_links(url):
    """(link, link text) for every link obscura sees on the page. No stealth mode: a bot check stays one."""
    if os.environ.get("JOBHUNT_OFFLINE"):
        raise RuntimeError("offline (JOBHUNT_OFFLINE)")
    r = subprocess.run([obscura_path(CFG.get("search")), "fetch", "--dump", "links", "--quiet", "--timeout", "45", url],
                       capture_output=True, encoding="utf-8", errors="replace", timeout=60)
    if r.returncode:
        raise RuntimeError(f"obscura exit code {r.returncode}")
    return [line.partition("\t")[::2] for line in r.stdout.splitlines()]


def web_pages():
    """(label, page URL, board) for each page to list: search.web, then with search.web_careers the careers page of
    every companies.md row without an API endpoint (board None)."""
    search = CFG.get("search") or {}
    pages = []
    for url in search.get("web") or []:
        parts = urlsplit(str(url))
        board = BOARDS.get(parts.hostname) if parts.scheme == "https" else None
        if not board:
            raise ValueError(f"config.yaml search.web: {url} isn't an https page of {', '.join(BOARDS)}")
        # StepStone's robots.txt disallows every query string except /jobs/...?q=
        if board[0] == "StepStone" and parts.query and not (
                parts.path.startswith("/jobs/") and parts.query.startswith("q=")):
            raise ValueError(f"config.yaml search.web: StepStone's robots.txt disallows {url}; remove the ?... part")
        pages.append((board[0], str(url), board))
        if sum(p[0] == board[0] for p in pages) > WEB_PAGES:
            raise ValueError(f"config.yaml search.web: more than {WEB_PAGES} {board[0]} pages")
    if search.get("web_careers"):
        for _, cells in extract.watch_rows((ROOT / "companies.md").read_text(encoding="utf-8").splitlines()):
            if cells[2] and not extract.endpoint_ats((cells[4].split() or [""])[0]):
                url = cells[2].split()[0]
                pages.append((cells[1], url if url.startswith("https://") else f"https://{url}", None))
    return pages


def web_job(page, board, link, text):
    """The job a link on a listing page points to, or None when it isn't a job link."""
    parts, host = urlsplit(link), urlsplit(page).hostname
    if parts.scheme != "https" or parts.hostname != host:
        return None
    title, company, posted = text.strip(), "", ""
    if board:
        match = board[1].fullmatch(parts.path)
        # GermanTechJobs links each job twice; only the one from its table of titles has the title as text
        if not match or (board[0] == "GermanTechJobs" and "mygoogle_table_results" not in parts.query):
            return None
        url = f"https://{host}{parts.path}"  # without the tracking parameters, so the ledger knows it next time
        if board[0] == "Stellenwerk":  # "<title>  <company>·<address> ..."
            title, _, rest = title.partition("  ")
            company = rest.partition("\u00b7")[0].strip() if "\u00b7" in rest else ""
            try:
                posted = f"{dt.datetime.strptime(match['posted'], '%y%m%d'):%Y-%m-%d}"
            except ValueError:
                pass
    else:  # a careers page: the title filter is what tells a job link from the menu
        if parts.path.rstrip("/") == urlsplit(page).path.rstrip("/") or len(title) > MAX_FIELD or not in_scope(title):
            return None
        url = f"https://{host}{parts.path}" + (f"?{parts.query}" if parts.query else "")
    if not title:
        return None
    return dict(id=extract.lead_id(url), title=title, company=company, location="", posted=posted, url=url, web=True)


def web(since, status):
    """Jobs from listing pages (web_pages). A page that fails or shows no job (bot check, empty page, new layout)
    is reported as that board's error, and the other pages still run."""
    jobs, counts, errors = {}, {}, {}
    for i, (label, page, board) in enumerate(web_pages()):
        if i:
            time.sleep(3)
        try:
            links = dump_links(page)
            found = [j for link, text in links if (j := web_job(page, board, link, text))]
            # a board's search page always has jobs; a careers page may have none that are in scope
            if not links or (board and not found):
                raise RuntimeError("blocked or empty page (no job links)")
        except (OSError, RuntimeError, ValueError, subprocess.TimeoutExpired) as e:
            errors[label] = str(e)
            continue
        source = label if board else f"Careers ({label})"
        for j in found:
            jobs.setdefault(j["url"], {**j, "source": source, "company": j["company"] if board else label})
        counts[label] = len({j["url"] for j in jobs.values() if j["source"] == source})
    status.update({k: f"{v} jobs" for k, v in counts.items()})
    status.update({k: f"error: {v}" for k, v in errors.items()})
    return [j for j in jobs.values() if not j["posted"] or j["posted"] >= since]


def days_arg(text):
    return text if text == "auto" else int(text)


def auto_days(today):
    """The search window since the newest full brief before today (a "Setup needed" brief searched nothing)."""
    for day, path in briefs():
        if day < today and not re.search(r"^[#*\s]*Setup needed", path.read_text(encoding="utf-8"), re.M):
            return min(max((today - day).days + 1, 3), 14)
    return 3


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--days", type=days_arg, default=3,
                    help="posted within the last N days (default 3), or auto: since the last full brief")
    ap.add_argument("--details", action="store_true")
    a = ap.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    days = auto_days(dt.date.today()) if a.days == "auto" else a.days
    since = f"{dt.date.today() - dt.timedelta(days=days):%Y-%m-%d}"
    print(f"Window: the last {days} days (since {since})")
    status = {"Arbeitsagentur": {}, "Arbeitnow": {}, "Watchlist": {}}

    sources = [("Arbeitsagentur", lambda s: arbeitsagentur(since, days, s)),
               ("Arbeitnow", lambda s: arbeitnow(since, s)),
               ("Watchlist", lambda s: watchlist(since, s))]
    if (CFG.get("search") or {}).get("web") or (CFG.get("search") or {}).get("web_careers"):
        status["Web"] = {}
        sources.append(("Web", lambda s: web(since, s)))

    found = []
    for name, fn in sources:
        try:
            jobs = fn(status[name])
            status[name]["in_window"] = len(jobs)
            found += jobs
        except Exception as e:
            status[name]["error"] = str(e)

    idx = ledger.Index(ledger.load())
    seen_keys, jobs = set(), []
    for j in found:
        # API text is untrusted (RULES.md rule 7): no control characters, a bounded length, checked before printing
        j.update({k: extract.clean(str(j.get(k) or ""))[:MAX_FIELD] for k in ("title", "company", "location", "posted")})
        if not in_scope(j["title"]) or not REGION.keep(j):
            continue
        key = ledger.make_key(j["company"], j["title"])
        same = key if j["company"] else j["id"]  # without a company, equal titles are different jobs
        if same in seen_keys:  # same job on several sources this run
            continue
        seen_keys.add(same)
        hit = idx.find(j["company"], j["title"], j["url"], j["id"])
        j.update(role_type=role_type(j["title"]), key=key,
                 seen=bool(hit), seen_as=f"{hit['first_seen']} {hit['verdict']} {hit['score']}".strip() if hit else "")
        jobs.append(j)

    # The last run's jobs that this search didn't return and the ledger doesn't have: one added by link (extract.py
    # add) stays until it does; any other (a reader's lead, an ad now outside the window) comes back for one more
    # run, as the brief says, and is then dropped, so pages that never open don't pile up.
    have = {j["id"] for j in jobs} | {j["url"] for j in jobs}
    kept = dropped = 0
    for j in extract.load_candidates()["jobs"]:
        if j["id"] in have or j["url"] in have:
            continue
        if j.get("source") == "manual":
            if j["url"] in idx.by_url or j["id"] in idx.by_id:
                continue
        elif j["seen"] or j["key"] in seen_keys or idx.find(j["company"], j["title"], j["url"], j["id"]):
            continue
        elif extract.has_extract(j["id"]):  # read, but that run stopped before step 4 recorded it: a new job again
            j.pop("carried", None)
        elif j.get("carried"):
            dropped += 1
            continue
        else:
            j["carried"] = True
            kept += 1
        for error in ("read_error", "detail_error"):  # tried again, like a searched job
            j.pop(error, None)
        jobs.append(j)

    new = [j for j in jobs if not j["seen"]]
    write(jobs, status, since)  # before the details, so a crash there can't lose the search
    if a.details:
        fetch_details(new, status["Arbeitsagentur"])
        write(jobs, status, since)

    for name, s in status.items():
        print(f"{name}: " + ", ".join(f"{k} {v}" for k, v in s.items() if k not in ("errors", "page_limit"))
              + (f", {len(s['errors'])} errors" if s.get("errors") else "")
              + (f", page limit hit in {len(s['page_limit'])} searches" if s.get("page_limit") else ""))
        for hit in s.get("page_limit", []):
            print(f"  WARNING page limit: {hit} results fetched; narrow the term or the radius, or run more often")
    print(f"\nIn scope: {len(jobs)} ({len(new)} new, {len(jobs) - len(new)} already seen). Written to {OUT.relative_to(ROOT)}\n")
    if kept or dropped:
        print(f"From the last run: {kept} unread job(s) kept for one more try (extract.py pending lists them), "
              f"{dropped} dropped after two runs\n")
    for j in sorted(new, key=lambda j: (j["role_type"], j["posted"])):
        if not j.get("carried"):  # the last run printed it
            print(new_line(j))
    return 0


def new_line(j):
    """The printed line for a new job. A title, company or location with a link or an instruction, or a link the
    routine can't use, prints as SUSPICIOUS without that text: the ad reader still reads the job."""
    fields = {k: j[k] for k in ("title", "company", "location")}
    odd = extract.text_problems(fields) or extract.url_problems(j["url"]) or not DATE_ONLY.fullmatch(j["posted"] or "-")
    text = ("SUSPICIOUS (reader will check) | " + extract.file_stem(j["id"]) if odd
            else f"{j['title']} | {j['company']} | {j['location']} | {j['url']}")
    return (f"NEW  {j['posted'] if not odd else '-'}  [{j['role_type']}] {text}"
            + (" | no ad text (detail_error)" if "detail_error" in j else ""))


if __name__ == "__main__":
    sys.exit(main())
