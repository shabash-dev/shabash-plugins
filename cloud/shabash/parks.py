"""Keep the parks and closes a session asks for, and hand its closes to the app when the turn ends.

A parked thread is filed back under Not started, by a mark kept at once. A close is kept until the turn ends
and then handed to the app.

Part of the session-event hook (session_event.py).
"""

from __future__ import annotations

import os, json  # datetime and subprocess load where they're used: after most tool calls neither is needed
import agentio, base, own  # the hooks' shared modules, most of them copies of the engine's
from chatmerge_gate import CHAT_DECISIONS  # <session>-<ns>.json each: a decision a chat asked for, waiting for the app
import chat_marks  # the prompt hook's other parts (session_event.py)
import kinds  # the hook events' names

TYPE_CHECKING = False  # never true when it runs: the hook starts on every prompt, so typing isn't loaded
if TYPE_CHECKING:
    from collections.abc import Mapping

    import datetime

    from records_settings import DecisionChange
    from records_session import TookMark
    from session_types import ChatPlace


# Parking and closing from a chat: a park asked in the chat files the task back with its data kept, and a close asked
# there closes it in Shabash. Claude
# writes the task's name and a line `park` or `close` to the mailbox. Park files it back under Not started at once,
# its thread, to-do list and chats kept (park_later). Close is kept for the session until the turn ends, then handed
# to the app, which takes it as the row's own Close (srv_done.take_chat_decisions)
PARKING = "parking"  # <session>.json: a close asked this turn, not yet handed to the app


def park_later(home: str, sid: str, said: TookMark, w: ChatPlace | None) -> TookMark | None:
    """File a task back as a todo, with the day it comes back when one was given.

    The task goes back under Not started, as `up next` files work (backlog.filed_items), with its thread's id so
    Start there carries on the same thread, its list and chats, and the day it comes back as its `after`.

    The chat goes back to the task before it, if any (resume_after_ask), and never offers the parked one as next
    (waiting_here). It gives the mark, with "parked" for the note to Claude, or None in a folder Shabash doesn't
    know or for a chat with no thread to park.
    """
    tid = asked_thread(home, sid, said) if w and sid else None
    if not tid:
        return None
    before = [x for x in chat_marks.session_tasks(home, sid) if x[1] != tid]
    keep: TookMark = {"task": said["task"], "id": tid}
    if said.get("until"):
        keep["after"] = said["until"]
    keep = {**keep, "asked": True, "parked": True}
    if before:
        keep["back"] = list(before[-1])
    rec: TookMark = {**chat_marks.keep_mark(home, sid, keep), "parked": "park"}
    if said.get("until"):
        rec["until"] = said["until"]
    return rec


def close_mark(home: str, sid: str, said: TookMark, w: ChatPlace | None) -> TookMark | None:
    """Keep a close the session asked for until its turn ends, or return None when none can be kept.

    It waits for the turn's end (flush_parks), since closed any earlier, Claude's reply after it would count as
    new activity and bring the row straight back (work.js workLive).

    It gives {task, id, company, parked} for the note to Claude, or None in a folder Shabash doesn't know (w:
    where(), the folder's place) or for a chat with no thread to close.
    """
    tid = asked_thread(home, sid, said) if w and sid else None
    if not w or not tid:
        return None
    rec: TookMark = {
        "task": said["task"],
        "id": tid,
        "company": w.project["key"],
        "parked": "close",
    }
    d = os.path.join(home, PARKING)
    os.makedirs(d, exist_ok=True)
    # one read, change and write under the folder's lock: two closes asked by parallel tool calls in one turn run
    # this in two hooks at once, and each kept only its own close when both read before either wrote
    with _held(home):
        # every close asked this turn is kept, each thread once: one file holding one close would lose all but the last
        recs: list[Mapping[str, object]] = [r for r in pending_closes(home, sid) if r.get("id") != rec["id"]]
        recs.append(rec)
        own.write_json(os.path.join(d, sid + ".json"), recs)  # its own temp file: two writers never share one
    return rec


def _held(home: str) -> own.held:
    """Return the parking folder's lock, held while a session's closes are read and changed or handed over.

    It sits beside the folder (parking.lock), so the folder holds only closes waiting, and one that can't be written
    to still lets a stuck close be said."""
    import levers

    return own.held(os.path.join(home, PARKING + ".lock"), levers.HOOK_FILE_WAIT_SECONDS)


