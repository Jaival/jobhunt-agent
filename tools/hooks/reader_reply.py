"""Hook: save the ad reader's or the mail reader's reply to data/ads/incoming/<agent id>.json and keep it out of the
main session.

The workspace's .claude/settings.json starts it through .claude/hooks/reader_reply.py, for the `ad-reader` and
`mail-reader` agents only. The routine then runs `extract.py save data/ads/incoming/`, which checks and stores every
reply in the folder, and reads the jobs with `extract.py show`. The reply itself would stay in the main session's
context until the end of the run and be paid for again on every call, so the session gets one short line instead:

- SubagentStop (the reader ends with a text message): the reply is saved, and the hook asks the reader for one more
  answer, the word "saved". Claude Code hands the last answer to the session. It asks once only.
- PreToolUse on SubagentHandback (in Auto mode a subagent ends with that tool instead): the reply is saved and the
  tool's message is replaced. In a workspace without this entry (settings from an older engine) SubagentStop reads
  the reply from the subagent's transcript, and the session gets the whole reply.

The reply is only held back after it was saved: every error is printed to stderr and the hook exits 0 without an
answer, so the session gets the reply and writes it to a file itself (ROUTINE.md step 2). Exit 2 would keep the
reader running.
"""
import json
import os
import re
import sys
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TOOLS))
import atomic  # noqa: E402

ROOT = Path(os.environ.get("JOBHUNT_ROOT") or os.environ.get("CLAUDE_PROJECT_DIR") or TOOLS.parents[1])
INCOMING = ROOT / "data" / "ads" / "incoming"
AGENTS = {"ad-reader", "mail-reader"}


def handed_back(transcript):
    """The message of the last SubagentHandback call in a subagent's transcript (JSON lines), or ""."""
    reply = ""
    for line in Path(transcript).read_text(encoding="utf-8").splitlines():
        if '"SubagentHandback"' not in line:
            continue
        content = (json.loads(line).get("message") or {}).get("content")
        for block in content if isinstance(content, list) else []:
            if block.get("type") == "tool_use" and block.get("name") == "SubagentHandback":
                reply = block["input"].get("message") or ""
    return reply


def save(event, reply):
    name = re.sub(r"[^A-Za-z0-9_-]", "", str(event.get("agent_id") or "")) or "reply"
    INCOMING.mkdir(parents=True, exist_ok=True)
    atomic.write_text(INCOMING / f"{name}.json", reply)


def main():
    event = json.loads(sys.stdin.buffer.read().decode("utf-8") or "{}")  # text stdin is cp1252 on Windows
    if event.get("agent_type") not in AGENTS:
        return
    if event.get("tool_name") == "SubagentHandback":
        reply = event["tool_input"].get("message") or ""
        if reply.strip():
            save(event, reply)
            print(json.dumps({"hookSpecificOutput": {
                "hookEventName": "PreToolUse", "permissionDecision": "allow",
                "updatedInput": {**event["tool_input"], "message": f"saved ({len(reply)} characters)"}}}))
        return
    if event.get("stop_hook_active"):  # the "saved" this hook asked for
        return
    handback = handed_back(event["agent_transcript_path"]) if event.get("agent_transcript_path") else ""
    if handback.strip():  # the session has it already; a text after it is a closing word, not the reply
        if not re.fullmatch(r"saved \(\d+ characters\)", handback):  # the PreToolUse entry saved the real one
            save(event, handback)
        return
    reply = event.get("last_assistant_message") or ""
    if reply.strip():
        save(event, reply)
        print(json.dumps({"decision": "block", "reason": "Your reply is saved. Now answer with this one word and "
                                                         "nothing else: saved"}))


if __name__ == "__main__":
    try:
        main()
    except Exception as e:  # exit 2 would keep the reader running; the routine falls back to writing the reply
        print(f"reader_reply: {e}", file=sys.stderr)
    sys.exit(0)
