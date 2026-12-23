"""Agents: each coding agent Shabash works with, in one place.

Shabash reads the history of, and adds its hooks and commands to, each agent in FILES the person ticks. What differs between
them is one Profile each: what it's called, where its files are, the program and Mac app that run it, how its
commands are typed and what its hooks can't do. Each agent's record is its own file (agent_claude.py...), plain data
this module makes a Profile of. Code asks the profile (`agents.get_profile(a).hooks_file`, `agents.get_profile(a).own_switch`) instead
of comparing an agent's name, so a new agent is one more file like those, and the code that truly differs (reading its
chats, writing its hooks file) in its own module.

The words are kinds.AGENTS (the type checker's Agent); tools/gen_agents.py writes the page's copy of the profiles
(web/app/agents.js). Standard library only and nothing of Shabash's but kinds.py and the agents' files: the hooks and the
PR receipt carry a copy of each (plugin/hooks/, plugin/scripts/, mac/build.sh) and import them on every prompt.
"""

from __future__ import annotations

import agent_claude, agent_codex, agent_copilot, agent_cursor, agent_goose, agent_grok, agent_opencode, agent_other  # each agent's own file: its record, as plain data
from kinds import AGENTS

TYPE_CHECKING = False  # typing.TYPE_CHECKING without importing typing (a hook pays for every import)
if TYPE_CHECKING:
    from typing import Callable, Literal, Mapping

    from kinds import RunsIn

    from typing_extensions import TypeGuard  # typing's own from 3.10

    from kinds import Agent


# A session, an event or a run with no "agent" field is Claude Code's: it was Shabash's first agent, and the writers
# still leave the field out for it (build.py's sessions, the hooks' event lines), so
# srv_agents.heard_from tells Claude Code's lines by the field being absent. Stored data, not a guess: find_agent() is its one
# reading.
STORED = "claude"
# Nothing stands in for an agent Shabash can't tell: a launch of work done in more than one agent opens
# each piece in its own (srv_launch.request_agents), and new work with no agent on this Mac, or a Setup with none
# ticked, names none and says what's missing (srv_launch.none_here, the page's projAgentKey and firstAgent).
# No "agents" list in shabash.config.json (a config from before Setup asked which agents to read) is Claude Code alone,
# as it was then (flags.picked_agents).
UNASKED = (STORED,)
# the agents the reader sends, whose word a server chat's events keep on the Mac (cloudinbox.hand_on, agentio.agent_of)
FROM_SERVERS = ("codex", "cursor", "grok", "copilot", "goose", "opencode")


