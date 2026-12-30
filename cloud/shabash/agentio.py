"""Let one set of hook scripts serve every agent, whatever shape its events and answers take.

Claude Code, Codex, Cursor and Grok Build call the same scripts with slightly different input.

Claude Code sends its own events (UserPromptSubmit, PreToolUse, Stop...). Codex sends the same names and fields, plus
turn_id, and its session files are under ~/.codex. Cursor runs Shabash's own entries in ~/.cursor/hooks.json, and the
hooks in ~/.claude/settings.json too ("third-party configs", on by default; that copy steps aside: twin()), with its
own names (beforeSubmitPrompt, preToolUse, stop...), no cwd (workspace_roots instead), and its own tool names (Shell,
Write, Read), as Cursor 3.22 sends them (cursor.com/docs/agent/hooks). Grok Build runs Shabash's own entries in
~/.grok/hooks/shabash.json (marked --grok), and the hooks in ~/.claude/settings.json and ~/.cursor/hooks.json too (its
"Claude Code compatibility" and "Cursor compatibility", on by default; those copies step aside: twin()). Its events
carry Claude Code's event name as hook_event_name, and the rest in camelCase (hookEventName, sessionId, toolName,
toolInput), its own tool names (run_terminal_command, read_file, search_replace), and no transcript_path; it reads
Claude Code's answers (hookSpecificOutput's permissionDecision, a Stop's decision "block"). That shape is its docs'
(docs.grok.com/build/features/hooks; github.com/xai-org/grok-build, docs/user-guide/10-hooks.md), not yet checked
against a real Grok event.

normalize() turns any of them into the Claude shape the scripts read, with "agent" added. The reply helpers write
each agent's answer: Claude's hookSpecificOutput; Codex's is the same except that it can't show an "ask" (it fails the
hook and runs the step), so an ask becomes a deny that says how to go ahead; Cursor reads Claude's shape from these
hooks and its own (permission, agent_message, additional_context), so both are sent. A Stop's send-on (carry_on) is
decision "block" for Claude Code and Codex, and followup_message for Cursor, which has no stop_hook_active: carried_on
reads its loop_count instead.

It also holds what every hook reads from its input the same way: the event (event()), the session id it names files by
(session_id()) and the step's input (tool_input()), how a hook writes down its own failure (trace()), and how it starts
work it leaves running in the background (background()).
"""

from __future__ import annotations

import os

import agents  # each agent's profile: standard library and kinds only, so every hook can pay for it
import own  # the data folder's files
import reads  # what this looks at and reads outside the data folder, and why (a copy of the engine's)
import kinds  # the hook events' names

TYPE_CHECKING = False  # every hook imports this module: typing is read by the type checker, never loaded
if TYPE_CHECKING:
    from records_thread import HookAnswer
    from session_types import Event
    from typing import Callable, Mapping

    from typing_extensions import TypeGuard  # typing's own from 3.10


# An event with none of Cursor's, Grok's or Codex's marks is Claude Code's own: its events don't say which agent sent
# them, and Shabash's hooks go in these agents only. A choice where a mark is missing: a Codex event with no turn_id whose
# transcript isn't under ~/.codex (a moved Codex home) is read as Claude Code's.
UNMARKED = "claude"


def from_server(e: Event) -> bool:
    """Whether an event comes from a session on a server, which the Mac hands on from its inbox.

    cloudinbox.hand_on hands it on, and Shabash's reader read it there.

    Taken whether or not that agent is ticked on this Mac: pasting the setup on that server is the person's yes to it.
    """
    return e.get("cloud") is True and e.get("agent") in agents.FROM_SERVERS


