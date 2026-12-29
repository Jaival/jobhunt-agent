"""The workspace permission template and permissions.install (S1-1): what it denies, and merging without loss."""
import fnmatch
import json
import os
import shutil
import subprocess
import sys

import pytest
import yaml

import permissions
from conftest import TOOLS, runner

DENY = json.loads(permissions.TEMPLATE.read_text(encoding="utf-8"))["permissions"]["deny"]
TOOL_RULES = [r for r in DENY if "(" not in r]
# Connector names differ per surface: Desktop scheduled runs use the connector ID, the CLI claude_ai_<Name>, cloud
# and Cowork the bare name (docs/spike-scheduled-tasks.md).
PREFIXES = ["mcp__7d0bd227-64a7-4b4c-aede-c1c972a37d98__", "mcp__claude_ai_Gmail__", "mcp__Gmail__"]


def denied(tool):
    return any(fnmatch.fnmatchcase(tool, rule) for rule in TOOL_RULES)


@pytest.mark.parametrize("prefix", PREFIXES)
@pytest.mark.parametrize("name", ["send_message", "reply", "forward", "create_draft", "update_draft",
                                  "trash_message", "trash_thread", "mark_message_spam", "mark_thread_spam"])
def test_denies_gmail_writes_under_every_name(prefix, name):
    assert denied(prefix + name)


@pytest.mark.parametrize("tool", [
    "mcp__obscura__browser_type", "mcp__obscura__browser_fill", "mcp__obscura__browser_fill_form",
    "mcp__obscura__browser_select_option", "mcp__obscura__browser_press_key", "mcp__obscura__browser_set_cookie",
    "mcp__obscura__browser_set_storage_state", "mcp__Claude_Browser__form_input",
    "mcp__claude_ai_Upwork__upwork__send_message", "mcp__claude_ai_Google_Drive__share_file",
])
def test_denies_tools_that_send_or_type_data(tool):
    assert denied(tool)


@pytest.mark.parametrize("tool", [
    # what the daily runs call (transcripts of 18-25 Oct 2026) and what ROUTINE.md needs
    "mcp__obscura__browser_navigate", "mcp__obscura__browser_evaluate", "mcp__obscura__browser_markdown",
    "mcp__obscura__browser_links", "mcp__obscura__browser_close", "mcp__obscura__browser_forward",
    "mcp__obscura__browser_network_requests", "mcp__obscura__browser_click", "mcp__Claude_Browser__navigate",
    "mcp__Claude_Browser__get_page_text", "mcp__679f2676-80e4-4a78-88dd-ce42b5a2e410__search_jobs",
    "mcp__claude_ai_Indeed__get_job_details", "mcp__claude_ai_Gmail__search_threads",
    "mcp__claude_ai_Gmail__get_thread", "mcp__claude_ai_Gmail__untrash_message",
    "mcp__claude_ai_Gmail__get_message",
])
def test_keeps_what_the_routine_uses(tool):
    assert not denied(tool)


def test_master_files_from_config_are_read_only():
    want = permissions.wanted({"master_cv": "cv/Jonas_Becker_Lebenslauf.docx",
                               "master_letter": "./cv/Jonas_Becker_Anschreiben.docx"})
    deny = want["permissions"]["deny"]
    assert "Edit(/cv/Jonas_Becker_Lebenslauf.docx)" in deny and "Edit(/cv/Jonas_Becker_Anschreiben.docx)" in deny
    assert "Edit(/engine/**)" in deny and "Edit(/.claude/**)" in deny


def test_template_and_outside_masters_get_no_rule():
    for cfg in ({"master_cv": "cv/Your_Name_CV.docx", "master_letter": "cv/Your_Name_CoverLetter.docx"},
                {"master_cv": "C:/Users/me/CV.docx"}, {}):
        assert permissions.wanted(cfg)["permissions"]["deny"] == DENY


