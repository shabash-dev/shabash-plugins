"""Whether a session has Shabash's tools, and what it's told when it may have none.

An agent asks the helper for its tools once, as it starts it, and in a folder the person didn't tick it's given none
(shabash_mcp._offered). Such a chat can still become Shabash's: it moves into a ticked repo, or its folder is ticked
while it's open. Nothing an agent sends with an event says which tools its chat has, so a chat that hasn't shown it
has them may have none: what Shabash tells it is true either way (without), and a hold that asks for a tool lets it
through (lets_by).

Two things show it, each by the session it names. Claude Code says that a chat started (began), and one started in a
ticked folder was given them: until that chat is opened again, maybe elsewhere. And a call (called), for as long as the
helper that took it runs: that's the chat's own, and the chat opened again has a new one. Kept in
~/.shabash/chat-tools/<session>.jsonl, as the steps held there are (fixcheck.change).
"""

from __future__ import annotations

import os
import agentio, agents, flags, whose_chat  # the hooks' shared modules, copies of the engine's where it has one

TYPE_CHECKING = False
if TYPE_CHECKING:
    from session_types import Event

KIND = "chat-tools"
# the agents that start the helper in the folder their chat is in, so a chat can be given none (shabash_mcp._folder_here;
# Codex: rmcp-client's stdio_server_launcher.rs, with no cwd in its entry). Cursor, Grok Build and Copilot say nowhere
# which folder they start it in, and always get them
STARTS_HERE = ("claude", "codex")
BEGAN = "began"


def began(e: Event) -> None:
    """Record whether a starting session was given Shabash's tools.

    It's for Claude Code's SessionStart.

    A new chat in a folder that's ticked (asked as shabash_mcp._offered asks it, by the folder alone) was given the
    tools. One resumed or cleared may be in the process of another, so it has yet to show them; a compacted one is as
    it was.
    """
    import fixcheck

    if e.get("source") == "compact":
        return
    cwd = e.get("cwd")
    given = bool(e.get("source") == "startup" and cwd and whose_chat.first([cwd]))
    fixcheck.change(
        flags.find_data_home(),
        KIND,
        agentio.session_id(e),
        lambda was: [k for k in was if k != BEGAN] + [BEGAN] * given,
    )


def called(sid: str) -> None:
    """The helper took a call from this chat: it has the tools while this helper runs."""
    import fixcheck

    here = f"pid {os.getpid()}"
    fixcheck.change(
        flags.find_data_home(),
        KIND,
        sid,
        lambda was: [*(k for k in was if not k.startswith("pid ") or k == here), here],
    )


def may_lack(e: Event) -> bool:
    """Whether this event's session may have none of Shabash's tools.

    That's one that can be given none, and that hasn't shown since it was opened that it has them. A cloud chat ran on
    another machine, with a helper of its own.
    """
    import event_log, fixcheck

    if e.get("cloud") is True or agentio.profile(e).id not in STARTS_HERE:
        return False
    shown = fixcheck.marks(flags.find_data_home(), KIND, agentio.session_id(e))
    pids = [k[4:] for k in shown if k.startswith("pid ")]
    return BEGAN not in shown and not any(event_log.alive(int(p), mine=True) for p in pids if p.isdigit())


# added to a refusal that names a tool
AGAIN = " If this chat doesn't have that tool, make the same step again: it goes through."


def lets_by(e: Event, tid: str, call: str, step: str = "") -> bool:
    """Whether a held step goes through because the session may not have the tool it was told to use.

    The step is held for thread tid until the agent makes this call. What goes through is the same step (step: what it
    changes) made again, and from then on every step held for that call. Two steps sent together are each held.
    """
    import fixcheck, hashlib

    let = f"let {tid} {call}"
    held = f"held {tid} {call} {hashlib.sha1(step.encode('utf-8', 'surrogateescape')).hexdigest()[:16]}"
    through: list[bool] = []

    def made(was: list[str]) -> list[str]:
        through[:] = [let in was or held in was]
        return [*was, let if held in was else held] if let not in was else was

    fixcheck.change(flags.find_data_home(), KIND, agentio.session_id(e), made)
    return through[0]


def without(agent: str, box: str, lines: str) -> str:
    """Write what a session is told to do if it doesn't have the tool that names a task.

    It's said where `save_task` is named: the tool comes first, then the way that agent has without it. Claude Code
    writes the task's file (box, with these lines). Codex would ask the person before each write there, so it has no
    other way.
    """
    if (p := agents.PROFILES.get(agent)) and p.writes_lists_unasked:
        return (
            f" If this chat doesn't have `save_task`, write the name as the first line of `{box}` with the Write tool "
            f"instead, {lines}. Where Shabash names another tool it doesn't have, go on without it."
        )
    return (
        " If this chat doesn't have that tool, don't look for it: go on without it, and without any other tool Shabash "
        "names."
    )