def agent_of(e: Event) -> str:
    """Return which agent called the hook, judged from the event and the mark on the hook's entry.

    It's "cursor", "grok", "codex" or "claude" (UNMARKED), or a server-only agent (agents.SERVER_ONLY).
    """
    # from the hook's own input only, its event and the entry's own mark: never the environment (rule 2)
    if from_server(e):
        # a server's chat the Mac hands on from its inbox, read there by Shabash's reader: one with no profile
        # (agents.SERVER_ONLY) the hooks treat as Claude Code's (profile), keeping the word
        return str(e["agent"])
    if _flag("other") in _args():
        # the command the person's own agent runs, which only the prompt Shabash gave them for it carries: first, since
        # that agent may copy another's event fields
        return "other"
    for a, p in agents.PROFILES.items():  # an agent whose events carry a field or names of its own (Cursor's, Grok's)
        if (p.version_field and p.version_field in e) or e.get("hook_event_name") in p.hook_events:
            return a
    # the mark on Shabash's own entry in the agent's hooks file (--cursor, --grok), after the event's own fields: Grok
    # also runs the entries in Cursor's hooks file, whose mark is Cursor's, and its event says it's Grok's
    marked = [a for a in agents.PROFILES if _flag(a) in _args()]
    if marked:
        return marked[0]
    tp = str(e.get("transcript_path") or "")
    codex_home = os.path.expanduser(agents.get_profile("codex").home)
    # Codex's events carry turn_id (its docs' common fields); PermissionRequest is Claude Code's event too, so its name
    # says nothing of the agent
    if "turn_id" in e or tp.startswith(codex_home + os.sep) or "/.codex/" in tp:
        return "codex"
    return UNMARKED


_CALLER: list[str] = []  # the agent of the event this process read last (normalize): a hook run handles one event


def caller() -> str:
    """Return the agent this hook runs for, as the last event read says it.

    It's the agent's profile id (one of kinds.AGENTS): the event's that normalize read last, Claude Code's before
    any (agents.find_agent).

    For notices (for_caller) and the writers of a thread's log that are never handed the event: a task's mark and its
    list (mark_box.log_named, todo_list) and the commits a newly named task claims (commit_stamps.claim_waiting). A
    writer with the event in hand names its agent from it (agents.find_agent).
    """
    return _CALLER[0] if _CALLER else agents.STORED


def for_caller(template: str) -> str:
    """Name the acting agent before inserting a person's task title or branch name."""
    return template.replace("Claude", agents.name_agent(caller()))


def calls_as(agent: str) -> None:
    """Set whose calls this process makes, for a program that reads no hook event.

    That's Shabash's helper, started for one agent (its `--agent`), which takes a task's mark with the hooks' own
    writers (caller).
    """
    _CALLER[:] = [agent]


def profile(e: Event) -> agents.Profile:
    """Return the profile of the agent an event is from.

    It's by the "agent" normalize added, or Claude Code's for an event with none (as its own events come, and
    stored ones: agents.find_agent).
    """
    return agents.get_profile(agents.find_agent(e))


def cursor_format(e: Event) -> bool:
    """Whether the event's agent speaks Cursor's hook format rather than Claude Code's.

    Cursor's has its own event names, answers and loop_count (cursor.com/docs/agent/hooks).
    """
    return profile(e).hook_format == "cursor"


def _flag(agent: str) -> str:
    """Return the mark Shabash's own entries carry in an agent's hooks file.

    It's --cursor, --grok (hooks.py writes them).
    """
    return "--" + agent


def _args() -> list[str]:
    """Return what this hook's entry gave it after the script's name.

    That's its mark, when it's one of Shabash's own (_flag).
    """
    import sys

    return sys.argv[1:]


def own_entry(e: Event) -> bool:
    """Whether this hook runs from Shabash's own entry in the agent's hooks file, not from a copy.

    hooks.py marks Cursor's with --cursor and Grok's with --grok. A copy is one that agent runs too: Claude
    Code's settings (Cursor and Grok run them) or Cursor's hooks file (Grok runs it).
    """
    return _flag(profile(e).id) in _args()


def event() -> Event | None:
    """Read this hook's event from its input, or None when there's nothing to act on.

    It's read from stdin and normalized. None when Shabash was deleted or is in the Trash (flags.app_gone: then
    every hook does nothing) or the input isn't JSON.

    Anything else that's JSON is normalize()'s answer ({} for a non-object).
    """
    import flags, json, sys

    if flags.app_gone():
        return None
    try:
        return normalize(json.load(sys.stdin))
    except ValueError:
        return None  # not JSON: no event, so the hook does nothing


def session_id(e: Mapping[str, object]) -> str:
    """Return the session's id in the form Shabash names files by.

    It names asking/<id> and marks/<id>.jsonl: letters, digits and "-", at most 80.
    """
    import re

    return re.sub(r"[^A-Za-z0-9-]", "", str(e.get("session_id") or ""))[:80]


