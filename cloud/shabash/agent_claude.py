"""Hold what Shabash knows about Claude Code, the agent.

That's its folder, its hooks and settings files, its program and Mac app, how its commands are typed, the files of
its own in a repo, and what its hooks can and can't do.

Plain data, the fields agents.Profile lists and documents, read by agents.py, which makes its profile. It imports only
kinds and agent_shared, which holds the pieces other agents share with it: the hooks and the PR receipt carry a copy
(plugin/hooks/agent_claude.py, plugin/scripts/agent_claude.py, mac/build.sh) and import it on every prompt. A new
agent is one more file like this, its id in kinds.AGENTS and its file in agents.py.
"""

from __future__ import annotations

import agent_shared  # the hook shapes, entries and commands other agents share with Claude Code
import kinds  # the places an agent runs (kinds.RUNS_IN): Claude Code runs in all of them

TYPE_CHECKING = False  # typing.TYPE_CHECKING without importing typing (a hook pays for every import)
if TYPE_CHECKING:
    from typing import Mapping


def read_step_result(e: Mapping[str, object]) -> bool | None:
    """Whether the shell step this hook event reports passed, or None when the event doesn't say.

    Seen with Claude Code 2.1.332 (tools/hook_probe.py; docs/SETTINGS.md §4.9): PostToolUseFailure comes after a step
    that exited non-zero, its `error` starting `Exit code`, and PostToolUse after one that exited 0, but also after a
    non-zero exit Claude Code reads as no error (`diff` of two files that differ, `grep` with no match: its
    tool_response then has `returnCodeInterpretation`) and after a step sent to the background, by the agent or by
    Claude Code itself (`backgroundTaskId`), which hasn't finished. Those two, an interrupt (is_interrupt, or
    tool_response's interrupted) and an event without the fields seen say nothing.
    """
    kind, out, inp = e.get("hook_event_name"), e.get("tool_response"), e.get("tool_input")
    if kind == "PostToolUse":
        if not isinstance(out, dict) or out.get("interrupted") is True:
            return None
        unsure = "returnCodeInterpretation" in out or "backgroundTaskId" in out
        later = isinstance(inp, dict) and inp.get("run_in_background") is True
        return None if unsure or later else True
    failed = kind == "PostToolUseFailure" and e.get("is_interrupt") is False
    return False if failed and str(e.get("error") or "").startswith("Exit code") else None


def find_unsaid_reason(e: Mapping[str, object]) -> str | None:
    """Say why a shell step's result isn't known, when the agent can do something about it.

    It's why read_step_result says nothing of the step, as one of check_runs.WHY's names: `background` for a step that
    hadn't finished, `unsaid` for one Claude Code gave no exit code for; None for an interrupt and anything else.
    """
    out, inp = e.get("tool_response"), e.get("tool_input")
    if e.get("hook_event_name") != "PostToolUse" or not isinstance(out, dict) or out.get("interrupted") is True:
        return None
    if "backgroundTaskId" in out or (isinstance(inp, dict) and inp.get("run_in_background") is True):
        return "background"
    return "unsaid" if "returnCodeInterpretation" in out else None


# the agent types Claude Code may send to work in its chat's own folder, waited for or not, with no worktree of their
# own (before_tool._agent_folder): its built-in types that can't change a file (Explore and Plan have every
# tool but Edit, Write and NotebookEdit; web-fetch has WebFetch alone: code.claude.com/docs/en/sub-agents;
# claude-code-guide has Bash, Read, WebFetch and WebSearch, as Claude Code's list of agent types says), Shabash's
# plan reader (Read alone: plugin/agents/shabash-plan-reader.md) and its PR reviewer, which cleans up this branch in
# place once the chat's edits are done, before the PR opens, where a worktree would start from the default branch
# (code.claude.com/docs/en/worktrees, "Isolate subagents with worktrees"). Any other type, or none named, can change
# files: a custom agent's file isn't read to see its tools (trust rule 1)
IN_CHATS_FOLDER = frozenset(
    {"Explore", "Plan", "web-fetch", "claude-code-guide", "shabash-plan-reader", "shabash-pr-reviewer"}
)