class Profile:
    """What one coding agent is to Shabash.

    Every field is given (no defaults), so a new agent can't leave one out.
    """

    __slots__ = (
        "id",
        "name",
        "short",
        "runs_in",
        "cloud",
        "logo",
        "home",
        "hooks_file",
        "commands_dir",
        "typed",
        "command_names",
        "command_word",
        "command_files",
        "old_commands",
        "reads_commands_of",
        "program",
        "get_from",
        "install_cmd",
        "trust_steps",
        "install",
        "mac_app",
        "app_says_here",
        "home_moves",
        "app_opens_work",
        "procs",
        "headless",
        "own_switch",
        "says_waiting",
        "note_each_prompt",
        "followups",
        "names_chat",
        "hook_format",
        "runs_claude_hooks",
        "helper_file",
        "turn_from_hooks",
        "typed_from_hooks",
        "stop_gives_last",
        "tells_passed",
        "checks_unread",
        "archived_at_end",
        "if_missing",
        "app_resumes",
        "reads_claude_skills",
        "held_to_tools",
        "runs_checkout_guard",
        "repo_files",
        "repo_dirs",
        "looked_for_first",
        "shows_line",
        "says_compacted",
        "reader",
        "settings_files",
        "version_field",
        "hook_events",
        "hook_tools",
        "hook_fields",
        "shell_events",
        "helper_events",
        "helper_fields",
        "helpers_in_folder",
        "hook_fallback",
        "blocked_says",
        "hook_entries",
        "hook_when",
        "hook_what",
        "hook_note",
        "row_link",
        "commands_copied",
        "commands_record",
        "resume_args",
        "resume_mark",
        "start_session_flag",
        "missing_says",
        "missing_title",
        "missing_command",
        "subagent_lookups",
        "deny_fields",
        "writes_lists_unasked",
    )

    id: str
    name: str
    short: str
    runs_in: tuple[RunsIn, ...]
    cloud: str | None
    logo: str
    home: str
    hooks_file: str
    commands_dir: str | None
    typed: str
    command_names: tuple[str, ...]
    command_word: str
    command_files: tuple[str, ...]
    old_commands: tuple[str, ...]
    reads_commands_of: tuple[str, ...]
    program: str
    get_from: str
    install_cmd: str | None
    trust_steps: tuple[str, ...]
    install: str
    mac_app: str | None
    app_says_here: bool
    home_moves: bool
    app_opens_work: bool
    procs: tuple[str, ...]
    headless: tuple[str, ...]
    own_switch: bool
    says_waiting: bool
    note_each_prompt: bool
    followups: int | None
    names_chat: bool
    hook_format: str
    runs_claude_hooks: bool
    helper_file: str | None
    turn_from_hooks: bool
    typed_from_hooks: bool
    stop_gives_last: bool
    tells_passed: bool
    checks_unread: str | None
    archived_at_end: bool
    if_missing: str | None
    app_resumes: bool
    reads_claude_skills: bool
    held_to_tools: bool
    runs_checkout_guard: bool
    repo_files: tuple[str, ...]
    repo_dirs: tuple[str, ...]
    looked_for_first: bool
    shows_line: bool
    says_compacted: bool
    reader: str
    settings_files: tuple[str, ...]
    version_field: str | None
    hook_events: dict[str, str]
    hook_tools: dict[str, str]
    hook_fields: dict[str, str]
    shell_events: tuple[str, ...]
    helper_events: tuple[str, ...]
    helper_fields: dict[str, str]
    helpers_in_folder: frozenset[str]
    hook_fallback: dict[str, str | None]
    blocked_says: str | None
    hook_entries: dict[str, list[tuple[str | None, str]]]
    hook_when: dict[str, tuple[str, str]]
    hook_what: dict[tuple[str, str], tuple[str, ...]]
    hook_note: dict[str, tuple[str, ...]]
    row_link: bool
    commands_copied: bool
    commands_record: str
    resume_args: tuple[str, ...]
    resume_mark: tuple[str, str] | None
    start_session_flag: str | None
    missing_says: str | None
    missing_title: str | None
    missing_command: str | None
    subagent_lookups: str
    deny_fields: (
        tuple[Literal["permissionDecision", "decision"], str, Literal["permissionDecisionReason", "reason"]] | None
    )
    writes_lists_unasked: bool

    def __init__(self, **fields: object) -> None:
        missing = [f for f in self.__slots__ if f not in fields]
        extra = [f for f in fields if f not in self.__slots__]
        if missing or extra:
            raise TypeError(f"agents.Profile: missing {missing}, unknown {extra}")
        for f in self.__slots__:
            setattr(self, f, fields[f])

    def trust_said(self) -> str:
        """Return the agent's trust steps as plain text, or an empty text when it has none.

        It's for text with no list (its skills, Terminal's setup).
        """
        if not self.trust_steps:
            return ""
        steps = " ".join(f"{i}. {s}." for i, s in enumerate(self.trust_steps, 1))
        return f"In {self.name}: {steps} Then send {self.name} a message."

    def page(self) -> dict[str, object]:
        """Return what the page knows of this agent, as JSON has it.

        tools/gen_agents.py writes it into web/app/agents.js.
        """
        got = {f: getattr(self, f) for f in PAGE_FIELDS}
        return {f: list(v) if isinstance(v, tuple) else v for f, v in got.items()}  # a tuple is a list in JSON


