"""PreToolUse hook: refuse tool calls that could damage the workspace or leak the candidate's data.

Claude Code runs it before each matching tool call (the workspace's .claude/settings.json, installed by
setup_check.py --init, starts it through .claude/hooks/jobhunt_guard.py). It reads the call as JSON on stdin and
exits 2 with a one-line reason on stderr to block it; the model sees the reason and lists the block in the brief.

What it blocks (docs/spike-scheduled-tasks.md, "Browser and network policy"):
- writes into engine/, .claude/ and the master CV and letter: file tools by path, Bash/PowerShell by pattern
  (also downloads with an output file, git commands that change the work tree, and paths through `..`);
- the tools that send or type data (Gmail send / reply / drafts, browser typing and form filling), also denied
  by the permission rules;
- curl, wget, Invoke-WebRequest, WebFetch and inline Python HTTP calls to hosts outside the allowlist (the job
  APIs, every host in sources.md and the careers pages in companies.md); to.indeed.com only as the redirect lookup;
- URLs that leak: the candidate's name, email, phone, address, birth date or a distinctive last name (also hidden
  in base64, base32, hex or double URL-encoding in any path segment or query value), a long encoded value, an IP
  address, a port or a scheme other than http(s). Browser navigation may go to any host but gets this check, and on
  a host outside companies.md and sources.md also a shorter value that decodes to text or looks random;
- browser scripts that make network calls (fetch, XMLHttpRequest, sendBeacon, WebSocket, ...);
- writes to its own files (data/guard.json, data/guard.log), so a run can't hide its blocks;
- `git push` and `git remote add / set-url / rename` from Bash or PowerShell: the workspace history is never pushed;
- a script file that does one of these things: the text of the file in `python x.py`, `bash x.sh` or `./x.sh` gets the
  same checks as the command (the scripts in engine/ and .claude/ don't: a run can't change them);
- a URL with a backslash before its path (`https://a.example\\@b.example/`: two programs may read two hosts);
- a WebSearch query that holds the candidate's name, email or phone number;
- a reader using a tool it doesn't need: the ad reader anything but reading files, web search / fetch, the Indeed
  job tools and obscura's read-only browser tools (so no mail, and no tool of an MCP server added later); the mail
  reader WebFetch, WebSearch or any MCP tool other than Gmail.

Every call it sees refreshes data/guard.json (the heartbeat, with the session's transcript path); blocks are
appended to data/guard.log. `python engine/tools/hooks/guard.py --status` prints whether the guard is active in
this session: run through Bash, the hook itself sees that call first, so a fresh heartbeat proves it ran.
Calls the permission rules refuse (deny rules, auto-mode classifier) never reach the hook, so --status also
reads this session's transcript for tool results saying so and lists them as "refused" lines.

Limits: plain words in a URL (`?cv=SAP+FI+5+years`) can't be told from a search query, so CV facts that aren't
personal markers pass, as does text encoded in a way it doesn't try (reversed, ciphered, split over several
parameters). A bare first name or common last name isn't a marker. It reads Bash as text, not as a shell would:
it follows cd / pushd / Set-Location and plain variable assignments, and blocks a write after a cd it can't follow
and a curl / wget whose URL it can't read. Of a script file it reads the text, not the modules it imports or a URL it
puts together or reads from a file. Generated code or an encoded command get past it, and so can a page told
something by which URL is opened. The permission rules are the main
control; this is defence in depth. It never blocks because of its own error: a crash lets the call through and is
logged. `--status` lists such errors.
"""
import ast
import base64
import binascii
import datetime as dt
import functools
import ipaddress
import json
import os
import re
import shlex
import sys
import warnings
from pathlib import Path
from urllib.parse import unquote, urlsplit

TOOLS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TOOLS))
import atomic  # noqa: E402

ROOT = Path(os.environ.get("JOBHUNT_ROOT") or os.environ.get("CLAUDE_PROJECT_DIR") or TOOLS.parents[1])
HEARTBEAT = ROOT / "data" / "guard.json"
LOG = ROOT / "data" / "guard.log"
# tool_result texts of refused calls, anchored so that command output mentioning them doesn't count
REFUSED = re.compile(r"(<tool_use_error>[^<]*denied by your permission settings|Permission to use .* has been "
                     r"denied\.?$|Permission for this action was denied by the Claude Code auto mode classifier)", re.S)
MAX_TRANSCRIPT = 200 * 2**20
FRESH = 120  # seconds: --status counts the guard as active when it saw a call this recently

API_HOSTS = ["rest.arbeitsagentur.de", "arbeitnow.com", "jobs.personio.de", "jobs.personio.com", "api.ashbyhq.com",
             "boards-api.greenhouse.io", "api.lever.co", "api.eu.lever.co", "api.smartrecruiters.com",
             "myworkdayjobs.com"]
SEND_TOOLS = re.compile(r"^mcp__.+__(send_message|reply|forward|create_draft|update_draft|trash_\w+|\w*spam\w*|"
                        r"share_file|browser_type|browser_fill\w*|browser_select_option|browser_press_key|"
                        r"browser_set_\w+|browser_upload\w*|form_input)$")
FILE_TOOLS = {"Write", "Edit", "MultiEdit", "NotebookEdit"}
SHELL_TOOLS = {"Bash", "PowerShell"}
NAVIGATE = re.compile(r"^mcp__.+__(browser_)?navigate$")
SCRIPT_TOOLS = re.compile(r"^mcp__.+__(browser_evaluate|javascript_tool)$")
NETWORK_JS = re.compile(r"\bfetch\s*\(|XMLHttpRequest|sendBeacon|WebSocket|EventSource|\bimport\s*\(|"
                        r"window\.open|\blocation(\.href)?\s*=(?!=)|\.(src|href|action)\s*=(?!=)|"
                        r"\.(?:submit|requestSubmit)\s*\(")
FETCHERS = re.compile(r"(?<![\w-])(curl|wget|Invoke-WebRequest|Invoke-RestMethod|iwr|irm)(?:\.exe)?(?![\w-])", re.I)
PY_HTTP = re.compile(r"\b(requests|urllib|httpx|http\.client|aiohttp|urlopen)\b|\bfetch\s*\(|\bhttps?\.(get|request)\(")
INLINE_CODE = re.compile(r"python3?(\.exe)?\s+-c|<<|-Command|\bnode\s+-e")
URL = re.compile(r"https?://[^\s'\"<>`|;)]+")
BARE = re.compile(r"(?:[a-z0-9-]+\.)+[a-z]{2,}(?::\d+)?(?:[/?#]\S*)?", re.I)   # host[/path] without a scheme
# Options of curl / wget / Invoke-WebRequest that take a value (skipped when looking for the target host).
SHORT_ARGS = {"-o", "-O", "-w", "-A", "-H", "-d", "-X", "-m", "-e", "-u", "-b", "-c", "-D", "-T", "-F", "-r", "-U",
              "-t", "-P"}
LONG_ARGS = {"--output", "--write-out", "--user-agent", "--header", "--data", "--data-raw", "--data-binary",
             "--data-urlencode", "--json", "--request", "--max-time", "--connect-timeout", "--referer", "--user",
             "--cookie", "--cookie-jar", "--dump-header", "--upload-file", "--form", "--retry", "--range",
             "--output-document", "--post-data", "--tries", "-outfile", "-method", "-headers", "-body",
             "-useragent", "-timeoutsec", "-contenttype"}
