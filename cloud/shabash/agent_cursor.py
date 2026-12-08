"""Cursor, as Shabash knows it: its folder, its hooks, commands and helper files, its command line tool and Mac app,
the files of its own in a repo, and what its hooks can and can't do. Plain data, read and copied as agent_claude.py
says; its commands are Claude Code's kind, so it reads that one piece of agent_claude.py."""

from __future__ import annotations

import agent_claude  # its commands are typed, named and filed as Claude Code's

TYPE_CHECKING = False  # typing.TYPE_CHECKING without importing typing (a hook pays for every import)
if TYPE_CHECKING:
    from typing import Mapping


def ran(e: Mapping[str, object]) -> bool | None:
    """Whether the shell step this hook event (in Claude Code's names: agentio.normalize) reports passed: True, False,
    or None when the event doesn't say. Seen on 2026-12-06 with cursor-agent (tools/hook_probe.py; docs/SETTINGS.md §4.9):
    a step that exits 0 comes as postToolUse, tool_name `Shell`, its tool_output a JSON object written as text with
    `output` and `exitCode`; one that exits non-zero comes as postToolUseFailure only, failure_type `error`,
    is_interrupt false, with error_message and no exit code. A postToolUse whose exitCode isn't 0 is a fail too. A
    timeout or a denied step (failure_type `timeout`, `permission_denied`), an interrupt and an event without the
    fields seen say nothing."""
    kind = e.get("hook_event_name")
    if kind == "PostToolUseFailure":
        return False if e.get("failure_type") == "error" and e.get("is_interrupt") is False else None
    out = e.get("tool_response") if kind == "PostToolUse" else None
    if not isinstance(out, str):
        return None
    import json  # only for a shell step's end

    try:
        got = json.loads(out)
    except ValueError:
        return None
    code = got.get("exitCode") if isinstance(got, dict) else None
    return code == 0 if isinstance(code, int) and not isinstance(code, bool) else None


# its tools that read or edit a file, and that run a shell command, by its own names (hook_tools)
_FILES = "^(Write|StrReplace|MultiEdit|Delete|edit_file|edit_file_v2|search_replace|delete_file|Read|read_file|read_file_v2)$"
_SHELL = "^(Shell|run_terminal_command|run_terminal_command_v2)$"
# GitHub's MCP merge tool, as it names an MCP tool (MCP:<tool_name>: cursor.com/docs/agent/hooks, preToolUse), so a
# merge made there is refused, naming `gh pr merge` (mergeroutes.py)
_MCP_MERGE = "^MCP:(.*:)?merge_pull_request$"
_T3_PR = "^MCP:(t3-code:)?pull_request_(create|update|merge)$"  # T3 Code's PR tools (mergeroutes.T3_TOOLS)