# The fields, in order:
#   id                kinds.AGENTS' word for it
#   name              what the page calls it ("Open in Cursor")
#   short             what a sentence calls it ("Answer Claude", "Cursor was turned away")
#   runs_in           where Shabash follows its chats (kinds.RUNS_IN): its terminal program, its Mac app (mac_app),
#                     an editor's panel that takes the prompt and the session it reopens (srv_terminal.open_terminal:
#                     the Claude Code extension's), its cloud (cloud)
#   cloud             what the page calls its cloud ("Open in Claude cloud"), None for an agent with none
#   logo              its logo as one <svg>: tools/gen_agents.py makes it the page's #i-ag-<id> (state.agentIcon)
#   home              its own folder (Claude Code's can be moved in Setup: flags.claude_dir)
#   hooks_file        the file Shabash's hooks go in, as Setup and Settings show it; "" for Other agent, whose own hooks
#                     the person asks it to connect
#   commands_dir      where it reads the person's own commands; None for Claude Code's, next to its settings
#                     (thread_cmd.commands_dir)
#   typed             what the person types before a command's name: "/" (/test), Codex's skills "$" ($shabash-test)
#   command_names     the names a thread command goes in under, "{}" its own, tried in order: the first one free is
#                     used, so a person's own /test leaves Shabash's as /thread-test; /thread only ever under the
#                     first (thread_cmd.list_command_names). Codex's are skills in a folder other agents read too
#                     (~/.agents/skills), so they carry Shabash's name and have no second try
#   command_word      what a sentence calls one of them: a "command", or Codex's "skill" (Setup's hooks step)
#   command_files     the files of one command, under commands_dir, "{}" its name: the first carries Shabash's mark
#                     and says whose the command is, the rest are written beside it (thread_cmd.convert_command
#                     gives them in this order); the first part of their path is what the name holds: a file, or a
# skill's folder
#   old_commands      the files, "{}" a command's name, where an older Shabash put this agent's commands and the agent
#                     no longer reads (Codex's custom prompts, removed in Codex 0.117): Remove takes out the ones with
#                     Shabash's mark (hooks_commands._thread_commands_uninstall)
#   reads_commands_of the other agents whose commands folder it also reads, typed its own way (Cursor reads
#                     ~/.agents/skills: cursor.com/docs/context/skills), so a typed one there is Shabash's too
#   program           the program Setup finds for it (programpaths.TOOLS)
#   get_from          where its program is got, for the screen that says it isn't found (AGENTS.md rule 8)
#   install_cmd       the Terminal command that installs its program, shown with a copy button on that screen, or None
#                     where its maker gives a page, not a command
#   trust_steps       what the person does to trust Shabash's hooks before the agent runs them, as numbered steps,
#                     for Setup, Settings, Threads, a row's drawer and its skills (trust_said); empty for an agent that
#                     runs them once they're added
#   install           what to install when its work can't open on this Mac, said on All work's card that asks for
#                     its program (macfix.find_tool_problems): Cursor's opens from its command line tool or its app
#   mac_app           its Mac app's name, found in /Applications or ~/Applications (onmac.mac_app), or None
#   app_says_here     its Mac app (mac_app) being in Applications means it's on this Mac (onmac.list_agent_paths): the
#                     Codex and Cursor apps; the Claude app isn't Claude Code
#   home_moves        its own folder can be moved in Setup, so it's the one Setup chose (common.claude_dir)
#   app_opens_work    its Mac app takes its work when its program isn't here (srv_launch.app_for_work): the Codex app,
#                     given the brief to paste; Claude's app is handed its session by claude itself, so it needs the
#                     program, and Cursor's editor is found as Cursor (srv_launch.HERE)
#   procs             its processes' names (agentprocs.read_agent_processes, agentio's twin)
#   headless          the start of the command that runs it with nobody at the keyboard (runs.py's playbooks)
#   own_switch        Shabash writes into its own files (Codex's, Cursor's), not Claude Code's (hooks_state.has_own_switch)
#   says_waiting      its hooks say when it waits on the person (Cursor's have no such event: cursor.com/docs/agent/hooks)
#   note_each_prompt  its prompt hook can add the to-do note to every message (Cursor's only at the chat's start)
#   followups         how many times in one chat a hook's answer can send it on, or None for no limit (Cursor's
#                     loop_count, agentio.may_carry_on)
#   names_chat        a new chat can be given the work's name as it opens (claude -n)
#   hook_format       the shape of its hooks' input and answers: "claude" for Claude Code's (Codex sends and reads the
#                     same: learn.chatgpt.com/docs/hooks), "cursor" for Cursor's own names and answers
#                     (cursor.com/docs/agent/hooks); agentio alone reads it
#   runs_claude_hooks it also runs the hooks in Claude Code's settings (Cursor's "third-party configs"; Grok's "Claude
#                     Code compatibility", and Cursor's hooks file too), so that copy steps aside for its own entry's,
#                     marked --<its id> (agentio.twin)
#   helper_file       where Shabash's helper (shabash_mcp.py), which saves its task and checklists, is set up; None for
#                     Claude Code, which writes their files itself (agentio.helper_ready)
#   turn_from_hooks   its hooks note each tool call of a turn for the Stop to read (turns.note_turn): its
#                     records aren't Claude Code's, whose transcript turn_facts reads
#   typed_from_hooks  its prompt hook keeps what the person typed, for the ask check (turns.typed): Cursor's
#                     transcript is written a while after the chat and timed to the minute (design_checks.TYPED)
#   stop_gives_last   its Stop hook is given the turn's last message (last_assistant_message); Cursor's only the
#                     transcript, which event_log.last_said reads
#   tells_passed      its hooks say whether a shell step passed or failed, so a check its agent ran has a result
#                     (threadview.list_tab_checks: where they can't, the check reads No result, never passed)
#   checks_unread     why its own record of a chat can't say whether a check passed, so the person's checks never hold its
#                     commits and merges (Cursor's, Grok Build's), or None where commitchecks.py reads it
#   archived_at_end   its transcript is copied into Shabash's archive as its session ends (session_end starts
#                     archive_one); Cursor's are copied after a Refresh (archive.keep_cursor), and no other agent's are
#   if_missing        who opens its work when its program isn't on this Mac (srv_launch.launch_one): itself (Claude
#                     Code's: srv_launch.claude_missing turned the request away first), another agent, or None
#                     (Continue says what's missing: srv_launch.MISSING_AGENT)
#   app_resumes       its Mac app can be handed a session to resume, when that's where you work (the Claude app)
#   reads_claude_skills  "/name" starts a repo's .claude skill or command in it (Codex doesn't look in .claude/, so a
#                     run's prompt points it at the file: runs.agent_prompt)
#   held_to_tools     a background run's declared tools (allowed_tools) bind it, as --allowedTools; the others' own
#                     sandbox is the limit (runs.build_command)
#   runs_checkout_guard Shabash's before-tool hook runs a Shabash checkout's own shared-checkout guard for it
#                     (before_tool.shared_checkout_answer): its hooks don't load the repo's .claude/settings.json
#   repo_files        the files of its own in a repo that a background run's yes covers (runs.COVERED_FILES, every
#                     agent's in kinds.AGENTS' order; Cursor reads AGENTS.md too, listed once, as Codex's)
#   repo_dirs         the same for folders (runs.COVERED_DIRS)
#   looked_for_first  its program's saved path is looked at before the history step's Allow (Claude Code's: it's the
#                     program Shabash itself runs; srv_agents.light_agents)
#   shows_line        its chat shows a hook's systemMessage to the person, where the teal ◆ Shabash line goes
#                     (shabash_line.add); Codex receives plain text, Claude Code receives terminal colours
#   says_compacted    its SessionStart says when it compacted, resumed or cleared a chat, so the standing rules go in
#                     full again (session_event.given_again); Shabash isn't told when Codex or Cursor compacts
#   settings_files    its own settings files in its folder, in the order it reads them: Claude Code's settings.json
#                     then settings.local.json (onmac.list_settings_files); Codex's config.toml and Cursor's
#                     cli-config.json, where Shabash's helper's save tools are approved
#   reader            the module that reads its history, whose what_it_reads(its folder) names every file it reads
#                     there, as patterns: what Setup's history step lists before Allow (srv_agents.what_it_reads)
#   version_field     a field only its hook events carry, which tells them apart (Cursor's cursor_version, Grok's
#                     hookEventName), or None
#   hook_events       its own hook event names, each as Claude Code's (agentio.normalize); its events carry them too
#   hook_tools        its own tool names, each as Claude Code's; an "mcp:" tool becomes "mcp__..." (agentio.normalize)
#   hook_fields       its events' own field names, each as Claude Code's (Grok's sessionId is session_id), where its
#                     events don't carry Claude Code's beside them (agentio.normalize)
#   shell_events      its own events that report a shell step on its own, read as Bash (agentio.normalize)
#   helper_events     its own events that report a helper agent about to start, read as Claude Code's Agent step, the
#                     event's fields its input (Cursor's subagentStart; agentio.normalize)
#   helper_fields     the fields of the step that starts a helper, each as Claude Code's Agent input names it (Cursor's
#                     task is prompt), where they differ (agentio.normalize)
#   helpers_in_folder its built-in helpers that can't change files, by the type it starts them by, which work in the
#                     session's own folder with no worktree of their own (before_tool._agent_folder)
#   hook_fallback     where its hooks carry a note at an event it lacks: the event named, or None when it can't be
#                     said (rulebook.event_for); "reviewer" None where it doesn't run Shabash's reviewer agent, and
#                     "reader" None where it doesn't run Shabash's plan reader (planread: nothing is recorded of one)
#   blocked_says      what /thread's line says about the prompt Shabash stopped, in its own words, or None to say it
#                     plainly (row_link.open_row)
#   hook_entries      Shabash's entries in its hooks file: its event -> [(matcher, script)], one entry per script, so
#                     Shabash's are easy to find and take out (hooks.install_hooks and its status)
#   hook_when         for an agent whose events have names of their own (Cursor's): its event -> (the name Claude Code's
#                     event goes by, when it fires in Setup's words), for the screens that show each entry before it's
#                     written (hooks_cursor.cursor_entries)
#   hook_what         what its entry (its event, script) does, where Claude Code's words for it (hooks_claude.WHAT) don't say
#                     it; hook_note the same for the checklist note (hooks_claude.NOTE), by its event
#   row_link          its settings carry Shabash's status line and /thread (hooks_commands.install_row_link)
#   commands_copied   its thread commands are the app's files copied as they are, not thread_cmd.convert_command's copy
#   commands_record   the key of its thread commands in the record of what Shabash added (hooks_state.ADDED)
#   resume_args       what follows its program to reopen a chat, "{}" the chat's ID (srv_launch.COMMAND)
#   resume_mark       the session record's field and value that say it reopens in a terminal (its CLI's chats), or
#                     None where the terminal or app it was seen in says (sessionroute.resume_place)
#   start_session_flag  the flag that starts a run with a session ID Shabash chose, or None (runs.with_session)
#   missing_says      what Continue says when its program isn't on this Mac, with missing_title and the command
#                     (missing_command) that finds it (rule 8; srv_launch.MISSING_AGENT); None where if_missing is
#                     itself (Claude Code's request is turned away first: srv_launch.claude_missing)
#   subagent_lookups  the part of the note on keeping a chat short (prompt_note.lookups_part) that sends broad searches
#                     and screenshot checks to its own subagents, in its words, or "" where it starts one only when the
#                     person asks (Codex: developers.openai.com/codex/subagents)
#   deny_fields       the keys of its own refusal beside Claude Code's (decision key, its word, reason key), or None
#                     where Claude Code's answer or Cursor's (hook_format) is all it reads (agentio.decide)
#   writes_lists_unasked  it writes the task's file under ~/.shabash without asking the person, so a chat without
#                     Shabash's tools is told to save a task there (chat_tools.without); Codex would ask each time
# each agent's file, in kinds.AGENTS' order: a new agent is its file here and its id there (test_agents checks they agree).
# A new agent is a new read and write on the person's Mac, so it needs the owner's yes (AGENTS.md rule 1)
FILES = (agent_claude, agent_codex, agent_cursor, agent_grok, agent_copilot, agent_goose, agent_opencode, agent_other)
PROFILES: dict[str, Profile] = {str(m.PROFILE["id"]): Profile(**m.PROFILE) for m in FILES}
# each agent's own reading of whether a shell step passed (its file's read_step_result), by its id
RAN: dict[str, Callable[[Mapping[str, object]], bool | None]] = {
    str(m.PROFILE["id"]): m.read_step_result for m in FILES
}