def tool_input(e: Event) -> dict[str, object]:
    """Return what the step was given, or an empty dict when that isn't a dict."""
    given = e.get("tool_input")
    return given if isinstance(given, dict) else {}


def helper_call(e: Event) -> str | None:
    """Return the name of the Shabash helper's tool this step called, or None for any other step.

    Such as save_task or start_ask, by its name as the hooks get it once normalize has run: mcp__shabash__<tool>
    (Claude Code's and Codex's mcp__<server>__<tool>, Cursor's MCP:shabash:<tool>), or mcp__<tool> (Cursor's
    MCP:<tool>, which names no server: cursor.com/docs/agent/hooks). Another server's tool of the same name is not
    the helper's."""
    t = str(e.get("tool_name") or "")
    for head in ("mcp__shabash__", "mcp__"):
        name = t[len(head) :] if t.startswith(head) else ""
        if name and "__" not in name:
            return name
    return None


OUTSIDE: list[bool] = []  # not empty from an event's arrival (normalize) until whose_chat.ours says it's Shabash's


def trace(hook: str) -> None:
    """Write down a hook's failure, without ever getting in the session's way.

    It goes in ~/.shabash/hook-errors.log, kept small, and in a crash report waiting for the engine to send, when
    the person said yes to them (crashes.py writes it on this Mac only).

    Called from the hook's except block, so the traceback is the one being handled, or for a failure that raised
    nothing (GitHub didn't answer in time: commit_stamps.pr_head, row_link) with why in hook, its traceback then
    empty. In a chat Shabash isn't in, the log has where its own code failed and the error's type, never its words,
    which can hold the chat's folder, files or commands (OUTSIDE).
    """
    try:
        import base, flags

        base.append_error(flags.find_data_home(), hook, base.HOOK_LOG, words=not OUTSIDE)  # the one writer of both logs
    except Exception:  # not a shortcut: this is where failures are written down, and that must never fail its caller
        pass  # the log is a courtesy: a hook that can't write it still mustn't fail the session
    try:
        import crashes

        crashes.record_crash("hook")
    except Exception:  # not a shortcut: this is where failures are written down, and that must never fail its caller
        pass  # as the log: a crash report must never fail the session either


class _Traced:
    """traced's block: see traced."""

    __slots__ = ("hook",)

    def __init__(self, hook: str) -> None:
        self.hook = hook

    def __enter__(self) -> None:
        return None

    def __exit__(self, kind: type[BaseException] | None, error: BaseException | None, tb: object) -> bool:
        if kind is None or not issubclass(kind, Exception):
            return False  # finished, or an interrupt or exit: it goes on up
        trace(self.hook)
        return True


def traced(hook: str) -> _Traced:
    """Run a with block so it never gets in the way of the hook.

    `with agentio.traced(hook):` writes down an Exception the block raises under hook (trace), and the hook goes on
    after the block; an interrupt or exit goes on up. A with block, not a call,
    so the traceback written starts in the caller's own function, as an except block there would have it.
    Not a shortcut: a hook is never in the way, and this is where its failure is written down."""
    return _Traced(hook)


def background() -> list[str]:
    """Return how a command starts for work a hook leaves running after it returns.

    `taskpolicy -b` puts it on the efficiency cores, so the fan stays off; nothing on a Mac without taskpolicy.
    """
    return ["/usr/sbin/taskpolicy", "-b"] if reads.is_path_there("/usr/sbin/taskpolicy", "setup") else []


# each field a hook reads, by the type it must have (records_thread.HookEvent): another type is left out, as if it weren't sent
_FIELDS: dict[str, tuple[type, ...]] = {
    **dict.fromkeys(
        (
            "hook_event_name", "session_id", "transcript_path", "prompt", "prompt_id", "tool_name", "agent", "agent_id",
            "agent_type", "last_assistant_message", "source", "notification_type", "message", "status",
            "conversation_id", "command", "cursor_event", "cursor_tool", "at", "branch", "reason", "server",
            "permission_mode", "agent_transcript_path", "error",
        ),
        (str,),
    ),
    "cwd": (str, type(None)),
    "tool_input": (dict,),
    "workspace": (dict,),
    "workspace_roots": (list,),
    "background_tasks": (list,),
    "session_crons": (list,),
    "stop_hook_active": (bool,),
    "is_interrupt": (bool,),
    "answers_told": (bool,),
    "cloud": (bool,),
    "loop_count": (int,),
}  # fmt: skip


