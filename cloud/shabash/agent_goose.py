"""What Shabash knows about Goose, kept as plain data.

It holds its folder, its hooks plugin, its program, the files of its own in a repo, and what its hooks can and can't
do.

The data is for agents.Profile, its fields documented there; agents.py makes it a profile, as every agent_*.py. It
imports only agent_shared's pieces (Claude Code's event names and entries, and a hooks file of its own in Claude's
shapes), and plugin/hooks/ holds a copy the hooks read (mac/build.sh).

Goose's hooks (goose-docs.ai/docs/guides/context-engineering/hooks; aaif-goose/goose crates/goose/src/hooks/mod.rs)
come from a plugin's hooks/hooks.json, in Claude Code's nested layout and event names, with fields of its own
(HOOK_FIELDS). Only PreToolUse and Stop can answer: {"decision": "block", "reason"} refuses a step or sends the agent
on; every other output is only watched, so nothing a hook says reaches the agent's context, and it gets no to-do note.
A subagent runs its turns through the same steps as the chat that sent it (subagent_handler.rs run_subagent_turn), its
hooks with them, so a block holds there too. Its delegate step, which starts one, comes to PreToolUse as Claude Code's
Agent (TOOLS), its instructions as the prompt.
"""

from __future__ import annotations

from collections.abc import Mapping

import agent_shared  # Claude Code's event names and entries, and a hooks-only plugin: Goose's are the same


def read_step_result(e: Mapping[str, object]) -> bool | None:
    """Whether a Goose shell step passed, by its result's exit code, or None when the event doesn't say.

    True for 0, False for another. Goose sends PostToolUse after a step whose result isn't flagged is_error
    and PostToolUseFailure after one that is, each with tool_output, the step's whole result (aaif-goose/goose
    crates/goose/src/agents/state_machine/tool_hooks.rs emit_post_tool_use). Its shell's result
    carries structuredContent's exit_code (platform_extensions/developer/shell.rs ShellOutput), absent for a step
    killed by its timeout; a denied step or one that never ran has no tool_output. Those say nothing.
    """
    out = e.get("tool_response")  # Goose's tool_output (HOOK_FIELDS)
    told = out.get("structuredContent") if isinstance(out, dict) else None
    code = told.get("exit_code") if isinstance(told, dict) else None
    ends = e.get("hook_event_name") in ("PostToolUse", "PostToolUseFailure")
    return code == 0 if ends and type(code) is int else None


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
    "developer__text_editor": "Edit",  # in its hooks' own example; its tools are write and edit (developer/mod.rs)
    "text_editor": "Edit",
    "developer__read": "Read",
    "read": "Read",
    # its summon extension's delegate starts a subagent, as Claude Code's Agent; the session waits for it, but each
    # delegate one message sends runs at the same time ("Delegates cannot coordinate", platform_extensions/summon.rs)
    "summon__delegate": "Agent",
    "delegate": "Agent",
}

# its input's own field names, each as Claude Code's (HookContext in its hooks/mod.rs): the event, the folder, the
# prompt (message, on UserPromptSubmit), a tool's result, and the ID one tool call's events share, which a check's
# start is kept under (check_runs.keep_step_start)
HOOK_FIELDS = {
    "event": "hook_event_name",
    "working_dir": "cwd",
    "message": "prompt",
    "tool_output": "tool_response",
    "tool_call_id": "tool_use_id",
}

