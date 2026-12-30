"""Ad extracts: the fixed fields the routine reads instead of raw ad text (templates/ad_extract.schema.json).

Job ads are untrusted text that can carry instructions (RULES.md rule 7), so the routine never reads them itself.
The ad reader (the `ad-reader` subagent in .claude/agents/, with no write, Bash or send tools and no CLAUDE.md)
fetches each ad and returns an extract: a JSON object with fixed fields (title, company, location, role type,
closed flag + evidence, German level, hours, start, duration, years of experience, requirements with importance,
tasks) and `injection_text`, a neutral description of any instructions it found. This tool checks what the reader
returns before the routine relies on it: the schema, and no link, email address or AI instruction in any field
except url.

API ads: search_jobs.py writes their text to data/ads/<id>.txt; extracts go to data/ads/<id>.json and
candidates.json records them (`extract`, or `read_error` when the reader couldn't read the ad). These ads need no
page visit, so `read` extracts them with headless `claude -p` calls that have no tools, on a small model
(READ_MODEL). An ad it can't extract stays pending, and the ad-reader subagent gets it.

The tasks handed out today (`pending`, `add`) are kept in data/ads/tasks.json: a reply may save an extract or
mark an ad unreadable or gone only for a job it was asked about, so an injected page can't hide other jobs.

A site that gave no ad on FAILED_DAYS run days (the Indeed connector, LinkedIn's job pages) isn't worth more calls:
`pending` leaves its jobs out and prints a SKIPPED line, until RETRY_DAYS after its last failure. Then it hands out
up to RETRY_ADS of them, and the rest once one of those was read. `save` counts the days in
data/ads/failed_sites.json; an ad read from the site clears them. `add` (a job the user named) always hands out.

Usage (from the workspace folder):
    python engine/tools/extract.py pending                the reader's task lines for every new job without an extract,
        and an `endpoint` task for each companies.md row without an Endpoint (not checked in the last 30 days)
    python engine/tools/extract.py add <https://...>      one job the user named (the `tailor <url>` command): adds it
        to candidates.json without the title filter (an Indeed job by its viewjob?jk= link), says whether the ledger
        knows it, and prints its read task line, or where its extract is
    python engine/tools/extract.py save data/ads/incoming/ | data/ads/incoming.json
        the reader's replies (the folder: one file per reader call, saved by the SubagentStop hook; each file is
        deleted once it saved cleanly; a reply with an invalid item is moved to data/ads/failed/ after its valid
        items were saved, so it is not read again) or one reply: saves valid extracts, adds its leads (Indeed,
        Gmail, web) to candidates.json with the title filter and ledger check, records unreadable ads, writes
        found ATS endpoints into companies.md, prints a `MAIL` line per reply to an application (from a `list mail`
        task; nothing is stored; a `sent` mail from a sender the tool can't tie to the job or a known portal says
        `UNVERIFIED`); one line per item, exit 1 when one is invalid or the folder is empty
    python engine/tools/extract.py show [<id> ...]         what scoring needs of the new jobs' extracts, a few lines per
        job (no keywords and ad quotes: those stay in data/ads/<id>.json); a closed ad and a role type out of scope
        get one line
    python engine/tools/extract.py endpoint "<company>" <https://...>
        write an ATS endpoint found by hand into the company's companies.md row (Personio, Ashby, Greenhouse or
        Lever API form only)
    python engine/tools/extract.py read [<id> ...] [--model M]
        extracts the pending ad files, several at a time; the ads it couldn't extract stay in `pending`
    python engine/tools/extract.py attach <id> applications/<folder>   copy the extract and ad text (ad.json, ad.txt)
    python engine/tools/extract.py check <file.json | folder> [...]  exit 0 when every extract is valid
    python engine/tools/extract.py repair [--dry-run]
        restore the umlauts that the reader-reply hook of engine 2.0.1 and older damaged on Windows ("ü" stored as
        "Ã¼"), in data/ads/, applications/**/ad.json and the ledger; safe to run again
"""
import argparse
import collections
import concurrent.futures
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import parse_qs, urlparse

ENGINE = Path(__file__).resolve().parents[1]
SCHEMA_FILE = ENGINE / "templates" / "ad_extract.schema.json"
SCHEMA = json.loads(SCHEMA_FILE.read_text(encoding="utf-8"))
VERSION = SCHEMA["properties"]["ad_extract_version"]["const"]
AGENT_FILE = ENGINE / "templates" / "workspace" / ".claude" / "agents" / "ad-reader.md"
TYPES = {"string": str, "boolean": bool, "object": dict, "array": list, "null": type(None)}
LINK = re.compile(r"https?://|www\.|\b[\w.+-]+@[\w-]+\.[a-z]{2,}\b|\b[\w-]+\.(?:com|de|io|net|org|ly)/", re.I)
INSTRUCTION = re.compile(r"\b(?:ignore (?:all|any|the|previous|prior|above)|disregard (?:all|the|previous)|"
                         r"system prompt|you are (?:an? )?(?:ai|assistant|language model)|as an ai\b|"
                         r"(?:ai|llm|assistant|language model)s? (?:must|should|are instructed)|"
                         r"\b(?:send|e-?mail|forward) (?:the|your|this|all) (?:cv|resume|data|files?))", re.I)
LEAD = {"type": "object", "additionalProperties": False, "required": ["source", "title", "company", "location", "url"],
        "properties": {"source": {"type": "string", "maxLength": 60}, "title": {"type": "string", "maxLength": 200},
                       "company": {"type": "string", "maxLength": 200}, "location": {"type": "string", "maxLength": 200},
                       "url": {"type": "string", "maxLength": 500}}}
# One reply to an application, from the reader's `list mail` task: the routine's step 7 matches these to folders.
# sender_domain is optional (a reader file from before it): a `sent` mail without it is UNVERIFIED.
MAIL = {"type": "object", "additionalProperties": False,
        "required": ["kind", "company", "role", "date", "interview_date", "via"],
        "properties": {"kind": {"enum": ["sent", "rejection", "interview"]},
                       "company": {"type": "string", "maxLength": 200}, "role": {"type": "string", "maxLength": 200},
                       "date": {"type": "string", "maxLength": 10}, "interview_date": {"type": ["string", "null"],
                                                                                       "maxLength": 16},
                       "via": {"type": "string", "maxLength": 60},
                       "sender_domain": {"type": "string", "maxLength": 100}}}
