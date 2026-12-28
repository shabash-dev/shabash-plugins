"""Hold an orchestrator's call open until a session it completes needs it.

The call is wait_for_sessions (shabash_mcp.py).

An agent goes on by itself only while its turn lasts, and nothing starts its next one but the person. So the
orchestrator's turn waits inside a call to Shabash's helper: the call is answered when another session ends its turn,
asks the person something or closes, as the hooks write it down.

Nothing polls and there's no thread: the helper already waits on its agent's pipe (helper_input.read_messages), and
waits there on the hooks' files too, by the engine's waits.FileWatch. Its agent hears progress meanwhile, since agents
end a call they hear nothing from.

  find_news(...)  which other sessions stopped that the orchestrator wasn't told of, and whether any is still going
  Waits           the open calls of one helper, a session's one at a time
"""

from __future__ import annotations

import datetime, os, time

import base, lastheard, levers, orchestrators, own

TYPE_CHECKING = False  # the helper never loads typing: these names are for the type checker
if TYPE_CHECKING:
    from collections.abc import Callable, Collection, Mapping
    from typing import IO
    from orchestrators import Told
    from records_thread import LiveEvent
    from waits import FileWatch

    Reply = dict[str, object]  # one JSON-RPC message to the agent

# what the hooks write as a session goes on, stops or asks, as it ends, and as each window of it closes
HEARD_IN = ("events.jsonl", "ended.jsonl", "windows.jsonl")
CLOSED = "closed"  # how_stopped's word for a session whose last window closed
# a turn nothing was heard from in this long isn't waited for: the app stops calling it working then too
WORKING_FOR = datetime.timedelta(minutes=levers.HEARD_WORKING_MINUTES)


def reply(mid: object, text: str, failed: bool) -> Reply:
    """Return a tool call's answer, as MCP writes one."""
    return {"jsonrpc": "2.0", "id": mid, "result": {"content": [{"type": "text", "text": text}], "isError": failed}}


def file_watch() -> type[FileWatch] | None:
    """Return the engine's watch on a file, or None where this helper runs without the app's engine."""
    try:
        from waits import FileWatch  # lazy: optional
    except ImportError:  # the plugin's own copy has the hooks' files alone
        return None
    return FileWatch


def how_stopped(e: LiveEvent, unclosed: Collection[str]) -> str:
    """Say how a session stopped, or "" while its turn goes on. e is the last event heard from it.

    A turn in the cloud has no window here to close, so only its events say."""
    if e["sid"] not in unclosed and not lastheard.in_cloud(e["sid"]):
        return CLOSED
    return "" if lastheard.is_going(e) else str(e["event"])


def read_ends(home: str) -> dict[str, str]:
    """Return when each session last ended, as the hook that saw it end wrote it."""
    try:
        lines = own.read_lines(os.path.join(home, "ended.jsonl"))
    except FileNotFoundError:  # no session has ended yet
        return {}
    return {str(d.get("session_id")): str(d.get("ended_at") or "") for d in base.json_records(lines)}


def find_news(
    others: list[LiveEvent],
    unclosed: Collection[str],
    ends: Mapping[str, str],
    since: tuple[str, Told],
    now: datetime.datetime,
) -> tuple[Told, bool]:
    """Return the stops the orchestrator wasn't told of, and whether to wait for more.

    others is the last event of each other session in the repo, and ends when each one that closed did. since is when
    the orchestrator began and what it was told: what happened before it began is no news. A session is worth waiting for while its
    turn goes on or a question of its own waits, for as long as the app calls it working or asking. One whose turn ended is
    the person's to start again, whenever that is, unless it left background work running, whose end starts it again.
    """
    started, told = since
    news: Told = {}
    going = False
    for e in others:
        stopped = how_stopped(e, unclosed)
        at = max(e["at"], ends.get(e["sid"], "")) if stopped == CLOSED else e["at"]
        last_at, last = told.get(e["sid"], (started, ""))
        # nothing from before what was told last: a killed session's close has its last stop's own time, and comes after it
        if stopped and (at > last_at or (at == last_at and last not in (stopped, CLOSED))):
            news[e["sid"]] = (at, stopped)
        if stopped == CLOSED:
            continue
        age = now - datetime.datetime.fromisoformat(e["at"])
        if not stopped or e.get("job_left"):
            going = going or age < WORKING_FOR
        else:
            going = going or lastheard.waits_on_person(e, age) == "asking"
    return news, going


