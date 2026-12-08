"""GitHub Copilot CLI, as Shabash knows it: its folder, its hooks and settings, its program, how its commands are
typed, the files of its own in a repo, and what its hooks can and can't do.

Plain data for agents.Profile (its fields documented there), made into a profile by agents.py, like every agent_*.py:
it imports only agent_claude's shared pieces (Claude Code's event names, tool matchers and fields) and agent_codex's
(a hooks file of its own in Claude's shapes), and plugin/hooks/ holds a copy the hooks read (mac/build.sh).
"""

from __future__ import annotations

import agent_claude  # Claude Code's event names: Copilot runs a hook under one on its own matching event
import agent_codex  # what an agent with its own Claude-shaped hooks file is: Copilot is the same

# whether the shell step a hook event reports passed: never said, as Codex's, so no check's result is recorded from
# Copilot (check_runs), and it has no entry for a failed step (agent_claude.FAILED_STEP)
ran = agent_codex.ran

# Copilot's own tool names, each as Claude Code's: a hook under a Claude Code event name is matched and given the
# tool by Claude's names (`copilot help config`, "Claude Code plugins, skills, hooks and settings"), and this maps any
# that still come by Copilot's own (docs.github.com/en/copilot/reference/copilot-cli-reference/cli-hooks-reference)
TOOLS = {"bash": "Bash", "view": "Read", "edit": "Edit", "create": "Write", "glob": "Glob", "grep": "Grep"}

# the Claude Code events Copilot runs a hook under, by that name, on its own matching event (`copilot help config`):
# the only ones whose input comes in Claude Code's field names, so Shabash's entries are on these alone
CLAUDE_NAMED = ("PreToolUse", "PostToolUse", "UserPromptSubmit", "Stop", "SessionStart")

PROFILE: dict[str, object] = dict(
    id="copilot",
    name="Copilot CLI",
    short="Copilot",
    home="~/.copilot",
    # Copilot loads every ~/.copilot/hooks/*.json (cli-hooks-reference); Shabash writes one file so Install and
    # Remove find only its own
    hooks_file="~/.copilot/hooks/shabash.json",
    # personal skills, each a folder with its SKILL.md, typed /<name> (`copilot help config`; /skills)
    commands_dir="~/.copilot/skills",
    typed="/",
    command_names=("shabash-{}",),
    command_word="skill",
    command_files=("{}/SKILL.md",),
    old_commands=(),
    reads_commands_of=("codex",),  # it reads ~/.agents/skills too
    program="copilot",
    get_from="github.com/github/copilot-cli",
    install_cmd="npm install -g @github/copilot",
    install="Install Copilot CLI from github.com/github/copilot-cli",
    **agent_codex.TERMINAL_ONLY,
    procs=("copilot",),
    # one prompt with nobody at the keyboard; a tool it would ask for is refused, not run
    headless=("copilot", "--no-color", "-p"),
    # its prompt hook's answer is dropped (a hooks file's userPromptSubmitted: cli-hooks-reference), and its
    # Notification hooks aren't among the events given Claude's input (CLAUDE_NAMED)
    **agent_codex.WATCHED_PROMPT_HOOKS,
    # its own MCP servers' file, where the helper can go later (`copilot mcp add`)
    helper_file="~/.copilot/mcp-config.json",
    typed_from_hooks=True,
    reads_claude_skills=True,  # a repo's .claude/skills and .claude/commands
    held_to_tools=False,
    repo_files=(
        "AGENTS.md",
        "CLAUDE.md",
        "GEMINI.md",
        ".github/copilot-instructions.md",
        ".claude/settings.json",
        ".claude/settings.local.json",
    ),
    repo_dirs=(".github/hooks", ".github/instructions", ".github/agents", ".github/skills", ".claude/rules"),
    looked_for_first=False,
    shows_line=False,
    says_compacted=False,
    reader="copilot",
    checks_unread=None,
    settings_files=("settings.json",),
    # Claude Code's shapes: with Claude's event names its input carries Claude's field names, and nothing of its own
    # tells its events apart, so Shabash's entries carry --copilot (agentio.agent_of)
    **{**agent_claude.HOOK_SHAPES, "hook_tools": TOOLS},
    # no hook for an agent it sends starting or ending, the reviewer or the plan reader: only CLAUDE_NAMED come in
    # Claude's shape
    hook_fallback=agent_claude.NO_AGENTS,
    blocked_says=None,
    hook_entries={k: v for k, v in agent_claude.HOOK_ENTRIES.items() if k in CLAUDE_NAMED},
    row_link=False,
    commands_copied=False,
    commands_record="commands_copilot",
    resume_args=("--resume", "{}"),
    start_session_flag="--session-id",
    missing_says=(
        "This work was done in Copilot CLI, but Shabash can't find the copilot command. Install Copilot CLI "
        "(npm install -g @github/copilot), or paste the path of copilot into Settings → Advanced → Programs, then "
        "try again."
    ),
    missing_title="Shabash can't find Copilot CLI",
    missing_command="which copilot",
    # its built-in explore and general-purpose agents (`copilot help commands`: /agent)
    subagent_lookups="send broad searches to the explore agent and screenshot checks to the general-purpose agent; ",
)
