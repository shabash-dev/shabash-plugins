"""The pieces several agents' records share.

Claude Code's hook shapes, entries and commands, which other agents' hooks copy, and what an agent with a hooks file
of its own in those shapes is to Shabash.

Plain data, like each agent_*.py that spreads these into its PROFILE (agents.Profile documents every field). Each
agent's file imports this one and no other agent's. The hooks and the PR receipt carry a copy
(plugin/hooks/agent_shared.py, plugin/scripts/agent_shared.py, mac/build.sh) and import it on every prompt.
"""

from __future__ import annotations

import os

TYPE_CHECKING = False  # typing.TYPE_CHECKING without importing typing (a hook pays for every import)
if TYPE_CHECKING:
    from typing import Mapping


def step_folder(cwd: str, workdir: object) -> str:
    """Return the folder a tool step ran in: its workdir read from the session's folder, or that folder.

    OpenCode's bash and Codex's shell tools take a workdir, whole or from the session's folder (OpenCode tool/bash.ts:
    params.workdir || Instance.directory); a step that names none runs in the session's folder.
    """
    return os.path.join(cwd, workdir) if isinstance(workdir, str) and workdir else cwd


def never_said(_e: Mapping[str, object]) -> bool | None:
    """Say nothing of whether a shell step passed, for an agent whose hooks never report it.

    Always None, so no check's result is recorded from it (check_runs). Codex's, Grok Build's and Copilot CLI's."""
    return None


# how commands are typed, named and filed in Claude Code: /test, or /thread-test when the person has a /test of their
# own, one Markdown file each. Cursor's and Grok Build's are the same
COMMANDS: dict[str, object] = dict(
    typed="/",
    command_names=("{}", "thread-{}"),
    command_word="command",
    command_files=("{}.md",),
    old_commands=(),
)

# what Claude Code's hooks send: its own event and tool names, with no field of their own to tell them apart. Codex's
# are the same (learn.chatgpt.com/docs/hooks), and Grok Build, Copilot CLI, Goose and OpenCode start from them
HOOK_SHAPES: dict[str, object] = dict(
    version_field=None,
    hook_events={},
    hook_tools={},
    hook_fields={},
    shell_events=(),
    helper_events=(),
    helper_fields={},
    helpers_in_folder=frozenset(),
    hook_when={},
    hook_what={},  # hooks_claude.WHAT and NOTE say its entries, in its own name (hooks_claude.said_by)
    hook_note={},
)

# where an agent's hooks hear no agent the chat sends, so none is told anything at its start or stop, and it runs
# neither of Shabash's agents, the PR reviewer and the plan reader (agents.py's hook_fallback)
NO_AGENTS: dict[str, str | None] = {"SubagentStart": None, "SubagentStop": None, "reviewer": None, "reader": None}

# no SessionStart it can answer (its prompt's runs instead), no hook for an agent it sends, and no reviewer or plan
# reader: the HOOKS_ONLY agents'
NO_START_ANSWER: dict[str, str | None] = {"SessionStart": "UserPromptSubmit", **NO_AGENTS}

# the hook entries for a chat ending, a message sent and a turn ending, under Claude Code's event names
CHAT_ENTRIES: dict[str, list[tuple[str | None, str]]] = {
    "SessionEnd": [(None, "session_end.py")],
    "UserPromptSubmit": [(None, "session_event.py")],
    "Stop": [(None, "session_event.py")],
}

# after a shell step, where the agent names it `Bash` exactly: the PR receipt, then what the session is doing
# (Codex's and OpenCode's)
BASH_AFTER: list[tuple[str | None, str]] = [("^Bash$", "pr_receipt.py"), (None, "session_event.py")]

