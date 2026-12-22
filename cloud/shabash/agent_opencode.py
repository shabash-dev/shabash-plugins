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
tool/task.ts), so a block holds there too, under the chat that sent it.
"""

from __future__ import annotations

from collections.abc import Mapping

import agent_shared  # Claude Code's event names, and a hooks-only plugin: OpenCode's hands its events on in them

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
    # its hooks, and no helper, commands or line of its own; its plugin hands on each shell step's exit code
    **{**agent_shared.HOOKS_ONLY, "tells_passed": True},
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
