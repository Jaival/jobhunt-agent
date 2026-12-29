"""The Status column of the platforms table in sources.md (routine step 2), for several platforms in one call.

Usage (from the workspace folder):
    python engine/tools/sources.py status "Arbeitnow=ok 900 fetched, 300 in window" "XING=blocked"
        Writes "ok <today> (900 fetched, 300 in window)" and "blocked <today>". Each argument is
        <platform>=ok|blocked|error, then details if there are any. The platform is its name in the table; the rest
        of the file stays as it is.
"""
import argparse
import datetime as dt
import re
import sys

import atomic
from config import ROOT

SOURCES = ROOT / "sources.md"
UPDATE = re.compile(r"([^=]+)=\s*(ok|blocked|error)\b[\s:,]*(.*)", re.S)


def platform_rows(lines):
    """{platform name, casefolded: (line index, cells)} for the rows of the platforms table."""
    out, width = {}, 0
    for i, line in enumerate(lines):
        cells = line.rstrip("\r\n").split("|")
        names = [c.strip() for c in cells]
        if names[1:3] == ["On", "Platform"] and names[-2:] == ["Status", ""]:
            width = len(cells)
        elif width and len(cells) >= width and not names[-1] and not set(names[2]) <= set("-: "):
            out[names[2].casefold()] = (i, cells)  # a "|" in the notes makes more cells: Status stays the last one
        elif width and not line.startswith("|"):
            break
    return out


def cmd_status(a):
    lines = SOURCES.read_bytes().decode("utf-8").splitlines(keepends=True)
    rows, failed = platform_rows(lines), 0
    for text in a.updates:
        m = UPDATE.fullmatch(text)
        row = rows.get(m[1].strip().casefold()) if m else None
        if not row:
            failed += 1
            print(f"FAILED  {text}: " + (f"no such platform in sources.md (it has {', '.join(c[2].strip() for _, c in rows.values())})" if m
                                         else "write <platform>=ok|blocked|error <details>"))
            continue
        i, cells = row
        details = " ".join(m[3].replace("|", "/").split())
        if details and not details.startswith("("):
            details = f"({details})"
        cells[-2] = f" {m[2]} {dt.date.today():%Y-%m-%d} {details}".rstrip() + " "
        lines[i] = "|".join(cells) + lines[i][len(lines[i].rstrip("\r\n")):]
    atomic.write_text(SOURCES, "".join(lines), newline="")
    print(f"{len(a.updates) - failed} of {len(a.updates)} platform(s) updated in sources.md")
    return 1 if failed else 0


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("status").add_argument("updates", nargs="+", metavar="PLATFORM=STATUS")
    return cmd_status(ap.parse_args())


if __name__ == "__main__":
    sys.exit(main())