PROFILE: dict[str, object] = dict(
    id="cursor",
    name="Cursor",
    short="Cursor",
    home="~/.cursor",
    hooks_file="~/.cursor/hooks.json",
    commands_dir="~/.cursor/commands",
    **agent_claude.COMMANDS,
    reads_commands_of=("codex",),
    program="cursor-agent",
    get_from="cursor.com/cli",
    install_cmd=None,
    trust_steps=(),
    install="Install Cursor's command line tool from cursor.com/cli, or the Cursor app",
    mac_app="Cursor",
    app_says_here=True,
    home_moves=False,
    app_opens_work=False,
    procs=("cursor-agent", "agent"),
    # print mode with its sandbox on
    headless=("cursor-agent", "-p", "--sandbox", "enabled", "--trust", "--output-format", "text"),
    own_switch=True,
    says_waiting=False,
    note_each_prompt=False,
    followups=5,
    names_chat=False,
    hook_format="cursor",
    runs_claude_hooks=True,
    helper_file="~/.cursor/mcp.json",
    turn_from_hooks=True,
    typed_from_hooks=True,
    stop_gives_last=False,
    tells_passed=True,
    archived_at_end=False,
    if_missing="claude",
    app_resumes=False,
    editor_panel=False,
    reads_claude_skills=True,
    held_to_tools=False,
    repo_files=(
        ".cursor/hooks.json",
        ".cursor/mcp.json",
        ".cursor/cli.json",
        ".cursor/permissions.json",
        ".cursor/sandbox.json",
    ),
    repo_dirs=(".cursor/skills", ".cursor/commands", ".cursor/rules"),
    looked_for_first=False,
    shows_line=False,
    says_compacted=False,
    reader="cursor",
    checks_unread="Cursor keeps no record of whether a check passed",
    settings_files=("cli-config.json",),
    version_field="cursor_version",
    # seen on 2026-09-29 with Cursor 3.22 (cursor.com/docs/agent/hooks); a shell step reported on its own is Bash
    hook_events={
        "beforeSubmitPrompt": "UserPromptSubmit",
        "stop": "Stop",
        "preToolUse": "PreToolUse",
        "postToolUse": "PostToolUse",
        "postToolUseFailure": "PostToolUseFailure",
        "sessionStart": "SessionStart",
        "sessionEnd": "SessionEnd",
        "beforeShellExecution": "PreToolUse",
        "afterShellExecution": "PostToolUse",
        "subagentStop": "SubagentStop",
        "preCompact": "PreCompact",
    },
    hook_tools={
        "Shell": "Bash",
        "run_terminal_command": "Bash",
        "run_terminal_command_v2": "Bash",
        "StrReplace": "Edit",
        "edit_file": "Edit",
        "edit_file_v2": "Edit",
        "search_replace": "Edit",
        "MultiEdit": "MultiEdit",
        "Delete": "Write",
        "delete_file": "Write",
        "Write": "Write",
        "Read": "Read",
        "read_file": "Read",
        "read_file_v2": "Read",
        "WebFetch": "WebFetch",
        "web_fetch": "WebFetch",
        "WebSearch": "WebSearch",
        "web_search": "WebSearch",
    },
    hook_fields={},  # its fields are Claude Code's, but cwd (workspace_roots: agentio.normalize)
    shell_events=("beforeShellExecution", "afterShellExecution"),
    # its prompt can't carry a note, so its notes go with the next tool step (hooks.cursor_entries); no subagent
    # events, and no reviewer agent
    hook_fallback={"UserPromptSubmit": "PostToolUse", **agent_claude.NO_AGENTS},
    blocked_says=None,  # how it shows a blocked prompt isn't in its docs
    # in ~/.cursor/hooks.json (cursor.com/docs/agent/hooks). A matcher is a regex over its own tool name (hook_tools). A
    # shell command is checked before it runs, an edit in preToolUse; either is refused with its reason
    # (agentio.decide). It has no event for "the agent is asking you"
    hook_entries={
        "sessionStart": [(None, "session_event.py")],
        "sessionEnd": [(None, "session_end.py")],
        "beforeSubmitPrompt": [(None, "session_event.py")],
        "stop": [(None, "session_event.py")],
        "beforeShellExecution": [(None, "before_tool.py")],
        "preToolUse": [(_FILES + "|" + _MCP_MERGE + "|" + _T3_PR, "before_tool.py")],
        "postToolUse": [(_SHELL + "|^MCP:", "pr_receipt.py"), (None, "session_event.py")],
        # a shell step that failed: whether a check Cursor marked for its thread failed (check_runs.py)
        "postToolUseFailure": [(_SHELL, "session_event.py")],
    },
    hook_when={
        "sessionStart": ("SessionStart", "A chat starts"),
        "sessionEnd": ("SessionEnd", "A chat ends"),
        "beforeSubmitPrompt": ("beforeSubmitPrompt", "You send a message"),  # not /thread: that's Claude Code's
        "stop": ("Stop", "Cursor finishes a turn"),
        "beforeShellExecution": ("PreToolUse", "Before Cursor runs a command"),
        "preToolUse": ("PreToolUse", "Before Cursor reads or edits a file, or merges through GitHub's MCP tool"),
        "postToolUse": ("PostToolUse", "After Cursor uses a tool"),
        "postToolUseFailure": ("PostToolUseFailure", "After a command Cursor runs fails"),
    },
    # where its entry does something Claude Code's words (hooks.WHAT) don't say
    hook_what={
        ("beforeSubmitPrompt", "session_event.py"): "Notes that Cursor started working",
        ("sessionStart", "session_event.py"): "Notes that a Cursor chat started",
        ("preToolUse", "before_tool.py"): "Refuses an edit to your checks before a commit, which only you set, and a "
        "commit that adds a key or, with Plan checks on, a known shortcut (it reads only the lines a commit adds) or an "
        "edit of a file git tracks before its thread's plan is saved, and a merge through GitHub's MCP tool, naming the "
        "`gh pr merge` to run instead",
        # Cursor never says it's asking (no Notification), so this entry only notes the step and picks up the task
        ("postToolUse", "session_event.py"): "Notes that Cursor is still working, and that a check Cursor ran "
        "for its thread passed",
    },
    # a chat starting gets the checklist note, and never Claude Code's rules again after it shortens a chat
    # (session_event.given_again is Claude Code's alone)
    hook_note={"sessionStart": "Adds the checklist note when a Cursor chat starts"},
    hook_shell_says="refuses a merge until the PR's checks pass",  # its beforeShellExecution entry
    row_link=False,
    commands_copied=False,
    commands_record="commands_cursor",
    resume_args=("--resume={}",),  # a chat the Cursor CLI keeps; the editor's start fresh
    start_session_flag=None,
    missing_says="This work was done in Cursor, but Shabash can't find Cursor or its cursor-agent command. Install "
    "Cursor in Applications, or run the command below in Terminal and paste what it prints into Settings → Advanced → "
    "Programs, then try again.",
    missing_title="Shabash can't find Cursor",
    missing_command="which cursor-agent",
    # its built-in Explore and Browser subagents (docs.grok.com/build/agents-window/subagents, where
    # cursor.com/docs/subagents now redirects)
    subagent_lookups="send broad searches to the Explore subagent and screenshot checks to the Browser subagent; ",
)