def _fits(k: str, v: object) -> bool:
    want = _FIELDS.get(k)
    return want is None or (isinstance(v, want) and not (bool not in want and isinstance(v, bool)))


def _is_event(d: dict[str, object]) -> TypeGuard[Event]:
    """Whether each field a hook reads holds a value of its expected type.

    The types are in _FIELDS.
    """
    return all(_fits(k, v) for k, v in d.items())


def pascal(name: str) -> str:
    """Write an event's name the way Claude Code does.

    Grok's "pre_tool_use" is "PreToolUse"; "PreToolUse" stays.
    """
    return "".join(w[:1].upper() + w[1:] for w in name.split("_"))


def normalize(raw: object) -> Event:
    """Turn any agent's event into the shape Claude Code sends.

    "agent" is added, and each field a hook reads is in its type (a field of another type is left out).

    Never raises: a hook must never get in a session's way.
    """
    OUTSIDE[:] = [True]
    if not isinstance(raw, dict):
        return {}
    sent = {k: v for k, v in raw.items() if isinstance(k, str) and _fits(k, v)}
    if not _is_event(sent):
        return {}  # never: sent holds only what fits
    named_as = agents.get_profile(
        agents.find_agent({"agent": agent_of(sent)})
    ).hook_fields  # Grok's camelCase, as Claude Code's
    both = {**{named_as[k]: v for k, v in sent.items() if k in named_as}, **sent}  # a field sent in both: its own
    if "hook_event_name" not in sent and isinstance(both.get("hook_event_name"), str):  # Grok's name alone
        both["hook_event_name"] = pascal(str(both["hook_event_name"]))
    kept = {k: v for k, v in both.items() if _fits(k, v)}
    if not _is_event(kept):
        return {}  # never: kept holds only what fits
    e = kept
    e["agent"] = agent_of(e)
    if e["agent"] == "other":
        e.pop("transcript_path", None)  # Setup says none of its files are read: no hook is given one to open
    _CALLER[:] = [agents.find_agent(e)]
    if not cursor_format(e):
        if cwd := e.get("cwd"):
            e["cwd"] = _spelled(cwd)
        t = e.get("tool_name")
        if t and profile(e).hook_tools:  # Grok's own tool names; an MCP tool is server__tool (its docs, matcher)
            mcp = t if t.startswith("mcp__") or "__" not in t else "mcp__" + t
            e["tool_name"] = profile(e).hook_tools.get(t, mcp)
        if e.get("tool_name") == "Agent" and profile(e).helper_fields:  # a helper's input, in Claude Code's names
            named_in = profile(e).helper_fields
            e["tool_input"] = {named_in.get(k, k): v for k, v in tool_input(e).items()}
        return _as_gh(e)
    named = e.get("hook_event_name") or ""
    e["cursor_event"] = named
    own = profile(e)
    e["hook_event_name"] = own.hook_events.get(named, named)
    inp = tool_input(e)
    if named in own.shell_events:  # a shell step reported on its own: as Bash
        e["tool_name"], inp = "Bash", {"command": e.get("command") or inp.get("command") or ""}
        e["tool_input"] = inp
    elif named in own.helper_events:  # a helper about to start, reported on its own: as Claude Code's Agent step
        sent_fields: Mapping[str, object] = e
        e["tool_name"], inp = "Agent", {to: sent_fields[k] for k, to in own.helper_fields.items() if k in e}
        e["tool_input"] = inp
    elif e.get("tool_name"):
        t = e["cursor_tool"] = str(e["tool_name"])  # Cursor's own name, what its matchers read (twin)
        e["tool_name"] = own.hook_tools.get(
            t, ("mcp__" + t[4:].replace(":", "__")) if t.lower().startswith("mcp:") else t
        )
    if "tool_output" in e and "tool_response" not in e:
        e["tool_response"] = e["tool_output"]
    roots = [r for r in e.get("workspace_roots") or [] if isinstance(r, str) and r]
    there = inp.get("cwd")
    cwd = e.get("cwd") or (there if isinstance(there, str) else None) or _root(roots)
    e["cwd"] = _spelled(cwd) if cwd else None
    sid = e.get("session_id") or e.get("conversation_id")
    if sid:
        e["session_id"] = sid
    else:
        e.pop("session_id", None)  # none, or empty: no session, as e.get says
    return _as_gh(e)


