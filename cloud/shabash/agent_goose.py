"""Goose, as Shabash knows it: its folder, its hooks plugin, its program, the files of its own in a repo, and what its
hooks can and can't do.

Plain data for agents.Profile, its fields documented there; agents.py makes it a profile, as every agent_*.py. It
imports only agent_claude's shared pieces (Claude Code's event names and entries) and agent_codex's (a hooks file
of its own in Claude's shapes), and plugin/hooks/ holds a copy the hooks read (mac/build.sh).

Goose's hooks (goose-docs.ai/docs/guides/context-engineering/hooks; aaif-goose/goose crates/goose/src/hooks/mod.rs,
read 4 Dec) come from a plugin's hooks/hooks.json, in Claude Code's nested layout and event names, with fields of its
own (HOOK_FIELDS). Only PreToolUse and Stop can answer: {"decision": "block", "reason"} refuses a step or sends the
agent on; every other output is only watched, so nothing a hook says reaches the agent's context, and it gets no
to-do note. A subagent runs its turns through the same steps as the chat that sent it (subagent_handler.rs
run_subagent_turn), its hooks with them, so a block holds there too.
"""

from __future__ import annotations

import agent_claude  # Claude Code's event names: Goose's hooks use the same ones
import agent_codex  # what an agent with its own Claude-shaped hooks file is: Goose's plugin is the same

# whether the shell step a hook event reports passed: never said here, since Shabash runs nothing on Goose's
# PostToolUseFailure (which fires for a step its result flags is_error: a non-zero exit or a timeout, its
# state_machine/tool_hooks.rs) and its PostToolUse carries no result; the checks blocks read how each step ended from
# its database instead (commitchecks._goose), so no check's result is recorded from Goose (check_runs)
ran = agent_codex.ran

# Goose's one database, where it keeps every chat and each step's result (goose.py reads its history from it)
SESSIONS_DB = "~/.local/share/goose/sessions/sessions.db"

# Goose's own tool names, each as Claude Code's: its developer extension's, server__tool, and the bare names its docs'
# matchers use (categorize_tool reads the part after the last "__")
TOOLS = {
    "developer__shell": "Bash",
    "shell": "Bash",
    "developer__write": "Write",
    "write": "Write",
    "developer__edit": "Edit",
    "edit": "Edit",
    "developer__text_editor": "Edit",  # in its hooks' own example; its tools are write and edit (developer/mod.rs, 8 Dec)
    "text_editor": "Edit",
    "developer__read": "Read",
    "read": "Read",
}

# its input's own field names, each as Claude Code's (HookContext in its hooks/mod.rs): the event, the folder, the
# prompt (message, on UserPromptSubmit) and a tool's result
HOOK_FIELDS = {"event": "hook_event_name", "working_dir": "cwd", "message": "prompt", "tool_output": "tool_response"}

PROFILE: dict[str, object] = dict(
    id="goose",
    name="Goose",
    short="Goose",
    home="~/.config/goose",
    # Goose loads the hooks of each plugin in ~/.agents/plugins (its hooks docs): Shabash's is a plugin of its own, so
    # Install and Remove find only its files
    hooks_file="~/.agents/plugins/shabash/hooks/hooks.json",
    # no thread commands: a skill in Goose is the model's to load (/skills only turns one on), and its hooks can't
    # hand the agent the note a command needs (thread_cmd)
    command_word="skill",
    program="goose",
    get_from="goose-docs.ai",
    install_cmd="brew install block-goose-cli",
    install="Install Goose from goose-docs.ai",
    procs=("goose",),
    # one prompt with nobody at the keyboard (`goose run --help`)
    headless=("goose", "run", "--no-session", "-t"),
    **agent_codex.HOOKS_ONLY,  # its hooks, and no helper, commands or line of its own
    repo_files=("AGENTS.md", ".goosehints"),
    repo_dirs=(".agents/skills", ".goose/skills"),
    reader="goose",
    checks_unread=None,
    settings_files=("config.yaml",),
    # matcher_context, which every one of its events carries and no other agent's does, tells them apart; its own
    # field and tool names, as Claude Code's
    **{**agent_claude.HOOK_SHAPES, "version_field": "matcher_context", "hook_tools": TOOLS, "hook_fields": HOOK_FIELDS},
    # Claude Code's entries on the events Goose has; a PR receipt after a shell step (its matcher a regex on Goose's
    # own tool name)
    hook_entries={
        **agent_claude.CHAT_ENTRIES,
        "PostToolUse": [("shell", "pr_receipt.py"), (None, "session_event.py")],
        "PreToolUse": [(None, "before_tool.py")],
    },
    commands_record="commands_goose",
    # `goose run -s -r --session-id <id> -t <prompt>` reopens the session, sends the prompt and stays open
    resume_args=("-r", "--session-id", "{}"),
    missing_says=(
        "This work was done in Goose, but Shabash can't find the goose command. Install Goose "
        "(brew install block-goose-cli), or paste the path of goose into Settings → Advanced → Programs, then try again."
    ),
    missing_title="Shabash can't find Goose",
    missing_command="which goose",
    subagent_lookups="",  # it starts a subagent only when the person asks
)
