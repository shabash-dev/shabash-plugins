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
    editor_panel=False,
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

PROFILE: dict[str, object] = dict(
    id="codex",
    name="Codex",
    short="Codex",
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