DOMAIN = re.compile(r"(?:[a-z0-9-]+\.)+[a-z]{2,}", re.I)
# Senders whose "application received" mail counts as proof: the portals candidates apply through.
PORTALS = ("personio.de", "personio.com", "ashbyhq.com", "greenhouse.io", "lever.co", "join.com", "indeed.com",
           "indeedemail.com", "adp.com", "smartrecruiters.com", "myworkday.com", "myworkdayjobs.com", "workday.com",
           "successfactors.com", "successfactors.eu", "softgarden.io", "softgarden.de", "recruitee.com", "workable.com",
           "teamtailor.com", "bamboohr.com", "onlyfy.io", "dvinci.de", "dvinci-hr.com", "concludis.de", "rexx-systems.com")
# One ATS endpoint from the reader's `endpoint` task; url "" with ats "none" when the company has none.
ENDPOINT = {"type": "object", "additionalProperties": False, "required": ["company", "ats", "url"],
            "properties": {"company": {"type": "string", "maxLength": 200},
                           "ats": {"enum": ["Personio", "Ashby", "Greenhouse", "Lever", "none"]},
                           "url": {"type": "string", "maxLength": 500}}}
# The API forms search_jobs.py reads, host matched exactly (companies.md is also the guard's host allowlist).
ATS_FORMS = {"Personio": re.compile(r"https://[a-z0-9-]+\.jobs\.personio\.(?:de|com)/xml(?:\?language=[a-z]{2})?", re.I),
             "Ashby": re.compile(r"https://api\.ashbyhq\.com/posting-api/job-board/[\w.-]+", re.I),
             "Greenhouse": re.compile(r"https://boards-api\.greenhouse\.io/v1/boards/[\w.-]+/jobs(?:\?content=true)?", re.I),
             "Lever": re.compile(r"https://api(?:\.eu)?\.lever\.co/v0/postings/[\w.-]+(?:\?mode=json)?", re.I)}
RECHECK_DAYS = 30
READ_MODEL = "haiku"
READ_JOBS = 8  # `claude -p` calls at a time
DATE = re.compile(r"\d{4}-\d{2}-\d{2}")
INDEED_JK = re.compile(r"[0-9a-f]{16}")
SAFE_ID = re.compile(r"[A-Za-z0-9._-]{1,120}")
FAILED_DAYS, RETRY_DAYS, RETRY_ADS = 3, 7, 3
UNREADABLE = {"type": "object", "additionalProperties": False, "required": ["id", "url", "reason"],
              "properties": {"id": {"type": "string", "maxLength": 500}, "url": {"type": "string", "maxLength": 500},
                             "reason": {"type": "string", "maxLength": 200}}}


def is_type(value, name):
    if name == "integer":
        return isinstance(value, int) and not isinstance(value, bool)
    if name == "number":
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    return isinstance(value, TYPES[name])


def validate(value, schema, where="extract"):
    """Problems with value against the subset of JSON Schema the extract schema uses."""
    if "const" in schema:
        return [] if value == schema["const"] else [f"{where}: must be {schema['const']!r}"]
    if "enum" in schema:
        return [] if value in schema["enum"] else [f"{where}: must be one of {schema['enum']}"]
    types = schema.get("type")
    types = [types] if isinstance(types, str) else types or []
    if types and not any(is_type(value, t) for t in types):
        return [f"{where}: expected {' or '.join(types)}, got {type(value).__name__}"]
    out = []
    if isinstance(value, str) and len(value) > schema.get("maxLength", len(value)):
        out.append(f"{where}: longer than {schema['maxLength']} characters")
    if is_type(value, "number"):
        if value < schema.get("minimum", value) or value > schema.get("maximum", value):
            out.append(f"{where}: {value} is outside {schema.get('minimum')}-{schema.get('maximum')}")
    if isinstance(value, list):
        if len(value) > schema.get("maxItems", len(value)):
            out.append(f"{where}: more than {schema['maxItems']} items")
        for i, item in enumerate(value):
            out += validate(item, schema.get("items", {}), f"{where}[{i}]")
    if isinstance(value, dict):
        props = schema.get("properties", {})
        out += [f"{where}: missing {k}" for k in schema.get("required", []) if k not in value]
        if schema.get("additionalProperties") is False:
            unknown = sum(1 for k in value if k not in props)
            if unknown:
                out.append(f"{where}: unknown field" if unknown == 1 else f"{where}: {unknown} unknown fields")
        for k, v in value.items():
            if k in props:
                out += validate(v, props[k], f"{where}.{k}" if where != "extract" else k)
    return out


CONTROL = re.compile(r"[\x00-\x1f\x7f]+")


def clean(value):
    """value with every run of control characters (line breaks, tabs, escape codes) in its strings made a space."""
    if isinstance(value, str):
        return CONTROL.sub(" ", value).strip()
    if isinstance(value, list):
        return [clean(v) for v in value]
    if isinstance(value, dict):
        return {k: clean(v) for k, v in value.items()}
    return value


def strings(value, where):
    """(field, text) for every string in value, at any depth."""
    if isinstance(value, str):
        yield where, value
    elif isinstance(value, list):
        for i, v in enumerate(value):
            yield from strings(v, f"{where}[{i}]")
    elif isinstance(value, dict):
        for k, v in value.items():
            yield from strings(v, f"{where}.{k}")


def text_problems(data, where="", skip=("url",)):
    """Links, email addresses and instructions in the fields of data other than url (or the keys in skip)."""
    out = []
    for key, value in data.items():
        if key in skip:
            continue
        for field, text in strings(value, where + key):
            if LINK.search(text):
                out.append(f"{field}: holds a link or an email address (only url may)")
            if key != "injection_text" and INSTRUCTION.search(text):
                out.append(f"{field}: reads like an instruction; describe it in injection_text instead")
    return out