def _spelled(cwd: str) -> str:
    """Return the session's folder under the name the person ticked it by.

    flags.as_ticked finds it.
    """
    import flags

    return flags.as_ticked(cwd)


def _root(roots: list[str]) -> str | None:
    """Return the folder a Cursor session is in, of the ones its window has open.

    It's the first that makes the session Shabash's, else the first (whose_chat.first). None when none is open.
    """
    if len(roots) < 2:
        return roots[0] if roots else None
    import whose_chat

    return whose_chat.first(roots) or roots[0]


def _as_gh(e: Event) -> Event:
    """Read a PR step made through GitHub's API as the gh command it stands for.

    A PR opened, readied or merged with `gh api` is read so that every hook checks and records it as that command
    (restpr.py); a step that names no such call costs two string tests.
    """
    cmd = tool_input(e).get("command")
    if e.get("tool_name") != "Bash" or not isinstance(cmd, str) or "api" not in cmd or "pulls" not in cmd:
        return e
    import restpr

    return restpr.read_as_gh(e)


def context(e: Event, text: str) -> HookAnswer:
    """Return the answer that adds text to what the agent reads next.

    That's at a prompt, a session start or a tool's result: hookSpecificOutput's additionalContext for Claude
    Code and Codex (Codex adds it "as extra developer context": its hooks docs, PostToolUse), and
    additional_context for Cursor too (cursor.com/docs/agent/hooks, postToolUse).
    """
    import standing_rules  # a long rule said once a chat, then its short line

    return shaped_context(e, standing_rules.said_once(e, text))


def shaped_context(e: Event, text: str) -> HookAnswer:
    """Return context's answer with the text exactly as given, reading and writing no file."""
    ev = e.get("hook_event_name")
    out: HookAnswer = {"hookSpecificOutput": {"hookEventName": ev, "additionalContext": text}}
    if cursor_format(e):
        out["additional_context"] = text
    return out


def answered(e: Event) -> bool:
    """Whether Shabash answers this agent's hooks: it must be on, unless its session is off this Mac.

    On is flags.hooks_on, for every agent, whoever put the hooks in.

    IT's managed settings run them for a Claude Code turned off here, and Cursor runs the ones in
    ~/.claude/settings.json ticked or not: each is told nothing, and nothing it does is kept (rule 1).
    """
    import flags

    return _on(e, flags.hooks_on)


def refused(e: Event) -> bool:
    """Whether Shabash may refuse this agent's steps.

    It may wherever it answers the agent's hooks, and while the settings file can't be read (flags.refusals_on).
    """
    import flags

    return _on(e, flags.refusals_on)


def _on(e: Event, on: Callable[[str], bool]) -> bool:
    """Ask one of the on-or-off checks about the event's agent.

    It's on's answer; yes for a chat off this Mac, no for an agent Shabash doesn't know.
    """
    agent = e.get("agent")
    if from_server(e) or (e.get("cloud") is True and agent == "claude"):
        # a server's or a cloud session's chat (cloudinbox.hand_on): the person agreed by setting it up there, not by a
        # tick on this Mac
        return True
    # no known agent: input that isn't an object ({})
    return agents.is_known_agent(agent) and on(profile(e).id)


def block_prompt(e: Event, reason: str) -> HookAnswer:
    """Stop a prompt before the agent reads it, and show the person why.

    Claude Code and Codex read decision and reason (learn.chatgpt.com/docs/hooks); Cursor reads continue and
    user_message (cursor.com/docs/agent/hooks).
    """
    out: HookAnswer = {"decision": "block", "reason": reason}
    if cursor_format(e):
        out.update({"continue": False, "user_message": reason})
    return out


