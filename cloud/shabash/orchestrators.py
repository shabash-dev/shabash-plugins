"""The sessions started as a repo's orchestrator, and what each completes and needs.

An orchestrator is a session the person starts to get the sessions they select in one repo finished. The launch's mark
says so, and openedchats.claim_session starts its record here when its first prompt claims that mark: one file a
session, ~/.shabash/orchestrators/<session>.jsonl, whose first line is the role:

  {"project": the repo's company key, "at": when it started, "selected": the IDs of the sessions it completes}

A role line again is the person's Continue, which goes on in the same session. Each line after adds to the record, so
nothing is ever deleted and two calls at once both stay:

  {"selected": session IDs, "at"}                            the person changed which sessions it completes
  {"saw": the "at" of a change}                              wait_for_sessions told it of that change
  {"need": the need's ID, "at", "text", "session", "task"}   a need, or the same one in new words
  {"need": the need's ID, "answered": when}                  the person answered it: it's struck off and kept
  {"messaged": a session's ID, "task", "at"}                 a message it sent, without its words
  {"read": a session's ID, "task", "at"}                     a linked session's chat it read, without its words
  {"told": a session's ID, "heard", "state"}                 how and when a session stopped, as wait_for_sessions said

A session has the role only by this file, never by its name or its words, and only the last one started in a repo has it.

  start_role(home, sid, leads)   give a session the role
  select_sessions(home, sid, ..) change which sessions it completes
  list_selected(home, sid)       the sessions it completes
  find_change(home, sid)         the change to them it wasn't told of yet, by its time
  note_saw(home, sid, at)        note that it was told of that change
  find_project(home, sid)        the company whose sessions it directs, or None for any other session
  save_needs(home, sid, changes) add needs, or change them by ID
  note_message(home, sid, ...)   note a message it sent
  note_read(home, sid, ...)      note a chat it read
  note_told(home, sid, told)     note which sessions' stops it was told of
  read_told(home, sid)           when it started, and the last stop it was told of for each session
  hold_wait(home, sid)           hold its record while a call of wait_for_sessions is open
  is_waiting(home, sid)          whether a call is
  read_all(home)                 each repo's orchestrator, by session ID: the last one started there
  count_lists(home)              how many lists are kept, for Settings
  remove_all(home)               delete every list and role: Settings' Remove

The hooks carry a byte copy of this file, so it uses only the standard library and their shared modules.
"""

from __future__ import annotations

import datetime, json, os, re
import base, levers, own

TYPE_CHECKING = False  # true only for a type checker: the import below is for hints
if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping
    from typing import IO
    from records_chats import Leads, NeedChange, OrchestratorNeed, OrchestratorRecord

    Told = dict[str, tuple[str, str]]  # by session: when it stopped, and how (session_wait.how_stopped)

FOLDER = "orchestrators"  # in the data home: one file a session
NAMED = re.compile(r"([A-Za-z0-9-]{1,160})\.jsonl")


def _now() -> str:
    return datetime.datetime.now(datetime.timezone.utc).isoformat()


def _add(home: str, sid: str, *records: Mapping[str, object]) -> None:
    """Add records to a session's file, in one write.

    ValueError for no usable session ID, OSError when it can't be written."""
    path = own.session_file(home, FOLDER, sid)
    if not path:
        raise ValueError("no session ID to keep an orchestrator by")
    base.append_log_bytes(path, "".join(json.dumps(r) + "\n" for r in records).encode())


def start_role(home: str, sid: str, leads: Leads) -> None:
    """Give a session the role, for one company's repo and the sessions the person selected there."""
    _add(home, sid, {"project": leads["project"], "at": _now(), "selected": leads["selected"]})


def select_sessions(home: str, sid: str, selected: list[str]) -> None:
    """Change which sessions an orchestrator completes to exactly these, by ID."""
    _add(home, sid, {"selected": selected, "at": _now()})


def list_selected(home: str, sid: str) -> list[str]:
    """Return the IDs of the sessions an orchestrator completes, none for a session that isn't one.

    As the hooks name a session's files (agentio.session_id): OpenCode's and Goose's own IDs have a "_"."""
    found = read_all(home).get(sid)
    return [re.sub(r"[^A-Za-z0-9-]", "", s)[:80] for s in found["selected"]] if found else []