# what the page is given of each profile (the rest is the engine's and the hooks')
PAGE_FIELDS = (
    "id",
    "name",
    "short",
    "runs_in",
    "cloud",
    "hooks_file",
    "commands_dir",
    "typed",
    "command_names",
    "command_word",
    "reads_commands_of",
    "own_switch",
    "says_waiting",
    "checks_unread",
    "program",
    "get_from",
    "install_cmd",
    "trust_steps",
    "mac_app",
    "headless",
)


def get_profile(agent: str) -> Profile:
    """The profile of one of kinds.AGENTS; KeyError for any other word, which is a bug in the caller."""
    return PROFILES[agent]


def is_known_agent(agent: object) -> TypeGuard[Agent]:
    """Whether a word from outside names one of the agents Shabash knows.

    Those are kinds.AGENTS; the word comes from a request, a stored record or a hook's event.
    """
    return isinstance(agent, str) and agent in PROFILES


def find_agent(rec: Mapping[str, object] | None) -> str:
    """Return the agent a stored session, event line or run belongs to, Claude Code when it names none.

    It's the record's "agent" field, or Claude Code (STORED) when it has none, or a word with no profile (a newer
    build's agent; a damaged file): such work opens in Claude Code, as it did before the profiles.
    """
    a = (rec or {}).get("agent")
    return a if isinstance(a, str) and a in PROFILES else STORED