def test_install_merges_and_is_idempotent(tmp_path):
    (tmp_path / ".claude").mkdir()
    own = {"model": "opus", "permissions": {"allow": ["Bash(git status)"], "deny": ["mcp__*__reply"]},
           "hooks": {"Stop": [{"hooks": [{"type": "command", "command": "echo done"}]}]}}
    (tmp_path / ".claude" / "settings.json").write_text(json.dumps(own), encoding="utf-8")
    added = permissions.install(tmp_path, {"master_cv": "cv/Me_CV.docx"})
    data = json.loads((tmp_path / ".claude" / "settings.json").read_text(encoding="utf-8"))
    assert data["model"] == "opus" and data["hooks"]["Stop"] == own["hooks"]["Stop"]
    assert "jobhunt_guard.py" in data["hooks"]["PreToolUse"][0]["hooks"][0]["command"]
    assert (tmp_path / ".claude" / "hooks" / "jobhunt_guard.py").is_file()
    assert "file .claude/hooks/jobhunt_guard.py" in added
    reader = data["hooks"]["SubagentStop"][0]
    assert reader["matcher"] == "ad-reader|mail-reader" and "reader_reply.py" in reader["hooks"][0]["command"]
    assert (tmp_path / ".claude" / "hooks" / "reader_reply.py").is_file()
    assert data["permissions"]["allow"] == ["Bash(git status)", "Bash(python engine/tools/*)"]
    assert data["permissions"]["deny"].count("mcp__*__reply") == 1
    assert set(DENY) | {"Edit(/cv/Me_CV.docx)"} == set(data["permissions"]["deny"])
    assert "deny mcp__*__reply" not in added and "deny Edit(/cv/Me_CV.docx)" in added
    assert permissions.install(tmp_path, {"master_cv": "cv/Me_CV.docx"}) == []
    assert permissions.missing(tmp_path, {"master_cv": "cv/Me_CV.docx"}) == []


def test_install_adds_the_handback_hook_to_older_settings(tmp_path):
    """Settings from an older engine have the guard and the SubagentStop entry only."""
    permissions.install(tmp_path)
    settings = tmp_path / ".claude" / "settings.json"
    data = json.loads(settings.read_text(encoding="utf-8"))
    guard, handback = data["hooks"]["PreToolUse"]
    assert handback["matcher"] == "SubagentHandback" and "reader_reply.py" in handback["hooks"][0]["command"]
    data["hooks"]["PreToolUse"] = [guard]
    settings.write_text(json.dumps(data), encoding="utf-8")
    assert len(permissions.install(tmp_path)) == 1
    assert json.loads(settings.read_text(encoding="utf-8"))["hooks"]["PreToolUse"] == [guard, handback]


def test_install_removes_a_deny_for_agent_with_a_backup(tmp_path):
    (tmp_path / ".claude").mkdir()
    settings = tmp_path / ".claude" / "settings.json"
    own = {"permissions": {"deny": ["Agent", "Agent(ad-reader)", "ListAgents", "mcp__*__reply", "Skill"]}}
    settings.write_text(json.dumps(own), encoding="utf-8")
    assert {"removed deny Agent", "removed deny Agent(ad-reader)"} <= set(permissions.missing(tmp_path))
    added = permissions.install(tmp_path)
    assert "removed deny Agent" in added and "removed deny Agent(ad-reader)" in added
    deny = json.loads(settings.read_text(encoding="utf-8"))["permissions"]["deny"]
    assert "Agent" not in deny and "Agent(ad-reader)" not in deny
    assert {"ListAgents", "mcp__*__reply", "Skill"} <= set(deny)
    backups = list(settings.parent.glob("settings.json.bak-*"))
    assert len(backups) == 1 and json.loads(backups[0].read_text(encoding="utf-8")) == own
    assert permissions.missing(tmp_path) == []


def test_hooks_are_merged_by_command():
    want = {"hooks": {"PreToolUse": [{"matcher": "*", "hooks": [{"type": "command", "command": "python g.py"}]}]}}
    have = {"hooks": {"PreToolUse": [{"matcher": "Bash", "hooks": [{"type": "command", "command": "python g.py"}]}]}}
    assert permissions.merge(have, want) == (want, ["matcher PreToolUse *"])   # the engine's matcher wins
    merged, added = permissions.merge({}, want)
    assert merged["hooks"] == want["hooks"] and added == ["hook PreToolUse python g.py"]


def test_broken_settings_are_left_alone(tmp_path):
    (tmp_path / ".claude").mkdir()
    (tmp_path / ".claude" / "settings.json").write_text("{not json", encoding="utf-8")
    with pytest.raises(permissions.SettingsError, match="isn't valid JSON"):
        permissions.install(tmp_path)
    assert (tmp_path / ".claude" / "settings.json").read_text(encoding="utf-8") == "{not json"


def test_setup_check_installs_and_warns(tool, sample):
    settings = sample / ".claude" / "settings.json"
    result = json.loads(tool("setup_check.py", "--json").stdout)
    check = next(c for c in result["checks"] if c["area"] == "safety")
    assert check["status"] == "warn" and "--init" in check["fix"]
    result = json.loads(tool("setup_check.py", "--init", "--json").stdout)
    assert any("permission rule(s)" in line for line in result["init"])
    assert next(c for c in result["checks"] if c["area"] == "safety")["status"] == "ok"
    cfg = yaml.safe_load((sample / "config.yaml").read_text(encoding="utf-8"))
    deny = json.loads(settings.read_text(encoding="utf-8"))["permissions"]["deny"]
    assert f"Edit(/{cfg['master_cv']})" in deny and f"Edit(/{cfg['master_letter']})" in deny