PROFILE: dict[str, object] = dict(
    id="goose",
    name="Goose",
    short="Goose",
    # where Shabash follows it (kinds.RUNS_IN), and its cloud as the page names it ("Open in …"), None for none
    runs_in=("terminal",),
    cloud=None,
    # its logo, the page's #i-ag-goose (tools/gen_agents.py writes web/agent-logos.html)
    logo=(
        '<svg viewBox="0 0 24 24" fill-rule="evenodd"><path d="M21.595 23.61c1.167-.254 2.405-.944 2.405-.944l-2.167-1.784a12.124 12.124 0 01-2.695-3.131 12.127 12.127 0 00-3.97-4.049l-.794-.462a1.115 1.115 0 01-.488-.815.844.844 0 01.154-.575c.413-.582 2.548-3.115 2.94-3.44.503-.416 1.065-.762 1.586-1.159.074-.056.148-.112.221-.17.003-.002.007-.004.009-.007.167-.131.325-.272.45-.438.453-.524.563-.988.59-1.193-.061-.197-.244-.639-.753-1.148.319.02.705.272 1.056.569.235-.376.481-.773.727-1.171.165-.266-.08-.465-.086-.471h-.001V3.22c-.007-.007-.206-.25-.471-.086-.567.35-1.134.702-1.639 1.021 0 0-.597-.012-1.305.599a2.464 2.464 0 00-.438.45l-.007.009c-.058.072-.114.147-.17.221-.397.521-.743 1.083-1.16 1.587-.323.391-2.857 2.526-3.44 2.94a.842.842 0 01-.574.153 1.115 1.115 0 01-.815-.488l-.462-.794a12.123 12.123 0 00-4.049-3.97 12.133 12.133 0 01-3.13-2.695L1.332 0S.643 1.238.39 2.405c.352.428 1.27 1.49 2.34 2.302C1.58 4.167.73 3.75.06 3.4c-.103.765-.063 1.92.043 2.816.726.317 1.961.806 3.219 1.066-1.006.236-2.11.278-2.961.262.15.554.358 1.119.64 1.688.119.263.25.52.39.77.452.125 2.222.383 3.164.171l-2.51.897a27.776 27.776 0 002.544 2.726c2.031-1.092 2.494-1.241 4.018-2.238-2.467 2.008-3.108 2.828-3.8 3.67l-.483.678c-.25.351-.469.725-.65 1.117-.61 1.31-1.47 4.1-1.47 4.1-.154.486.202.842.674.674 0 0 2.79-.861 4.1-1.47.392-.182.766-.4 1.118-.65l.677-.483c.227-.187.453-.37.701-.586 0 0 1.705 2.02 3.458 3.349l.896-2.511c-.211.942.046 2.712.17 3.163.252.142.509.272.772.392.569.28 1.134.49 1.688.64-.016-.853.026-1.956.261-2.962.26 1.258.75 2.493 1.067 3.219.895.106 2.051.146 2.816.043a73.87 73.87 0 01-1.308-2.67c.811 1.07 1.874 1.988 2.302 2.34h-.001z"></path></svg>'
    ),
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
    headless=("goose", "run", "--no-session"),
    run_prompt_with=("-t",),  # its prompt is -t's value (`goose run --help`); -s keeps a terminal's open
    start_args=("run", "-s"),
    prompt_with=("-t",),
    # its hooks, and no helper, commands or line of its own; its shell steps' exit codes say whether a check passed
    **{**agent_shared.HOOKS_ONLY, "tells_passed": True},
    hooks_say=(
        "They also run when a step fails.",
        "Shabash reads a folder's commit and uncommitted changes with git before and after Goose runs a task's check "
        "there.",
    ),
    helper_says=(),
    saves_says=None,
    allow_at=None,
    hooks_own="a plugin of Shabash's own that Goose loads, with its <code>plugin.json</code>",
    reads_says=("Its sessions database: each session's folder and name, and its messages.",),
    history_missing="<p><b>Goose:</b> no sessions in <code>~/.local/share/goose/sessions/sessions.db</code>. Use Goose once in a repo, then check again.</p>",
    history_place=5,
    tag_tip="Opens in Goose",
    **agent_shared.SESSIONS_ONLY,
    **agent_shared.NO_SAVES,
    repo_files=("AGENTS.md", ".goosehints"),
    repo_dirs=(".agents/skills", ".goose/skills"),
    reader="goose",
    runs_checkout_guard=False,
    checks_unread=None,
    settings_files=("config.yaml",),
    # matcher_context, which every one of its events carries and no other agent's does, tells them apart; its own
    # field and tool names, as Claude Code's
    **{
        **agent_shared.HOOK_SHAPES,
        "version_field": "matcher_context",
        "hook_tools": TOOLS,
        "hook_fields": HOOK_FIELDS,
        "helper_fields": {"instructions": "prompt"},  # delegate's task (summon.rs DelegateParams)
    },
    # Claude Code's entries on the events Goose has; a PR receipt after a shell step (its matcher a regex on Goose's
    # own tool name); and a failed step, whose check's result is kept as Claude Code's is (session_event.step_failed)
    hook_entries={
        **agent_shared.CHAT_ENTRIES,
        "PostToolUse": [("shell", "pr_receipt.py"), (None, "session_event.py")],
        "PostToolUseFailure": [(None, "session_event.py")],
        "PreToolUse": [(None, "before_tool.py")],
    },
    commands_record="commands_goose",
    # `goose run -s -r --session-id <id> -t <prompt>` reopens the session, sends the prompt and stays open
    resume_args=("-r", "--session-id", "{}"),
    resume_mark=None,
    missing_says=(
        "This work was done in Goose, but Shabash can't find the goose command. Install Goose "
        "(brew install block-goose-cli), or paste the path of goose into Settings → Advanced → Command-line tools, then try again."
    ),
    missing_title="Shabash can't find Goose",
    missing_command="which goose",
    subagent_lookups="",  # it starts a subagent only when the person asks
    # its PreToolUse reads only its own refusal keys (its hooks/mod.rs classify_output)
    **{**agent_shared.NO_CLAUDE_EXTRAS, "deny_fields": ("decision", "block", "reason")},
)
