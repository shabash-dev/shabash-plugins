"""Claude Code, as Shabash knows it: its folder, its hooks and settings files, its program and Mac app, how its commands
are typed, the files of its own in a repo, and what its hooks can and can't do.

Plain data, the fields agents.Profile lists and documents, read by agents.py, which makes its profile. Nothing imported:
the hooks and the PR receipt carry a copy (plugin/hooks/agent_claude.py, plugin/scripts/agent_claude.py, mac/build.sh)
and import it on every prompt. A new agent is one more file like this, its id in kinds.AGENTS and its file in agents.py.
"""

from __future__ import annotations

import kinds  # the places an agent runs (kinds.RUNS_IN): Claude Code runs in all of them

TYPE_CHECKING = False  # typing.TYPE_CHECKING without importing typing (a hook pays for every import)
if TYPE_CHECKING:
    from typing import Mapping


def ran(e: Mapping[str, object]) -> bool | None:
    """Whether the shell step this hook event reports passed: True, False, or None when the event doesn't say. Seen
    on 2026-11-27 with Claude Code 2.1.332 (tools/hook_probe.py; docs/SETTINGS.md §4.9): PostToolUseFailure comes after a
    step that exited non-zero, its `error` starting `Exit code`, and PostToolUse after one that exited 0, but also
    after a non-zero exit Claude Code reads as no error (`diff` of two files that differ, `grep` with no match: its
    tool_response then has `returnCodeInterpretation`) and after a step sent to the background, by the agent or by
    Claude Code itself (`backgroundTaskId`), which hasn't finished. Those two, an interrupt (is_interrupt, or
    tool_response's interrupted) and an event without the fields seen say nothing."""
    kind, out, inp = e.get("hook_event_name"), e.get("tool_response"), e.get("tool_input")
    if kind == "PostToolUse":
        if not isinstance(out, dict) or out.get("interrupted") is True:
            return None
        unsure = "returnCodeInterpretation" in out or "backgroundTaskId" in out
        later = isinstance(inp, dict) and inp.get("run_in_background") is True
        return None if unsure or later else True
    failed = kind == "PostToolUseFailure" and e.get("is_interrupt") is False
    return False if failed and str(e.get("error") or "").startswith("Exit code") else None


def unsaid(e: Mapping[str, object]) -> str | None:
    """Why ran says nothing of a step, when the agent can do something about it (one of check_runs.WHY's names):
    `background` for a step that hadn't finished, `unsaid` for one Claude Code gave no exit code for; None for an
    interrupt and anything else."""
    out, inp = e.get("tool_response"), e.get("tool_input")
    if e.get("hook_event_name") != "PostToolUse" or not isinstance(out, dict) or out.get("interrupted") is True:
        return None
    if "backgroundTaskId" in out or (isinstance(inp, dict) and inp.get("run_in_background") is True):
        return "background"
    return "unsaid" if "returnCodeInterpretation" in out else None


# how its commands are typed, named and filed: /test, or /thread-test when the person has a /test of their own, one
# Markdown file each; Cursor's are the same (agents.py)
COMMANDS: dict[str, object] = dict(
    typed="/",
    command_names=("{}", "thread-{}"),
    command_word="command",
    command_files=("{}.md",),
    old_commands=(),
)

# what its hooks send: Claude Code's own event and tool names, with no field of their own to tell them apart; Codex's
# are the same (learn.chatgpt.com/docs/hooks)
HOOK_SHAPES: dict[str, object] = dict(
    version_field=None,
    hook_events={},
    hook_tools={},
    hook_fields={},
    shell_events=(),
    hook_when={},
    hook_what={},  # hooks.WHAT and NOTE say its entries, in its own name (hooks.said_by)
    hook_note={},
)

# where an agent's hooks hear no agent the chat sends, so none is told anything at its start or stop, and it runs
# neither of Shabash's agents, the PR reviewer and the plan reader (agents.py's hook_fallback): Codex's and Cursor's
NO_AGENTS: dict[str, str | None] = {"SubagentStart": None, "SubagentStop": None, "reviewer": None, "reader": None}

# its hooks' entries for a chat ending, a message sent and a turn ending, which Codex's events share by name
CHAT_ENTRIES: dict[str, list[tuple[str | None, str]]] = {
    "SessionEnd": [(None, "session_end.py")],
    "UserPromptSubmit": [(None, "session_event.py")],
    "Stop": [(None, "session_event.py")],
}

# every hook entry: the session ending, what a session is doing (working, waiting for you), and the PR receipt after
# Claude opens a PR or pushes to one. Grok Build's Claude-shaped hooks run the same ones (agent_grok.py)
HOOK_ENTRIES: dict[str, list[tuple[str | None, str]]] = {
    **CHAT_ENTRIES,
    # an agent Claude sent starts or finishes: its work goes onto its thread's branch (agentwork.py)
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
    # Claude Code about to compact the chat: what its summary keeps, each thread's list, spec and plan and the person's
    # decisions (compact_note)
    "PreCompact": [(None, "session_event.py")],
    # the steps Shabash holds: a merge before its checks, a commit on another thread's branch (before_tool.py)
    # and a chat Shabash opened reading Claude Code's settings files (chatlock.py)
    "PreToolUse": [
        (
            "Read|Grep|Edit|Write|MultiEdit|NotebookEdit|Bash|mcp__.*merge_pull_request|mcp__t3-code__pull_request_(create|update|merge)",
            "before_tool.py",
        )
    ],
}
# a shell step that failed: whether a check the agent marked for its thread failed (check_runs.py). Not in
# HOOK_ENTRIES, which Grok Build shares: its hooks aren't seen to say how a step went (tells_passed). Cursor's is its
# own postToolUseFailure entry (agent_cursor.py)
FAILED_STEP: dict[str, list[tuple[str | None, str]]] = {"PostToolUseFailure": [("Bash", "session_event.py")]}