def test_migrate_adds_rules_to_existing_settings(tool_de, sample_de):
    (sample_de / ".claude").mkdir(exist_ok=True)
    (sample_de / ".claude" / "settings.local.json").write_text('{"permissions": {"allow": ["Bash(ls)"]}}',
                                                               encoding="utf-8")
    (sample_de / ".claude" / "settings.json").write_text('{"permissions": {"allow": ["Bash(git log)"]}}',
                                                         encoding="utf-8")
    r = tool_de("upgrade.py", "migrate", "--dry-run")
    assert "permission rules: would add" in r.stdout, r.stdout + r.stderr
    assert "engine" not in (sample_de / ".claude" / "settings.json").read_text(encoding="utf-8")
    r = tool_de("upgrade.py", "migrate")
    assert r.returncode == 0, r.stdout + r.stderr
    assert "permission rules: added" in r.stdout
    data = json.loads((sample_de / ".claude" / "settings.json").read_text(encoding="utf-8"))
    assert data["permissions"]["allow"][0] == "Bash(git log)" and "Edit(/engine/**)" in data["permissions"]["deny"]
    assert (sample_de / ".claude" / "settings.local.json").read_text(encoding="utf-8") == \
        '{"permissions": {"allow": ["Bash(ls)"]}}'
    assert "permission rules: all in place" in tool_de("upgrade.py", "migrate").stdout


# Tools the daily run, the skills or the candidate's own sessions in a workspace call (transcripts 2026-09-28 to
# 2026-11-08). A tool-name deny removes the tool from every session in the workspace, so none may match these.
USED = ["Read", "Write", "Edit", "Bash", "Glob", "Grep", "Agent", "Skill", "ToolSearch", "WebFetch", "WebSearch",
        "Monitor", "TaskStop", "AskUserQuestion", "SendUserFile", "SuggestSkills", "ListSkills", "SearchSkills",
        "SendMessage", "SubagentHandback", "mcp__ccd_turn__update_plan", "mcp__ccd_turn__wrap_up",
        "mcp__ccd_pr__get_status", "mcp__obscura__browser_navigate", "mcp__obscura__browser_markdown",
        "mcp__Claude_Browser__navigate", "mcp__visualize__show_widget", "mcp__scheduled-tasks__list_scheduled_tasks",
        "mcp__claude_ai_Gmail__search_threads", "mcp__claude_ai_Gmail__get_thread", "mcp__claude_ai_Indeed__search_jobs"]


def removes(rule, tool):
    """A bare tool-name deny: a name or glob for the whole name, or an MCP server (mcp__<server>)."""
    return fnmatch.fnmatchcase(tool, rule) or (rule.count("__") == 1 and tool.startswith(rule + "__"))


@pytest.mark.parametrize("tool", USED)
def test_no_deny_rule_removes_a_tool_in_use(tool):
    assert not [r for r in TOOL_RULES if removes(r, tool)]


def test_unused_desktop_tools_are_denied():
    """Their schemas loaded on every call of the daily run (docs/research/token-usage-2026-11-08.md)."""
    assert {"SuggestPluginInstall", "SearchPlugins", "mcp__terminal", "mcp__ccd_session", "mcp__claude-in-chrome"} <= set(DENY)
    assert removes("mcp__ccd_session", "mcp__ccd_session__spawn_task")
    assert not removes("mcp__ccd_session", "mcp__ccd_session_mgmt__get_session")


def test_merge_updates_the_matcher_of_an_existing_hook(tmp_path):
    want = permissions.wanted()
    old = json.loads(json.dumps(want))
    old["hooks"]["PreToolUse"][0]["matcher"] = "Bash|Write"
    merged, added = permissions.merge(old, want)
    assert merged["hooks"]["PreToolUse"][0]["matcher"] == want["hooks"]["PreToolUse"][0]["matcher"]
    assert len(merged["hooks"]["PreToolUse"]) == len(want["hooks"]["PreToolUse"])
    assert any(a.startswith("matcher PreToolUse") for a in added)
    assert permissions.merge(merged, want)[1] == []