def pending_closes(home: str, sid: str) -> list[dict[str, object]]:
    """List the closes this session asked for this turn that the app hasn't been handed, oldest first.

    A file from before the list (one close, a dict) reads as a list of one; [] when there's none or it doesn't parse.
    """
    try:
        with own.open_text(os.path.join(home, PARKING, sid + ".json")) as fh:
            got = json.load(fh)
    except (OSError, ValueError):  # none asked (the usual case), or one cut off mid-write: nothing pending
        return []
    got = [got] if isinstance(got, dict) else got
    return [r for r in got if isinstance(r, dict)] if isinstance(got, list) else []


def asked_thread(home: str, sid: str, said: TookMark) -> str | None:
    """Return the ID of the task a park or close asks about, or None when there's none.

    It's the one its `id:` names, else the chat's current thread (the one the note says it's on).

    Never found by the name Claude wrote.
    """
    tid = chat_marks.thread_of(said.get("id"))
    if tid:
        return tid
    now = chat_marks.current_task(home, sid)
    return now.thread_id if now else None


def close_changes(rec: Mapping[str, object], now: datetime.datetime) -> list[DecisionChange]:
    """Return the decisions that close a task, the same ones the row's own Close button writes.

    They're made from rec, close_mark's record, as render.js workVerb makes Close's: the row dropped and its
    thread archived. The decision's time is now, an aware datetime.
    """
    at, label = now.isoformat(timespec="seconds"), str(rec.get("task") or "")[:200]
    tid = str(rec["id"])  # close_mark's thread id: flush_parks hands on only a close whose id and company are text
    return [
        {"kind": "work", "id": f"w:{rec['company']}|thread:{tid}", "state": "dropped", "label": label, "at": at},
        {"kind": "threads", "id": tid, "state": "archived", "label": label, "at": at},
    ]


def flush_parks(home: str, sid: str) -> None:
    """Hand the closes asked for this turn to the app, once the turn is over.

    It's done at the next message when no turn end was heard. They go in one file in CHAT_DECISIONS, timed now,
    after the turn's last word.

    Written whole and then moved in, so the app never reads half of one.
    """
    import datetime, time

    p = os.path.join(home, PARKING, sid + ".json")
    if not own.is_path_there(p):
        return  # none asked: the usual case, and no lock taken. A close kept after this look waits for the next turn end
    # the read and the remove under the lock close_mark holds: a close kept between them was removed unhanded
    with _held(home):
        # a close as close_mark writes it, its thread and company named by text: one of another shape is no close
        recs = [r for r in pending_closes(home, sid) if r.get("id") and r.get("company") and _named(r)]
        base.remove_if_there(p, "parks.flush_parks")
    if not recs:
        return
    now = datetime.datetime.now().astimezone()
    changes = [c for r in recs for c in close_changes(r, now)]
    d = os.path.join(home, CHAT_DECISIONS)
    os.makedirs(d, exist_ok=True)
    own.write_json(os.path.join(d, f"{sid}-{time.time_ns()}.json"), {"changes": changes})  # its own temp file


def _named(r: Mapping[str, object]) -> bool:
    return isinstance(r.get("id"), str) and isinstance(r.get("company"), str)


def hand_over(kind: str, home: str, sid: str) -> None:
    """Hand the app the closes a turn asked for, when it ends or at the next message.

    The next message is for when no turn end was heard.
    """
    if kind not in (kinds.STOP, kinds.PROMPT) or not sid:
        return
    with agentio.traced("session_event park"):
        flush_parks(home, sid)


def parked(home: str, sid: str, tid: str | None) -> bool:
    """Whether this session parked a task, or the task is closed.

    Parked means the thread tid was filed back, and not marked as the chat's task since. Closed means asked this
    turn and waiting for the app, or decided. Either way keep_going never sends Claude on with its steps, even
    straight after a park.
    """
    if not tid:
        return False
    for m in reversed(chat_marks.session_marks(home, sid)):
        if chat_marks.thread_of(m.get("id")) == tid:
            if m.get("parked"):
                return True
            break  # marked as the chat's task since it was parked, or never parked here
    return ended(home, sid, tid)


def ended(home: str, sid: str, tid: str | None) -> bool:
    """Whether a task is closed, or this session asked to close it.

    The thread tid is then over, unlike a park, which can mean "not now". So keep_going carries the chat on to
    the work it filed, and a closed thread never leaves filed work waiting.
    """
    if not tid:
        return False
    return any(r.get("id") == tid for r in pending_closes(home, sid)) or closed(home, tid)


def closed(home: str, tid: str) -> bool:
    """Whether the person closed a task.

    It's chatmerge_gate.is_thread_closed for the thread tid: the one rule the merge gate reads too.
    """
    import chatmerge_gate

    return chatmerge_gate.is_thread_closed(home, tid)