def _read_record(home: str, sid: str) -> Iterable[Mapping[str, object]]:
    """Read each line of an orchestrator's record, oldest first."""
    return base.json_records(own.read_lines(os.path.join(home, FOLDER, sid + ".jsonl")))


def find_change(home: str, sid: str) -> str:
    """Return when the person last changed the selection, or "" once the orchestrator was told.

    The sessions it was started with aren't a change: it reads those first."""
    changed = ""
    for x in _read_record(home, sid):
        if "project" in x or x.get("saw") == changed:
            changed = ""
        elif "selected" in x:
            changed = str(x["at"])
    return changed


def note_saw(home: str, sid: str, at: str) -> None:
    """Note that an orchestrator was told of the change made then, so one made since is still news."""
    _add(home, sid, {"saw": at})


def hold_wait(home: str, sid: str) -> IO[bytes]:
    """Hold an orchestrator's record while its wait is open: closing what this returns lets go.

    macOS lets go by itself when the helper ends, however it ends, so a wait never outlives it. OSError when there's
    no record. Adding to the record takes no lock (base.append_log_bytes), so nothing waits for this one."""
    import fcntl  # lazy: start-up

    fh = own.open_bytes(os.path.join(home, FOLDER, sid + ".jsonl"))
    fcntl.flock(fh, fcntl.LOCK_SH)  # held against is_waiting alone, for as long as its look takes
    return fh


def is_waiting(home: str, sid: str) -> bool:
    """Whether a helper holds a session's wait open now. No other session has a record to hold.

    One look at a time, by a lock on the records' folder that ends with the look: two at once would each find the
    other's lock on the record and take it for a wait."""
    import fcntl  # lazy: start-up

    folder = os.path.join(home, FOLDER)
    try:
        looks = own.os_open(folder, os.O_RDONLY)
    except FileNotFoundError:
        return False
    try:
        fcntl.flock(looks, fcntl.LOCK_EX)
        with own.open_bytes(os.path.join(folder, sid + ".jsonl")) as fh:
            fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except FileNotFoundError:
        return False
    except BlockingIOError:
        return True
    finally:
        os.close(looks)
    return False


def _read(path: str) -> tuple[str, OrchestratorRecord] | None:
    """Return when an orchestrator started, and the orchestrator as its file's lines add up.

    None when the file isn't there or names no company."""
    try:
        lines = own.read_lines(path)
    except FileNotFoundError:
        return None
    project = started = ""
    selected: list[str] = []
    needs: dict[str, OrchestratorNeed] = {}
    for x in base.json_records(lines):
        given = {k: v for k, v in x.items() if isinstance(v, str)}
        if "project" in given:
            project, started = given["project"], given.get("at", "")
        if isinstance(ids := x.get("selected"), list):
            selected = [s for s in ids if isinstance(s, str)]
        nid = given.get("need")
        if nid is None:
            continue
        was = needs.get(nid)
        if "text" in given:
            needs[nid] = {
                "id": nid,
                "text": given["text"],
                "session": given.get("session", was["session"] if was else ""),
                "task": given.get("task", was["task"] if was else ""),
                "at": was["at"] if was else given.get("at", ""),
                "answered": was["answered"] if was else "",
            }
        elif was and not was["answered"]:
            was["answered"] = given.get("answered", "")
    return (started, {"project": project, "selected": selected, "needs": list(needs.values())}) if project else None


def read_all(home: str) -> dict[str, OrchestratorRecord]:
    """Return each repo's orchestrator, by its session's ID.

    The last one started in a repo is its only one. Two can be started before either is heard from, and an old one's
    session can be opened again, so the role is settled here, where everything reads it: an earlier one is an ordinary
    session from then on, and its list stays until Settings' Remove."""
    last: dict[str, tuple[str, str, OrchestratorRecord]] = {}
    for sid, path in _files(home):
        found = _read(path)
        if not found:
            continue
        started, role = found
        was = last.get(role["project"])
        if was is None or (started, sid) > was[:2]:
            last[role["project"]] = (started, sid, role)
    return {sid: role for _, sid, role in last.values()}