REDIRECT_LOOKUP = re.compile(r"-o\s+(/dev/null|NUL)\b|(?<!\S)(-I|--head|-\w*I)(?!\S)")
SENDS_DATA = re.compile(r"(?<!\S)(-d|--data\S*|-F|--form\S*|-T|--upload-file|--json|-X\s*(POST|PUT|PATCH))(?!\S)")
COPY_CMDS = {"cp", "copy", "copy-item", "cpi", "xcopy", "robocopy", "ln", "unzip", "tar"}
# A word that runs the file named after it, one that does so only where a command starts (`grep . x.json` doesn't), and
# the options that take code instead.
RUNNER = re.compile(r"(?:.*/)?(?:(python[\d.]*|py|(node))|bash|sh|zsh|pwsh|powershell)(?:\.exe)?", re.I)
PREFIX = re.compile(r"source|nohup|exec|env|sudo|command|time|do|then|else|[.&]")
CODE_OPTION = re.compile(r"-[a-z]*c|-m|-e|-p|--eval|-command", re.I)    # what follows is code, no script comes after it
SHEBANG = re.compile(rb"#!.*\b(python|node)|#!")
SUFFIXES = {".py": "python", ".js": "node", ".mjs": "node", ".sh": "shell", ".bash": "shell", ".ps1": "shell"}
MAX_SCRIPT = 100_000     # bytes; the hook has 15 seconds (.claude/settings.json), then the call goes through
# What a Python script calls to write (a method of the path, a function that gets it), to run a command, and the
# modules that open connections (urllib.parse doesn't).
PATH_WRITES = {"write_text", "write_bytes", "unlink", "touch", "rmdir", "mkdir"}
FILE_WRITES = {"remove", "unlink", "rename", "replace", "rmdir", "move", "rmtree", "copy", "copy2", "copyfile", "copytree"}
RUNS_COMMAND = {"run", "call", "check_call", "check_output", "Popen", "system", "popen", "getoutput", "getstatusoutput"}
HTTP_MODULE = re.compile(r"(?!urllib\.(?:parse|error)\b)(requests|urllib3?|httpx|http|aiohttp)(\..+)?")
RAW_NETWORK = re.compile(r"(socket|smtplib|ftplib|http\.client|xmlrpc\.client)(\..+)?")    # a host, no URL to check
RUNS_TOOL = re.compile(r"\s*python3?(\.exe)?\s+(\S*[/\\])?engine[/\\]tools[/\\]")
# A tool call holding one of these runs more than the tool (a substitution, a second line), so it gets the checks.
RUNS_MORE = re.compile(r"\n|\$\(|`|[<>]\(")
CD = re.compile(r"^\s*\(?\s*(cd|chdir|pushd|popd|Set-Location|sl|Push-Location|Pop-Location)(?![\w-])(.*)$",
                re.I | re.S)
REDIRECT_TO = re.compile(r"(?<![<>])\d?>{1,2}\|?\s*(?!&)([^\s;&|<>()]+)")
NO_WRITE = {"/dev/null", "nul", "$null"}
UNRESOLVED = re.compile(r"\$\(|`|<\(")
# what may stand before a fetcher that runs (rather than a word like `grep curl x`): wrappers, xargs, a substitution
FETCH_PREFIX = re.compile(r"(?:^\s*(?:\w+=\S*\s+)*(?:(?:sudo|env|command|exec|nohup|time|timeout(?:\s+\S+)?|"
                          r"xargs(?:\s+-\S+)*|&)\s+)*|(?:\$\(|`|\()\s*)$", re.I)
HOST = re.compile(r"(?:https?://)?((?:[a-z0-9-]+\.)+[a-z]{2,})", re.I)
WRITE_CMD = re.compile(r"(?<![\w-])(cp|mv|rm|rmdir|tee|touch|truncate|ln|chmod|dd|unzip|tar|sed\s+-i|perl\s+-i|"
                       r"Set-Content|Add-Content|Out-File|Remove-Item|Move-Item|Copy-Item|New-Item|Rename-Item|"
                       r"del|erase|copy|move|ren|xcopy|robocopy|sc|ac|ri|mi|cpi|ni|rni)(?![\w-])", re.I)
GIT_CHANGES = re.compile(r"(?<![\w-])git(?:\.exe)?\b.*?\s(checkout|switch|reset|restore|clean|apply|am|merge|pull|"
                         r"rebase|stash|rm|mv|commit|cherry-pick|revert)(?![\w-])", re.I)
GIT_SENDS = re.compile(r"(?<![\w-])git(?:\.exe)?\b[^|;&\n]*?\s(push|remote\s+(?:add|set-url|rename))(?![\w-])", re.I)
DRIVE = re.compile(r"^/([a-zA-Z])/")   # Git Bash: /d/x -> D:/x
HEREDOC = re.compile(r"<<(-?)[ \t]*")
SEPARATORS = re.compile(r"&&|\|\||;|\||\r?\n")
SH_VAR = re.compile(r"""(?:^|(?<=[\s;&|(]))(?:(?:export|local|readonly|declare(?:\s+-\w+)?)\s+)?"""
                    r"""([A-Za-z_]\w*)=('[^']*'|"[^"]*"|[^\s;&|)]*)""")
PS_VAR = re.compile(r"""\$(?:env:)?([A-Za-z_]\w*)\s*=\s*(@'.*?'@|@".*?"@|'[^']*'|"[^"]*"|[^\s;|]+)""", re.S)
VAR_USE = re.compile(r"\$\{([A-Za-z_]\w*)\}|\$(?:env:)?([A-Za-z_]\w*)")
WRITE_CODE = re.compile(r"open\([^)]*,\s*['\"][^'\"]*[wax+]|write_text|write_bytes|\.unlink|rmtree|os\.remove|"
                        r"os\.rename|os\.replace|shutil\.(copy|move)|\.save\(|WriteAllText|\.touch\(|"
                        r"\b(?:write|append|copy)File(?:Sync)?\(|\b(?:rename|unlink|rm|rmdir|truncate)(?:Sync)?\(|"
                        r"\bwriteSync\(|createWriteStream\(")
ENCODED = re.compile(r"^(?:[0-9a-f]{64,}|[A-Za-z0-9+/_=-]{64,})$")
SLUG = re.compile(r"[A-Za-z0-9]{1,40}(?:[-_]+[A-Za-z0-9]{1,40})+")   # words and ids joined by hyphens (German: long)
UUID = re.compile(r"[0-9a-f]{8}-?[0-9a-f]{4}-?[0-9a-f]{4}-?[0-9a-f]{4}-?[0-9a-f]{12}", re.I)
LABELED = re.compile(r"(?im)^[-*\s]*(?:address|adresse|anschrift|born|birth\w*|date of birth|dob|geboren\w*|"
                     r"geburt\w*)\s*[:=]\s*(.+)$")
STREET = re.compile(r"\b[^\W\d_][\w.-]*(?:stra(?:ß|ss)e|str\.|weg|platz|allee|gasse|damm)\s*\d+\s*[a-z]?\b", re.I)
PROFILE = re.compile(r"(?:linkedin\.com/in|xing\.com/profile)/([\w.%-]{4,})", re.I)
# Not markers on their own: mailbox names, and surnames that are everyday words (a job search may use them).
GENERIC_LOCAL = {"info", "kontakt", "contact", "bewerbung", "bewerbungen", "jobs", "karriere", "career", "careers",
                 "hello", "office", "mail", "post", "service", "support", "recruiting", "personal", "hallo"}
COMMON_NAMES = {"koch", "bauer", "schneider", "schmied", "schmid", "maurer", "richter", "lehrer", "jaeger", "jäger",
                "meister", "fuchs", "wolf", "klein", "gross", "groß", "lang", "krueger", "krüger", "vogel", "hahn",
                "stein", "berg", "wald", "winter", "sommer", "frank", "ernst", "kaiser", "koenig", "könig", "braun",
                "weiss", "weiß", "schwarz", "roth", "fisher", "baker", "smith", "miller", "young", "king", "hall"}


class Block(Exception):
    pass


# ---------- what the workspace protects and allows ----------

