"""Starts the engine's guard (engine/tools/hooks/guard.py) for Claude Code's PreToolUse hook.

Installed by engine/tools/setup_check.py --init. It lets every call through when the engine has no guard (an
older engine after a rollback): a hook command whose file is missing would exit 2 and block every tool call.
"""
import os
import runpy
import sys
from pathlib import Path

# A session in a git worktree of the workspace has no engine/ next to it: JOBHUNT_ROOT (.claude/settings.json) does.
roots = [Path(os.environ["JOBHUNT_ROOT"])] if os.environ.get("JOBHUNT_ROOT") else []
for root in [*roots, Path(__file__).resolve().parents[2]]:
    guard = root / "engine" / "tools" / "hooks" / "guard.py"
    if guard.is_file():
        sys.argv = [str(guard)]
        runpy.run_path(str(guard), run_name="__main__")
        break
