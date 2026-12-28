"""Tell, from the hooks' event log, what each session did last and whether it waits on the person.

One set of rules for both who ask: the app's list of sessions (live.py), and the helper when an agent asks
about the repo's other sessions (plugin/hooks/shabash_mcp.py). The hooks carry a copy (made by mac/build.sh),
so of Shabash's this imports only kinds, levers and taskbox, which the hooks carry too.
"""

from __future__ import annotations

import datetime
import kinds, levers, taskbox

TYPE_CHECKING = False  # typing.TYPE_CHECKING without importing typing (a hook's start-up time); mypy reads it as True

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, MutableMapping
    from typing_extensions import TypeGuard  # typing's own from 3.10
    from records_thread import LiveEvent

# a question the agent asked (its Notification) is asking the person this long after it, and a turn that ended saying it
# needs them (Stop with needs) is waiting on them this long: past them, the session reads as idle
ASKING_FOR = datetime.timedelta(minutes=levers.ASKING_MINUTES)
NEEDS_YOU_FOR = datetime.timedelta(days=levers.WAITING_DAYS)
# a session nothing was heard from in this long is left out
HEARD_FOR = datetime.timedelta(days=levers.HEARD_DAYS)


def asks_person(e: LiveEvent) -> bool:
    """Whether a Notification's line is a question to the person."""
    return kinds.is_asking_notice(e.get("type"), e.get("msg"))


def waits_on_person(e: LiveEvent, age: datetime.timedelta) -> str | None:
    """Say how a session whose last event this is waits on the person, or None when it doesn't.

    It's "asking" at a question of its own, such as for permission, and "waiting" when its turn ended saying what it
    needs (`needs`). age is how long ago the event was: past ASKING_FOR and NEEDS_YOU_FOR it's neither.
    """
    event = kinds.logged_event(e)
    if event == "Notification" and asks_person(e) and age < ASKING_FOR:
        return "asking"
    if event == "Stop" and e.get("needs") and age < NEEDS_YOU_FOR:
        return "waiting"
    return None


def plus_seconds(at: str | None, secs: float) -> str:
    """The local time secs after at, written the same way; "" when at doesn't read as a time."""
    if not at:
        return ""  # no time: no time
    try:
        return (datetime.datetime.fromisoformat(at) + datetime.timedelta(seconds=secs)).isoformat(timespec="seconds")
    except (TypeError, ValueError):
        return ""  # a time that doesn't read: no time


def fold_events(
    recs: Iterable[object], out: MutableMapping[str, LiveEvent], join: Callable[[LiveEvent, LiveEvent], LiveEvent]
) -> None:
    """Put into out each session's last event that says something of it, by session ID.

    recs is the event log's records, in order. join makes what's kept of an event and the one kept before it for the
    session ({} for its first), so each reader carries on what it needs.
    """
    for got in _without_day_chats([e for e in recs if is_line(e)]):
        e = got.copy()  # changed by join; the reader's parsed copy is kept for its next call
        event = kinds.logged_event(e)  # read once: nothing below changes it
        if event in ("Task", "Pushed"):
            # the agent naming its task (marks.py), or its push or PR (for GitHub's side, live.hook_lines): neither
            # says whether it's working
            continue
        prev: LiveEvent = out.get(e["sid"]) or {}
        if event == "SessionStart" and prev:
            continue  # Cursor says its chat started after the prompt that started it
        # the permission prompt right after a gate's reason (written by the guard in older builds) says
        # less than the reason did (but knows the window)
        if (
            event == "Notification"
            and prev.get("type") == "gate"
            and e.get("type") != "gate"
            and (e.get("at") or "") <= plus_seconds(prev.get("at"), 120)
        ):
            prev["tty"] = prev.get("tty") or e.get("tty")
            continue
        # a notice that asks nothing (a finished turn left idle, a sign-in done) says nothing new of the session: it never
        # buries what a turn asked, or that one is running
        if event == "Notification" and not asks_person(e) and prev:
            continue
        out[e["sid"]] = join(e, prev)


def is_going(e: LiveEvent) -> bool:
    """Whether a turn had started in a session that Shabash hasn't heard end."""
    return e.get("event") in ("UserPromptSubmit", "Resumed") or bool(e.get("going"))


def in_cloud(sid: str) -> bool:
    """Whether a session runs in the cloud, so none of its hooks run on this Mac.

    Its ID says so: cloudinbox.local_sid makes Claude Code's, an older version made Codex's, and no session on the
    Mac has one that starts like either.
    """
    return sid.startswith(("cloud-", "codexcloud-"))


def is_line(e: object) -> TypeGuard[LiveEvent]:
    """Whether a line of the event log is one a session's state can be read from.

    It's a line of events.jsonl or windows.jsonl that is an object naming its session. Today's hooks write only a text
    ID, folder and transcript (agentio.normalize drops any other), so a line with another kind is a damaged one, or from
    a build before that check. Each value the readers look up, compare or open is checked here: a line where one is
    another kind is no session's.
    """
    if not isinstance(e, dict):
        return False
    sid, pid = e.get("sid"), e.get("pid")
    if not isinstance(sid, str) or not sid or not (pid is None or isinstance(pid, int)):
        return False
    for k in ("at", "cwd", "transcript", "tty"):  # a loop, not all(): this runs for every line of the log
        v = e.get(k)
        if v is not None and not isinstance(v, str):
            return False
    return True


def _without_day_chats(recs: list[LiveEvent]) -> list[LiveEvent]:
    """Leave out the event lines of Start of day's sessions.

    They're never a row or an open window of work.

    A chat is one by its first prompt (taskbox.day_chat), or by the "day" mark the hook puts on its lines, which still
    holds once that first prompt has rotated out of the file.
    """
    seen, day = set[str](), set[str]()
    for e in recs:
        sid = e["sid"]
        if e.get("day") or (
            kinds.logged_event(e) == "UserPromptSubmit" and sid not in seen and taskbox.day_chat(e.get("prompt"))
        ):
            day.add(sid)
        seen.add(sid)
    return [e for e in recs if e["sid"] not in day] if day else recs