def config():
    try:
        import yaml
        cfg = yaml.safe_load((ROOT / "config.yaml").read_text(encoding="utf-8"))
        return cfg if isinstance(cfg, dict) else {}
    except Exception:
        return {}


def protected(cfg):
    """Workspace paths (resolved) that tool calls must not write: engine/, engine-new/ (the next engine: an update runs
    its tools), .claude/, the guard's own heartbeat and log, the master files."""
    paths = [ROOT / "engine", ROOT / "engine-new", ROOT / ".claude", HEARTBEAT, LOG]
    session = Path(os.environ.get("CLAUDE_PROJECT_DIR") or ROOT)
    if session.resolve() != ROOT.resolve():  # a git worktree of the workspace: its hooks and settings are in use
        paths += [session / "engine", session / ".claude"]
    for key in ("master_cv", "master_letter"):
        if cfg.get(key):
            paths.append(ROOT / str(cfg[key]))
    return [p.resolve() for p in paths]


class Pii(list):
    """Regexes that must not appear anywhere in a URL; .weak (a distinctive last name) only in query values."""
    weak = ()


def marker(words):
    return re.compile(r"[\W_]*".join(re.escape(w.lower()) for w in words))


def personal(cfg):
    """Regexes for the candidate's name, emails, phone numbers, address and birth date (config.yaml, CLAUDE.md)."""
    out, out.weak = Pii(), []
    profile = cfg.get("profile") if isinstance(cfg.get("profile"), dict) else {}
    titles = set(re.findall(r"[a-zäöüß]{3,}", str(profile.get("include_titles")).lower()))
    for key in ("applicant", "name_in_master"):
        words = re.findall(r"\w+", str(cfg.get(key) or ""))
        if len(words) >= 2 and str(cfg.get(key)) != "Your Name":
            out.append(marker(words))
            last = words[-1].lower()
            if len(last) >= 4 and last.isalpha() and last not in COMMON_NAMES | titles:
                out.weak.append(re.compile(rf"(?<![^\W\d_]){last}(?![^\W\d_])"))
    try:
        text = (ROOT / "CLAUDE.md").read_text(encoding="utf-8")
    except OSError:
        text = ""
    for email in set(re.findall(r"[\w.+-]+@[\w-]+\.[\w.-]+", text)):
        out.append(re.compile(re.escape(email.lower())))
        local = email.lower().split("@")[0]
        if len(local) >= 6 and local not in GENERIC_LOCAL:
            out.append(re.compile(re.escape(local)))
    for phone in set(re.findall(r"\+?\d[\d ()/.-]{7,}\d", text)):
        digits = re.sub(r"\D", "", phone)
        if len(digits) >= 8:
            out.append(re.compile(r"\D*".join(digits[-8:])))
    for value in LABELED.findall(text):
        words = re.findall(r"\w+", value)
        if len(words) >= 2 and len("".join(words)) >= 8:
            out.append(marker(words))
    for street in STREET.findall(text):
        out.append(marker(re.findall(r"\w+", street)))
    for slug in PROFILE.findall(text):
        out.append(re.compile(re.escape(unquote(slug).lower())))
    return out


def allowed_hosts():
    """API_HOSTS, every host in sources.md, and the Careers page column of the companies.md table. The Endpoint
    column adds nothing: extract.py writes only ATS API endpoints there, whose hosts are in API_HOSTS, so a
    reader's answer can't widen the list."""
    hosts = set(API_HOSTS)
    for name in ("companies.md", "sources.md"):
        try:
            text = (ROOT / name).read_text(encoding="utf-8")
        except OSError:
            continue
        if name == "companies.md":
            rows = [line.split("|") for line in text.splitlines() if line.lstrip().startswith("|")]
            text = "\n".join(cells[2] for cells in rows if len(cells) > 2)
        hosts |= {h.lower() for h in HOST.findall(text)}
    return hosts


def host_ok(host, hosts):
    return any(host == h or host.endswith("." + h) for h in hosts)


# ---------- checks ----------

def unquoted(text):
    """URL-decoded until nothing changes (a double-encoded %2540 is still found)."""
    for _ in range(4):
        new = unquote(text)
        if new == text:
            break
        text = new
    return text


def chunks(parts):
    """(text, kind) for each path segment, query key and value and fragment part, URL-decoded but not split further;
    kind is "path", "query" or "joined" (the segments run together, for base64 that contains slashes)."""
    segs = [s for s in parts.path.split("/") if s]
    out = [(unquoted(s), "path") for s in segs] + [(unquoted("".join(segs)), "joined")] * (len(segs) > 1)
    for q in (parts.query, parts.fragment):
        for pair in re.split(r"[&;]", q):
            out += [(unquoted(x), "query") for x in pair.split("=", 1) if x]
    return out


def tokens(v):
    return [v] + [t for t in re.split(r"[\s.,;:|~]+", v) if t and t != v]


def decodings(v):
    """What a value may encode: hex, base64 / base64url (with or without padding, hyphens dropped) and base32."""
    out = []
    hexed = re.sub(r"(?i)0x|\\x|[\s:,._-]", "", v)
    if re.fullmatch(r"(?:[0-9a-f]{2}){4,}", hexed, re.I):
        out.append(bytes.fromhex(hexed))
    for w in {v, v.replace("-", "")}:
        if re.fullmatch(r"[A-Za-z0-9+/_=-]{8,}", w):
            b64 = w.replace("-", "+").replace("_", "/").rstrip("=")
            b64 = b64[:-1] if len(b64) % 4 == 1 else b64
            try:
                out.append(base64.b64decode(b64 + "=" * (-len(b64) % 4)))
            except (binascii.Error, ValueError):
                pass
    if re.fullmatch(r"[A-Za-z2-7]{8,}=*", v):
        try:
            out.append(base64.b32decode(v.rstrip("=").upper() + "=" * (-len(v.rstrip("=")) % 8)))
        except (binascii.Error, ValueError):
            pass
    return out


def expansions(v, depth=2):
    """v and the text hidden in it by up to `depth` layers of encoding."""
    seen, level = [v], [v]
    for _ in range(depth):
        level = [d.decode("utf-8", "ignore") for x in level for t in tokens(x) for d in decodings(t)]
        seen += level
    return seen


def is_text(data):
    """Bytes that read as words: mostly printable ASCII with some letters (random bytes and ids don't)."""
    s = data.decode("latin-1")
    return (len(s) >= 8 and sum(32 <= ord(c) < 127 or c in "\n\t" for c in s) >= 0.9 * len(s)
            and sum(c.isalpha() for c in s) >= max(6, 0.5 * len(s)))


def looks_random(t):
    """A mixed-case letters-and-digits run of 16+ characters that switches case like base64, not like CamelCase."""
    if len(t) < 16 or not re.fullmatch(r"[A-Za-z0-9+/_=]+", t) or UUID.fullmatch(t):
        return False
    letters = [c for c in t if c.isalpha()]
    switches = sum(a.isupper() != b.isupper() for a, b in zip(letters, letters[1:]))
    return len(letters) >= 4 and any(c.isdigit() for c in t) and switches >= 0.3 * len(letters)


def opaque(v):
    """True when v hides text (base64 / hex that decodes to words) or looks random, outside slugs, UUIDs and ids."""
    for t in tokens(v):
        if len(t) < 12 or UUID.fullmatch(t):
            continue
        if looks_random(t) or any(is_text(d) for d in decodings(t)):
            return True
    return False