# a step that failed, of any tool: whether a check the agent marked for its thread failed (check_runs.py), and that
# the asker went on after a permission prompt (session_event._answered). A permission prompt, before it shows: who asks,
# by agent_id, so a helper agent's question is its own (session_event._asking); the hook prints nothing, so Claude
# Code decides the permission as it would without it. Not in agent_shared.CLAUDE_ENTRIES, which Grok Build shares: its
# hooks aren't seen to say how a step went (tells_passed). Cursor's is its own postToolUseFailure entry
# (agent_cursor.py). Each goes in at a press that shows it (kinds.ENTRIES_PRESSED)
FAILED_STEP: dict[str, list[tuple[str | None, str]]] = {
    "PostToolUseFailure": [("*", "session_event.py")],
    "PermissionRequest": [("*", "session_event.py")],
}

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
    **agent_shared.COMMANDS,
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
    # whatever the person's own defaultMode is: the comment on runs.build_command says why
    headless=("claude", "-p", "--setting-sources", "user", "--strict-mcp-config", "--permission-mode", "default"),
    run_prompt_with=("--",),
    start_args=(),
    prompt_with=("--",),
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
    reader="claude_history",
    runs_checkout_guard=False,
    checks_unread=None,
    settings_files=("settings.json", "settings.local.json"),
    **{**agent_shared.HOOK_SHAPES, "helpers_in_folder": IN_CHATS_FOLDER},
    hook_fallback={},
    # Claude Code heads every blocked prompt "operation blocked by hook", so the line says that's the command working
    blocked_says='Claude Code says "blocked" because Shabash stops this prompt on purpose, before Claude sees it.',
    hook_entries={**agent_shared.CLAUDE_ENTRIES, **FAILED_STEP},
    row_link=True,
    commands_copied=True,
    commands_record="commands",
    resume_args=("--resume", "{}"),
    resume_mark=None,  # any terminal it was seen in, or the app it was opened from (sessionroute.resume_place)
    start_session_flag="--session-id",
    missing_says=None,
    missing_title=None,
    missing_command=None,
    # its Explore agent (Agent tool); a subagent is a fresh cache write, so one grep or a named file stays in the chat
    subagent_lookups="send broad searches to the Explore agent and screenshot checks to a subagent; ",
    deny_fields=None,
    writes_lists_unasked=True,
    sees_card=True,
    line_colours=True,
    takes_notes=True,
    hooks_say=(),
    helper_says=("Helper: added by Claude Code's own <code>claude mcp add --scope user shabash</code>.",),
    mcp_scope=("--scope", "user"),
    saves_says="It saves without asking you, because these tools are allowed in <code>~/.claude/settings.json</code>:",
    allow_at=("permissions.allow", "a list"),
    hooks_own=None,
    reads_says=(
        "Its sessions, and the list of prompts you typed.",
        "Also reads your own Claude Code setup, to show it on Workflow: skills, commands, agents, workflows, CLAUDE.md, rules and output styles.",
        "And its plugins, settings, hooks and their scripts, MCP servers, and your company's managed settings.",
        "The same on your own plan, an API key, or your company's Bedrock or Vertex.",
    ),
    history_missing="",
    history_place=0,
    tag_tip="",
    off_says="Shabash stops reading its sessions and your own Claude Code setup.",
    managed_settings=True,
    saves=tuple(s for s in kinds.SAVES if s not in ("save_checklist", "name_issue")),
    saves_before=(),
    save_form=("mcp__shabash__", ""),
    servers_key=None,
    takes_messages=True,  # PostToolUse's additionalContext, read before its next step (code.claude.com/docs/en/hooks)
    rule_flags=("--allowedTools", "--disallowedTools", True),  # each takes the whole list (`claude --help`)
)
