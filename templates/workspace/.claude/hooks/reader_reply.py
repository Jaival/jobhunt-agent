"""Starts the engine's reader-reply hook (engine/tools/hooks/reader_reply.py) for Claude Code's SubagentStop
and SubagentHandback hooks.

Installed by engine/tools/setup_check.py --init. It does nothing when the engine has no such hook (an older engine
after a rollback); the routine then writes the ad reader's reply itself.
"""
import os
import runpy
import sys
from pathlib import Path

# A session in a git worktree of the workspace has no engine/ next to it: JOBHUNT_ROOT (.claude/settings.json) does.
roots = [Path(os.environ["JOBHUNT_ROOT"])] if os.environ.get("JOBHUNT_ROOT") else []
for root in [*roots, Path(__file__).resolve().parents[2]]:
    hook = root / "engine" / "tools" / "hooks" / "reader_reply.py"
    if hook.is_file():
        sys.argv = [str(hook)]
        runpy.run_path(str(hook), run_name="__main__")
        break