def check_url(url, pii, hosts=None, known=None):
    """Raise Block when url leaks data, or (with hosts) when its host isn't allowed. Outside the hosts in
    `hosts` or `known` (which only widens the leak check, e.g. for browser navigation) a short encoded value
    that decodes to text or looks random is refused too."""
    if url in ("about:blank",):
        return
    if re.match(r"(?:[a-z][a-z0-9+.-]*://)?[^/?#]*\\", url, re.I):
        raise Block("the URL has a backslash before its path; write the address with forward slashes only")
    parts = urlsplit(url if "://" in url else "https://" + url)
    host = (parts.hostname or "").lower()
    if parts.scheme not in ("http", "https"):
        raise Block(f"only http(s) URLs, not {parts.scheme}:")
    try:
        ipaddress.ip_address(host)
        raise Block(f"{host} is an IP address; use the site's name")
    except ValueError:
        pass
    try:
        port = parts.port
    except ValueError:                                   # http://host:{port}/ in a script
        port = "in the URL"
    if port not in (None, 80, 443):
        raise Block(f"port {port} isn't allowed; only the default web ports")
    text = unquoted(url).lower()
    leak = ("the URL contains the candidate's name, email or phone number, or other personal data; never put "
            "personal data in a URL (for the candidate's own pages use projects.md and CLAUDE.md)")
    if any(p.search(text) for p in pii):
        raise Block(leak)
    trusted = hosts if hosts is not None else known
    unknown = trusted is not None and not host_ok(host, trusted)
    for value, kind in chunks(parts):
        for t in expansions(value):
            t = t.lower()
            weak = getattr(pii, "weak", ()) if kind == "query" else ()
            if any(p.search(t) for p in pii) or any(p.search(t) for p in weak):
                raise Block(leak)
        if kind == "joined":
            continue
        for t in tokens(value):
            if ENCODED.match(t) and not SLUG.fullmatch(t):
                raise Block("the URL carries a long encoded value; open the page without it")
        if unknown and opaque(value):
            raise Block(f"the URL carries an encoded or random-looking value to {host}, which isn't in companies.md "
                        "or sources.md; open the page without that parameter (job pages work without tracking values)")
    if hosts is not None and not host_ok(host, hosts):
        raise Block(f"{host} isn't an allowed API host for curl/WebFetch: read web pages with the obscura "
                    "browser, or add the company's ATS endpoint with `python engine/tools/extract.py endpoint`")


def check_path(path, cwd, protect):
    path = re.sub(r"^\\\\\?\\(UNC\\)?", lambda m: "\\\\" if m.group(1) else "", str(path))
    p = Path(path)
    p = (p if p.is_absolute() else Path(cwd) / p).resolve()
    for q in protect:
        if p == q or q in p.parents:
            raise Block(f"{rel(q)} is read-only: the engine, Claude's settings and the master CV and letter are "
                        "never changed by a run (propose changes in the brief instead)")


def rel(p):
    try:
        return p.relative_to(ROOT.resolve()).as_posix() + ("" if p.suffix else "/")
    except ValueError:
        return str(p)


def path_patterns(protect):
    """(label, path regex, redirect regex) per protected path, as it can appear in a command."""
    root = ROOT.resolve()
    out = []
    for q in protect:
        forms = {q.as_posix()} | ({q.relative_to(root).as_posix()} if root in q.parents else set())
        alt = "|".join(re.escape(f).replace("/", r"[/\\]+") for f in sorted(forms, key=len, reverse=True))
        tail = r"""(?=$|[/\\\s'")])"""
        out.append((rel(q), re.compile(rf"""(?:^|(?<=[\s'"=(,]))(?:\./)?(?:{alt}){tail}""", re.I),
                    re.compile(rf""">{{1,2}}\|?\s*['"]?(?:\./)?(?:{alt}){tail}""", re.I)))
    return out


def heredoc_word(cmd, i):
    """(terminator, strip tabs, end) of the heredoc operator `<<` at i, or None. The word may be quoted in parts
    (`<<E"O"F` ends at a line `EOF`), as Bash reads it."""
    m = HEREDOC.match(cmd, i)
    word, j, n = [], m.end(), len(cmd)
    while j < n and cmd[j] not in " \t\r\n;&|<>()":
        if cmd[j] in "'\"":
            k = cmd.find(cmd[j], j + 1)
            if k < 0:
                return None
            word.append(cmd[j + 1:k])
            j = k + 1
        elif cmd[j] == "\\" and j + 1 < n:
            word.append(cmd[j + 1])
            j += 2
        else:
            word.append(cmd[j])
            j += 1
    return ("".join(word), bool(m.group(1)), j) if "".join(word) else None


def closing(cmd, i):
    """The index after the parenthesis that closes the one at i (the end of the command if none does)."""
    depth = 0
    for j in range(i, len(cmd)):
        depth += {"(": 1, ")": -1}.get(cmd[j], 0)
        if depth == 0:
            return j + 1
    return len(cmd)


# A heredoc line whose body is only text: `cat > file <<EOF` or `<<'EOF'`, and nothing else on the line.
DATA_HEREDOC = re.compile(r"\s*cat\s+>\s*(\"[^\"$`\\\r\n]+\"|[^\s'\"&|;<>()`#\\]+)\s+<<-?('?)([A-Za-z_]\w*)\2[ \t]*\r?")
DATA_FILE = re.compile(r"\.(md|txt|csv|json)$", re.I)


def substitutions(text):
    """The $(...) and backtick commands in text: what still runs in an unquoted heredoc body. closing() counts
    parentheses only, so from a substitution with quotes, escapes, comments or `case` in it (where a `)` may not close
    it), ${...} or an inner heredoc, an escaped backtick or an unclosed one, the rest of the text is kept whole."""
    out, i = [], 0
    while (m := re.compile(r"\$\(|\\?`").search(text, i)):
        k = m.start()
        if m.group() == "$(":
            end = closing(text, k + 1)
            unsure = end == len(text) and not text.endswith(")")
        else:
            end = text.find("`", m.end()) + 1
            unsure = m.group() != "`" or end == 0
        sub = text[k:end]
        if unsure or re.search(r"['\"\\#`]|\$\{|<<|\bcase\b", sub[2:-1] if sub.startswith("$(") else sub[1:-1]):
            return [*out, text[k:]]
        out.append(sub)
        i = end
    return out


def segments(cmd):
    """The command's parts: split on &&, ||, ;, | and line breaks outside quotes. A heredoc body stays with the part
    that opens it, so the code in `python -c "..."`, a heredoc or a here-string is one part; the body of a heredoc
    that `cat` only copies is text, so just its $(...) and backticks are kept. Comments are dropped,
    and `<<` inside an arithmetic `$((...))` isn't a heredoc. With unbalanced quotes it splits on every separator."""
    parts, quote, pending, i, n = [[]], None, [], 0, len(cmd)
    while i < n:
        c, cur = cmd[i], parts[-1]
        word_start = i == 0 or cmd[i - 1] in " \t\r\n;&|("
        if quote:
            if c == "\\" and quote == '"' and i + 1 < n:
                cur.append(cmd[i:i + 2])
                i += 2
                continue
            quote = None if c == quote else quote
        elif c in "'\"":
            quote = c
        elif c == "\\" and i + 1 < n:
            cur.append(cmd[i:i + 2])
            i += 2
            continue
        elif c == "#" and word_start:
            i = n if cmd.find("\n", i) < 0 else cmd.find("\n", i)
            continue
        elif cmd.startswith("$((", i) or (cmd.startswith("((", i) and word_start):
            end = closing(cmd, i + (c == "$"))
            cur.append(cmd[i:end])
            i = end
            continue
        elif cmd.startswith("<<", i) and not cmd.startswith("<<<", i) and (h := heredoc_word(cmd, i)):
            # `cat > job.md <<EOF` only copies the body: it is text, not code, so `M.Sc.` isn't the `sc` alias. Only
            # its $(...) and backticks run, and only when the word is unquoted. Anything else on the line (a pipe,
            # `&`, more redirects, a file that could be run next like `> s.py`) keeps the body code.
            line_end = cmd.find("\n", i)
            m = DATA_HEREDOC.fullmatch("".join(cur) + cmd[i:n if line_end < 0 else line_end])
            data = bool(m) and m.group(3) == h[0] and bool(DATA_FILE.search(m.group(1).strip('"')))
            pending.append((h[0], h[1], cur, data and ("text" if m.group(2) else "subs")))
            cur.append(cmd[i:h[2]])
            i = h[2]
            continue
        elif c == "\n" and pending:
            end = i                                    # body: up to the line holding each terminator word
            for word, tabs, part, data in pending:
                start = end
                ended = False
                while end < n:
                    end = cmd.find("\n", end + 1)
                    end = n if end < 0 else end
                    line = cmd[cmd.rfind("\n", 0, end) + 1:end].rstrip("\r")
                    if (line.lstrip("\t") if tabs else line) == word:
                        ended = True
                        break
                body = cmd[start:end]
                kept = {"text": "\n", "subs": "\n" + "\n".join(substitutions(body))}.get(data) if ended else None
                part.append(body if kept is None else kept)
            pending, i = [], end
            continue
        elif cmd.startswith(("&&", "||"), i) or c in ";|\n":
            parts.append([])
            i += 2 if cmd.startswith(("&&", "||"), i) else 1
            continue
        cur.append(c)
        i += 1
    if quote:
        return SEPARATORS.split(cmd)
    return ["".join(p) for p in parts]


