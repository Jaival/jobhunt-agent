"""Read-only: count `extract.py save` FAILED lines and the leads behind them in routine transcripts.

Usage: python -I audit/leads_2026-12-10.py <out.json> <session.jsonl>...
Prints counts; writes the failed leads (source, title, company, url) to <out.json> for the redirect test.
"""
import json
import re
import sys
from collections import Counter
from pathlib import Path
from urllib.parse import urlparse

OUT, FILES = Path(sys.argv[1]), [Path(p) for p in sys.argv[2:]]


def rows(path):
    for line in path.open(encoding="utf-8"):
        try:
            yield json.loads(line)
        except json.JSONDecodeError:
            pass


def blocks(d):
    c = (d.get("message") or {}).get("content")
    return c if isinstance(c, list) else []


def result_text(b):
    c = b.get("content")
    return c if isinstance(c, str) else " ".join(x.get("text", "") for x in c or [] if isinstance(x, dict))


def leads_in(text):
    """Lead objects in a reader reply: any JSON object with source/title/company keys."""
    found = []
    for m in re.finditer(r"\{[^{}]*\"source\"[^{}]*\}", text):
        try:
            obj = json.loads(m.group(0))
        except json.JSONDecodeError:
            continue
        if {"title", "company"} <= set(obj):
            found.append(obj)
    return found


fails, causes, all_leads, per_run = [], Counter(), [], {}
for f in FILES:
    save_ids, run_fail, run_leads = set(), Counter(), []
    session = list(rows(f))
    for d in session:
        for b in blocks(d):
            if b.get("type") == "tool_use" and "extract.py save" in json.dumps(b.get("input", {})):
                save_ids.add(b["id"])
            if b.get("type") == "tool_result" and b.get("tool_use_id") in save_ids:
                lines = result_text(b).splitlines()
                for i, head in enumerate(lines):
                    if head.startswith("FAILED"):  # the reasons follow on indented lines
                        line = head + " " + " ".join(x.strip() for x in lines[i + 1:i + 4] if x.startswith("  "))
                        fails.append(line)
                        cause = ("lead: no https url" if "lead.url: must start" in line else
                                 "lead: Indeed short link" if "Indeed short link" in line else
                                 "other: " + re.sub(r"[\w-]+\.json|\d+", "#", line.split(":", 1)[-1])[:70])
                        causes[cause] += 1
                        run_fail[cause.split(":")[0]] += 1
    sub = f.with_suffix("") / "subagents"
    for sf in sorted(sub.glob("agent-*.jsonl")):
        last = None
        for d in rows(sf):
            if d.get("type") == "assistant":
                t = " ".join(b.get("text", "") for b in blocks(d) if b.get("type") == "text")
                last = t or last
        for lead in leads_in(last or ""):
            run_leads.append(lead)
    all_leads += run_leads
    per_run[f.parent.name[-30:]] = (dict(run_fail), len(run_leads))

print("FAILED lines:", len(fails))
for k, v in causes.most_common():
    print(f"  {v:4} {k}")
print("per run (fails by kind, leads in reader replies):")
for k, v in per_run.items():
    print(" ", k, v)


def kind(lead):
    url = lead.get("url") or ""
    host = urlparse(url).hostname or "" if url.startswith("http") else ""
    if not url:
        return "no url"
    if host == "to.indeed.com":
        return "to.indeed.com"
    if not url.startswith("https://"):
        return "not https"
    return "ok:" + (host.split(".")[-2] if "." in host else host)


k = Counter(kind(x) for x in all_leads)
print("leads in replies:", len(all_leads), dict(k.most_common()))
src = Counter((x.get("source", "")[:20], kind(x)) for x in all_leads if not kind(x).startswith("ok"))
print("bad leads by source:", dict(src.most_common()))
bad = [{k2: x.get(k2) for k2 in ("source", "title", "company", "location", "url")}
       for x in all_leads if not kind(x).startswith("ok")]
OUT.write_text(json.dumps(bad, ensure_ascii=False, indent=1), encoding="utf-8")
print("wrote", len(bad), "bad leads to", OUT)
