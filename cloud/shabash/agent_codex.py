"""Hold what Shabash knows about Codex, as plain data.

Its folder, its hooks and config files, its skills, its program and Mac app, the files of its own in a repo,
and what its hooks can and can't do. Read and copied as agent_claude.py says; its hooks send Claude Code's
shapes from a hooks file of its own, so it reads those pieces of agent_shared.py.
"""

from __future__ import annotations

import agent_shared  # its hooks send Claude Code's shapes, from a hooks file of its own
import kinds  # the helper's saves (kinds.SAVES), those it may call without asking

# whether the shell step a hook event reports passed: never said. Codex's hooks (learn.chatgpt.com/docs/hooks) have no
# event for a failed step, PostToolUse "also runs after commands that exit with a non-zero status", and no field of its
# input is documented to tell the two apart. With codex exec 0.174.0 (tools/hook_probe.py; docs/SETTINGS.md §4.9) a
# step that exits non-zero comes as PostToolUse, tool_name `Bash`, the same as one that exits 0, its tool_response the step's output as a string and no exit code, and no
# PostToolUseFailure comes. Telling the two apart from what the step printed would be a guess, so no check's result is
# recorded from Codex (check_runs) until its hooks give an exit code
read_step_result = agent_shared.never_said


# Codex's own tool name for starting a helper agent, as Claude Code's: spawn_agent comes to PreToolUse under its own name,
# which its matchers also read as Agent (learn.chatgpt.com/docs/hooks, Tool coverage). Its input names the helper's task
# `message` and its role `agent_type` (codex 0.179.0's spawn_agent tool), read as Claude Code's prompt and subagent_type
TOOLS = {"spawn_agent": "Agent"}

# what each Codex event runs. SessionStart, SubagentStart and SubagentStop come in Claude Code's fields and answers
# (learn.chatgpt.com/docs/hooks: SessionStart's source startup|resume|clear|compact|fork and additionalContext;
# SubagentStart's agent_id, agent_type and additionalContext for the agent alone; SubagentStop's agent_id,
# stop_hook_active and {"decision": "block", "reason"}), so they go to the same answers as Claude Code's: a compacted
# chat's note at once (session_event.given_again), and the agents a chat sends written down, told how to work for its
# thread and held for what they left (agentwork)
HOOK_ENTRIES: dict[str, list[tuple[str | None, str]]] = {
    **agent_shared.CHAT_ENTRIES,
    "SessionStart": [(None, "session_event.py")],
    "SubagentStart": [(None, "session_event.py")],
    "SubagentStop": [(None, "session_event.py")],
    "PermissionRequest": [(None, "session_event.py")],
    "PostToolUse": agent_shared.BASH_AFTER,
    # GitHub's MCP merge tool too, as Codex names an MCP tool (mcp__<server>__<tool>: learn.chatgpt.com/docs/hooks,
    # Tool coverage), so a merge made there is refused, naming `gh pr merge` (mergeroutes.py); and its spawn_agent, so a
    # helper that can change files gets a worktree of its own (before_tool._agent_folder)
    "PreToolUse": [
        (
            "^Bash$|^apply_patch$|^spawn_agent$|^mcp__.*merge_pull_request$"
            "|^mcp__t3-code__pull_request_(create|update|merge)$",
            "before_tool.py",
        )
    ],
}
# how many hooks Codex's Hooks screen lists for Shabash: it shows each one as Hook 1, Hook 2… under its event, never
# by name (a hook entry has no name field: learn.chatgpt.com/docs/hooks), so the count is how a person tells them apart
HOOK_COUNT = sum(len(v) for v in HOOK_ENTRIES.values())