def test_install_saves_an_edited_claude_file_before_replacing_it(tmp_path):
    import datetime as dt
    permissions.install(tmp_path)
    agent = tmp_path / ".claude" / "agents" / "tailor.md"
    template = (permissions.TEMPLATE.parent / "agents" / "tailor.md").read_text(encoding="utf-8")
    agent.write_text(template + "my own line\n", encoding="utf-8")
    added = permissions.install(tmp_path)
    folder = f"claude-files-{dt.date.today().isoformat()}"
    assert agent.read_text(encoding="utf-8") == template
    keep = tmp_path / "backups" / folder / "agents" / "tailor.md"
    assert keep.read_text(encoding="utf-8").endswith("my own line\n")
    assert f"saved the old .claude/agents/tailor.md to backups/{folder}/" in added
    assert not [a for a in permissions.install(tmp_path) if a.startswith("saved ")]
    assert [p.name for p in keep.parent.iterdir()] == ["tailor.md"]


# ---------- sessions in git worktrees of the workspace (a scheduler that starts each run in a fresh one) ----------

def git(root, *args):
    subprocess.run(["git", "-C", str(root), "-c", "user.name=t", "-c", "user.email=t@localhost", "-c",
                    "commit.gpgsign=false", *args], check=True, capture_output=True)


def settings_of(root):
    return json.loads((root / ".claude" / "settings.json").read_text(encoding="utf-8"))


@pytest.fixture
def worktree(sample, tool, tmp_path):
    """The sample workspace as a git repo with one linked worktree; returns the worktree's folder."""
    tool("setup_check.py", "--init")
    git(sample, "add", "-A")
    git(sample, "commit", "-q", "-m", "start")
    git(sample, "worktree", "add", "-q", "-b", "run", str(tmp_path / "session"))
    return tmp_path / "session"


def test_a_workspace_without_worktrees_gets_no_root(sample, tool):
    tool("setup_check.py", "--init")
    data = settings_of(sample)
    assert "env" not in data and "additionalDirectories" not in data["permissions"]


def test_init_points_worktree_sessions_at_the_workspace(sample, tool, worktree):
    root = sample.resolve().as_posix()
    assert f"env JOBHUNT_ROOT={root}" in permissions.missing(sample)
    data = settings_of(sample)
    (sample / ".claude" / "settings.json").write_text(json.dumps({**data, "env": {"MINE": "1"}}), encoding="utf-8")
    tool("setup_check.py", "--init")
    data = settings_of(sample)
    assert data["env"] == {"MINE": "1", "JOBHUNT_ROOT": root}
    assert data["permissions"]["additionalDirectories"] == [root]
    assert permissions.install(sample) == []
    assert "env" not in permissions.wanted({}, worktree)      # a worktree is never the workspace to point at


def check_item(tool, item):
    return next((c for c in json.loads(tool("setup_check.py", "--json").stdout)["checks"] if c["item"] == item), None)


def test_setup_check_says_when_worktrees_do_not_get_the_settings_yet(sample, tool, worktree, tmp_path):
    item = ".claude/ reaches sessions in git worktrees"
    tool("setup_check.py", "--init")                           # writes the root, not committed yet
    assert check_item(tool, item)["status"] == "warn" and "commit" in check_item(tool, item)["fix"]
    git(tmp_path, "init", "-q", "--bare", "remote.git")
    git(sample, "remote", "add", "origin", str(tmp_path / "remote.git"))
    git(sample, "push", "-q", "-u", "origin", "HEAD")
    git(sample, "add", "-A")
    git(sample, "commit", "-q", "-m", "root")
    assert check_item(tool, item)["status"] == "warn"          # worktrees may start from the remote branch
    git(sample, "push", "-q")
    assert check_item(tool, item)["status"] == "ok"


def test_setup_check_warns_inside_a_worktree(sample, worktree):
    c = check_item(runner(worktree), "this folder is the workspace, not a git worktree of it")
    assert c["status"] == "warn" and str(sample.resolve()) in c["fix"]


def test_setup_check_stops_when_the_stored_root_is_gone(sample, tmp_path):
    """The workspace was moved: --init must not build a new one at the old path."""
    shutil.copytree(TOOLS, sample / "engine" / "tools", ignore=shutil.ignore_patterns("__pycache__"))
    old = tmp_path / "old place"
    r = subprocess.run([sys.executable, str(sample / "engine" / "tools" / "setup_check.py"), "--init"],
                       capture_output=True, text=True, encoding="utf-8",
                       env={**os.environ, "JOBHUNT_ROOT": str(old), "PYTHONIOENCODING": "utf-8", "JOBHUNT_OFFLINE": "1"})
    assert r.returncode == 1 and "JOBHUNT_ROOT" in r.stderr and str(old) in r.stderr
    assert not old.exists()
