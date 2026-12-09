"""Codex, as Shabash knows it: its folder, its hooks and config files, its skills, its program and Mac app, the files
of its own in a repo, and what its hooks can and can't do. Plain data, read and copied as agent_claude.py says;
its hooks send Claude Code's shapes, so it reads that one piece of agent_claude.py."""

from __future__ import annotations

import agent_claude  # its hooks send Claude Code's shapes

TYPE_CHECKING = False  # typing.TYPE_CHECKING without importing typing (a hook pays for every import)
if TYPE_CHECKING:
    from typing import Mapping


def ran(_e: Mapping[str, object]) -> bool | None:
    """Whether the shell step this hook event reports passed: never said. Codex's hooks (learn.chatgpt.com/docs/hooks,
    read 2026-11-27) have no event for a failed step, PostToolUse "also runs after commands that exit with a non-zero
    status", and no field of its input is documented to tell the two apart. Tried on 2026-12-06 with codex exec
    0.174.0 (tools/hook_probe.py; docs/SETTINGS.md §4.9): a step that exits non-zero comes as PostToolUse, tool_name `Bash`,
    the same as one that exits 0, its tool_response the step's output as a string and no exit code, and no
    PostToolUseFailure comes. Telling the two apart from what the step printed would be a guess, so no check's result
    is recorded from Codex (check_runs) until its hooks give an exit code."""
    return None


# what each Codex event runs: no SessionStart or subagent events, and no reviewer agent (hook_fallback)
HOOK_ENTRIES: dict[str, list[tuple[str | None, str]]] = {
    **agent_claude.CHAT_ENTRIES,
    "PermissionRequest": [(None, "session_event.py")],
    "PostToolUse": [("^Bash$", "pr_receipt.py"), (None, "session_event.py")],
    # GitHub's MCP merge tool too, as Codex names an MCP tool (mcp__<server>__<tool>: learn.chatgpt.com/docs/hooks,
    # Tool coverage), so a merge made there is refused, naming `gh pr merge` (mergeroutes.py)
    "PreToolUse": [
        (
            "^Bash$|^apply_patch$|^mcp__.*merge_pull_request$|^mcp__t3-code__pull_request_(create|update|merge)$",
            "before_tool.py",
        )
    ],
}
# how many hooks Codex's Hooks screen lists for Shabash: it shows each one as Hook 1, Hook 2… under its event, never
# by name (a hook entry has no name field: learn.chatgpt.com/docs/hooks), so the count is how a person tells them apart
HOOK_COUNT = sum(len(v) for v in HOOK_ENTRIES.values())

# what an agent with a hooks file of its own in Claude Code's shapes is to Shabash (agents.Profile says each): its own
# switch, Claude's hook format and nothing of Claude's run, its turns and waits from its hooks, no archive at its end,
# no fallback chat, app resume or editor panel. Grok Build is the same (agent_grok.py)
# an agent that runs only in a terminal: no Mac app to open, find it by or open its work in, no trust steps in an app,
# and a folder of its own that never moves (Grok Build, Copilot CLI)
TERMINAL_ONLY: dict[str, object] = dict(
    trust_steps=(), mac_app=None, app_says_here=False, home_moves=False, app_opens_work=False
)

OWN_CLAUDE_SHAPED_HOOKS: dict[str, object] = dict(
    own_switch=True,
    says_waiting=True,
    note_each_prompt=True,
    followups=None,
    names_chat=False,
    hook_format="claude",
    runs_claude_hooks=False,
    turn_from_hooks=True,
    stop_gives_last=True,
    tells_passed=False,  # not seen to say how a shell step went (ran)
    archived_at_end=False,
    if_missing=None,
    app_resumes=False,
)

# no SessionStart it can answer (its prompt's runs instead), no hook for an agent it sends, and no reviewer or plan
# reader: Codex's and Goose's
NO_START_ANSWER: dict[str, str | None] = {"SessionStart": "UserPromptSubmit", **agent_claude.NO_AGENTS}

# the same, for an agent whose prompt hook only watches (its answer is dropped), so its to-do note goes in at the chat's
# start, and with no event for waiting on the person: Copilot CLI's and Goose's
WATCHED_PROMPT_HOOKS: dict[str, object] = {**OWN_CLAUDE_SHAPED_HOOKS, "note_each_prompt": False, "says_waiting": False}

# an agent that gets Shabash's hooks and nothing else: no helper, no thread commands, no line of its own (Goose's and
# OpenCode's, each a plugin of Shabash's own), its hooks able only to hold a step or send it on
HOOKS_ONLY: dict[str, object] = dict(
    commands_dir=None,
    typed="/",
    command_names=(),
    command_files=(),
    old_commands=(),
    reads_commands_of=(),
    **TERMINAL_ONLY,
    **WATCHED_PROMPT_HOOKS,
    helper_file=None,
    typed_from_hooks=True,
    reads_claude_skills=False,
    held_to_tools=False,
    looked_for_first=False,
    shows_line=False,
    says_compacted=False,
    hook_fallback=NO_START_ANSWER,
    blocked_says=None,
    row_link=False,
    commands_copied=False,
    start_session_flag=None,
)

# where Codex runs: its CLI, its Mac app and its cloud (Cursor runs in the same three, agent_cursor.py)
RUNS_IN = ("terminal", "app", "cloud")

PROFILE: dict[str, object] = dict(
    id="codex",
    name="Codex",
    short="Codex",
    # where Shabash follows it (kinds.RUNS_IN), and its cloud as the page names it ("Open in …"), None for none
    runs_in=RUNS_IN,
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
    # on each and Trust all at the top (Codex app, 29 Nov)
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
    **OWN_CLAUDE_SHAPED_HOOKS,
    helper_file="~/.codex/config.toml",
    typed_from_hooks=False,
    reads_claude_skills=False,
    held_to_tools=False,
    repo_files=("AGENTS.md", "AGENTS.override.md", ".codex/config.toml", ".codex/hooks.json"),
    repo_dirs=(".agents/skills", ".codex/skills"),
    looked_for_first=False,
    shows_line=False,
    says_compacted=False,
    reader="codex",
    checks_unread=None,
    settings_files=("config.toml",),
    **agent_claude.HOOK_SHAPES,  # the same names and fields as Claude Code's, plus turn_id
    # no SessionStart or subagent events (hook_entries), and no reviewer agent
    hook_fallback=NO_START_ANSWER,
    blocked_says=None,  # how it shows a blocked prompt isn't in its docs
    hook_entries=HOOK_ENTRIES,
    row_link=False,
    commands_copied=False,
    commands_record="commands_codex",
    resume_args=("resume", "{}"),  # `codex resume <id> <prompt>` reopens the session and sends the prompt in it
    start_session_flag=None,
    missing_says="This work was done in Codex, but Shabash can't find the codex program. In Terminal, run the command "
    "below, paste what it prints into Settings → Advanced → Programs, then try again.",
    missing_title="Shabash can't find codex",
    missing_command="which codex",
    subagent_lookups="",  # Codex starts a subagent only when the person asks for one (developers.openai.com/codex/subagents)
)
