"""What Shabash knows about an agent it doesn't list, kept as plain data.

It's the one agent the person connects themselves under Other agent: they give its name and paste a
prompt into it that asks it to run Shabash's commands from its own hooks. Shabash never opens or
writes a settings file of its, since it doesn't know the format, and reads none of its sessions.

agents.py turns it into a profile (agents.Profile documents each field). It imports only agent_shared's pieces, and
plugin/hooks/ holds a copy the hooks read (mac/build.sh).

Its events come in Claude Code's shapes, as the pasted prompt asks, from a command that ends in --other (MARK in
agentio.agent_of), so nothing in the event has to tell it apart. The name the person gave it is in
shabash.config.json ("other_agent") and is the page's to show; a sentence the engine or a hook writes says "Your
agent", so a rename never leaves an old record naming an agent nobody knows.
"""

from __future__ import annotations

import agent_shared  # Claude Code's event names and entries, and an agent that gets only Shabash's hooks

# whether the shell step a hook event reports passed: never said here, since how an unknown agent words a step's
# result isn't known, and a guess would mark a failed check as passed
read_step_result = agent_shared.never_said

PROFILE: dict[str, object] = dict(
    id="other",
    name="Other agent",
    short="Your agent",
    runs_in=("terminal",),
    cloud=None,
    # a terminal window: its own logo isn't known
    logo=(
        '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" '
        'stroke-linejoin="round"><rect x="3" y="4" width="18" height="16" rx="3"></rect>'
        '<path d="M7.5 9.5l3 2.5-3 2.5M13 15h3.5"></path></svg>'
    ),
    # Shabash's own record of its sessions (othersessions.py): no folder of the agent's own is looked for
    home="~/.shabash/other",
    hooks_file="",
    command_word="skill",
    # not a program's name: the key its saved path is kept under (programpaths.ANY_NAME)
    program="other-agent",
    get_from="",
    install_cmd=None,
    install="Paste its path in Settings → Advanced → Command-line tools",
    procs=(),  # its program's own name, read from its saved path (programpaths.list_agent_processes)
    headless=(),  # how it runs one prompt with nobody there isn't known, so no background run uses it
    run_prompt_with=(),
    start_args=(),
    prompt_with=(),  # its prompt goes last as a word of its own: whether it reads "--" isn't known
    # it may add a hook's answer to the chat, so its to-do note goes in with each prompt; it may say it's waiting
    **{**agent_shared.HOOKS_ONLY, "note_each_prompt": True, "says_waiting": True, "takes_notes": True},
    hooks_say=(),
    helper_says=(),
    saves_says=None,
    allow_at=None,
    hooks_own=None,
    reads_says=(
        "For a coding agent that isn't on this list. After Sign in, a screen shows how to connect it.",
        "None of its files. Its hooks tell Shabash when a session starts, you send a prompt, it uses a tool and it finishes.",
        "Shabash keeps on this Mac your prompts, what it asks you, the last line of each turn, and when and in which folder.",
        "Sessions from before you connect it don't show.",
    ),
    history_missing="",
    history_place=7,
    tag_tip="Opens in your own agent",
    **agent_shared.SESSIONS_ONLY,
    **agent_shared.NO_SAVES,
    repo_files=("AGENTS.md",),
    repo_dirs=(),
    reader="othersessions",
    runs_checkout_guard=False,
    checks_unread="it doesn't tell Shabash whether a command passed",
    settings_files=(),
    **agent_shared.HOOK_SHAPES,
    # what the pasted prompt asks it to run (hooks_other.py): the PR receipt finds its shell steps itself
    hook_entries={
        "SessionStart": [(None, "session_event.py")],
        **agent_shared.CHAT_ENTRIES,
        "Notification": [(None, "session_event.py")],
        "PostToolUse": [(None, "pr_receipt.py"), (None, "session_event.py")],
        "PreToolUse": [(None, "before_tool.py")],
    },
    commands_record="commands_other",
    resume_args=(),  # how it reopens a session isn't known: it starts a new one
    resume_mark=None,
    missing_says=(
        "To open this work, Shabash needs to know where your agent is on this Mac. In Terminal, type which, a space and "
        "the command that starts your agent, then press Return. Paste the line it prints next to your agent's name in "
        "Settings → Advanced → Command-line tools, then try again."
    ),
    missing_title="Shabash can't find your agent",
    missing_command="",
    subagent_lookups="",
    **agent_shared.NO_CLAUDE_EXTRAS,
)