def followup_path(home: str, e: Event) -> str:
    """Return the file that says which of Cursor's next Stops ends a turn Shabash started.

    It holds the loop_count that Stop says when it ends the turn a send-on started (carry_on).
    """
    return os.path.join(home, "followup", session_id(e))


def carry_on(e: Event, home: str, text: str) -> HookAnswer:
    """Return the Stop hook's answer that sends the agent on, with text as what it reads next.

    Claude Code and Codex: decision "block" with text as its reason (Codex makes the reason its next prompt: its hooks
    docs, Stop). Cursor: followup_message, which it sends as the next message (cursor.com/docs/agent/hooks, stop); the
    loop_count its next Stop will say is kept, so carried_on knows that Stop ends the follow-up's turn.
    """
    import standing_rules  # a long rule said once a chat, then its short line

    text = standing_rules.said_once(e, text)
    if not cursor_format(e):
        return {"decision": "block", "reason": text}
    n = e.get("loop_count")
    os.makedirs(os.path.dirname(followup_path(home, e)), exist_ok=True)
    own.write_text(followup_path(home, e), str((n if isinstance(n, int) else 0) + 1))
    return {"followup_message": text}


def carried_on(e: Event, home: str) -> bool:
    """Whether this Stop ends a turn that one of Shabash's sends started.

    Keep going sends again only if that send did something (stop_sends.keep_going), and each other Stop sender
    keeps its own once-only rule.

    Claude Code and Codex say so (stop_hook_active). Cursor has no such field: its loop_count is the one carry_on
    kept. Read once: the kept count goes, whatever it said.
    """
    if not cursor_format(e):
        return bool(e.get("stop_hook_active"))
    try:
        with own.open_text(followup_path(home, e)) as fh:
            kept = fh.read().strip()
        os.remove(followup_path(home, e))
    except OSError:
        return False  # no send waiting on this chat: the usual case
    same: bool = kept == str(e.get("loop_count"))
    return same


def may_carry_on(e: Event) -> bool:
    """Whether the agent can be sent on from this Stop.

    Not from a Cursor turn the person stopped or that failed (its status says), and not from one past the
    follow-ups the agent allows Shabash's own entry: it would drop the send, and Shabash would wait on a turn
    that never comes.
    """
    # Cursor's cap (Profile.followups) is for an entry in ~/.cursor/hooks.json that sets no loop_limit (Shabash's sets
    # none); hooks it runs from ~/.claude/settings.json have none (cursor.com/docs/agent/hooks)
    cap, n = profile(e).followups, e.get("loop_count")
    capped = cap is not None and own_entry(e) and isinstance(n, int) and n >= cap
    return not capped and (not cursor_format(e) or e.get("status") == "completed")


def writes(e: Event) -> tuple[str, list[str] | None] | None:
    """Return a file-changing step's ID and the files it names, or None for any other step.

    The files are None for a shell step, which names none.
    """
    tool, step, inp = e.get("tool_name"), e.get("tool_use_id"), e.get("tool_input")
    if tool != "Bash" and tool not in EDITS:
        return None
    paths = edited_paths(tool, inp) if tool != "Bash" and isinstance(inp, dict) else None
    return (step if isinstance(step, str) else ""), paths


def edited_paths(tool: str, inp: Mapping[str, object]) -> list[str]:
    """List the files an edit tool changes, as its input names them.

    Codex edits through apply_patch, whose patch names each file ("*** Update File: path"); Cursor's own edit tools
    (StrReplace, Delete) may name the file as path.
    """
    import re

    if tool != "apply_patch":
        p = inp.get("file_path") or inp.get("notebook_path") or inp.get("path")
        return [p] if isinstance(p, str) and p else []
    found = re.findall(
        r"^\*\*\* (?:Add|Update|Delete) File: (.*\S|[^\S\n])\s*$|^\*\*\* Move to: (.*\S|[^\S\n])\s*$",
        str(inp.get("command") or ""),
        re.M,
    )
    return [a or b for a, b in found if a or b]


EDITS = (
    "Edit",
    "Write",
    "MultiEdit",
    "NotebookEdit",
    "apply_patch",
)  # every agent's edit tools, as normalize names them


