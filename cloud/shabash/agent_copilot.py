"""What Shabash knows about GitHub Copilot CLI, kept as plain data.

It holds its folder, its hooks and settings, its program, how its commands are typed, the files of its
own in a repo, and what its hooks can and can't do.

The data is for agents.Profile (its fields documented there), made into a profile by agents.py, like
every agent_*.py: it imports only agent_shared's pieces (Claude Code's event names, tool matchers and
fields, and a hooks file of its own in Claude's shapes), and plugin/hooks/ holds a copy the hooks read
(mac/build.sh).
"""

from __future__ import annotations

import agent_shared  # Claude Code's event names, and a Claude-shaped hooks file of its own: Copilot's are the same

# whether the shell step a hook event reports passed: never said, as Codex's, so no check's result is recorded from
# Copilot (check_runs), and it has no entry for a failed step (agent_claude.FAILED_STEP)
read_step_result = agent_shared.never_said

# Copilot's own tool names, each as Claude Code's: a hook under a Claude Code event name is matched and given the
# tool by Claude's names (`copilot help config`, "Claude Code plugins, skills, hooks and settings"), and this maps any
# that still come by Copilot's own (docs.github.com/en/copilot/reference/copilot-cli-reference/cli-hooks-reference)
TOOLS = {
    "bash": "Bash",
    "view": "Read",
    "edit": "Edit",
    "create": "Write",
    "glob": "Glob",
    "grep": "Grep",
    "task": "Agent",
}

# the Claude Code events Copilot runs a hook under, by that name, on its own matching event (`copilot help config`),
# its input then in Claude Code's field names ("VS Code compatible", cli-hooks-reference: "Hook event input
# payloads"), so Shabash's entries are on these alone: SessionEnd ends the session (/clear sends it, reason
# user_exit), and Notification says the agent waits on the person (notification_type permission_prompt or
# elicitation_dialog), its session's ID as sessionId (HOOK_FIELDS). Not here: PermissionRequest, whose input the
# reference doesn't give, so its Notification stands for it; SubagentStart, which has no PascalCase name, so an
# agent's start and end can't be paired (NO_AGENTS); and PreCompact, notification only, so it can't hand the agent
# its note (says_compacted)
CLAUDE_NAMED = ("PreToolUse", "PostToolUse", "UserPromptSubmit", "Stop", "SessionStart", "SessionEnd", "Notification")

# its input's own field names, each as Claude Code's: Notification's input names its session sessionId, in the
# camelCase of Copilot's own events, beside the snake_case of the rest (cli-hooks-reference: "notification hook")
HOOK_FIELDS = {"sessionId": "session_id"}