PROFILE: dict[str, object] = dict(
    id="codex",
    name="Codex",
    short="Codex",
    # where Shabash follows it (kinds.RUNS_IN), and its cloud as the page names it ("Open in …"), None for none
    runs_in=agent_shared.RUNS_IN,
    cloud="Codex cloud",
    # its logo, the page's #i-ag-codex (tools/gen_agents.py writes web/agent-logos.html)
    logo=(
        '<svg viewBox="0 0 24 24" fill-rule="evenodd"><path clip-rule="evenodd" d="M8.086.457a6.105 6.105 0 013.046-.415c1.333.153 2.521.72 3.564 1.7a.117.117 0 00.107.029c1.408-.346 2.762-.224 4.061.366l.063.03.154.076c1.357.703 2.33 1.77 2.918 3.198.278.679.418 1.388.421 2.126a5.655 5.655 0 01-.18 1.631.167.167 0 00.04.155 5.982 5.982 0 011.578 2.891c.385 1.901-.01 3.615-1.183 5.14l-.182.22a6.063 6.063 0 01-2.934 1.851.162.162 0 00-.108.102c-.255.736-.511 1.364-.987 1.992-1.199 1.582-2.962 2.462-4.948 2.451-1.583-.008-2.986-.587-4.21-1.736a.145.145 0 00-.14-.032c-.518.167-1.04.191-1.604.185a5.924 5.924 0 01-2.595-.622 6.058 6.058 0 01-2.146-1.781c-.203-.269-.404-.522-.551-.821a7.74 7.74 0 01-.495-1.283 6.11 6.11 0 01-.017-3.064.166.166 0 00.008-.074.115.115 0 00-.037-.064 5.958 5.958 0 01-1.38-2.202 5.196 5.196 0 01-.333-1.589 6.915 6.915 0 01.188-2.132c.45-1.484 1.309-2.648 2.577-3.493.282-.188.55-.334.802-.438.286-.12.573-.22.861-.304a.129.129 0 00.087-.087A6.016 6.016 0 015.635 2.31C6.315 1.464 7.132.846 8.086.457zm-.804 7.85a.848.848 0 00-1.473.842l1.694 2.965-1.688 2.848a.849.849 0 001.46.864l1.94-3.272a.849.849 0 00.007-.854l-1.94-3.393zm5.446 6.24a.849.849 0 000 1.695h4.848a.849.849 0 000-1.696h-4.848z"></path></svg>'
    ),
    home="~/.codex",
    hooks_file="~/.codex/hooks.json",
    # skills replaced custom prompts (learn.chatgpt.com/docs/build-skills): <name>/SKILL.md, and
    # agents/openai.yaml beside it saying it runs only when typed
    commands_dir="~/.agents/skills",
    typed="$",
    command_names=("shabash-{}",),
    command_word="skill",
    command_files=("{}/SKILL.md", "{}/agents/openai.yaml"),
    old_commands=("~/.codex/prompts/{}.md", "~/.codex/prompts/thread-{}.md"),
    reads_commands_of=(),
    program="codex",
    get_from="github.com/openai/codex",
    install_cmd="brew install --cask codex",
    # Codex skips new hooks until they're trusted (learn.chatgpt.com/docs/hooks): what the person does, as numbered
    # steps wherever Shabash asks for it. The app's Settings → Hooks lists them as Hook 1, Hook 2…, with a Trust button
    # on each and Trust all at the top, as the Codex app shows them
    trust_steps=(
        "Open Settings → Hooks (in Codex in Terminal, type /hooks)",
        f"Press Trust all, or Trust on each of Shabash's {HOOK_COUNT} if you have hooks of your own",
    ),
    install="Install Codex from github.com/openai/codex",
    mac_app="Codex",
    app_says_here=True,
    home_moves=False,
    app_opens_work=True,
    procs=("codex",),
    # exec inside its workspace sandbox: it never stops to ask, and a step the sandbox blocks fails
    headless=("codex", "exec", "--sandbox", "workspace-write"),
    run_prompt_with=("--",),
    start_args=(),
    prompt_with=("--",),
    **agent_shared.OWN_CLAUDE_SHAPED_HOOKS,
    helper_file="~/.codex/config.toml",
    typed_from_hooks=False,
    reads_claude_skills=False,
    held_to_tools=False,
    # its hooks don't load a repo's own .claude/settings.json: before_tool runs that file's shared-checkout guard itself
    repo_files=("AGENTS.md", "AGENTS.override.md", ".codex/config.toml", ".codex/hooks.json"),
    repo_dirs=(".agents/skills", ".codex/skills"),
    looked_for_first=False,
    shows_line=True,
    says_compacted=False,
    reader="codex",
    runs_checkout_guard=True,
    checks_unread=None,
    settings_files=("config.toml",),
    # the same names and fields as Claude Code's, plus turn_id, but its own tool for starting a helper (TOOLS). No role
    # of its own only reads: its explorer has the same tools as the session (codex 0.179.0: "The spawned agent will
    # have the same tools as you"), so every helper it starts can change files
    **{
        **agent_shared.HOOK_SHAPES,
        "hook_tools": TOOLS,
        "helper_fields": {"message": "prompt", "agent_type": "subagent_type"},
    },
    # the start's notes come with each prompt instead (note_each_prompt), as the rules said at a chat's start do; no
    # reviewer or plan reader agent of Shabash's
    hook_fallback={"SessionStart": "UserPromptSubmit", "reviewer": None, "reader": None},
    blocked_says=None,  # how it shows a blocked prompt isn't in its docs
    hook_entries=HOOK_ENTRIES,
    row_link=False,
    commands_copied=False,
    commands_record="commands_codex",
    resume_args=("resume", "{}"),  # `codex resume <id> <prompt>` reopens the session and sends the prompt in it
    resume_mark=("source", "cli"),  # only a chat started from its CLI reopens in a terminal
    start_session_flag=None,
    missing_says="This work was done in Codex, but Shabash can't find the codex program. In Terminal, run the command "
    "below, paste what it prints into Settings → Advanced → Command-line tools, then try again.",
    missing_title="Shabash can't find codex",
    missing_command="which codex",
    subagent_lookups="",  # Codex starts a subagent only when the person asks for one (learn.chatgpt.com/docs/agent-configuration/subagents)
    **agent_shared.NO_CLAUDE_EXTRAS,
    takes_notes=True,
    hooks_say=("They also run when a session starts, and when Codex starts a subagent or one finishes.",),
    helper_says=(
        "Helper: in <code>~/.codex/config.toml</code>.",
        "Shabash also reads in that file whether you trusted its hooks. It never changes that.",
    ),
    mcp_scope=(),
    saves_says='It saves without asking you, because these are in the same file, each with <code>approval_mode = "approve"</code>:',
    allow_at=None,
    hooks_own=None,
    reads_says=("Its sessions and their titles, archived ones too, and the list of prompts you typed.",),
    history_missing="<p><b>Codex:</b> no sessions in <code>~/.codex/sessions</code>. Use Codex once in a repo, then check again.</p>",
    history_place=2,
    tag_tip="Opens in Codex",
    **agent_shared.SESSIONS_ONLY,
    saves=kinds.SAVES,
    saves_before=kinds.SAVES[:2],
    save_form=("[mcp_servers.shabash.tools.", "]"),
    servers_key=None,
    # PostToolUse's additionalContext, "as extra developer context" (learn.chatgpt.com/docs/hooks); its PostToolUse
    # runs after shell steps only (BASH_AFTER), so a message waits for the next one
    takes_messages=True,
)