def written(e: Event) -> list[str]:
    """List the files this step wrote, as absolute paths.

    They're an edit tool's (Codex's apply_patch names several), or the list Shabash's helper saved (its
    save_checklist tool, by path). [] for any other step.
    """
    tool, inp = str(e.get("tool_name") or ""), tool_input(e)
    if helper_call(e) == "save_checklist":
        tool = "Write"
    elif tool not in EDITS:
        return []
    cwd = str(e.get("cwd") or "")
    return [os.path.join(cwd, os.path.expanduser(p)) for p in edited_paths(tool, inp)]


def decide(e: Event, reason: str) -> HookAnswer:
    """Refuse a step before it runs, with the reason, in the answer shape its agent reads.

    It's Claude Code's shape and, for Cursor and Copilot CLI, their own beside it (Copilot reads
    permissionDecision at the top:
    docs.github.com/en/copilot/reference/copilot-cli-reference/cli-hooks-reference).
    """
    out: HookAnswer = {
        "hookSpecificOutput": {
            "hookEventName": kinds.PRE_TOOL,
            "permissionDecision": "deny",
            "permissionDecisionReason": reason,
        }
    }
    if cursor_format(e):
        out.update({"permission": "deny", "agent_message": reason, "user_message": reason})
    elif (p := agents.PROFILES.get(agent_of(e))) and p.deny_fields:  # a server-only agent's word has no profile
        decision, word, why = p.deny_fields
        out[decision], out[why] = word, reason
    return out


def twin(e: Event, script: str) -> bool:
    """Whether this call is a copy that should step aside, since Shabash's own entry covers the step.

    The agent is running a copy of this hook from another agent's file while Shabash's own entry in its own hooks
    file runs this script for this very step, so the step is seen once.

    Cursor runs the copy in ~/.claude/settings.json (it loads Claude Code's hooks too, and runs every source's); Grok
    Build runs that one and the one in ~/.cursor/hooks.json. The own entry is told by its mark (own_entry), and it
    covers the step when its matcher matches: for Cursor a regex over its own tool name (over the command for its
    shell step, whose own entry is beforeShellExecution's); for Grok only one that names the tool exactly as Grok
    does, whole (^read_file$, as agent_grok writes it), one of the MCP patterns Shabash writes there (server__tool, no
    Claude name in it), or none, so a copy never steps aside on a guess at how Grok reads a regex. script: the hook's
    name ("before_tool").
    """
    p = profile(e)
    if not p.runs_claude_hooks or own_entry(e):
        return False
    try:
        settings = reads.at(os.path.expanduser(p.hooks_file), "setup")
        if not settings.isfile():
            return False  # no hooks file: this copy is the only one, and nothing read
        with settings.open_text() as fh:
            hooks = __import__("json").load(fh)["hooks"]
        ev = e.get("cursor_event") if cursor_format(e) else e.get("hook_event_name")
        shell = ev == "preToolUse" and e.get("tool_name") == "Bash"  # Cursor's own event, checked before it runs
        where = [(w, hooks.get(w) or []) for w in [ev] + (["beforeShellExecution"] if shell else [])]
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return False  # no hooks file, or one that doesn't read: this copy is the only one
    import re  # the script with python3, or the app's compiled program by its name (~/.shabash/bin/session_event)

    named = re.compile(r"[/\\]" + re.escape(script) + r"(\.py)?[\"']?\s+--" + re.escape(p.id) + r"\s*$")
    tool = str((e.get("cursor_tool") if cursor_format(e) else e.get("tool_name")) or "")
    # the MCP patterns Shabash's own entries in Grok's file are written with (agent_grok, from agent_claude's mcp__ ones),
    # which Grok tests as written on the same server__tool name: each written out here, the set of them checked equal
    # to Grok's profile by test_agent_hooks, and one counts only where Grok's profile gives it to this script and event
    mine = {
        ".*merge_pull_request": re.compile(r"merge_pull_request"),  # the same, searched: a leading .* adds nothing
        "t3-code__pull_request_(create|update|merge)": re.compile(r"t3-code__pull_request_(create|update|merge)"),
        "github__create_pull_request": re.compile(r"github__create_pull_request"),
    }
    mcp = {m: mine[m] for m, s in p.hook_entries.get(str(ev), []) if m in mine and s == script + ".py"}

    def covers(x: object, w: object) -> bool:
        m = x.get("matcher") if isinstance(x, dict) else None
        if not cursor_format(e):  # Grok's: no matcher, the tool's own name whole, or an MCP pattern Shabash writes
            raw = str(e.get("toolName") or "")
            return m in (None, "") or m == "^" + raw + "$" or (m in mcp and bool(mcp[m].search(raw)))
        on = str(tool_input(e).get("command") or "") if w == "beforeShellExecution" else tool
        try:
            return m in (None, "", "*") or bool(re.search(str(m), on))
        except re.error:
            return False  # a matcher Python can't read: this copy runs, so the step is still seen

    def commands(x: dict[str, object]) -> list[str]:  # Cursor's entry is its command; Grok's holds a list of them
        inner = x.get("hooks")
        return [str(x.get("command") or "")] + [
            str(h.get("command") or "") for h in (inner if isinstance(inner, list) else []) if isinstance(h, dict)
        ]

    return any(
        isinstance(x, dict) and any(named.search(c) for c in commands(x)) and covers(x, w)
        for w, entries in where
        for x in (entries if isinstance(entries, list) else [])
    )