def read_step_result(e: Mapping[str, object]) -> bool | None:
    """Whether the shell step an agent's hook event reports passed, or None when the event doesn't say.

    It's as that agent's own file reads its hooks (each one's read_step_result). None is Codex's answer, or an
    interrupt's, and then nothing is recorded of it (check_runs).
    """
    return RAN[find_agent(e)](e)


def says_ran(agent: str) -> bool:
    """Whether this agent's hooks ever say whether a shell step passed.

    It's the profile's tells_passed: Claude Code's and Cursor's do, as tools/hook_probe.py showed, and OpenCode's,
    whose plugin hands on each shell step's exit code (docs/SETTINGS.md §4.9).

    Nothing is kept of a check's run for one that doesn't (Codex, Grok Build).
    """
    return get_profile(agent).tells_passed


def find_unsaid_reason(e: Mapping[str, object]) -> str | None:
    """Return why an event doesn't say how its step went, or None when the agent can do nothing about it.

    It's one of check_runs.WHY's names, for an event read_step_result says nothing of, and only Claude Code's has one
    (agent_claude.find_unsaid_reason).

    In Cursor a step whose end says nothing is a timeout, a denial or an interrupt, none of which the agent can run
    differently, and nothing Codex does makes its hooks say.
    """
    return agent_claude.find_unsaid_reason(e) if find_agent(e) == agent_claude.PROFILE["id"] else None


