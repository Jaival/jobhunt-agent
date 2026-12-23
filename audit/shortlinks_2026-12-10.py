"""Read-only: follow each Indeed short link's redirects (no cookies, no login) and report whether a jk comes out.

Usage: python -I audit/shortlinks_2026-12-10.py <failed_leads.json> [n]
Prints per link: status chain, final host, jk found or not. Never prints page bodies.
"""
import json
import sys
import urllib.error
import urllib.request
from urllib.parse import parse_qs, urljoin, urlparse

leads = json.load(open(sys.argv[1], encoding="utf-8"))
n = int(sys.argv[2]) if len(sys.argv) > 2 else 10
urls = list(dict.fromkeys(x["url"] for x in leads if "to.indeed.com" in (x["url"] or "")))[:n]


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


opener = urllib.request.build_opener(NoRedirect)
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"}


def jk_of(url):
    u = urlparse(url)
    q = parse_qs(u.query)
    return (q.get("jk") or q.get("vjk") or [""])[0]


ok = 0
for i, url in enumerate(urls, 1):
    chain, cur, jk = [], url, ""
    for _ in range(5):  # one hop is the plan; up to 5 to see where it ends
        req = urllib.request.Request(cur, method="HEAD", headers=UA)
        try:
            r = opener.open(req, timeout=15)
            chain.append(str(r.status))
            break
        except urllib.error.HTTPError as e:
            chain.append(str(e.code))
            loc = e.headers.get("Location")
            if e.code in (301, 302, 303, 307, 308) and loc:
                cur = urljoin(cur, loc)
                jk = jk or jk_of(cur)
                if jk:
                    break
                continue
            break
        except Exception as e:  # network error: report it, go on with the next link
            chain.append(type(e).__name__)
            break
    ok += bool(jk)
    print(f"{i:2} {'->'.join(chain):18} final={urlparse(cur).hostname} path={urlparse(cur).path[:30]} "
          f"jk={'yes (' + str(len(jk)) + ' chars)' if jk else 'no'}")
print(f"jk found: {ok}/{len(urls)}")