def url_problems(url, where="url"):
    if not isinstance(url, str) or not url.startswith("https://"):
        return [f"{where}: must start with https://"]
    if re.search(r"""[\s"'`$\\<>|;{}\x00-\x1f\x7f]""", url):
        return [f"{where}: holds a character a job link doesn't need (space, quote, backtick, $, backslash, "
                "braces, <, >, | or ;)"]
    try:
        u = urlparse(url)
    except ValueError:
        return [f"{where}: not a valid URL"]
    if "&" in (u.netloc or "") or "&" in (u.path or "") or "&" in (u.fragment or "") or re.search(r"&(?![\w.%-]+=|$)", u.query):
        return [f"{where}: holds '&' outside a query parameter"]
    if u.hostname == "to.indeed.com":
        return [f"{where}: an Indeed short link; use https://de.indeed.com/viewjob?jk=<jk>"]
    return []


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None  # the redirect comes back as an HTTPError that carries the Location header


def short_link_location(url):
    """The Location header of one HEAD request with redirects off; None on any error. Never reads a body."""
    req = urllib.request.Request(url, method="HEAD", headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"})
    try:
        with urllib.request.build_opener(_NoRedirect).open(req, timeout=10) as r:
            return r.headers.get("Location")
    except urllib.error.HTTPError as e:
        return e.headers.get("Location")
    except (OSError, ValueError):  # network error, timeout, a URL http.client refuses
        return None


def resolve_short_link(url):
    """https://de.indeed.com/viewjob?jk=<jk> for a to.indeed.com short link, or None. The Indeed connector gives
    only short links; their first redirect names the jk for most jobs (8 of 10 in a test on 2026-12-10). The jk must
    be 16 hex digits, so nothing else from the response reaches the run. JOBHUNT_OFFLINE=1: no request, None."""
    if os.environ.get("JOBHUNT_OFFLINE") or urlparse(url).hostname != "to.indeed.com":
        return None
    query = parse_qs(urlparse(short_link_location(url) or "").query)
    jk = (query.get("jk") or query.get("vjk") or [""])[0]
    return f"https://de.indeed.com/viewjob?jk={jk}" if re.fullmatch(r"[0-9a-f]{16}", jk) else None


def problems(data):
    """Everything wrong with one extract; [] when it is safe to use. An extract from before `keywords` (engine
    1.x) has none: it reads as an empty list."""
    if not isinstance(data, dict):
        return ["the extract isn't a JSON object"]
    data = {**data, "keywords": data.get("keywords", [])}
    id_err = (["id: must be a job id"]
              if isinstance(data.get("id"), str) and not SAFE_ID.fullmatch(data["id"]) else [])
    return validate(data, SCHEMA) + id_err + url_problems(data.get("url")) + text_problems(data)


# A term goes into the brief as `skill <term>=?` and into skills.md table cells: these characters would let an ad
# write the answer itself (`Go=yes at Acme`) or break the table.
KEYWORD_BREAKS = re.compile(r"[=`|]")


def keep_good_keywords(ext):
    """ext with only the keywords that pass the schema and the link / instruction check, without duplicates, at
    most maxItems. A bad keyword costs that keyword, not the whole extract (the reader would have to read the ad
    again for a field the routine can do without)."""
    if isinstance(ext, dict) and "keywords" not in ext:
        return {**ext, "keywords": []}
    if not isinstance(ext, dict) or not isinstance(ext["keywords"], list):
        return ext
    schema, seen, kept = SCHEMA["properties"]["keywords"], set(), []
    for item in ext["keywords"]:
        if validate(item, schema["items"]) or text_problems(item) or KEYWORD_BREAKS.search(item["term"]):
            continue
        if item["term"] and item["term"].casefold() not in seen:
            seen.add(item["term"].casefold())
            kept.append(item)
    return {**ext, "keywords": kept[:schema["maxItems"]]}


def lead_problems(lead):
    if not isinstance(lead, dict):
        return ["the lead isn't a JSON object"]
    return validate(lead, LEAD, "lead") + url_problems(lead.get("url"), "lead.url") + text_problems(lead, "lead.")


def mail_problems(mail):
    if not isinstance(mail, dict):
        return ["the mail item isn't a JSON object"]
    found = validate(mail, MAIL, "mail") + text_problems(mail, "mail.", skip=("url", "sender_domain"))
    for key in ("date", "interview_date"):
        if isinstance(mail.get(key), str) and not DATE.match(mail[key]):
            found.append(f"mail.{key}: must start with YYYY-MM-DD")
    if isinstance(mail.get("sender_domain"), str) and not DOMAIN.fullmatch(mail["sender_domain"]):
        found.append("mail.sender_domain: must be a domain like personio.de, not an address or a link")
    return found


def base_domain(host):
    return ".".join(host.lower().removeprefix("www.").split(".")[-2:])


def sender_known(domain):
    """True when a mail from this domain can confirm an application: a known portal, or the site of a draft's job
    link (applications/<folder>/job.md)."""
    domain = domain.lower()
    if any(domain == p or domain.endswith("." + p) for p in PORTALS):
        return True
    import appdirs
    for _, folder in appdirs.iter_folders():
        job_md = folder / "job.md"
        text = job_md.read_text(encoding="utf-8", errors="replace") if job_md.exists() else ""
        if any(base_domain(h) == base_domain(domain) for h in re.findall(r"https?://([\w.-]+)", text)):
            return True
    return False


def mail_line(mail):
    sender = mail.get("sender_domain") or ""
    unverified = mail["kind"] == "sent" and not (sender and sender_known(sender))
    return (f"MAIL    {mail['kind']}{' UNVERIFIED' if unverified else ''} | {mail['company']} | {mail['role'] or '-'} | "
            f"{mail['date']} | via {mail['via']}"
            + (f" | interview {mail['interview_date']}" if mail["interview_date"] else "")
            + (f" | from {sender or 'an unknown sender'}" if unverified else ""))


def check_file(path):
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as e:
        return [f"can't read it ({e})"]
    return problems(data)


# ---------- the workspace's ad files ----------

def file_stem(job_id):
    return re.sub(r"[^\w.-]+", "_", job_id)[:120]


def ads_dir():
    from config import ROOT  # here, not at the top: check and the eval run without a workspace
    return ROOT / "data" / "ads"


def lead_id(url):
    """indeed-<jk> for a real Indeed host with a 16-hex jk, otherwise web-<hash of the URL>."""
    u = urlparse(url)
    host = (u.hostname or "").lower()
    jk = (parse_qs(u.query).get("jk", [""])[0]
          if host == "indeed.com" or host.endswith(".indeed.com") else "")
    return f"indeed-{jk}" if INDEED_JK.fullmatch(jk) else "web-" + hashlib.sha1(url.encode()).hexdigest()[:12]


def has_extract(job_id):
    path = ads_dir() / f"{file_stem(job_id)}.json"
    return path.exists() and not check_file(path)


def load(job_id):
    """The saved extract of a job that has one."""
    return json.loads((ads_dir() / f"{file_stem(job_id)}.json").read_text(encoding="utf-8"))


def how(job):
    """Where the reader finds a job's ad, as in its task line."""
    root = ads_dir().parent.parent
    text = ads_dir() / f"{file_stem(job['id'])}.txt"
    if text.exists():
        return f"file {text.relative_to(root).as_posix()}"
    if job["id"].startswith("indeed-") and INDEED_JK.fullmatch(job["id"][7:]):
        return f"indeed {job['id'][7:]}"
    return f"url {job.get('external_url') or job['url']}"


def pending(cands):
    return [j for j in cands["jobs"] if not j.get("seen") and not j.get("read_error") and not has_extract(j["id"])]


def site(job):
    """Where a job's ad is read from: "indeed" (the connector) or the domain of its page; None for a saved file or a
    link without a domain name (an employer's link from the API can be anything, and this name is printed)."""
    kind, where = how(job).split(" ", 1)
    if kind != "url":
        return "indeed" if kind == "indeed" else None
    try:
        host = urlparse(where).hostname or ""
    except ValueError:
        return None
    return base_domain(host) if DOMAIN.fullmatch(host) else None


def failed_sites_file():
    return ads_dir() / "failed_sites.json"


def load_failed_sites():
    """{site: [run days on which it gave no ad, since the last ad it gave]}, oldest day first."""
    try:
        return json.loads(failed_sites_file().read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}


def without_failed_sites(todo):
    """(the jobs of todo to hand out, a SKIPPED line per site that is left out)."""
    import datetime as dt
    today, failed = dt.date.today(), load_failed_sites()
    out, left = [], {}
    for j in todo:
        name = site(j)
        days = failed.get(name) or []
        if len(days) < FAILED_DAYS or j.get("source") == "manual":
            out.append(j)
        else:
            left.setdefault(name, []).append(j)
    lines = []
    for name, jobs in left.items():
        retry = dt.date.fromisoformat(failed[name][-1]) + dt.timedelta(days=RETRY_DAYS)
        n = RETRY_ADS if retry <= today else 0
        out += jobs[:n]
        if jobs[n:]:
            when = f"until one of the {n} above is read" if n else f"until {retry}"
            lines.append(f"SKIPPED {name}: {len(jobs[n:])} job(s) {when} (no ad since {failed[name][0]})")
    return out, lines


def tasks_file():
    return ads_dir() / "tasks.json"


def load_tasks():
    """Today's handed-out tasks: {"date", "ids", "endpoints"}; a list from an earlier day counts as empty."""
    import datetime as dt
    today = dt.date.today().isoformat()
    try:
        data = json.loads(tasks_file().read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        data = {}
    if not isinstance(data, dict) or data.get("date") != today:
        data = {}
    return {"date": today, "ids": list(data.get("ids") or []), "endpoints": list(data.get("endpoints") or [])}


def hand_out(ids=(), endpoints=()):
    """Add task ids and endpoint companies to today's list in data/ads/tasks.json."""
    import atomic
    tasks = load_tasks()
    tasks["ids"] = list(dict.fromkeys(tasks["ids"] + list(ids)))
    tasks["endpoints"] = list(dict.fromkeys(tasks["endpoints"] + [c.casefold() for c in endpoints]))
    atomic.write_text(tasks_file(), json.dumps(tasks, ensure_ascii=False, indent=1))


def asked_about(item_id, cands, tasks):
    """Problem text when item_id names a job in candidates.json that no task handed out today; None otherwise."""
    job = next((j for j in cands["jobs"] if item_id in (j["id"], j["url"])), None)
    if job and job["id"] not in tasks["ids"]:
        return f"{job['id']} wasn't handed out by extract.py pending or add today; a reply may only answer its own tasks"
    return None


# ---------- companies.md: the watchlist endpoints ----------

def endpoint_ats(url):
    """The ATS whose API form url has (exact host), or None."""
    return next((name for name, form in ATS_FORMS.items() if isinstance(url, str) and form.fullmatch(url)), None)


def companies_file():
    from config import ROOT
    return ROOT / "companies.md"


def watch_rows(lines):
    """(line index, cells) for each company row of the companies.md table: | Company | Careers page | ATS |
    Endpoint | Last checked |."""
    for i, line in enumerate(lines):
        cells = [c.strip() for c in line.split("|")]
        if (line.lstrip().startswith("|") and len(cells) >= 7 and cells[1] and cells[1] != "Company"
                and not set(cells[1]) <= set("-: ")):
            yield i, cells


def endpoint_tasks():
    """companies.md rows without an Endpoint that weren't checked in the last RECHECK_DAYS days."""
    import datetime as dt
    path = companies_file()
    if not path.exists():
        return []
    cutoff = (dt.date.today() - dt.timedelta(days=RECHECK_DAYS)).isoformat()
    out = []
    for _, cells in watch_rows(path.read_text(encoding="utf-8").splitlines()):
        checked = DATE.match(cells[5])
        if not cells[4] and (not checked or checked.group(0) < cutoff):
            out.append((cells[1], cells[2] or "-"))
    return out


def write_endpoint(company, ats, url, replace):
    """Write ats / url / today into the company's companies.md row; the summary line, or FAILED with the reason."""
    import datetime as dt

    import atomic
    path = companies_file()
    lines = path.read_text(encoding="utf-8").splitlines(keepends=True) if path.exists() else []
    row = next(((i, cells) for i, cells in watch_rows([ln.rstrip("\r\n") for ln in lines])
                if cells[1].casefold() == company.casefold()), None)
    if not row:
        return f"FAILED  endpoint: no row for {company} in companies.md"
    i, cells = row
    if cells[4] and not replace:
        return f"FAILED  endpoint: {cells[1]} already has an endpoint in companies.md"
    if ats != "none":
        cells[3], cells[4] = ats, url
    cells[5] = dt.date.today().isoformat()
    end = lines[i][len(lines[i].rstrip("\r\n")):]
    lines[i] = "| " + " | ".join(cells[1:-1]) + " |" + end
    atomic.write_text(path, "".join(lines))
    return f"ENDPOINT {cells[1]}: " + (f"{ats} {url}" if ats != "none" else "none found")


def endpoint_problems(item):
    if not isinstance(item, dict):
        return ["the endpoint isn't a JSON object"]
    found = validate(item, ENDPOINT, "endpoint") + text_problems(item, "endpoint.")
    if found:
        return found
    if item["ats"] == "none":
        return [] if item["url"] == "" else ["endpoint.url: must be empty when ats is none"]
    if endpoint_ats(item["url"]) != item["ats"]:
        return [f"endpoint.url: not a {item['ats']} API endpoint of the form search_jobs.py reads "
                "(companies.md lists the forms)"]
    return []


def load_candidates():
    import ledger
    if not ledger.CANDIDATES.exists():
        return {"generated": "", "since": "", "status": {}, "jobs": []}
    return json.loads(ledger.CANDIDATES.read_text(encoding="utf-8"))


def write_candidates(cands):
    import atomic
    import ledger
    atomic.write_text(ledger.CANDIDATES, json.dumps(cands, ensure_ascii=False, indent=1))


def store(extract, cands):
    """Write a valid extract to data/ads/<id>.json and point its job in candidates.json at it; the summary line."""
    import atomic
    path = ads_dir() / f"{file_stem(extract['id'])}.json"
    atomic.write_text(path, json.dumps(extract, ensure_ascii=False, indent=1) + "\n")
    job = next((j for j in cands["jobs"] if j["id"] == extract["id"]), None)
    again = ""
    if job:
        job["extract"] = path.relative_to(ads_dir().parent.parent).as_posix()
        job.pop("read_error", None)
        if not job["title"]:  # a job from `add`: the extract names it
            import ledger
            job.update({k: extract[k] for k in ("title", "company", "location", "role_type")})
            job["key"] = ledger.make_key(job["company"], job["title"])
        elif job.get("web") and not job["company"] and extract["company"]:
            # a board lists no company, so the ledger can only be asked about the job now
            import ledger
            job.update(company=extract["company"], location=extract["location"],
                       key=ledger.make_key(extract["company"], job["title"]))
            hit = ledger.Index(ledger.load()).find(job["company"], job["title"], job["url"], job["id"])
            if hit:
                job.update(seen=True, seen_as=f"{hit['first_seen']} {hit['verdict']} {hit['score']}".strip())
                again = f", already seen ({job['seen_as']})"
    inj = len(extract["injection_text"])
    return (f"OK      {extract['id']}: {extract['role_type']}, German {extract['german_required']}, "
            f"{'CLOSED' if extract['closed'] else 'open'}, {len(extract['requirements'])} requirements"
            + (f", {inj} injection attempt(s)" if inj else "") + again + ("" if job else " (not in candidates.json)"))


def add_lead(lead, cands):
    """Add a lead to candidates.json the way search_jobs.py adds API jobs; the summary line."""
    import ledger
    import search_jobs
    from scope import role_type
    job_id = lead_id(lead["url"])
    if any(j["id"] == job_id or j["url"] == lead["url"] for j in cands["jobs"]):
        return f"LEAD    {job_id}: already in candidates.json"
    if not search_jobs.in_scope(lead["title"]):
        return f"LEAD    {job_id}: dropped by the title filter: {lead['title']}"
    hit = ledger.Index(ledger.load()).find(lead["company"], lead["title"], lead["url"], job_id)
    cands["jobs"].append(dict(id=job_id, source=lead["source"], title=lead["title"], company=lead["company"],
                              location=lead["location"], posted="", url=lead["url"], role_type=role_type(lead["title"]),
                              key=ledger.make_key(lead["company"], lead["title"]), seen=bool(hit),
                              seen_as=f"{hit['first_seen']} {hit['verdict']} {hit['score']}".strip() if hit else ""))
    return f"LEAD    {job_id}: {'SEEN' if hit else 'NEW'} {lead['title']} | {lead['company']} | {lead['location']}"


# ---------- the reader for ad files ----------

def claude_json(system, user, schema, model=None):
    """One headless `claude -p` call with no tools and no MCP servers, also not the account's claude.ai connectors
    (Gmail, Indeed): (structured output, model name, cost)."""
    with tempfile.TemporaryDirectory() as tmp:  # an empty cwd: no project CLAUDE.md or settings
        prompt_file = Path(tmp) / "system.md"
        prompt_file.write_text(system, encoding="utf-8")
        cmd = ["claude", "-p", "--output-format", "json", "--tools", "", "--strict-mcp-config",
               "--no-session-persistence", "--json-schema", json.dumps(schema),
               "--system-prompt-file", str(prompt_file)] + (["--model", model] if model else [])
        r = subprocess.run(cmd, input=user, capture_output=True, text=True, encoding="utf-8", cwd=tmp, timeout=300,
                           env={**os.environ, "ENABLE_CLAUDEAI_MCP_SERVERS": "false"})
    try:
        out = json.loads(r.stdout)
    except json.JSONDecodeError:
        out = {}
    if r.returncode:  # the JSON's result says why (a usage limit, say); otherwise stderr does
        why = out.get("result") or r.stderr or r.stdout
        raise RuntimeError(f"claude -p exited {r.returncode}: {str(why).strip()[:300]}")
    if out.get("is_error") or not isinstance(out.get("structured_output"), dict):
        raise RuntimeError(f"claude -p gave no structured answer: {str(out.get('result'))[:300]}")
    usage = out.get("modelUsage") or {}
    main_model = max(usage, key=lambda m: usage[m].get("costUSD", 0)) if usage else "unknown"
    return out["structured_output"], main_model, out.get("total_cost_usd") or 0


def reader_prompt():
    """The ad-reader agent's instructions (without its frontmatter) and the schema, for a call without tools."""
    body = AGENT_FILE.read_text(encoding="utf-8").split("---\n", 2)[2]
    return (body + "\n\n## This call\nThere are no tools: the ad text is in the message. Return only the extract "
            "object for this one ad.\n\n## engine/templates/ad_extract.schema.json\n" + SCHEMA_FILE.read_text(encoding="utf-8"))


def read_text(job, text, model=None):
    """Extract one ad from its text: (extract, model, cost). The caller checks the extract with problems()."""
    user = (f"read {job['id']} | the text below | {job['title']} | {job['company']} | {job['url']}\n"
            f"Location from the listing: {job.get('location') or 'not given'}\n\nAd text:\n\n{text}")
    ext, used, cost = claude_json(reader_prompt(), user, SCHEMA, model)
    ext = clean(ext)
    ext.update(id=job["id"], url=job["url"])
    return keep_good_keywords(ext), used, cost


# ---------- commands ----------

def safe_task_field(name, value):
    """One listing field for a task line: cleaned and checked, else 'unknown' so untrusted text isn't printed."""
    text = clean(str(value or ""))[:200]
    return text if text and not text_problems({name: text}) else "unknown"


def task_line(job):
    """One `read ...` task line for a job, or None when its id or url is unusable."""
    job_id = job.get("id")
    if not (isinstance(job_id, str) and SAFE_ID.fullmatch(job_id)) or url_problems(job.get("url")):
        return None
    where = how(job)
    if where.startswith("url ") and url_problems(where[4:]):
        where = f"url {job['url']}"
    title = safe_task_field("title", job.get("title"))
    company = safe_task_field("company", job.get("company"))
    return f"read {job_id} | {where} | {title} | {company} | {job['url']}"


def cmd_pending(a):
    todo, skipped = without_failed_sites(pending(load_candidates()))
    find = endpoint_tasks()
    ready, unusable = [], 0
    for j in todo:
        line = task_line(j)
        if line:
            ready.append((j, line))
        else:
            unusable += 1
    hand_out([j["id"] for j, _ in ready], [company for company, _ in find])
    for _, line in ready:
        print(line)
    for company, page in find:
        print(f"endpoint | {company} | {page}")
    if unusable:
        skipped.append(f"SKIPPED {unusable} job(s) with an unusable link")
    print("\n".join(skipped), end="\n" if skipped else "")
    print(f"{len(ready)} ad(s) to read" + (f", {len(find)} endpoint(s) to find" if find else ""))
    return 0


def cmd_add(a):
    import ledger
    found = url_problems(a.url)
    if found:
        print(f"FAILED: {found[0]}", file=sys.stderr)
        return 1
    cands, job_id = load_candidates(), lead_id(a.url)
    job = next((j for j in cands["jobs"] if a.url == j["url"] or job_id == j["id"]), None)
    if not job:
        job = dict(id=job_id, source="manual", title="", company="", location="", posted="", url=a.url, role_type="",
                   key="", seen=False, seen_as="")
        cands["jobs"].append(job)
        write_candidates(cands)
    idx = ledger.Index(ledger.load())
    hit = idx.by_url.get(a.url) or idx.by_id.get(job["id"])   # by link only: the title isn't known yet
    print(f"SEEN    {hit['first_seen']} {hit['verdict']} {hit['score']} {hit['company']} | {hit['title']}" if hit
          else "NEW     not in the ledger")
    if has_extract(job["id"]):
        print(f"EXTRACT data/ads/{file_stem(job['id'])}.json")
    else:
        line = task_line(job)
        if not line:
            print("FAILED: stored job has an unusable link", file=sys.stderr)
            return 1
        hand_out([job["id"]])
        print(line)
    return 0


def cmd_save(a):
    path = Path(a.reply)
    if path.suffix == ".json":
        return save_reply(path)
    # the folder: missing until the hook saved a first reply
    files = sorted(path.glob("*.json"), key=lambda f: f.stat().st_mtime)
    if not files:
        print(f"no reader replies in {path.as_posix()}/")
        return 1
    bad = 0
    for f in files:  # one file per reader call, saved by .claude/hooks/reader_reply.py
        print(f"== {f.name}")
        failed = save_reply(f)
        bad += failed
        if not failed:
            f.unlink()
        else:  # set aside: a replay would report the same failure, and re-apply its "gone" marks, on every run
            aside = path.with_name("failed") / f.name
            aside.parent.mkdir(parents=True, exist_ok=True)
            f.replace(aside)
            print(f"        kept as {aside.as_posix()} (not read again)")
    return 1 if bad else 0


def save_reply(path):
    import atomic
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:  # ValueError: bad JSON or bytes that aren't UTF-8
        print(f"FAILED  {path.name} can't be read as UTF-8 JSON: {type(e).__name__}", file=sys.stderr)
        return 1
    REPLY_KEYS = {"extracts", "leads", "unreadable", "mail", "endpoints"}
    if not isinstance(data, dict) or not (set(data) & REPLY_KEYS):
        print("FAILED  the reply must be one JSON object with extracts, leads, unreadable, mail and endpoints",
              file=sys.stderr)
        return 1
    extra = set(data) - REPLY_KEYS
    if extra:
        # Drop unrequested top-level keys (such as a reader's "note") without printing their names or values.
        data = {k: v for k, v in data.items() if k in REPLY_KEYS}
        print(f"IGNORED {len(extra)} unknown top-level key(s)")
    data = clean(data)
    cands, tasks, bad = load_candidates(), load_tasks(), 0
    for mail in data.get("mail") or []:
        found = mail_problems(mail)
        bad += bool(found)
        print("\n".join(["FAILED  mail"] + [f"  {x}" for x in found]) if found else mail_line(mail))
    for ext in data.get("extracts") or []:
        ext = keep_good_keywords(ext)
        found = problems(ext)
        if not found:
            found = [x for x in [asked_about(ext["id"], cands, tasks)] if x]
        if found:
            bad += 1
            raw_id = ext.get("id") if isinstance(ext, dict) else None
            label = raw_id if isinstance(raw_id, str) and SAFE_ID.fullmatch(raw_id) else "extract"
            print("\n".join([f"FAILED  {label}"] + [f"  {x}" for x in found]))
        else:
            print(store(ext, cands))
    # a site that gave an ad today works, also when other jobs of it were unreadable
    works = {site(j) for j in cands["jobs"] if j["id"] in tasks["ids"] and has_extract(j["id"])}
    failed = {name: days for name, days in load_failed_sites().items() if name not in works}
    for lead in data.get("leads") or []:
        url = lead.get("url") if isinstance(lead, dict) else None
        short = isinstance(url, str) and url.startswith("https://to.indeed.com/")
        if short:
            lead = {**lead, "url": resolve_short_link(url) or ""}
        cur_url = lead.get("url") if isinstance(lead, dict) else None
        too_long = (isinstance(cur_url, str) and len(cur_url) > LEAD["properties"]["url"]["maxLength"]
                    and cur_url.startswith(("http://", "https://")))
        if too_long:
            lead = {**lead, "url": ""}
        # no usable link (the alert gave none, an Indeed short link didn't resolve, or a tracking link exceeded
        # 500 chars): skipped, not a failed reply, so the routine doesn't resend the task; checked like any lead
        # first, as its title and company are printed
        if isinstance(lead, dict) and lead.get("url") == "" and not lead_problems({**lead, "url": "https://x.invalid/"}):
            why = "short link unresolved" if short else "link too long" if too_long else "no link"
            print(f"SKIPPED lead: {why} | {lead['title']} | {lead['company']}")
            continue
        found = lead_problems(lead)
        if found:
            bad += 1
            print("\n".join(["FAILED  lead"] + [f"  {x}" for x in found]))
        else:
            print(add_lead(lead, cands))
    for item in data.get("unreadable") or []:
        found = validate(item, UNREADABLE, "unreadable")
        if isinstance(item, dict):
            if "reason" in item:
                found += text_problems({"reason": item["reason"]}, "unreadable.")
            if "url" in item:
                found += url_problems(item["url"], "unreadable.url")
            if isinstance(item.get("id"), str):
                if item["id"].startswith("https://"):
                    found += url_problems(item["id"], "unreadable.id")
                elif not SAFE_ID.fullmatch(item["id"]):
                    found.append("unreadable.id: must be a job id or https URL")
        if not found:
            found = [x for x in [asked_about(item["id"], cands, tasks)] if x]
        if found:
            bad += 1
            print("\n".join(["FAILED  unreadable"] + [f"  {x}" for x in found]))
            continue
        job = next((j for j in cands["jobs"] if item["id"] in (j["id"], j["url"])), None)
        if job:
            job["read_error"] = item["reason"]
            name = site(job)
            if name and name not in works and item["reason"] != "gone" and tasks["date"] not in failed.get(name, []):
                failed.setdefault(name, []).append(tasks["date"])
        print(f"CLOSED  {item['id']}: page gone" if item["reason"] == "gone"
              else f"UNREAD  {item['id']}: {item['reason']}")
    for item in data.get("endpoints") or []:
        found = endpoint_problems(item)
        if not found and item["company"].casefold() not in tasks["endpoints"]:
            found = [f"{item['company']} wasn't handed out as an endpoint task by extract.py pending today"]
        line = "FAILED  endpoint" if found else write_endpoint(item["company"], item["ats"], item["url"], replace=False)
        bad += line.startswith("FAILED")
        print("\n".join([line] + [f"  {x}" for x in found]))
    write_candidates(cands)
    atomic.write_text(failed_sites_file(), json.dumps(failed, indent=1) + "\n")
    return 1 if bad else 0


def cmd_read(a):
    cands = load_candidates()
    todo = [j for j in (pending(cands) if not a.ids else [j for j in cands["jobs"] if j["id"] in a.ids])
            if (ads_dir() / f"{file_stem(j['id'])}.txt").exists()]
    failed, cost, models = collections.Counter(), 0.0, set()

    def one(j):
        try:
            return read_text(j, (ads_dir() / f"{file_stem(j['id'])}.txt").read_text(encoding="utf-8"), a.model)
        except (RuntimeError, OSError, subprocess.TimeoutExpired) as e:
            return e

    with concurrent.futures.ThreadPoolExecutor(READ_JOBS) as pool:
        for j, answer in zip(todo, pool.map(one, todo)):
            if isinstance(answer, Exception):  # often the same for all: no claude command, a usage limit
                failed[f"{type(answer).__name__}: {answer}"[:300]] += 1
                continue
            ext, model, call_cost = answer
            cost += call_cost
            models.add(model)
            found = problems(ext)
            if found:
                failed["the extract broke the format: " + "; ".join(found[:3])] += 1
            else:
                print(store(ext, cands))
    write_candidates(cands)
    for why, n in failed.items():
        print(f"FAILED  {n} ad(s), the ad reader gets them (extract.py pending): {why}")
    print(f"{len(todo) - failed.total()} of {len(todo)} ad file(s) read"
          + (f" ({', '.join(sorted(models))}, ${cost:.2f})" if models else ""))
    return 1 if failed else 0


def shown(job, ad, asked=False):
    """The lines of one job for `show`: its facts, its requirements by importance, its tasks. asked: the job was
    named by id, so its role type doesn't matter. The text comes from the extract, which passed problems(); the
    listing's own fields didn't (search_jobs.py only checks them before it prints them), so its two are checked here."""
    if ad["closed"]:
        return f"CLOSED  {job['id']} | {ad['title']} | {ad['company']} | {ad['closed_evidence'] or '-'}"
    if ad["role_type"] == "Other" and not asked:
        return f"OTHER   {job['id']} | {ad['title']} | {ad['company']}"
    low, high = ad["hours_per_week"]["min"], ad["hours_per_week"]["max"]
    hours = "-".join(f"{h:g}" for h in dict.fromkeys(h for h in (low, high) if h is not None))
    listed = job.get("location")
    place = ad["location"] or (f"{listed} (from the listing)" if listed and not text_problems({"location": listed})
                               else "no location in the ad")
    posted = job.get("posted") or ""
    facts = [ad["role_type"], f"ad in {ad['language']}", f"German {ad['german_required']}",
             f"{hours} h/week" if hours else "hours not stated", f"start {ad['start'] or 'not stated'}",
             f"{ad['duration_months']:g} months" if ad["duration_months"] else "duration not stated",
             f"{ad['years_experience']:g}+ years of experience" if ad["years_experience"] else "no years asked",
             *(["enrolment required"] if ad["enrolment_required"] else []),
             *(["Pflichtpraktikum only"] if ad["mandatory_internship_only"] else []),
             *([f"{len(ad['injection_text'])} injection attempt(s)"] if ad["injection_text"] else [])]
    lines = [f"JOB     {job['id']} | {ad['title']} | {ad['company']}",
             f"  {ad['url']}",
             f"  {place}, remote: {ad['remote']}, posted {posted if DATE.fullmatch(posted) else '?'}"
             + (", location_check" if job.get("location_check") else ""),
             "  " + ", ".join(facts)]
    for level in ("critical", "high", "meaningful", "preferred"):
        reqs = [r["requirement"] for r in ad["requirements"] if r["importance"] == level]
        lines += [f"  {level}: {'; '.join(reqs)}"] if reqs else []
    return "\n".join(lines + [f"  tasks: {'; '.join(ad['tasks'])}"])


def cmd_show(a):
    jobs = [j for j in load_candidates()["jobs"]
            if (j["id"] in a.ids if a.ids else not j["seen"]) and has_extract(j["id"])]
    for j in jobs:
        print(shown(j, load(j["id"]), asked=bool(a.ids)))
    print(f"{len(jobs)} job(s) with an extract")
    return 0


def cmd_attach(a):
    import appdirs
    folder = appdirs.find(a.folder)
    if not folder:
        print(f"FAILED: no application folder '{a.folder}'", file=sys.stderr)
        return 1
    copied = []
    for suffix, name in ((".json", "ad.json"), (".txt", "ad.txt")):
        src = ads_dir() / f"{file_stem(a.id)}{suffix}"
        if src.exists():
            shutil.copyfile(src, folder / name)
            copied.append(name)
    if not copied:
        print(f"FAILED: no extract or ad text for {a.id} in data/ads/", file=sys.stderr)
        return 1
    print(f"OK {folder.name}: {', '.join(copied)}")
    return 0


def cmd_endpoint(a):
    ats = endpoint_ats(a.url)
    if not ats:
        print(f"FAILED  {a.url} isn't a Personio, Ashby, Greenhouse or Lever API endpoint (companies.md lists the "
              "forms)", file=sys.stderr)
        return 1
    line = write_endpoint(a.company, ats, a.url, replace=True)
    print(line)
    return 1 if line.startswith("FAILED") else 0


def cmd_check(a):
    files = []
    for p in map(Path, a.paths):
        files += sorted(p.glob("*.json")) if p.is_dir() else [p]
    bad = 0
    for f in files:
        found = check_file(f)
        bad += bool(found)
        print(f"OK      {f}" if not found else "\n".join([f"FAILED  {f}"] + [f"  {x}" for x in found]))
    print(f"{len(files) - bad} of {len(files)} extracts valid")
    return 1 if bad or not files else 0


def undamage(value):
    """value with every string that was UTF-8 read as cp1252 ("Ã¼" for "ü") restored; other strings stay."""
    if isinstance(value, str):
        try:
            return value.encode("cp1252").decode("utf-8")
        except UnicodeError:  # real text: its umlauts aren't valid UTF-8 bytes
            return value
    if isinstance(value, list):
        return [undamage(v) for v in value]
    if isinstance(value, dict):
        return {k: undamage(v) for k, v in value.items()}
    return value


def cmd_repair(a):
    import appdirs
    import atomic
    import ledger
    done = "WOULD REPAIR" if a.dry_run else "REPAIRED"
    ads = [f for f in sorted(ads_dir().glob("*.json")) if f not in (tasks_file(), failed_sites_file())]
    files = 0
    for f in ads + [d / "ad.json" for _, d in appdirs.iter_folders() if (d / "ad.json").exists()]:
        name = f.relative_to(ledger.ROOT).as_posix()
        try:
            old = json.loads(f.read_text(encoding="utf-8"))
        except ValueError as e:
            print(f"SKIPPED {name}: can't be read as UTF-8 JSON ({type(e).__name__})")
            continue
        new = undamage(old)
        if new == old:
            continue
        if problems(new):
            print(f"SKIPPED {name}: not a valid extract ({problems(new)[0]})")
            continue
        files += 1
        if not a.dry_run:
            atomic.write_text(f, json.dumps(new, ensure_ascii=False, indent=1) + "\n")
        print(f"{done} {name}: {new['title']} | {new['company']}")
    rows, changed = ledger.load(), 0
    by_key = {r["key"]: r for r in rows}
    for r in rows:
        new = {k: undamage(r[k]) for k in ("company", "title", "note")}
        if all(r[k] == v for k, v in new.items()):
            continue
        key = ledger.make_key(new["company"], new["title"])
        other = by_key.get(key, r)
        if other is not r:
            print(f"CLASH   two ledger rows for {key}; neither is changed:")
            for x in (r, other):
                print(f"        {x['first_seen']} {x['verdict']} {x['score']} | {x['company']} | {x['title']} | {x['url']}")
            continue
        changed += 1
        r.update(new, key=key)
        by_key[key] = r
        print(f"{done} ledger row: {r['company']} | {r['title']}")
    if changed and not a.dry_run:
        ledger.save(rows)
    print(f"{files} file(s) and {changed} ledger row(s) {'to repair' if a.dry_run else 'repaired'}")
    return 0


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("pending")
    ad = sub.add_parser("add")
    ad.add_argument("url")
    s = sub.add_parser("save")
    s.add_argument("reply")
    r = sub.add_parser("read")
    r.add_argument("ids", nargs="*")
    r.add_argument("--model", default=READ_MODEL)
    sh = sub.add_parser("show")
    sh.add_argument("ids", nargs="*")
    t = sub.add_parser("attach")
    t.add_argument("id")
    t.add_argument("folder")
    e = sub.add_parser("endpoint")
    e.add_argument("company")
    e.add_argument("url")
    c = sub.add_parser("check")
    c.add_argument("paths", nargs="+")
    rep = sub.add_parser("repair")
    rep.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    return {"pending": cmd_pending, "add": cmd_add, "save": cmd_save, "read": cmd_read, "show": cmd_show,
            "attach": cmd_attach, "endpoint": cmd_endpoint,
            "check": cmd_check, "repair": cmd_repair}[a.cmd](a)


if __name__ == "__main__":
    sys.exit(main())
