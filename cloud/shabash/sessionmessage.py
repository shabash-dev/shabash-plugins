"""Keep a message for a working session until its agent picks it up.

It's from the person, or from their orchestrator (orchestrators.py).

Shabash never types into the person's terminal (docs/decisions/sessions-run-in-their-own-window.md), so a message
written on a session's row waits in Shabash's own folder, and Shabash's hook adds it to what the agent reads after its
next tool step, or with the person's next prompt when that comes first. One file a session, named by the session's ID, in ~/.shabash/messages:

  <session>.json        waiting: {"text": the person's words, "at": when they pressed Send}. Send again replaces it.
                        One the repo's orchestrator sent (orchestrators.py) also has "by", its session's ID, and is only
                        kept where no message waits, so it never takes the place of the person's words.
  <session>.delivered   given: the same record, renamed there by the hook as it hands the words over
                        (take_message), so a message is given once, and a Send made meanwhile is a new waiting file
                        for the next step.
                        The session's next Stop or prompt deletes it (clear_given): the turn that read it is over.

A waiting message whose session stopped stays for the next prompt there, and the page says it wasn't delivered. Settings lists the folder under
What Shabash changes, with Remove (remove_all). A session's ID is a name of SESSION's shape, so a file can never be
written outside the folder.
"""

from __future__ import annotations

import datetime, os, re
import base, levers, own

TYPE_CHECKING = False  # typing.TYPE_CHECKING without importing typing (a hook's start-up time); mypy reads it as True
if TYPE_CHECKING:
    from typing import Literal

    from records_chats import SessionMessage

FOLDER = "messages"
WAITING, GIVEN = ".json", ".delivered"
# a session's ID as the agents give it (a UUID, Codex's, a cloud session's "codexcloud-…"): letters, digits, dot, dash
# and underscore, starting with a letter or digit, so no name climbs out of the folder or hides as a dot file
SESSION = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,159}")


class Waiting(ValueError):
    """An orchestrator's message wasn't kept: the session has one it hasn't read yet."""


def _message(rec: dict[str, object], state: Literal["sent", "delivered"]) -> SessionMessage | None:
    """Return a kept record as a message, or None when it has no words.

    It says who sent it when that wasn't the person."""
    text, at, by = rec.get("text"), rec.get("at"), rec.get("by")
    if not isinstance(text, str) or not text.strip():
        return None
    out: SessionMessage = {
        "text": text[: levers.MESSAGE_CHARS],
        "at": at if isinstance(at, str) else "",
        "state": state,
    }
    if isinstance(by, str) and by:
        out["by"] = by
    return out


def _folder(home: str) -> str:
    """The folder the messages are kept in."""
    return os.path.join(home, FOLDER)


def _file(home: str, sid: str, end: str) -> str | None:
    """A session's message file, or None for an ID of another shape, which Shabash never saved."""
    return os.path.join(_folder(home), sid + end) if SESSION.fullmatch(sid) else None


def _path(home: str, sid: str, end: str) -> str:
    path = _file(home, sid, end)
    if path is None:
        raise ValueError(f"not a session's ID: {sid!r}")
    return path


def save_message(home: str, sid: str, text: str, by: str = "") -> None:
    """Keep a message for a session.

    The person's takes the place of one still waiting there.

    by: the orchestrator's session ID, "" for the person. Its message is refused (Waiting) while another waits.

    ValueError for a session ID of another shape or words that are empty or past levers.MESSAGE_CHARS; OSError when
    it can't be written."""
    words = text.strip()
    if not words or len(words) > levers.MESSAGE_CHARS:
        raise ValueError(f"a message is 1 to {levers.MESSAGE_CHARS} characters")
    path = _path(home, sid, WAITING)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    at = datetime.datetime.now(datetime.timezone.utc).isoformat()
    # one writer at a time: an orchestrator that saw nothing waiting never writes over what the person sent meanwhile
    with own.held(os.path.join(home, FOLDER + ".lock"), levers.HOOK_FILE_WAIT_SECONDS):
        if by and own.is_path_there(path):
            raise Waiting("a message already waits for that session")
        own.write_json(path, {"text": words, "at": at, **({"by": by} if by else {})})


def remove_message(home: str, sid: str) -> bool:
    """Delete a session's waiting message, and say whether there was one.

    False when none waits: its agent may have just picked it up. The delete itself says which, so a hook that takes
    the message at the same moment is never answered as a removal."""
    try:
        os.remove(_path(home, sid, WAITING))
    except FileNotFoundError:
        return False
    return True


def take_message(home: str, sid: str) -> SessionMessage | None:
    """Return a session's waiting message as its agent is given it, or None when none waits.

    The file is renamed to its given name first: a rename is one step, so two hooks of one session never both give
    it, and the page's next Send makes a new waiting file. A record that can't be read is given as nothing."""
    src, dst = _file(home, sid, WAITING), _file(home, sid, GIVEN)
    if src is None or dst is None:
        return None  # no session ID of that shape was ever saved
    try:
        os.rename(src, dst)
    except FileNotFoundError:
        return None  # nothing waiting: the usual step
    return _message(own.read_dict(dst) or {}, "delivered")


def clear_given(home: str, sid: str) -> None:
    """Delete a session's given message once the turn that read it ends.

    Its turn has ended, or the person wrote again, so it's no longer news."""
    path = _file(home, sid, GIVEN)
    if path is not None:  # an ID of another shape was never saved
        base.remove_if_there(path, "sessionmessage.clear_given")


def read_all(home: str) -> dict[str, SessionMessage]:
    """Return each session's message by its ID: waiting, or given while its turn goes on.

    A session with both (a new Send after one was given) shows the waiting one."""
    out: dict[str, SessionMessage] = {}
    try:
        files = own.list_folder(_folder(home))
    except FileNotFoundError:
        return out  # none written yet
    for file in sorted(files, key=lambda f: f.endswith(WAITING)):  # given first, so a waiting one replaces it
        end = WAITING if file.endswith(WAITING) else GIVEN if file.endswith(GIVEN) else ""
        sid = file[: -len(end)] if end else ""
        if not SESSION.fullmatch(sid):
            continue  # a temp file mid-write, or not Shabash's
        rec = own.read_dict(os.path.join(_folder(home), file)) or {}
        message = _message(rec, "sent" if end == WAITING else "delivered")
        if message:
            out[sid] = message
    return out


def count_messages(home: str) -> int:
    """How many messages Shabash keeps, waiting or given, for Settings."""
    return len(read_all(home))


def remove_all(home: str) -> None:
    """Delete every message, waiting or given, and their folder: Settings' Remove.

    OSError when one can't be deleted, so the button never says it's done while a file stays."""
    try:
        files = own.list_folder(_folder(home))
    except FileNotFoundError:
        return  # nothing to remove
    for file in files:
        base.remove_if_there(os.path.join(_folder(home), file))
    os.rmdir(_folder(home))