PROFILE: dict[str, object] = dict(
    id="claude",
    name="Claude Code",
    short="Claude",
    # where Shabash follows it (kinds.RUNS_IN), and its cloud as the page names it ("Open in …"), None for none
    runs_in=kinds.RUNS_IN,
    cloud="Claude cloud",
    # its logo, the page's #i-ag-claude (tools/gen_agents.py writes web/agent-logos.html)
    logo=(
        '<svg viewBox="0 0 24 24" fill-rule="evenodd"><path d="M4.709 15.955l4.72-2.647.08-.23-.08-.128H9.2l-.79-.048-2.698-.073-2.339-.097-2.266-.122-.571-.121L0 11.784l.055-.352.48-.321.686.06 1.52.103 2.278.158 1.652.097 2.449.255h.389l.055-.157-.134-.098-.103-.097-2.358-1.596-2.552-1.688-1.336-.972-.724-.491-.364-.462-.158-1.008.656-.722.881.06.225.061.893.686 1.908 1.476 2.491 1.833.365.304.145-.103.019-.073-.164-.274-1.355-2.446-1.446-2.49-.644-1.032-.17-.619a2.97 2.97 0 01-.104-.729L6.283.134 6.696 0l.996.134.42.364.62 1.414 1.002 2.229 1.555 3.03.456.898.243.832.091.255h.158V9.01l.128-1.706.237-2.095.23-2.695.08-.76.376-.91.747-.492.584.28.48.685-.067.444-.286 1.851-.559 2.903-.364 1.942h.212l.243-.242.985-1.306 1.652-2.064.73-.82.85-.904.547-.431h1.033l.76 1.129-.34 1.166-1.064 1.347-.881 1.142-1.264 1.7-.79 1.36.073.11.188-.02 2.856-.606 1.543-.28 1.841-.315.833.388.091.395-.328.807-1.969.486-2.309.462-3.439.813-.042.03.049.061 1.549.146.662.036h1.622l3.02.225.79.522.474.638-.079.485-1.215.62-1.64-.389-3.829-.91-1.312-.329h-.182v.11l1.093 1.068 2.006 1.81 2.509 2.33.127.578-.322.455-.34-.049-2.205-1.657-.851-.747-1.926-1.62h-.128v.17l.444.649 2.345 3.521.122 1.08-.17.353-.608.213-.668-.122-1.374-1.925-1.415-2.167-1.143-1.943-.14.08-.674 7.254-.316.37-.729.28-.607-.461-.322-.747.322-1.476.389-1.924.315-1.53.286-1.9.17-.632-.012-.042-.14.018-1.434 1.967-2.18 2.945-1.726 1.845-.414.164-.717-.37.067-.662.401-.589 2.388-3.036 1.44-1.882.93-1.086-.006-.158h-.055L4.132 18.56l-1.13.146-.487-.456.061-.746.231-.243 1.908-1.312-.006.006z"></path></svg>'
    ),
    home="~/.claude",
    hooks_file="~/.claude/settings.json",
    commands_dir=None,
    **COMMANDS,
    reads_commands_of=(),
    program="claude",
    get_from="claude.com/claude-code",
    install_cmd=None,
    trust_steps=(),
    install="Install Claude Code from claude.com/claude-code",
    mac_app="Claude",
    app_says_here=False,
    home_moves=True,
    app_opens_work=False,
    procs=("claude", "claude.exe"),
    # its own settings only (not the repo's), no MCP servers it didn't ask for, and the default permission mode
    # whatever the person's own defaultMode is: runs.HEADLESS says why
    headless=("claude", "-p", "--setting-sources", "user", "--strict-mcp-config", "--permission-mode", "default"),
    own_switch=False,
    says_waiting=True,
    note_each_prompt=True,
    followups=None,
    names_chat=True,
    hook_format="claude",
    runs_claude_hooks=False,
    helper_file=None,
    turn_from_hooks=False,
    typed_from_hooks=False,
    stop_gives_last=True,
    tells_passed=True,
    archived_at_end=True,
    if_missing="claude",
    app_resumes=True,
    reads_claude_skills=True,
    held_to_tools=True,
    repo_files=(
        ".claude/settings.json",
        ".claude/settings.local.json",
        ".mcp.json",
        "CLAUDE.md",
        "CLAUDE.local.md",
        ".claude/CLAUDE.md",
    ),
    repo_dirs=(".claude/skills", ".claude/commands", ".claude/agents"),
    looked_for_first=True,
    shows_line=True,
    says_compacted=True,
    reader="scan",
    checks_unread=None,
    settings_files=("settings.json", "settings.local.json"),
    **HOOK_SHAPES,
    hook_fallback={},
    # Claude Code heads every blocked prompt "operation blocked by hook", so the line says that's the command working
    blocked_says='Claude Code says "blocked" because Shabash stops this prompt on purpose, before Claude sees it.',
    hook_entries={**HOOK_ENTRIES, **FAILED_STEP},
    row_link=True,
    commands_copied=True,
    commands_record="commands",
    resume_args=("--resume", "{}"),
    start_session_flag="--session-id",
    missing_says=None,
    missing_title=None,
    missing_command=None,
    # its Explore agent (Agent tool); a subagent is a fresh cache write, so one grep or a named file stays in the chat
    subagent_lookups="send broad searches to the Explore agent and screenshot checks to a subagent; ",
)