def in_quotes(cmd, ps=False):
    """For each character of cmd: True when it is inside a quoted string (Bash, or PowerShell with ps)."""
    out, quote, i, n = [False] * len(cmd), None, 0, len(cmd)
    escape = "`" if ps else "\\"
    while i < n:
        c = cmd[i]
        if quote:
            out[i] = True
            if c == escape and quote == '"' and i + 1 < n:
                out[i + 1] = True
                i += 2
                continue
            quote = None if c == quote else quote
        elif c in "'\"":
            quote, out[i] = c, True
        elif c == escape:
            i += 1
        i += 1
    return out


def expand_vars(cmd, ps=False):
    """The command with $name and ${name} (Bash) or $name and $env:name (PowerShell, with ps) replaced by the value
    of the last plain assignment before them (Bash name=value, PowerShell $name = value), so a path kept in a
    variable is checked like one written out. Bash names are case-sensitive, PowerShell names aren't. An assignment
    inside a quoted string is text, not an assignment. Values computed when the command runs ($(...), read,
    Join-Path) aren't known and stay as they are."""
    fold = str.lower if ps else str
    quoted = in_quotes(cmd, ps)
    found = sorted((m.start(), m.end(), fold(m.group(1)), m.group(2))
                   for m in (PS_VAR if ps else SH_VAR).finditer(cmd) if not quoted[m.start()])
    values = []                                        # (end of assignment, name, value)

    def value(m, pos):
        name = fold(m.group(1) or m.group(2))
        hits = [v for end, n, v in values if n == name and end <= pos]
        return hits[-1] if hits else m.group()

    for start, end, name, raw in found:
        if raw.startswith(("$(", "`")):                # V=$(cmd): only known when it runs, and the match is cut
            values.append((end, name, "$" + name))     # at the first space ("$(python"), so leave $V as it is
            continue
        if raw[:2] in ("@'", '@"'):
            raw = raw[2:-2].strip("\r\n")
        elif raw[:1] in "'\"" and len(raw) > 1:
            raw = raw[1:-1]
        values.append((end, name, VAR_USE.sub(lambda m, pos=start: value(m, pos), raw)))   # a=x; b=$a/y
    return VAR_USE.sub(lambda m: value(m, m.start()), cmd) if values else cmd


def split_words(text):
    try:
        return shlex.split(text, posix=True)
    except ValueError:
        return text.split()


@functools.lru_cache(None)
def resolved(folder, word):
    """The full path of a word, or None. A network share (`//a/b`, in a script often a comment) isn't looked up: that
    takes Windows seconds, and no protected path is there unless the workspace is."""
    if re.match(r"[\\/]{2}", word) and not re.match(r"[\\/]{2}", str(ROOT)):
        return None
    try:
        return (Path(folder) / word).resolve()
    except (OSError, ValueError):
        return None


def touches(seg, cwd, q, bare=False):
    """True when a path-like word of the command segment resolves to q or a path inside it. Words without a slash
    count only with bare (after a cd, where `rm RULES.md` may mean engine/RULES.md)."""
    for w in split_words(seg):
        for part in re.split(r"[=,]", w):            # --out=engine/x, a,b lists
            part = part.strip("'\"")
            if not part or "://" in part or not bare and "/" not in part and "\\" not in part:
                continue
            part = DRIVE.sub(lambda m: f"{m.group(1).upper()}:/", part) if os.name == "nt" else part
            part = re.sub(r"^\\\\\?\\", "", part)
            p = resolved(cwd, part)
            if p and (p == q or q in p.parents):
                return True
    return False


def with_dirs(segs, cwd):
    """(segment, directory) for each part that isn't a cd: the directory it runs in after the cd, pushd, popd and
    Set-Location parts before it, or None after one the guard can't follow (a variable, `-`, a substitution)."""
    out, here, stack = [], cwd, []
    for seg in segs:
        m = CD.match(seg)
        if not m:
            out.append((seg, here))
            continue
        verb = m.group(1).lower()
        if verb in ("popd", "pop-location"):
            here = stack.pop() if stack else None
            continue
        if verb in ("pushd", "push-location"):
            stack.append(here)
        args = [a for a in split_words(m.group(2).rstrip(") \t\r\n")) if a == "-" or not a.startswith("-")]
        target = args[0] if args else "~"
        if here is None or target == "-" or re.search(r"[$`(]", target):
            here = None
        else:
            target = DRIVE.sub(lambda m: f"{m.group(1).upper()}:/", target) if os.name == "nt" else target
            try:
                here = str((Path(here) / Path(target).expanduser()).resolve())
            except (OSError, ValueError, RuntimeError):
                here = None
    return out


def writes_somewhere(seg):
    return bool(WRITE_CMD.search(seg) or WRITE_CODE.search(seg) or GIT_CHANGES.search(seg)
                or any(t.lower() not in NO_WRITE for t in REDIRECT_TO.findall(seg)))


def check_writes(cmd, protect, cwd=None):
    cwd = cwd or str(ROOT)
    segs = segments(cmd)
    for seg in segs:
        m = RUNS_TOOL.match(seg)
        if m and ".." in re.split(r"[/\\]", seg[m.end():].split()[0] if seg[m.end():].split() else ""):
            raise Block("run engine tools by their plain path (python engine/tools/<name>.py): no '..' in it")
    placed = with_dirs(segs, cwd)
    for seg, here in placed:
        if here is None and writes_somewhere(seg):
            raise Block("the command changes into a directory the guard can't follow (a variable, `cd -` or a "
                        "substitution) and then writes; write the directory out, or use full paths without cd")
    root = ROOT.resolve()
    for (label, path, redirect), q in zip(path_patterns(protect), protect):
        if redirect.search(cmd):
            raise Block(f"the command writes into {label}, which is read-only")
        for seg, here in placed:
            if here is None:
                continue
            bare = resolved(here, "") != root                 # relative words name other paths outside the root
            if RUNS_TOOL.match(seg) and not RUNS_MORE.search(seg):
                continue                                   # a plain engine tool call
            if not (path.search(seg) or touches(seg, here, q, bare)):
                continue
            m = WRITE_CMD.search(seg)
            if m and m.group(1).lower() in COPY_CMDS:
                args = seg[m.end():].split()
                # only the last argument is written
                hit = bool(args) and (bool(path.search(args[-1])) or touches(args[-1], here, q, bare))
            else:
                hit = bool(m) or bool(WRITE_CODE.search(seg))
            hit = hit or any(touches(t, here, q, True) for t in REDIRECT_TO.findall(seg) if t.lower() not in NO_WRITE)
            if hit or FETCHERS.search(seg) or GIT_CHANGES.search(seg):
                raise Block(f"the command changes {label}, which is read-only: the engine, Claude's settings and "
                            "the master CV and letter are never changed by a run (propose changes in the brief)")