def heard(e: Event, script: str) -> bool:
    """Say whether script answers this event.

    It does when Shabash answers its agent's hooks (answered), the chat is one Shabash is in (whose_chat.ours, which keeps a failure's words out of the log until it says yes), and this run isn't the copy that
    steps aside for the agent's own entry (twin). Asked in that order, each only when the one before says yes."""
    import whose_chat

    return answered(e) and whose_chat.ours(e) and not twin(e, script)


def has_helper(agent: str) -> bool:
    """Whether Shabash's helper can be set up in this agent at all: never in one that gets only its hooks.

    One that can't (Goose, an agent Shabash doesn't list) keeps a task as a list it ticks itself. A recorded
    thread's list is ticked by the helper's calls alone, so its steps would never be done there.
    """

    return bool(agents.get_profile(agent).helper_file) or agents.get_profile(agent).save_form is not None


def helper_ready(agent: str, call: str | None = None) -> bool:
    """Whether Shabash's helper is set up in this agent, so it can save its work without asking.

    The helper is shabash_mcp.py, and what it saves is the agent's task and checklist.

    Never while the last install left a note that it stayed out (hooks.helper_notes: a `shabash` server of the
    person's own, a file that didn't read). For Claude Code, whose own program puts the helper in (no helper_file), by
    what the install kept: its saves went in at an install, a launch's included (hookperms.saves_now). call: also that
    this one save (one of its profile's saves) runs without asking, by the same record (agents.saves_shown): one
    this build added that no install has recorded yet asks first, and Settings says to press Update.
    """
    import flags, kinds

    kept = [
        own.read_dict(os.path.join(flags.find_data_home(), x)) or {} for x in (kinds.HOOKS_ADDED, kinds.HELPER_NOTES)
    ]
    if agent in kept[1]:
        return False
    if call is not None:
        entry = agents.save_entries(agent, (call,))
        if not entry or agents.saves_shown(agent, kept[0]).get(entry[0]) is None:
            return False
    f = agents.get_profile(agent).helper_file
    if not f:
        form = agents.get_profile(agent).save_form  # none for an agent with no helper (Goose): nothing it saves
        if form is None:
            return False
        saves = kept[0].get("saves")
        return isinstance(saves, dict) and any(str(r).startswith(form[0]) for r in saves)
    try:
        config = reads.at(os.path.expanduser(f), "setup")
        if not config.isfile():
            return False  # no config: the helper isn't set up, and nothing read
        with config.open_text() as fh:
            key = agents.get_profile(agent).servers_key
            if key:  # a JSON file's servers by name: Cursor's mcp.json, OpenCode's opencode.json
                return "shabash" in ((__import__("json").load(fh) or {}).get(key) or {})
            return "[mcp_servers.shabash]" in fh.read()  # Codex's config.toml
    except (OSError, ValueError, AttributeError):
        return False  # no config, or one that doesn't read: the helper isn't set up


def helper_here(e: Event, call: str | None = None) -> bool:
    """Whether Shabash's helper is set up in the agent this event is from.

    It's helper_ready's answer. This one chat may still have been given no tools (chat_tools.may_lack).
    """
    return helper_ready(profile(e).id, call)