class _Wait:
    """One open call: what to look at when a file changes, and when to stop."""

    def __init__(self, mid: object, token: object, look: Callable[[], str | None], watches: list[FileWatch]) -> None:
        self.mid, self.token, self.look, self.watches = mid, token, look, watches
        self.held: IO[bytes] | None = None  # the record, which says to the app that this call is open
        self.beats = 0
        self.beat_at = time.monotonic() + levers.SESSION_WAIT_PROGRESS_SECONDS
        self.end = time.monotonic() + levers.SESSION_WAIT_MINUTES * 60

    def next_at(self) -> float:
        return self.end if self.token is None else min(self.end, self.beat_at)

    def close(self) -> None:
        for w in self.watches:
            w.close()
        if self.held:
            self.held.close()


class Waits:
    """The open calls of one helper, by the session that waits.

    send writes a message to the agent. A session has one at a time: a newer call answers the one before it, whose
    agent stopped listening or is asking again.
    """

    def __init__(self, send: Callable[[Reply], None]) -> None:
        self._send = send
        self._open: dict[str, _Wait] = {}

    def start(self, home: str, sid: str, mid: object, token: object, look: Callable[[], str | None]) -> Reply | None:
        """Answer a call now when there's something to say, else keep it open and return None.

        look returns what to answer, or None to go on waiting. It may raise ValueError or OSError, which is the answer.
        """
        watch = file_watch()
        if watch is None:
            raise ValueError("Waiting for sessions needs the Shabash app on this Mac")
        if sid in self._open:
            self._end(sid, "A newer call took this one's place, so there's nothing to do for this one.", False)
        watches: list[FileWatch] = []
        kept = _Wait(mid, token, look, watches)
        self._open[sid] = kept
        try:
            kept.held = orchestrators.hold_wait(home, sid)
            # its own record too, where a new selection is written; watched before the look, so nothing after it is missed
            for name in (*HEARD_IN, os.path.join(orchestrators.FOLDER, sid + ".jsonl")):
                watches.append(watch(os.path.join(home, name)))
        except OSError as e:
            return self._drop(sid, str(e), True)
        said = self._look(kept, ())
        return None if said is None else self._drop(sid, *said)

    def cancel(self, mid: object) -> None:
        """Forget a call its agent gave up on: it wants no answer, so what happens next stays news."""
        for sid in [s for s, w in self._open.items() if w.mid == mid]:
            self._open.pop(sid).close()

    def files(self) -> list[FileWatch]:
        """Return what the helper's loop waits on beside its agent, nothing while no call is open."""
        return [f for w in self._open.values() for f in w.watches]

    def seconds_left(self) -> float | None:
        """Return how long the loop may wait before progress or a call's end is due, or None with none open."""
        due = [w.next_at() for w in self._open.values()]
        return max(0.0, min(due) - time.monotonic()) if due else None

    def go_on(self, ready: Collection[object]) -> None:
        """Answer the calls there's news for, and tell the others' agents theirs are still open."""
        for sid, w in list(self._open.items()):
            heard = [f for f in w.watches if f in ready]
            said = self._look(w, heard) if heard else None
            if said is not None:
                self._end(sid, *said)
            elif time.monotonic() >= w.end:
                self._end(sid, NOTHING_YET, False)
            elif w.token is not None and time.monotonic() >= w.beat_at:
                w.beats += 1
                w.beat_at = time.monotonic() + levers.SESSION_WAIT_PROGRESS_SECONDS
                about: Reply = {"progressToken": w.token, "progress": w.beats}
                self._send({"jsonrpc": "2.0", "method": "notifications/progress", "params": about})

    def _look(self, w: _Wait, heard: Collection[FileWatch]) -> tuple[str, bool] | None:
        try:
            for f in heard:  # before the look, so nothing written after it is missed
                f.rearm()
            said = w.look()
        except (ValueError, OSError) as e:
            return str(e), True
        return None if said is None else (said, False)

    def _drop(self, sid: str, text: str, failed: bool) -> Reply:
        w = self._open.pop(sid)
        w.close()
        return reply(w.mid, text, failed)

    def _end(self, sid: str, text: str, failed: bool) -> None:
        self._send(self._drop(sid, text, failed))


NOTHING_YET = (
    f"No selected session has stopped in {levers.SESSION_WAIT_MINUTES} minutes. Read `threads`, and call this again "
    "only if one is still working."
)
NONE_WORKING = (
    "No selected session is working or asking the user something, so there's nothing to wait for. End your "
    "turn if no closed one is left to finish, and say which of the user's answers are left."
)