def script_files(seg, here):
    """(file, runner, directory it runs in) for each script a command segment runs: `python x.py`, `bash x.sh`,
    `. x.sh`, `./x.sh`, also inside a quoted command (`bash -c "cd data && python x.py"`). runner: "python", "node",
    "shell" or "" for a file that runs by itself. A backslash is an escape in Bash and a folder separator in
    PowerShell, so both readings count."""
    out = []
    for text in dict.fromkeys((seg, seg.replace("\\", "/"))):
        runs, runner, option = True, "", ""              # runs: the next word that isn't an option is run
        for w in split_words(text):
            w = w.lstrip("({<")
            if runs and w != text.strip() and re.search(r"[\s;&|]", w):    # a quoted command; `w` alone would come back
                out += [hit for part, at in with_dirs(segments(w), here) for hit in script_files(part, at or here)]
            if runs and PREFIX.fullmatch(w):
                runner = "shell" if w in ("source", ".") else runner
                continue
            if m := RUNNER.fullmatch(w):
                runs, runner, option = True, "node" if m.group(2) else "python" if m.group(1) else "shell", ""
            elif w.startswith(("-", "+")):
                option = w
            elif runs and w and not re.match(r"\w+=", w):
                word = DRIVE.sub(lambda m: f"{m.group(1).upper()}:/", w) if os.name == "nt" else w
                p = resolved(here, word.rstrip(")};&"))
                found = p is not None and os.path.isfile(p)
                if found:
                    out.append((p, runner or SUFFIXES.get(p.suffix.lower(), ""), here))
                # `-ExecutionPolicy Bypass x.ps1`: a word after an option may be its value, and the script comes later
                runs = not found and bool(option) and not CODE_OPTION.fullmatch(option)
                option = ""
    return list(dict.fromkeys(out))


def strings(node, values, seen):
    """The string constants of an expression in order, also those behind the names it uses."""
    if isinstance(node, ast.Constant):
        return [node.value] if isinstance(node.value, str) else []
    if isinstance(node, ast.Attribute) and node.attr in ("name", "stem", "suffix"):
        return []                                        # Path("out") / template.name is a path in out/
    if isinstance(node, ast.Name):
        nodes = [] if node.id in seen else values.get(node.id, [])
        seen.add(node.id)
    else:
        nodes = ast.iter_child_nodes(node)
    return [text for n in nodes for text in strings(n, values, seen)]


def argv(node, values, nth=0, depth=5):
    """The words of the command in a subprocess.run or os.system argument; `$x` for one known only at run time. A name
    that is assigned several times stands for its nth value (or its last)."""
    if isinstance(node, ast.Constant):
        return [str(node.value)]
    if isinstance(node, ast.JoinedStr):
        return ["".join(str(part.value) if isinstance(part, ast.Constant) else "$x" for part in node.values)]
    if isinstance(node, (ast.List, ast.Tuple)):
        return [w for el in node.elts for w in argv(el, values, nth, depth)]
    if isinstance(node, ast.Starred):
        return argv(node.value, values, nth, depth)
    if isinstance(node, ast.BinOp):
        words = argv(node.left, values, nth, depth) + argv(node.right, values, nth, depth)
        return words if any(isinstance(n, (ast.List, ast.Tuple)) for n in ast.walk(node)) else ["".join(words)]
    if isinstance(node, ast.Attribute) and node.attr == "executable":
        return ["python"]
    if isinstance(node, ast.Name) and values.get(node.id) and depth:
        return argv(values[node.id][:nth + 1][-1], values, nth, depth - 1)
    return ["$x"]


def effects(tree):
    """(expressions a Python script writes to, commands it runs with their cwd= expression, {name: expressions
    assigned to it}, modules and functions it imports)."""
    values, targets, commands, imports, known_as = {}, [], [], [], {}
    nodes = list(ast.walk(tree))
    for n in nodes:
        if isinstance(n, (ast.Assign, ast.AnnAssign, ast.AugAssign, ast.NamedExpr, ast.For, ast.comprehension)):
            value = n.iter if isinstance(n, (ast.For, ast.comprehension)) else n.value
            for name in ast.walk(ast.Tuple(n.targets) if isinstance(n, ast.Assign) else n.target) if value else ():
                if isinstance(name, ast.Name):
                    values.setdefault(name.id, []).append(value)
        elif isinstance(n, (ast.Import, ast.ImportFrom)):
            known_as.update({x.asname: x.name for x in n.names if x.asname})
            imports += [f"{n.module}.{x.name}" if isinstance(n, ast.ImportFrom) else x.name for x in n.names]

    def each(nodes):                                     # a name stands for each value it gets
        return [v for node in nodes for v in (values.get(node.id) if isinstance(node, ast.Name) else 0) or [node]]

    for n in nodes:
        if not isinstance(n, ast.Call) or not isinstance(n.func, (ast.Attribute, ast.Name)):
            continue
        of = n.func.value if isinstance(n.func, ast.Attribute) else None
        name = n.func.attr if of else known_as.get(n.func.id, n.func.id)
        module = known_as.get(of.id, of.id) if isinstance(of, ast.Name) else None
        named = {k.arg: k.value for k in n.keywords}
        if name == "open":                               # open(path, mode), io.open(path, mode) or path.open(mode)
            method = of is not None and module not in ("io", "codecs", "os", "builtins")
            mode = [*n.args[0 if method else 1:][:1], *(named[k] for k in ("mode", "flags") if k in named)]
            flags = {getattr(x, "attr", "") or getattr(x, "id", "") for m in each(mode) for x in ast.walk(m)}
            if any(re.search("[wax+]", text) for m in mode for text in strings(m, values, set())) or any(
                    known_as.get(f, f).startswith("O_") and known_as.get(f, f) != "O_RDONLY" for f in flags):
                targets += [of] if method else [*n.args[:1], *(named[k] for k in ("file", "path") if k in named)]
        elif name in FILE_WRITES and (of is None or module in ("os", "shutil")):
            named.pop("src" if name.startswith("copy") else "", None)             # a copy only reads its source
            targets += [*(n.args[1:] if name.startswith("copy") else n.args), *named.values()]
        elif name in PATH_WRITES and of:
            targets.append(of)
        elif name in ("rename", "replace") and of and len(n.args) + len(named) == 1:    # of a path; str.replace takes two
            targets += [of, *n.args, *named.values()]
        elif name == "save":                             # a Word or Excel file
            targets += [*n.args, *named.values()]
        elif name in RUNS_COMMAND:
            for command in [*n.args[:1], *(named[k] for k in ("args", "cmd") if k in named)]:
                used = [len(values.get(x.id, [])) for x in ast.walk(command) if isinstance(x, ast.Name)]
                for nth in range(min(max(used, default=1), 20) or 1):
                    words = argv(command, values, nth)
                    commands += [(words[0] if len(words) == 1 else shlex.join(words), folder)
                                 for folder in each([named.get("cwd")])]
    return [*targets, *each(n for n in targets if isinstance(n, ast.Name))], dict.fromkeys(commands), values, imports