def make_agent_field(agent: str) -> dict[str, str]:
    """Return the field that names a record's agent, or nothing when it's Claude Code's.

    It's the "agent" field a record is written with: none for Claude Code's (STORED), so what's read back is the same.
    """
    return {} if agent == STORED else {"agent": agent}


def own_switch() -> tuple[str, ...]:
    """List the agents whose own files Shabash writes into.

    They're every agent but Claude Code (Codex and Cursor among them), in kinds.AGENTS' order.
    """
    return tuple(a for a in AGENTS if PROFILES[a].own_switch)


def name_agent(agent: str | None) -> str:
    """Return what a sentence calls an agent, such as Claude, Codex or Cursor."""
    return get_profile(agent or STORED).short


def name_record_agent(rec: Mapping[str, object] | None) -> str | None:
    """Return what a sentence calls the agent a stored record names, or None when it's Claude Code's.

    It's "Codex" or "Copilot", say. None is for a record with no field (Claude Code's) or a word this build doesn't
    know.
    """
    a = (rec or {}).get("agent")
    if not isinstance(a, str) or a == STORED:
        return None
    return name_agent(a) if is_known_agent(a) else None


def server_names() -> tuple[str, ...]:
    """List the name of each agent whose sessions Shabash can read from a server.

    Each is what a sentence calls it ("Codex", "Grok Build"), in the order of FROM_SERVERS, the agents a server's
    reader reads.
    """
    return tuple(get_profile(a).name for a in FROM_SERVERS)


def list_short_names() -> tuple[str, ...]:
    """Every agent's short name, in kinds.AGENTS' order, for words that start with one."""
    return tuple(name_agent(a) for a in AGENTS)


def list_agent_processes() -> tuple[str, ...]:
    """Every agent's processes' names, in kinds.AGENTS' order."""
    return tuple(p for a in AGENTS for p in PROFILES[a].procs)