PROFILE: dict[str, object] = dict(
    id="copilot",
    name="Copilot CLI",
    short="Copilot",
    # where Shabash follows it (kinds.RUNS_IN), and its cloud as the page names it ("Open in …"), None for none
    runs_in=("terminal", "cloud"),
    cloud="Copilot cloud agent",
    # its logo, the page's #i-ag-copilot (tools/gen_agents.py writes web/agent-logos.html)
    logo=(
        '<svg viewBox="0 0 16 16"><path d="M7.998 15.035c-4.562 0-7.873-2.914-7.998-3.749V9.338c.085-.628.677-1.686 1.588-2.065.013-.07.024-.143.036-.218.029-.183.06-.384.126-.612-.201-.508-.254-1.084-.254-1.656 0-.87.128-1.769.693-2.484.579-.733 1.494-1.124 2.724-1.261 1.206-.134 2.262.034 2.944.765.05.053.096.108.139.165.044-.057.094-.112.143-.165.682-.731 1.738-.899 2.944-.765 1.23.137 2.145.528 2.724 1.261.566.715.693 1.614.693 2.484 0 .572-.053 1.148-.254 1.656.066.228.098.429.126.612.012.076.024.148.037.218.924.385 1.522 1.471 1.591 2.095v1.872c0 .766-3.351 3.795-8.002 3.795Zm0-1.485c2.28 0 4.584-1.11 5.002-1.433V7.862l-.023-.116c-.49.21-1.075.291-1.727.291-1.146 0-2.059-.327-2.71-.991A3.222 3.222 0 0 1 8 6.303a3.24 3.24 0 0 1-.544.743c-.65.664-1.563.991-2.71.991-.652 0-1.236-.081-1.727-.291l-.023.116v4.255c.419.323 2.722 1.433 5.002 1.433ZM6.762 2.83c-.193-.206-.637-.413-1.682-.297-1.019.113-1.479.404-1.713.7-.247.312-.369.789-.369 1.554 0 .793.129 1.171.308 1.371.162.181.519.379 1.442.379.853 0 1.339-.235 1.638-.54.315-.322.527-.827.617-1.553.117-.935-.037-1.395-.241-1.614Zm4.155-.297c-1.044-.116-1.488.091-1.681.297-.204.219-.359.679-.242 1.614.091.726.303 1.231.618 1.553.299.305.784.54 1.638.54.922 0 1.28-.198 1.442-.379.179-.2.308-.578.308-1.371 0-.765-.123-1.242-.37-1.554-.233-.296-.693-.587-1.713-.7Z"/><path d="M6.25 9.037a.75.75 0 0 1 .75.75v1.501a.75.75 0 0 1-1.5 0V9.787a.75.75 0 0 1 .75-.75Zm4.25.75v1.501a.75.75 0 0 1-1.5 0V9.787a.75.75 0 0 1 1.5 0Z"/></svg>'
    ),
    home="~/.copilot",
    # Copilot loads every ~/.copilot/hooks/*.json (cli-hooks-reference); Shabash writes one file so Install and
    # Remove find only its own
    hooks_file="~/.copilot/hooks/shabash.json",
    # personal skills, each a folder with its SKILL.md, typed /<name> (`copilot help config`; /skills)
    commands_dir="~/.copilot/skills",
    typed="/",
    command_names=("shabash-{}",),
    command_word="skill",
    command_files=("{}/SKILL.md",),
    old_commands=(),
    reads_commands_of=("codex",),  # it reads ~/.agents/skills too
    program="copilot",
    get_from="github.com/github/copilot-cli",
    install_cmd="npm install -g @github/copilot",
    install="Install Copilot CLI from github.com/github/copilot-cli",
    **agent_shared.TERMINAL_ONLY,
    procs=("copilot",),
    # one prompt with nobody at the keyboard; a tool it would ask for is refused, not run
    headless=("copilot", "--no-color"),
    run_prompt_with=("-p",),  # its prompt is -p's value, and -i's in a terminal (`copilot --help`)
    start_args=(),
    prompt_with=("-i",),
    # its prompt hook's answer is dropped (a hooks file's userPromptSubmitted: cli-hooks-reference); its Notification
    # says when it waits on the person, though not in the cloud, where nobody is asked (cli-hooks-reference)
    **{**agent_shared.WATCHED_PROMPT_HOOKS, "says_waiting": True},
    # its own MCP servers' file, where the helper can go later (`copilot mcp add`)
    helper_file="~/.copilot/mcp-config.json",
    typed_from_hooks=True,
    reads_claude_skills=True,  # a repo's .claude/skills and .claude/commands
    held_to_tools=False,
    repo_files=(
        "AGENTS.md",
        "CLAUDE.md",
        "GEMINI.md",
        ".github/copilot-instructions.md",
        ".claude/settings.json",
        ".claude/settings.local.json",
    ),
    repo_dirs=(".github/hooks", ".github/instructions", ".github/agents", ".github/skills", ".claude/rules"),
    looked_for_first=False,
    shows_line=False,
    says_compacted=False,
    reader="copilot",
    runs_checkout_guard=False,
    checks_unread=None,
    settings_files=("settings.json",),
    # Claude Code's shapes: with Claude's event names its input carries Claude's field names, and nothing of its own
    # tells its events apart, so Shabash's entries carry --copilot (agentio.agent_of)
    # its task tool starts a helper by agent_type; explore is its built-in that only reads (`copilot help`)
    **{
        **agent_shared.HOOK_SHAPES,
        "hook_tools": TOOLS,
        "hook_fields": HOOK_FIELDS,
        "helper_fields": {"agent_type": "subagent_type"},
        "helpers_in_folder": frozenset({"explore"}),
    },
    # no hook for an agent it sends starting or ending, the reviewer or the plan reader: only CLAUDE_NAMED come in
    # Claude's shape
    hook_fallback=agent_shared.NO_AGENTS,
    blocked_says=None,
    hook_entries={k: v for k, v in agent_shared.CLAUDE_ENTRIES.items() if k in CLAUDE_NAMED},
    row_link=False,
    commands_copied=False,
    commands_record="commands_copilot",
    resume_args=("--resume", "{}"),
    resume_mark=None,
    start_session_flag="--session-id",
    missing_says=(
        "This work was done in Copilot CLI, but Shabash can't find the copilot command. Install Copilot CLI "
        "(npm install -g @github/copilot), or paste the path of copilot into Settings → Advanced → Command-line tools, then "
        "try again."
    ),
    missing_title="Shabash can't find Copilot CLI",
    missing_command="which copilot",
    # its built-in explore and general-purpose agents (`copilot help commands`: /agent)
    subagent_lookups="send broad searches to the explore agent and screenshot checks to the general-purpose agent; ",
    # its own refusal keys are read at the top too (cli-hooks-reference)
    **{**agent_shared.NO_CLAUDE_EXTRAS, "deny_fields": ("permissionDecision", "deny", "permissionDecisionReason")},
    takes_notes=True,
    hooks_say=("They also run when a session ends, and when Copilot asks you something.",),
    helper_says=(
        "Helper: added by Copilot's own <code>copilot mcp add shabash</code>, in <code>~/.copilot/mcp-config.json</code>.",
        "Copilot asks you before each save.",
    ),
    # its `mcp add` has no --scope: it writes only its user file, ~/.copilot/mcp-config.json
    mcp_scope=(),
    saves_says=None,
    allow_at=None,
    hooks_own="a file of Shabash's own among Copilot's hooks",
    reads_says=("Its sessions: each one's folder and events.",),
    history_missing="<p><b>Copilot CLI:</b> no sessions in <code>~/.copilot/session-state</code>. Use Copilot CLI once in a repo, then check again.</p>",
    history_place=4,
    tag_tip="Opens in Copilot CLI",
    **agent_shared.SESSIONS_ONLY,
    saves=(),
    saves_before=(),
    save_form=None,
    servers_key="mcpServers",
    takes_messages=True,  # postToolUse "can ... inject additional context for the model" (cli-hooks-reference)
)