def check_python(text, protect, cwd, pii, hosts, seen):
    """Check what a Python script writes, runs and fetches. ValueError or SyntaxError when it can't be parsed."""
    with warnings.catch_warnings():                      # an invalid escape in the script isn't the guard's message
        warnings.simplefilter("ignore")
        tree = ast.parse(text)
    targets, commands, values, imports = effects(tree)
    for target in targets:
        parts = [part for part in strings(target, values, set()) if part and len(part) < 260 and part.isprintable()]
        for path in [*parts, "/".join(parts)]:           # Path("engine") / "x", "engine/x", os.path.join("cv", "x")
            if path:
                check_path(path, cwd, protect)
    for command, folder in commands:
        folder = "/".join(strings(folder, values, set())) if folder else ""
        check_command(command, protect, str(Path(cwd) / folder), pii, hosts, seen)
    if raw := next((name for name in imports if RAW_NETWORK.fullmatch(name)), None):
        raise Block(f"it imports {raw}: the guard can't see which host that connects to; use curl or urllib.request "
                    "with the URL written out")
    if any(HTTP_MODULE.fullmatch(name) for name in imports):
        for u in URL.findall(text):
            if hostname(u):
                check_url(u, pii, hosts)
        if any(p.search(text.lower()) for p in pii):
            raise Block("it would send the candidate's name, email or phone number over the network")


def check_command(cmd, protect, cwd, pii, hosts, seen=()):
    """Check a Bash or PowerShell command, and in the same way the text of each script file it runs."""
    if GIT_SENDS.search(cmd):
        raise Block("the routine never pushes or changes git remotes: the workspace history stays on this "
                    "computer (the candidate can push from a terminal)")
    check_writes(cmd, protect, cwd)
    check_network(cmd, pii, hosts)
    for seg, here in with_dirs(segments(cmd), cwd):
        for path, runner, folder in script_files(seg, here or str(ROOT)):
            if path in seen or any(q == path or q in path.parents for q in protect):
                continue                                 # nothing in a protected folder comes from a run
            try:
                with path.open("rb") as f:
                    data = f.read(MAX_SCRIPT + 1)
            except OSError:
                continue
            if not runner and (m := SHEBANG.match(data)):
                runner = (m.group(1) or b"shell").decode()
            utf16 = data[:2] in (b"\xff\xfe", b"\xfe\xff")  # what Out-File writes in Windows PowerShell
            if not runner and b"\0" in data and not utf16:
                continue                                 # a program, not a script
            if len(data) > MAX_SCRIPT:
                raise Block(f"the script {rel(path)} is too long to check")
            text = data.decode("utf-16" if utf16 else "utf-8-sig", errors="replace")
            args = protect, folder, pii, hosts, (*seen, path)
            try:
                try:
                    if runner == "python":
                        check_python(text, *args)
                        continue
                except (SyntaxError, ValueError, RecursionError):    # not Python: judged by its words, like JavaScript
                    pass
                check_command(f"{runner} - <<'END_OF_SCRIPT'\n{text}\nEND_OF_SCRIPT" if runner in ("python", "node")
                              else expand_vars(text, ps=path.suffix.lower() == ".ps1"), *args)
            except Block as e:
                raise Block(f"in the script {rel(path)}: {e}") from None


def hostname(url):
    """The URL's host in lower case; None when it isn't a URL, like the pattern `https://[^ ]+` in a script."""
    try:
        return (urlsplit(url if "://" in url else "https://" + url).hostname or "").lower()
    except ValueError:
        return None


def fetch_targets(seg):
    """Positional arguments of a curl/wget/Invoke-WebRequest call that look like a URL or host."""
    try:
        tokens = shlex.split(seg, posix=True)
    except ValueError:
        tokens = seg.split()
    out, skip = [], False
    for t in tokens[1:] if tokens else []:
        if skip:
            skip = False
            continue
        if t.startswith("-"):
            skip = t in SHORT_ARGS or t.lower() in LONG_ARGS
            continue
        if BARE.fullmatch(t) or t.lower().startswith(("http://", "https://")):
            out.append(t)
    return out


def hidden_targets(fetcher, call):
    """True when the call reads URLs, options or a body from somewhere the guard can't see (a file, stdin)."""
    for t in split_words(call)[1:]:
        if t.startswith("@") or "=@" in t:
            return True
        if fetcher == "curl" and (re.fullmatch(r"-[a-zA-Z]*K", t) or t.startswith("--config")):
            return True
        if fetcher == "wget" and (re.fullmatch(r"-[a-zA-Z]*[ieB]", t)
                                  or t.startswith(("--input-file", "--execute", "--config", "--base"))):
            return True
        if fetcher in ("invoke-webrequest", "invoke-restmethod", "iwr", "irm") and t.lower() == "-infile":
            return True
    return False


def check_network(cmd, pii, hosts):
    if not (FETCHERS.search(cmd) or (PY_HTTP.search(cmd) and INLINE_CODE.search(cmd))):
        return
    if re.search(r"(?<!\S)(-x|--proxy|--socks\S*|--connect-to|--resolve)(?!\S)", cmd):
        raise Block("proxy and host-override options aren't allowed")
    for seg in segments(cmd):
        urls = set(URL.findall(seg))
        if m := FETCHERS.search(seg):
            call = seg[m.start():]
            targets = fetch_targets(call)
            if FETCH_PREFIX.search(seg[:m.start()]) and (UNRESOLVED.search(call) or VAR_USE.search(call)
                                                          or hidden_targets(m.group(1).lower(), call) or not targets):
                raise Block(f"{m.group(1)} needs its URL written out: no $(...), backticks, variables the guard "
                            "can't read, URL lists or config files (-K, --config, -i, -e, @file, -InFile)")
            urls |= set(targets)
        for u in urls:
            if hostname(u) is None:
                continue
            if hostname(u) == "to.indeed.com":
                if not REDIRECT_LOOKUP.search(seg) or SENDS_DATA.search(seg):
                    raise Block('to.indeed.com is allowed only as the redirect lookup: '
                                'curl -s -o /dev/null -w "%{redirect_url}" <short link>')
                check_url(u, pii)
            else:
                check_url(u, pii, hosts)
    if any(p.search(cmd.lower()) for p in pii):
        raise Block("the command would send the candidate's name, email or phone number over the network")


# What the ad reader may call. An allowlist, not a deny list: the servers a session has differ per computer.
AD_READER_TOOLS = re.compile(r"Read|Glob|Grep|ToolSearch|WebSearch|WebFetch|mcp__.+__(search_jobs|get_job_details)|"
                             r"mcp__obscura__browser_(navigate|markdown|evaluate|links|close)")
# The mail reader's Gmail tools. The Claude app names a connector's server by an id (mcp__7d0bd227-...__search_threads),
# so the tool name, not the server name, says it is Gmail. Sending is blocked before this (SEND_TOOLS).
MAIL_READER_MCP = re.compile(r"mcp__.*gmail.*|mcp__.+__(search_threads|get_thread|get_message|list_labels)", re.I)
TAILOR_READ_ONLY = ("skills.md", "CLAUDE.md", "projects.md")
KEYWORDS_FACT = re.compile(r"keywords\.py\b.*?\bfact\b", re.I | re.S)


