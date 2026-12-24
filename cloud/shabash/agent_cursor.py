"""What Shabash knows about Cursor, kept as plain data.

It holds its folder, its hooks, commands and helper files, its command line tool and Mac app, the files of its own in
a repo, and what its hooks can and can't do. It's read and copied as agent_claude.py says; its commands are Claude
Code's kind and it runs where Codex runs, so it reads those pieces of agent_shared.py.
"""

from __future__ import annotations

import json
import agent_shared  # its commands are typed, named and filed as Claude Code's, and it runs where Codex runs
import kinds  # the helper's saves (kinds.SAVES), those it may call without asking

TYPE_CHECKING = False  # typing.TYPE_CHECKING without importing typing (a hook pays for every import)
if TYPE_CHECKING:
    from typing import Mapping


def read_step_result(e: Mapping[str, object]) -> bool | None:
    """Return whether the shell step a hook event reports passed, or None when the event doesn't say.

    The event is in Claude Code's names (agentio.normalize).

    Seen with cursor-agent (tools/hook_probe.py; docs/SETTINGS.md §4.9): a step that exits 0 comes as postToolUse,
    tool_name `Shell`, its tool_output a JSON object written as text with `output` and `exitCode`; one that exits
    non-zero comes as postToolUseFailure only, failure_type `error`, is_interrupt false, with error_message and no
    exit code. A postToolUse whose exitCode isn't 0 is a fail too. A timeout or a denied step (failure_type `timeout`,
    `permission_denied`), an interrupt and an event without the fields seen say nothing.
    """
    kind = e.get("hook_event_name")
    if kind == "PostToolUseFailure":
        return False if e.get("failure_type") == "error" and e.get("is_interrupt") is False else None
    out = e.get("tool_response") if kind == "PostToolUse" else None
    if not isinstance(out, str):
        return None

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
    # where Shabash follows it (kinds.RUNS_IN), and its cloud as the page names it ("Open in …"), None for none
    runs_in=agent_shared.RUNS_IN,
    cloud="Cursor cloud agents",
    # its logo, the page's #i-ag-cursor (tools/gen_agents.py writes web/agent-logos.html)
    logo=(
        '<svg viewBox="0 0 24 24" fill-rule="evenodd"><path d="M22.106 5.68L12.5.135a.998.998 0 00-.998 0L1.893 5.68a.84.84 0 00-.419.726v11.186c0 .3.16.577.42.727l9.607 5.547a.999.999 0 00.998 0l9.608-5.547a.84.84 0 00.42-.727V6.407a.84.84 0 00-.42-.726zm-.603 1.176L12.228 22.92c-.063.108-.228.064-.228-.061V12.34a.59.59 0 00-.295-.51l-9.11-5.26c-.107-.062-.063-.228.062-.228h18.55c.264 0 .428.286.296.514z"></path></svg>'
    ),
    home="~/.cursor",
    hooks_file="~/.cursor/hooks.json",
    commands_dir="~/.cursor/commands",
    **agent_shared.COMMANDS,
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
    run_prompt_with=("--",),
    start_args=(),
    prompt_with=("--",),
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
    runs_checkout_guard=False,
    checks_unread=None,  # its hooks say how each shell step ended, kept for its commit checks (hook_steps)
    settings_files=("cli-config.json",),
    version_field="cursor_version",
    # seen with Cursor 3.22 (cursor.com/docs/agent/hooks); a shell step reported on its own is Bash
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
        "subagentStart": "PreToolUse",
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
    # a subagent about to start, its fields as Cursor's hooks page gives them (cursor.com/docs/agent/hooks, which now
    # redirects to docs.grok.com/build/agents-window/hooks, where Cursor's docs are kept): the prompt it's
    # sent (task), its type, and the branch it will work on; its built-ins that only read (Explore, Browser) by the ids
    # the subagents page's FAQ gives them
    helper_events=("subagentStart",),
    helper_fields={"subagent_type": "subagent_type", "task": "prompt", "git_branch": "git_branch"},
    helpers_in_folder=frozenset({"explore", "browser"}),
    # its prompt can't carry a note, so its notes go with the next tool step (hooks_cursor.cursor_entries); no note
    # at a subagent's start or stop (subagentStart only allows or refuses it), and no reviewer agent
    hook_fallback={"UserPromptSubmit": "PostToolUse", **agent_shared.NO_AGENTS},
    blocked_says=None,  # how it shows a blocked prompt isn't in its docs
    # in ~/.cursor/hooks.json (cursor.com/docs/agent/hooks). A matcher is a regex over its own tool name (hook_tools). A
    # shell command is checked before it runs, an edit in preToolUse; either is refused with its reason
    # (agentio.decide). It has no event for "the agent is asking you". No entry on preCompact, which hook_events maps:
    # it only watches, its one output a user_message for the person (cursor.com/docs/agent/hooks, preCompact), so it
    # can't hand the agent the note compact_note gives Claude Code
    hook_entries={
        "sessionStart": [(None, "session_event.py")],
        "sessionEnd": [(None, "session_end.py")],
        "beforeSubmitPrompt": [(None, "session_event.py")],
        "stop": [(None, "session_event.py")],
        "beforeShellExecution": [(None, "before_tool.py")],
        "subagentStart": [(None, "before_tool.py")],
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
        "subagentStart": ("PreToolUse", "Before Cursor starts a subagent"),
        "preToolUse": ("PreToolUse", "Before Cursor reads or edits a file, or merges through GitHub's MCP tool"),
        "postToolUse": ("PostToolUse", "After Cursor uses a tool"),
        "postToolUseFailure": ("PostToolUseFailure", "After a command Cursor runs fails"),
    },
    # where its entry does something Claude Code's words (hooks_claude.WHAT) don't say
    hook_what={
        ("beforeSubmitPrompt", "session_event.py"): ("Notes that Cursor started working.",),
        ("sessionStart", "session_event.py"): ("Notes that a Cursor chat started.",),
        ("sessionEnd", "session_end.py"): ("Notes that the chat ended.",),  # no copy is made then (archived_at_end)
        # after the edits every agent's entry refuses (hooks_claude.EDITS_REFUSED)
        ("preToolUse", "before_tool.py"): (
            "Refuses a merge through GitHub's MCP tool where a block you added holds merges, and names the gh pr merge "
            "to run instead.",
        ),
        ("subagentStart", "before_tool.py"): (
            "Asks Cursor to give a subagent that can change files a worktree of its own, or to say why it shares "
            "Cursor's folder.",
        ),
        # Cursor never says it's asking (no Notification), so this entry only notes the step and picks up the task
        ("postToolUse", "session_event.py"): (
            "Notes that Cursor is still working.",
            "Notes that a check Cursor ran for its thread passed.",
            agent_shared.same_file_says("Cursor"),
        ),
        ("postToolUseFailure", "session_event.py"): ("Notes that a check Cursor ran for its thread failed.",),
    },
    # a chat starting gets the checklist note, and never Claude Code's rules again after it shortens a chat
    # (session_event.given_again is Claude Code's alone)
    hook_note={"sessionStart": ("Adds the note about the thread's steps when a Cursor chat starts.",)},
    row_link=False,
    commands_copied=False,
    commands_record="commands_cursor",
    resume_args=("--resume={}",),  # a chat the Cursor CLI keeps; the editor's start fresh
    resume_mark=("via", "cli"),  # only a chat started with cursor-agent reopens in a terminal
    start_session_flag=None,
    missing_says="This work was done in Cursor, but Shabash can't find Cursor or its cursor-agent command. Install "
    "Cursor in Applications, or run the command below in Terminal and paste what it prints into Settings → Advanced → "
    "Programs, then try again.",
    missing_title="Shabash can't find Cursor",
    missing_command="which cursor-agent",
    # its built-in Explore and Browser subagents (docs.grok.com/build/agents-window/subagents, where
    # cursor.com/docs/subagents now redirects)
    subagent_lookups="send broad searches to the Explore subagent and screenshot checks to the Browser subagent; ",
    **agent_shared.NO_CLAUDE_EXTRAS,
    takes_notes=True,
    hooks_say=(
        "Where you set Checks to run first in Workflow, Shabash keeps what Cursor does in that repo, to know the "
        "checks ran.",
        "It keeps each command, whether it passed, and the path of each file edited.",
        "It takes out keys it recognizes, keeps this on your Mac, and deletes it when the session ends.",
    ),
    helper_says=("Helper: in <code>~/.cursor/mcp.json</code>.",),
    mcp_scope=(),
    saves_says="If you have <code>~/.cursor/cli-config.json</code>, these tools are allowed there, so it saves without asking you:",
    allow_at=("permissions.allow", "a list"),
    hooks_own=None,
    reads_says=(
        "Its session databases: the main one, and one for each folder.",
        "Its sessions' own files, and which version of Cursor you have.",
    ),
    history_missing="<p><b>Cursor:</b> no sessions where Cursor keeps them. Send one message to Cursor's agent in a repo, then check again.</p>",
    history_place=1,
    tag_tip="Opens in Cursor",
    **agent_shared.SESSIONS_ONLY,
    saves=kinds.SAVES,
    saves_before=kinds.SAVES[:2],
    save_form=("Mcp(shabash:", ")"),
    servers_key="mcpServers",
    takes_messages=True,  # postToolUse's additional_context (cursor.com/docs/agent/hooks)
)
