"""Read-only measurements for audit/harness-audit-2026-12-10.md (run with `python -I`).

Reads the workspace's Claude Code transcripts (main sessions and subagents) and the eval baselines. Writes nothing.
Usage: python -I audit/measure_2026-12-10.py <transcript dir> <baselines dir>
"""
import json
import statistics
import sys
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path

TDIR, BDIR = Path(sys.argv[1]), Path(sys.argv[2])


def ts(s):
    return datetime.fromisoformat(s.replace("Z", "+00:00"))


def load(path):
    rows = []
    for line in path.open(encoding="utf-8"):
        try:
            rows.append(json.loads(line))
        except json.JSONDecodeError:
            pass
    return rows


def text_of(content):
    if isinstance(content, str):
        return content
    return " ".join(x.get("text", "") for x in content or [] if isinstance(x, dict))


def calls(rows):
    """One entry per API request (a request can span several transcript rows with the same message id)."""
    seen, out = set(), []
    for d in rows:
        m = d.get("message") or {}
        if d.get("type") != "assistant" or not m.get("id") or m["id"] in seen:
            continue
        seen.add(m["id"])
        out.append(d)
    return out


def start_context(call):
    u = call["message"].get("usage") or {}
    return u.get("input_tokens", 0) + u.get("cache_creation_input_tokens", 0) + u.get("cache_read_input_tokens", 0)


def latencies(rows):
    """Seconds from the row before each request's first row to that row: the request's wall clock (approx.)."""
    out, prev, seen = [], None, set()
    for d in rows:
        t = d.get("timestamp")
        if not t:
            continue
        m = d.get("message") or {}
        if d.get("type") == "assistant" and m.get("id") and m["id"] not in seen:
            seen.add(m["id"])
            if prev:
                out.append((ts(t) - prev).total_seconds())
        prev = ts(t)
    return out


def reads(rows, names):
    n = Counter()
    for d in rows:
        if d.get("type") != "assistant":
            continue
        for x in (d.get("message") or {}).get("content") or []:
            if isinstance(x, dict) and x.get("type") == "tool_use" and x.get("name") == "Read":
                p = str((x.get("input") or {}).get("file_path", "")).replace("\\", "/")
                for name in names:
                    if p.endswith("/" + name) or p == name:
                        n[p.split("/")[-2] + "/" + name if "engine/" in p else name] += 1
    return n


runs, sub = [], defaultdict(list)
for f in sorted(TDIR.glob("*.jsonl")):
    rows = load(f)
    first = next((d for d in rows if d.get("type") == "user"), None)
    if not first or "ROUTINE.md" not in text_of((first.get("message") or {}).get("content"))[:2000]:
        continue
    c = calls(rows)
    if not c:
        continue
    efforts = Counter(d.get("effort") for d in c)
    models = Counter((d["message"].get("model") or "?") for d in c)
    runs.append(dict(id=f.stem[:8], start=first["timestamp"][:16], calls=len(c), models=dict(models),
                     effort=dict(efforts), first_ctx=start_context(c[0]),
                     first_write=(c[0]["message"].get("usage") or {}).get("cache_creation_input_tokens", 0),
                     reads=dict(reads(rows, ["CLAUDE.md", "RULES.md"])),
                     lat_max=max(latencies(rows) or [0])))
    for mf in (TDIR / f.stem / "subagents").glob("*.meta.json"):
        meta = json.loads(mf.read_text(encoding="utf-8"))
        srows = load(mf.with_name(mf.name.replace(".meta.json", ".jsonl")))
        sc = calls(srows)
        stamps = [ts(d["timestamp"]) for d in srows if d.get("timestamp")]
        if not sc or not stamps:
            continue
        sub[meta.get("agentType", "?")].append(dict(
            run=f.stem[:8], shape=meta.get("requestShape"), calls=len(sc),
            effort=Counter(d.get("effort") for d in sc), model=Counter(d["message"].get("model") for d in sc),
            dur=(max(stamps) - min(stamps)).total_seconds(), lat=latencies(srows), first_ctx=start_context(sc[0]),
            reads=reads(srows, ["CLAUDE.md"])))

print(f"## Main sessions of scheduled runs: {len(runs)}")
for r in sorted(runs, key=lambda r: r["start"]):
    print(f"{r['start']} {r['id']} calls={r['calls']} models={r['models']} effort={r['effort']} "
          f"start_ctx={r['first_ctx']} first_write={r['first_write']} reads={r['reads']} max_req_s={r['lat_max']:.0f}")

print("\n## Subagents")
for kind, items in sorted(sub.items()):
    durs = [i["dur"] for i in items]
    lats = [x for i in items for x in i["lat"]]
    eff, mod, shape, rd = Counter(), Counter(), Counter(i["shape"] for i in items), Counter()
    for i in items:
        eff.update(i["effort"])
        mod.update(i["model"])
        rd.update(i["reads"])
    print(f"{kind}: n={len(items)} shape={dict(shape)} models={dict(mod)} effort={dict(eff)}")
    print(f"  task duration s: median={statistics.median(durs):.0f} max={max(durs):.0f}")
    if lats:
        p99 = sorted(lats)[max(0, -(-99 * len(lats) // 100) - 1)]  # nearest rank
        print(f"  per-request s: n={len(lats)} median={statistics.median(lats):.0f} p99={p99:.0f} max={max(lats):.0f}")
    print(f"  start context tokens: median={statistics.median(i['first_ctx'] for i in items):.0f}; "
          f"CLAUDE.md reads={sum(rd.values())} in {sum(1 for i in items if i['reads'])} of {len(items)} tasks")

print("\n## Eval baselines")
for b in sorted(BDIR.glob("v*.json")):
    d = json.loads(b.read_text(encoding="utf-8"))
    print(f"{d.get('version')} {d.get('date')} {d.get('model')} ${d.get('cost_usd', 0):.2f} "
          f"ads={len(d.get('results', []))} duration_fields={'duration_ms' in json.dumps(d)}")
