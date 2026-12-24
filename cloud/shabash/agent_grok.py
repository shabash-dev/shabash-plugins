"""Hold Grok Build's profile: its folder, hooks, settings, program, typed commands and their limits.

It also has the files of its own in a repo, and what its hooks can and can't do.

Plain data, the fields agents.Profile lists and documents, read by agents.py, which makes its profile. Nothing
imported but the shared pieces Grok matches, agent_shared's: Claude-compatible hooks and slash commands, and a hooks
file of its own in Claude's shapes. The hooks and the PR receipt carry a copy (plugin/hooks/, mac/build.sh) and import
it on every prompt.
"""

from __future__ import annotations

import agent_shared  # slash commands, Claude-shaped hooks and a hooks file of its own: Grok's are the same

# whether the shell step a hook event reports passed: never said, as Codex's, until tools/hook_probe.py has been run
# in Grok Build and shows a field that tells a passed step from a failed one (docs/SETTINGS.md §4.9). So no check's result
# is recorded from Grok (check_runs), and it has no entry for a failed step (agent_claude.FAILED_STEP)
read_step_result = agent_shared.never_said

# Grok's own tool names, each as Claude Code's (its docs' tool name aliases: docs.grok.com/build/features/hooks;
# github.com/xai-org/grok-build docs/user-guide/10-hooks.md)
TOOLS = {
    "run_terminal_command": "Bash",
    "read_file": "Read",
    "search_replace": "Edit",  # its edit and write, as Claude's Edit, Write and MultiEdit are
    "grep": "Grep",
    "list_dir": "Glob",
    "web_search": "WebSearch",
    "spawn_subagent": "Agent",  # a helper it starts, as Claude Code's Agent
}


def _alternatives(matcher: str) -> list[str]:
    """Split a matcher into its alternatives at the top level, leaving those inside parentheses together.

    "Bash|mcp__t3__pr_(a|b)" is "Bash" and "mcp__t3__pr_(a|b)".
    """
    parts, depth, start = [], 0, 0
    for i, ch in enumerate(matcher):
        depth += {"(": 1, ")": -1}.get(ch, 0)
        if ch == "|" and depth == 0:
            parts.append(matcher[start:i])
            start = i + 1
    return [*parts, matcher[start:]]


def _own_matchers(matcher: str | None) -> list[str | None]:
    """Turn Claude Code's matcher into Grok's matchers, one for each tool.

    So Grok never maps a Claude name inside a regex: each Claude tool is by Grok's own name, whole, as ^read_file$
    (one with none, NotebookEdit, left out), and an MCP tool, which Grok names server__tool, has no mcp__ before it.
    "*" (no regex Grok reads) and none are every step.
    """
    if not matcher or matcher == "*":
        return [None]
    named = {claude: own for own, claude in reversed(TOOLS.items())}
    named.update(Write="search_replace", MultiEdit="search_replace")
    out: list[str | None] = []
    for a in _alternatives(matcher):
        # a tool's name whole (Grok tests a matcher as a regex anywhere in the name), an MCP tool's pattern as it was
        own = a[len("mcp__") :] if a.startswith("mcp__") else named.get(a) and "^" + named[a] + "$"
        if own and own not in out:
            out.append(own)
    return out