# every Claude Code hook entry: the session ending, what a session is doing (working, waiting for you), and the PR
# receipt after the agent opens a PR or pushes to one. Grok Build's and Copilot CLI's Claude-shaped hooks run these
CLAUDE_ENTRIES: dict[str, list[tuple[str | None, str]]] = {
    **CHAT_ENTRIES,
    # an agent the chat sent starts or finishes: its work goes onto its thread's branch (agentwork.py)
    "SubagentStart": [(None, "session_event.py")],
    "SubagentStop": [(None, "session_event.py")],
    "Notification": [(None, "session_event.py")],
    "PostToolUse": [
        ("Bash|mcp__github__create_pull_request", "pr_receipt.py"),
        ("*", "session_event.py"),
    ],
    # a Cursor chat starting (Cursor runs these hooks too, as its own events); and a Claude chat Claude Code
    # compacted, resumed or cleared, whose thread's rules go to Claude again (session_event.given_again)
    "SessionStart": [(None, "session_event.py")],
    # the steps Shabash holds: a merge before its checks, a commit on another thread's branch (before_tool.py), a chat
    # Shabash opened reading Claude Code's settings files (chatlock.py) and a helper agent sent into the chat's own
    # folder (Claude Code's Agent tool: before_tool._agent_folder)
    "PreToolUse": [
        (
            "Read|Grep|Edit|Write|MultiEdit|NotebookEdit|Bash|Agent|mcp__.*merge_pull_request|mcp__t3-code__pull_request_(create|update|merge)",
            "before_tool.py",
        )
    ],
}

# where an agent runs in all three places: its CLI, its Mac app and its cloud (Codex and Cursor)
RUNS_IN = ("terminal", "app", "cloud")

# an agent that runs only in a terminal: no Mac app to open, find it by or open its work in, no trust steps in an app,
# and a folder of its own that never moves (Grok Build, Copilot CLI, Goose, OpenCode)
TERMINAL_ONLY: dict[str, object] = dict(
    trust_steps=(), mac_app=None, app_says_here=False, home_moves=False, app_opens_work=False
)

# what an agent with a hooks file of its own in Claude Code's shapes is to Shabash: its own switch, Claude's hook
# format and nothing of Claude's run, its turns and waits from its hooks, no archive at its end, no fallback chat or
# app resume (Codex, Grok Build)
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
    tells_passed=False,  # not seen to say how a shell step went (never_said)
    archived_at_end=False,
    if_missing=None,
    app_resumes=False,
)

# the same, for an agent whose prompt hook only watches (its answer is dropped), so its to-do note goes in at the chat's
# start, and with no event for waiting on the person: Goose's (Copilot CLI and OpenCode say it all the same)
WATCHED_PROMPT_HOOKS: dict[str, object] = {**OWN_CLAUDE_SHAPED_HOOKS, "note_each_prompt": False, "says_waiting": False}

# what only Claude Code does, off: write a task's file under ~/.shabash without
# asking; no refusal keys of its own beside Claude Code's, which Copilot CLI and Goose add over this; and a
# Shabash line in plain text, since only Claude Code's terminal is known to draw colour codes
NO_CLAUDE_EXTRAS: dict[str, object] = dict(
    deny_fields=None, writes_lists_unasked=False, rule_flags=None, sees_card=False, line_colours=False
)

# an agent with no helper: nothing to say of one, add, or allow its saves in (Goose, and one of the person's own)
NO_HELPER: dict[str, object] = dict(helper_says=(), mcp_scope=(), saves_says=None, allow_at=None)

# Settings' Off line and managed settings for an agent of which Shabash reads only its sessions, and whose hooks no
# company's managed settings hold: every agent but Claude Code
SESSIONS_ONLY: dict[str, object] = dict(off_says="Shabash stops reading its sessions.", managed_settings=False)

# an agent with no saves it may call without asking and no JSON helper file: Grok Build's, Goose's and the agent Shabash
# doesn't list (agents.Profile's saves)
NO_SAVES: dict[str, object] = dict(saves=(), saves_before=(), save_form=None, servers_key=None)

# an agent that gets Shabash's hooks, each a plugin of Shabash's own, and no thread commands or line of its own (Goose's
# and OpenCode's), its hooks able only to hold a step or send it on; no helper unless its profile names its file
# (OpenCode's)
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
    takes_notes=False,
    takes_messages=False,
)


def incoming_says(agent: str) -> str:
    """Return what an agent's after-a-step hook entry says of teammates' commits, in the agent's name."""
    return (
        f"Tells {agent} once when a teammate's commits are on GitHub's copy of its branch and not in its own, with who "
        "wrote each and its title."
    )


def same_file_says(agent: str) -> str:
    """Return what an agent's after-a-step hook entry does with the files it edits, in the agent's name.

    The list is sessionfiles.py's."""
    return (
        f"Keeps which files {agent} edits in each repo, in ~/.shabash/edited, and tells {agent} when another of your "
        "sessions edits one of them too. Same-file warnings in Settings → Access turns it off."
    )