def _files(home: str) -> list[tuple[str, str]]:
    """List every list kept, as its session's ID and its path."""
    return own.list_named_files(os.path.join(home, FOLDER), NAMED)


def count_lists(home: str) -> int:
    """How many lists Shabash keeps, an earlier orchestrator's too, for Settings."""
    return len(_files(home))


def find_project(home: str, sid: str) -> str | None:
    """Return the key of the company whose sessions this one directs.

    None when it isn't its repo's orchestrator."""
    found = read_all(home).get(sid)
    return found["project"] if found else None


def list_needs(home: str, sid: str) -> list[OrchestratorNeed]:
    """Return what an orchestrator needs from the person, oldest first, the answered ones too."""
    found = read_all(home).get(sid)
    return found["needs"] if found else []


def save_needs(home: str, sid: str, changes: list[NeedChange]) -> None:
    """Add needs, put them in new words or strike them off: all of them once every one is checked.

    One put in new words with no task keeps the task and session it had. ValueError, with nothing saved, for words past
    levers.NEED_CHARS, an ID this orchestrator never saved, new words for a need already answered, or a change that
    says nothing. OSError when they can't be written, which a full disk can do partway."""
    known = {n["id"]: bool(n["answered"]) for n in list_needs(home, sid)}
    now = _now()
    records: list[dict[str, str]] = []
    for x in changes:
        need, words, answered = x.get("id", ""), x.get("text", "").strip(), x.get("answered") is True
        if not words and not (need and answered):
            raise ValueError("each need gives `text`, or the `id` of one with `answered` true. Nothing was saved")
        if len(words) > levers.NEED_CHARS:
            raise ValueError(f"a need is 1 to {levers.NEED_CHARS} characters. Nothing was saved")
        if need and need not in known:
            raise ValueError(f"no need has the ID {need!r}. Nothing was saved")
        if words and known.get(need):
            raise ValueError(f"need {need!r} is answered: add the new question without an `id`. Nothing was saved")
        nid = need or os.urandom(4).hex()
        if words:
            about = {"session": x.get("session", ""), "task": x["task"]} if x.get("task") else {}
            records.append({"need": nid, "at": now, "text": words, **about})
        if answered:
            records.append({"need": nid, "answered": now})
            known[nid] = True
    _add(home, sid, *records)


def note_message(home: str, sid: str, to: str, task: str) -> None:
    """Note that an orchestrator sent a session a message, by ID and time, never its words."""
    _add(home, sid, {"messaged": to, "task": task, "at": _now()})


def note_read(home: str, sid: str, chat: str, task: str) -> None:
    """Note that an orchestrator read a session's chat, by ID and time, never its words."""
    _add(home, sid, {"read": chat, "task": task, "at": _now()})


def note_told(home: str, sid: str, told: Told) -> None:
    """Note the stops an orchestrator was told of, so none is told twice, by a helper started again either."""
    _add(home, sid, *({"told": other, "heard": at, "state": state} for other, (at, state) in told.items()))


def read_told(home: str, sid: str) -> tuple[str, Told]:
    """Return when an orchestrator started, and the last stop it was told of for each session.

    The start is written as the event log writes a time: the Mac's own, to the second. FileNotFoundError when it has no record."""
    started, told = "", {}
    for x in _read_record(home, sid):
        if "project" in x:
            began = datetime.datetime.fromisoformat(str(x["at"])).astimezone()
            started = began.replace(tzinfo=None).isoformat(timespec="seconds")
        elif "told" in x:
            told[str(x["told"])] = (str(x["heard"]), str(x["state"]))
    return started, told


def remove_all(home: str) -> None:
    """Delete every orchestrator's list, and with it the role: Settings' Remove.

    A session still open goes on as an ordinary one. The folder stays, since Finder can leave a file of its own there.
    OSError when a list can't be deleted."""
    for _, path in _files(home):
        base.remove_if_there(path)
