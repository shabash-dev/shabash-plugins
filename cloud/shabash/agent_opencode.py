"""Hold what Shabash knows about OpenCode, as plain data, and read whether a step passed.

Its folder, its hooks plugin, its program, the files of its own in a repo, and what its hooks can and can't
do.

Its profile is plain data, made from agent_shared's pieces as Goose's is; the hooks read their copy in
plugin/hooks/ (mac/build.sh).

OpenCode has no hooks file: its hooks are a plugin's functions (opencode.ai/docs/plugins; anomalyco/opencode
v1.19.6 packages/opencode/src/plugin). Shabash's plugin, ~/.config/opencode/plugins/shabash.js
(plugin/opencode/shabash.js), runs Shabash's hooks as Claude Code runs them, each event in Claude Code's
shape and tool names, and its tool.execute.before throws to refuse a step. Its prompt hook only watches
(nothing it says reaches the agent's context), and its Stop answer goes in as the chat's next prompt. A
subagent's child session runs its tools through the same tool.execute.before (session/tools.ts,
tool/task.ts), so a block holds there too, under the chat that sent it. Since no hook can hand it a note, a hold
that names one of the helper's calls says the session id to pass with it (before_tool._held_for).
"""

from __future__ import annotations

from collections.abc import Mapping

import agent_shared  # Claude Code's event names, and a hooks-only plugin: OpenCode's hands its events on in them
import kinds  # the helper's saves (kinds.SAVES), those it may call without asking

# OpenCode's one database, where it keeps every chat and each step's result (opencode.py reads its history from it)
SESSIONS_DB = "~/.local/share/opencode/opencode.db"


def read_step_result(e: Mapping[str, object]) -> bool | None:
    """Whether the shell step a hook event reports passed, or None when the event doesn't say.

    True for exit code 0, False for another. Shabash's plugin hands on tool.execute.after's output.metadata.exit
    as tool_response's exit_code (tool/shell.ts, v1.19.6), absent for a step killed by a timeout or an abort,
    which says nothing.
    """
    out = e.get("tool_response")
    code = out.get("exit_code") if isinstance(out, dict) and e.get("hook_event_name") == "PostToolUse" else None
    return code == 0 if type(code) is int else None


PROFILE: dict[str, object] = dict(
    id="opencode",
    name="OpenCode",
    short="OpenCode",
    # where Shabash follows it (kinds.RUNS_IN), and its cloud as the page names it ("Open in …"), None for none
    runs_in=("terminal",),
    cloud=None,
    # its logo, the page's #i-ag-opencode (tools/gen_agents.py writes web/agent-logos.html)
    logo=('<svg viewBox="0 0 24 24" fill-rule="evenodd"><path d="M16 6H8v12h8V6zm4 16H4V2h16v20z"></path></svg>'),
    home="~/.config/opencode",
    # OpenCode loads each .js file in its plugins folder (opencode.ai/docs/plugins): Shabash's is a file of its own, so
    # Install and Remove touch only it
    hooks_file="~/.config/opencode/plugins/shabash.js",
    # no thread commands: a hook can't hand the agent the note a command needs (thread_cmd)
    command_word="command",
    program="opencode",
    get_from="opencode.ai",
    install_cmd="npm install -g opencode-ai",
    install="Install OpenCode from opencode.ai",
    procs=("opencode",),
    # one prompt with nobody at the keyboard (`opencode run --help`)
    headless=("opencode", "run"),
    run_prompt_with=("--",),
    start_args=(),
    prompt_with=("--prompt",),  # in a terminal its prompt is --prompt's value (`opencode --help`)
    # its hooks, and no commands or line of its own; its plugin hands on each shell step's exit code. Its helper is a
    # local server in its global config's "mcp", its saves allowed in the same file's "permission"
    # (opencode.ai/docs/mcp-servers, opencode.ai/docs/permissions; hooks_opencode.install_opencode_helper)
    # its plugin hands on permission.asked and question.asked as notices that ask, and their answers as the notice that
    # ends the wait (opencode.ai/docs/plugins: events)
    **{
        **agent_shared.HOOKS_ONLY,
        "tells_passed": True,
        "helper_file": "~/.config/opencode/opencode.json",
        "says_waiting": True,
    },
    hooks_say=(),
    helper_says=(
        "Helper: in <code>~/.config/opencode/opencode.json</code>.",
        "When OpenCode runs a thread's check in a folder you selected, Shabash reads that folder with git before and after.",
        "It reads the folder's commit and uncommitted changes, and keeps whether the check passed.",
        "It never keeps the command or what it printed.",
    ),
    mcp_scope=(),
    saves_says='It saves without asking you, because these tools are set to <code>"allow"</code> in the same file\'s <code>permission</code>:',
    allow_at=("permission", "a set of rules"),
    hooks_own="a plugin of Shabash's own that OpenCode loads",
    reads_says=("Its database: each session's folder and title, and its messages.",),
    history_missing="<p><b>OpenCode:</b> no sessions in <code>~/.local/share/opencode/opencode.db</code>. Use OpenCode once in a repo, then check again.</p>",
    history_place=6,
    tag_tip="Opens in OpenCode",
    **agent_shared.SESSIONS_ONLY,
    saves=kinds.SAVES,
    saves_before=(),
    save_form=("shabash_", ""),
    servers_key="mcp",
    repo_files=("AGENTS.md", "opencode.json"),
    repo_dirs=(".opencode",),
    reader="opencode",
    runs_checkout_guard=False,
    checks_unread=None,
    settings_files=("opencode.json", "opencode.jsonc"),
    # the plugin hands every event on in Claude Code's own names and shapes, marked --opencode
    # its explore helper only reads (opencode.ai/docs/agents); the plugin hands its task tool on as Agent
    **{**agent_shared.HOOK_SHAPES, "helpers_in_folder": frozenset({"explore"})},
    # Claude Code's entries on the events the plugin hands on; a PR receipt after a shell step
    hook_entries={
        **agent_shared.CHAT_ENTRIES,
        "PostToolUse": agent_shared.BASH_AFTER,
        "PreToolUse": [(None, "before_tool.py")],
        # it asks the person something, or was answered (plugin/opencode/shabash.js)
        "Notification": [(None, "session_event.py")],
    },
    commands_record="commands_opencode",
    # `opencode -s <id> --prompt <prompt>` reopens the session with the prompt sent in it
    resume_args=("-s", "{}"),
    resume_mark=None,
    missing_says=(
        "This work was done in OpenCode, but Shabash can't find the opencode command. Install OpenCode "
        "(npm install -g opencode-ai), or paste the path of opencode into Settings → Advanced → Command-line tools, then try again."
    ),
    missing_title="Shabash can't find OpenCode",
    missing_command="which opencode",
    subagent_lookups="",  # it starts a subagent only when the person asks
    **agent_shared.NO_CLAUDE_EXTRAS,
)