def check(call):
    tool = call.get("tool_name") or ""
    inp = call.get("tool_input") or {}
    cwd = call.get("cwd") or str(ROOT)
    if SEND_TOOLS.match(tool):
        raise Block(f"{tool} sends or types data; the routine never sends anything (drafts go in applications/)")
    agent = call.get("agent_type") or ""
    if agent == "ad-reader" and not AD_READER_TOOLS.fullmatch(tool):
        raise Block(f"the ad reader only reads ads (files, web, Indeed jobs, the obscura browser), not {tool}; "
                    "mail goes through the mail reader")
    if agent == "mail-reader" and (tool in ("WebFetch", "WebSearch")
                                   or (tool.startswith("mcp__") and not MAIL_READER_MCP.fullmatch(tool))):
        raise Block("the mail reader only reads Gmail: no web, browser or Indeed tools")
    cfg = config()
    protect = protected(cfg)
    if agent == "tailor":
        # The tailor's facts are the candidate's files: it may not write them, or a failed grounding check could
        # be "fixed" by adding the claim as a fact (tailor.md Limits). The candidate and the main session can.
        protect += [(ROOT / name).resolve() for name in TAILOR_READ_ONLY]
        if tool in SHELL_TOOLS and KEYWORDS_FACT.search(inp.get("command") or ""):
            raise Block("the tailor doesn't record skills: skills.md holds the candidate's own answers "
                        "(report the term under actions instead)")
    if tool in FILE_TOOLS:
        check_path(inp.get("file_path") or inp.get("notebook_path") or "", cwd, protect)
    elif tool in SHELL_TOOLS:
        cmd = expand_vars(inp.get("command") or "", ps=tool == "PowerShell")
        check_command(cmd, protect, cwd, personal(cfg), allowed_hosts())
    elif tool == "WebFetch":
        check_url(inp.get("url") or "", personal(cfg), allowed_hosts())
    elif tool == "WebSearch":
        query = unquoted(str(inp.get("query") or "")).lower()
        if any(p.search(query) for p in personal(cfg)):
            raise Block("the search query contains the candidate's name, email or phone number; search without "
                        "personal data")
    elif NAVIGATE.match(tool):
        check_url(inp.get("url") or "", personal(cfg), known=allowed_hosts())
    elif SCRIPT_TOOLS.match(tool):
        script = inp.get("expression") or inp.get("script") or inp.get("text") or json.dumps(inp)
        if NETWORK_JS.search(script):
            raise Block("page scripts may only read the page: no fetch, XMLHttpRequest, sendBeacon, WebSocket, "
                        "window.open or changing location/src/href")
    elif tool.startswith("mcp__") and tool.endswith(("__computer", "__browser_batch")):
        text = json.dumps(inp)
        if re.search(r'"action":\s*"(type|key)"', text):
            raise Block("typing into a page isn't allowed; the routine only reads pages")
        pii = personal(cfg)
        hosts = allowed_hosts()
        for u in re.findall(r'"url":\s*"([^"]+)"', text):
            check_url(u, pii, known=hosts)


# ---------- heartbeat, log, status ----------

def now():
    return dt.datetime.now(dt.timezone.utc)


def beat(call, blocked=None):
    if os.environ.get("JOBHUNT_GUARD_SELFTEST"):  # setup_check.py proving the hook starts: not a real call
        return
    try:
        state = json.loads(HEARTBEAT.read_text(encoding="utf-8")) if HEARTBEAT.exists() else {}
    except (OSError, ValueError):
        state = {}
    if not isinstance(state, dict):
        state = {}
    sid = call.get("session_id") or ""
    if state.get("session_id") != sid:
        state = {"session_id": sid, "calls": 0, "blocked": 0}
    state["calls"] += 1
    state["transcript"] = call.get("transcript_path") or state.get("transcript") or ""
    state["blocked"] += bool(blocked)
    state["last_seen"] = now().isoformat(timespec="seconds")
    try:
        atomic.write_text(HEARTBEAT, json.dumps(state) + "\n")
        if blocked:
            with LOG.open("a", encoding="utf-8") as f:
                f.write(json.dumps({"time": state["last_seen"], "session_id": sid, "tool": call.get("tool_name"),
                                    "agent": call.get("agent_type"), "reason": blocked}) + "\n")
    except OSError:
        pass  # a read-only or missing data/ folder must not block the call


def text_of(content):
    if isinstance(content, list):
        content = " ".join(str(c.get("text", "")) for c in content if isinstance(c, dict))
    return content if isinstance(content, str) else ""


def summary(inp):
    """What a call was about: its path, command or URL, at most 80 characters. A long path keeps its end (the
    file name), a command or URL its start."""
    if isinstance(inp, dict):
        for key in ("file_path", "notebook_path", "path", "command", "url"):
            if isinstance(inp.get(key), str):
                text = " ".join(inp[key].split())
                if len(text) > 80 and key.endswith("path"):
                    return "..." + text[-77:]
                return text[:80]
    return ""


def refusals(state):
    """(tool, input summary, 'permission rule' | 'auto mode') per call of this session that the permission
    system refused, read from the transcript. An unreadable transcript gives []."""
    try:
        path = Path(state.get("transcript") or "")
        if not path.is_file() or path.stat().st_size > MAX_TRANSCRIPT:
            return []
        denied = {}   # tool_use_id -> why
        with path.open(encoding="utf-8", errors="replace") as f:
            for line in f:
                if '"is_error"' not in line or "denied" not in line:
                    continue
                try:
                    d = json.loads(line)
                    if d.get("sessionId") not in (None, state.get("session_id")):
                        continue
                    for c in d["message"]["content"]:
                        text = text_of(c.get("content"))
                        if c.get("type") == "tool_result" and c.get("is_error") and REFUSED.match(text.strip()):
                            denied[c["tool_use_id"]] = "auto mode" if "auto mode" in text else "permission rule"
                except (ValueError, KeyError, TypeError, AttributeError):
                    continue
        calls = {}
        if denied:
            with path.open(encoding="utf-8", errors="replace") as f:
                for line in f:
                    if '"tool_use"' not in line or not any(i in line for i in denied):
                        continue
                    try:
                        for c in json.loads(line)["message"]["content"]:
                            if c.get("type") == "tool_use" and c.get("id") in denied:
                                calls[c["id"]] = (str(c.get("name")), summary(c.get("input")))
                    except (ValueError, KeyError, TypeError, AttributeError):
                        continue
        return [(*calls.get(i, ("?", "")), why) for i, why in denied.items()]
    except (OSError, ValueError):
        return []


def status():
    try:
        state = json.loads(HEARTBEAT.read_text(encoding="utf-8"))
        age = (now() - dt.datetime.fromisoformat(state["last_seen"])).total_seconds()
    except (OSError, ValueError, KeyError, TypeError):
        state, age = {}, None
    if age is None or age > FRESH:
        print("guard NOT active: no tool call reached engine/tools/hooks/guard.py in this session. The task must be "
              "a local Code-tab task on this folder; run python engine/tools/setup_check.py --init (a session in a "
              "git worktree also needs .claude/ committed and pushed: SETUP.md)")
        return 1
    reasons, errors = [], 0
    if LOG.exists():
        for line in LOG.read_text(encoding="utf-8").splitlines():
            try:
                e = json.loads(line)
            except ValueError:
                continue
            if e.get("session_id") == state.get("session_id"):
                if "error" in e:
                    errors += 1
                else:
                    reasons.append(f"{e.get('tool')}: {e.get('reason')}")
    refused = refusals(state)
    print(f"guard active: {state.get('calls', 0)} call(s) checked, {state.get('blocked', 0)} blocked"
          + (f", {len(refused)} refused by the permission rules" if refused else "") + " this session")
    if errors:
        print(f"  guard errors: {errors} call(s) passed unchecked because the guard itself failed (data/guard.log); "
              "say 'update the engine'")
    for r in reasons[-10:]:
        print(f"  blocked {r}")
    for tool, what, why in refused[-10:]:
        print(f"  refused {tool}: {what or '-'} ({why})")
    return 0


def main():
    if sys.argv[1:] == ["--status"]:
        return status()
    try:
        call = json.loads(sys.stdin.buffer.read().decode("utf-8") or "{}")
    except ValueError:
        return 0
    try:
        check(call)
    except Block as e:
        print(f"guard: {e}", file=sys.stderr)
        try:
            beat(call, str(e))
        except Exception:
            pass  # the block stands even if the heartbeat can't be written
        return 2
    except Exception as e:  # never block because of the guard's own bug
        try:
            beat(call)
        except Exception:
            pass
        try:
            with LOG.open("a", encoding="utf-8") as f:
                f.write(json.dumps({"time": now().isoformat(timespec="seconds"),
                                    "session_id": call.get("session_id") or "", "error": repr(e)}) + "\n")
        except OSError:
            pass
        return 0
    beat(call)
    return 0


if __name__ == "__main__":
    sys.exit(main())
