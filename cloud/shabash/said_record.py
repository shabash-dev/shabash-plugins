"""Keep when the person last wrote in each session, which the app sorts and closes sessions by.

One record a session, in said/<session>, changed under its own lock (change) as turns.note_said settles it, and taken
away at the session's end (forget_said).

Part of the session-event hook (session_event.py). It imports none of the hooks that read transcripts, so they can all
use it.
"""

from __future__ import annotations

import os
import own  # the hooks' shared files and locks, a copy of the engine's

TYPE_CHECKING = False  # never true when it runs: the hook starts on every prompt, so typing isn't loaded
if TYPE_CHECKING:
    from session_types import Callable

SAID = "said"  # the folder of the records, one a session


def change(home: str, sid: str, to: Callable[[dict[str, object]], dict[str, object]]) -> None:
    """Rewrite a session's record from the one kept, holding the record's lock only while it does.

    `to` makes the new record from the one kept. The lock is held only for this read, change and write, so `to`
    reads nothing slow: a long turn's transcript read under it made the session's other hooks wait past their limit.
    """
    import levers

    p = os.path.join(home, SAID, sid)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with own.held(_lock(home, sid), levers.THREAD_LOG_WAIT_SECONDS):
        had = own.read_dict(p) or {}
        now = to(had)
        if now != had:
            own.write_json(p, now)


def kept(home: str, sid: str) -> dict[str, object]:
    """Return a session's record as it is now, or an empty one when none is kept."""
    return own.read_dict(os.path.join(home, SAID, sid)) or {}


def due_id() -> str:
    """A new prompt's own mark.

    Its own ID, so a read that began before this prompt can't take it for the one it settled.
    """
    return os.urandom(8).hex()


def _lock(home: str, sid: str) -> str:
    """The lock of a session's record: its own, so no other session's hooks wait on it.

    Hidden, so the app doesn't read it as a session's record."""
    return os.path.join(home, SAID, f".{sid}.lock")


def forget_said(home: str, sid: str) -> None:
    """Delete a session's record of when the person last wrote, and its lock, when the session ends.

    The app reads the record only for a session that hasn't ended (live._typed, before live._ended). A session resumed
    after its end is read again from its transcript at its next step or Stop, as one whose first prompt just came.
    """
    if not sid or os.path.basename(sid) != sid:
        return
    import levers

    own.remove_with_lock(_lock(home, sid), levers.THREAD_LOG_WAIT_SECONDS, os.path.join(home, SAID, sid))


def prune_said(home: str, days: float) -> None:
    """Delete the records no hook wrote for some days, each with its lock, as at a session's end.

    It's for sessions whose end never came (a crash, a closed laptop), and takes each as forget_said does. A lock file
    is never taken on its own age: it's made once and only locked after, so a session's lock stays while its record is
    kept, and goes under the lock.
    """
    import base, time

    try:
        names = own.list_folder(os.path.join(home, SAID))
    except FileNotFoundError:
        return  # nothing kept yet
    for sid in {n[1 : -len(".lock")] if n.startswith(".") and n.endswith(".lock") else n for n in names}:
        try:
            at = _written_at(home, sid)
            if at is not None and time.time() - at > days * 86400:
                forget_said(home, sid)
        except OSError:  # its lock stayed held too (TimeoutError) or a file couldn't go: the others still go
            base.log_failure("said_record.prune")


def _written_at(home: str, sid: str) -> float | None:
    """Return when a session's record was last written, or else when its lock was made.

    None when both are gone."""
    for p in (os.path.join(home, SAID, sid), _lock(home, sid)):
        try:
            return own.read_modified_time(p)
        except FileNotFoundError:
            continue  # not there: the lock's age stands for a record never written
    return None