PROFILE: dict[str, object] = dict(
    id="grok",
    name="Grok Build",
    short="Grok",
    # where Shabash follows it (kinds.RUNS_IN), and its cloud as the page names it ("Open in …"), None for none
    runs_in=("terminal",),
    cloud=None,
    # its logo, the page's #i-ag-grok (tools/gen_agents.py writes web/agent-logos.html)
    logo=(
        '<svg viewBox="0 0 24 24" fill-rule="evenodd"><path d="M9.27 15.29l7.978-5.897c.391-.29.95-.177 1.137.272.98 2.369.542 5.215-1.41 7.169-1.951 1.954-4.667 2.382-7.149 1.406l-2.711 1.257c3.889 2.661 8.611 2.003 11.562-.953 2.341-2.344 3.066-5.539 2.388-8.42l.006.007c-.983-4.232.242-5.924 2.75-9.383.06-.082.12-.164.179-.248l-3.301 3.305v-.01L9.267 15.292M7.623 16.723c-2.792-2.67-2.31-6.801.071-9.184 1.761-1.763 4.647-2.483 7.166-1.425l2.705-1.25a7.808 7.808 0 00-1.829-1A8.975 8.975 0 005.984 5.83c-2.533 2.536-3.33 6.436-1.962 9.764 1.022 2.487-.653 4.246-2.34 6.022-.599.63-1.199 1.259-1.682 1.925l7.62-6.815"></path></svg>'
    ),
    home="~/.grok",
    # Grok loads every ~/.grok/hooks/*.json; Shabash writes one file so Install/Remove find only its own
    hooks_file="~/.grok/hooks/shabash.json",
    commands_dir="~/.grok/commands",
    **agent_shared.COMMANDS,  # "/" and {}.md, same as Claude Code and Cursor
    reads_commands_of=("codex",),  # also picks up ~/.agents/skills when present
    program="grok",
    get_from="x.ai/cli",
    install_cmd="curl -fsSL https://x.ai/cli/install.sh | bash",
    install="Install Grok Build from x.ai/cli",
    **agent_shared.TERMINAL_ONLY,
    procs=("grok", "xai-grok-pager"),
    # -p (--single) takes the prompt as its value; --output-format is plain, json or streaming-json
    # (docs.grok.com/build/cli/headless-scripting)
    headless=("grok", "--output-format", "plain"),
    run_prompt_with=("-p",),
    start_args=(),
    prompt_with=("--",),
    # Claude-compatible events in a hooks file of its own, and Grok keeps its sessions (no archive at the end). It also
    # runs the hooks in ~/.claude/settings.json and ~/.cursor/hooks.json, Shabash's copies there included, which step
    # aside for its own entry's (agentio.twin); Shabash writes only ~/.grok/hooks
    **{**agent_shared.OWN_CLAUDE_SHAPED_HOOKS, "runs_claude_hooks": True},
    helper_file="~/.grok/config.toml",  # MCP helper can land here later
    typed_from_hooks=True,
    reads_claude_skills=True,  # also reads .claude/skills and Claude marketplaces
    held_to_tools=True,  # by its --allow rules (rule_flags)
    repo_files=(
        "AGENTS.md",
        "AGENT.md",
        ".grok/config.toml",
        "CLAUDE.md",
        "CLAUDE.local.md",
    ),
    repo_dirs=(".grok/hooks", ".grok/skills", ".grok/commands", ".grok/rules", ".grok/agents"),
    looked_for_first=False,
    shows_line=False,
    says_compacted=False,  # SessionStart does not say when it compacted
    reader="grok",
    runs_checkout_guard=False,
    checks_unread="Grok Build's isn't read yet",
    settings_files=("config.toml",),
    # its fields in camelCase: hookEventName, which no other agent sends, tells its events apart (its repo's guide
    # gives it Grok's own name, "pre_tool_use", beside Claude's as hook_event_name, "PreToolUse"; agentio.normalize
    # reads either); its tool names are its own (TOOLS)
    **{
        **agent_shared.HOOK_SHAPES,
        "version_field": "hookEventName",
        "hook_tools": TOOLS,
        # its built-ins that never edit or run a shell (docs.grok.com/build: explore, plan)
        "helpers_in_folder": frozenset({"explore", "plan"}),
        "hook_fields": {
            # the event's name: its docs send Claude's as hook_event_name beside it, which is kept where both come
            "hookEventName": "hook_event_name",
            "sessionId": "session_id",
            "toolName": "tool_name",
            "toolInput": "tool_input",
            "promptId": "prompt_id",
            "stopHookActive": "stop_hook_active",
            "lastAssistantMessage": "last_assistant_message",
        },
    },
    # Grok has the full Claude event set, but Shabash's own agents, the plan reader and the PR reviewer, are written
    # into Claude Code's agents folder only (hooks_own_agents.own_agent_file), and Grok's are ~/.grok/agents: so it
    # runs neither (planread.runs_reader; reviewstep.runs_review, which holds a merge for the review only where the
    # agent can start the reviewer)
    hook_fallback={"reader": None, "reviewer": None},
    blocked_says=None,
    # the same scripts on the same events as Claude Code's, but the failed step's (agent_claude.FAILED_STEP) and
    # PreCompact: what Grok does with its output isn't in its docs (compact_note). Each tool an entry of its own, by
    # Grok's own name (_own_matchers), which is the step agentio.twin's copies step aside for
    hook_entries={
        k: [(own, script) for m, script in v for own in _own_matchers(m)]
        for k, v in agent_shared.CLAUDE_ENTRIES.items()
        if k != "PreCompact"
    },
    row_link=False,
    commands_copied=False,
    commands_record="commands_grok",
    resume_args=("-r", "{}"),
    resume_mark=("source", "cli"),  # only a chat started from its CLI reopens in a terminal
    start_session_flag="--session-id",
    missing_says=(
        "This work was done in Grok Build, but Shabash can't find the grok command. Install Grok Build "
        "(curl -fsSL https://x.ai/cli/install.sh | bash), or paste the path of grok into Settings → Advanced → "
        "Programs, then try again."
    ),
    missing_title="Shabash can't find Grok Build",
    missing_command="which grok",
    # its built-in explore and general-purpose subagents (docs.x.ai/build/features/subagents)
    subagent_lookups="send broad searches to an explore subagent and screenshot checks to a general-purpose subagent; ",
    # --allow and --deny take one permission rule each, in Claude Code's syntax, in the terminal and headless alike
    # (Grok Build's user guide, 22-permissions-and-safety.md); --tools and --disallowed-tools take its tool IDs instead
    **{**agent_shared.NO_CLAUDE_EXTRAS, "rule_flags": ("--allow", "--deny", False)},
    takes_notes=True,
    hooks_say=(),
    helper_says=(
        "Helper: added by Grok's own <code>grok mcp add --scope user shabash</code>, in <code>~/.grok/config.toml</code>.",
        "Grok asks you before each save. You can choose Always allow there.",
    ),
    mcp_scope=("--scope", "user"),
    saves_says=None,
    allow_at=None,
    hooks_own="a file of Shabash's own among Grok's hooks",
    reads_says=("Its sessions: each one's summary, messages and updates.",),
    history_missing="<p><b>Grok Build:</b> no sessions in <code>~/.grok/sessions</code>. Use Grok Build once in a repo, then check again.</p>",
    history_place=3,
    tag_tip="Opens in Grok Build",
    **agent_shared.SESSIONS_ONLY,
    **agent_shared.NO_SAVES,
    # its terminal ignores a passive event's answer ("For passive events, stdout is ignored": its hooks docs), so
    # nothing reaches it after a tool step
    takes_messages=False,
)
