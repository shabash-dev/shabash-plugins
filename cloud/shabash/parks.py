"""A chat's parks and closes: a thread filed back under Not started or closed, kept until the turn ends and then
handed to the app. Part of the prompt hook (session_event.py)."""

from __future__ import annotations

import os, json  # datetime and subprocess load where they're used: after most tool calls neither is needed
import agentio, base, own  # the hooks' shared modules, most of them copies of the engine's
from sessiongate import CHAT_DECISIONS  # <session>-<ns>.json each: a decision a chat asked for, waiting for the app
import chat_marks  # the prompt hook's other parts (session_event.py)

TYPE_CHECKING = False  # never true when it runs: the hook starts on every prompt, so typing isn't loaded
if TYPE_CHECKING:
    from collections.abc import Mapping

    import datetime

    from records import DecisionChange, TookMark
    from session_types import Place


# Parking and closing from a chat (Robin, 12 Oct: "since i asked u to park it, it should have in shabash gone to a
# closed state"; "you can start a task and then move it back to the backlog with retaining the data it has"). Claude
# writes the task's name and a line `park` or `close` to the mailbox. Park files it back under Not started at once,
# its thread, to-do list and chats kept (park_later). Close is kept for the session until the turn ends, then handed
# to the app, which takes it as the row's own Close (srv_terminal.take_chat_decisions)
PARKING = "parking"  # <session>.json: a close asked this turn, not yet handed to the app


def park_later(home: str, sid: str, said: TookMark, w: Place | None) -> TookMark | None:
    """Park: the task back under Not started, as `up next` files work (backlog.filed_items), with its thread's id so
    Start there carries on the same thread, its list and chats, and the day it comes back as its `after`. The chat
    goes back to the task before it, if any (resume_after_ask), and never offers the parked one as next (waiting_here).
    -> the mark, with "parked" for the note to Claude, or None in a folder Shabash doesn't know or for a chat with no
    thread to park."""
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


def close_mark(home: str, sid: str, said: TookMark, w: Place | None) -> TookMark | None:
    """Close: kept for this session until its turn ends (flush_parks), since closed any earlier, Claude's reply after
    it would count as new activity and bring the row straight back (work.js workLive). -> {task, id, company, parked}
    for the note to Claude, or None in a folder Shabash doesn't know (w: where(), the folder's place) or for a chat with
    no thread to close."""
    tid = asked_thread(home, sid, said) if w and sid else None
    if not w or not tid:
        return None
    rec: TookMark = {
        "task": said["task"],
        "id": tid,
        "company": w[0]["key"],
        "parked": "close",
    }
    # every close asked this turn is kept, each thread once: one file holding one close lost all but the last
    # (15 Oct: three closes in one turn, only the third applied)
    recs: list[Mapping[str, object]] = [r for r in pending_closes(home, sid) if r.get("id") != rec["id"]]
    recs.append(rec)
    d = os.path.join(home, PARKING)
    os.makedirs(d, exist_ok=True)
    tmp = os.path.join(d, f".{sid}.tmp")
    with open(tmp, "w") as fh:
        json.dump(recs, fh)
    os.replace(tmp, os.path.join(d, sid + ".json"))
    return rec


def pending_closes(home: str, sid: str) -> list[dict[str, object]]:
    """The closes this chat asked for this turn, not yet handed to the app, oldest first. A file from before the list
    (one close, a dict) reads as a list of one; [] when there's none or it doesn't parse."""
    try:
        with own.open_text(os.path.join(home, PARKING, sid + ".json")) as fh:
            got = json.load(fh)
    except (OSError, ValueError):  # none asked (the usual case), or one cut off mid-write: nothing pending
        return []
    got = [got] if isinstance(got, dict) else got
    return [r for r in got if isinstance(r, dict)] if isinstance(got, list) else []


def asked_thread(home: str, sid: str, said: TookMark) -> str | None:
    """The thread a park or close asks about: the one its `id:` names, else the chat's current thread (the one the note
    says it's on). Never found by the name Claude wrote."""
    tid = chat_marks.thread_of(said.get("id"))
    if tid:
        return tid
    now = chat_marks.current_task(home, sid)
    return now[1] if now else None


def close_changes(rec: Mapping[str, object], now: datetime.datetime) -> list[DecisionChange]:
    """A close (close_mark's record) as the row's own Close writes it (render.js workVerb): the row dropped and its
    thread archived. now: an aware datetime, the decision's time."""
    at, label = now.isoformat(timespec="seconds"), str(rec.get("task") or "")[:200]
    tid = str(rec["id"])  # close_mark's thread id: flush_parks hands on only a close whose id and company are text
    return [
        {"kind": "work", "id": f"w:{rec['company']}|thread:{tid}", "state": "dropped", "label": label, "at": at},
        {"kind": "threads", "id": tid, "state": "archived", "label": label, "at": at},
    ]


def flush_parks(home: str, sid: str) -> None:
    """The closes asked this turn, handed to the app once the turn is over (or at the next message, when no turn end was
    heard): one file in CHAT_DECISIONS, timed now, after the turn's last word. Written whole and then moved in, so the
    app never reads half of one."""
    import datetime, time

    # a close as close_mark writes it, its thread and company named by text: one of another shape is no close
    recs = [r for r in pending_closes(home, sid) if r.get("id") and r.get("company") and _named(r)]
    try:
        os.remove(os.path.join(home, PARKING, sid + ".json"))
    except FileNotFoundError:  # none asked: the usual case
        pass
    except OSError:
        base.log_failure("parks.flush_parks")  # anything else is a failure, said; the same fallback follows
    if not recs:
        return
    now = datetime.datetime.now().astimezone()
    changes = [c for r in recs for c in close_changes(r, now)]
    d = os.path.join(home, CHAT_DECISIONS)
    os.makedirs(d, exist_ok=True)
    tmp = os.path.join(d, f".{sid}.tmp")
    with open(tmp, "w") as fh:
        json.dump({"changes": changes}, fh)
    os.replace(tmp, os.path.join(d, f"{sid}-{time.time_ns()}.json"))


def _named(r: Mapping[str, object]) -> bool:
    return isinstance(r.get("id"), str) and isinstance(r.get("company"), str)


def hand_over(kind: str, home: str, sid: str) -> None:
    """At a turn's end (or the next message, when none was heard), the close it asked for goes to the app."""
    if kind not in ("Stop", "UserPromptSubmit") or not sid:
        return
    try:
        flush_parks(home, sid)
    except Exception:
        agentio.trace("session_event park")


def parked(home: str, sid: str, tid: str | None) -> bool:
    """Whether the thread tid was parked by this chat (filed back, and not marked as its task since), or closed (asked
    this turn, waiting for the app, or decided). keep_going never sends Claude on with its steps (12 Oct: it did,
    straight after Robin parked one)."""
    if not tid:
        return False
    for m in reversed(chat_marks.session_marks(home, sid)):
        if chat_marks.thread_of(m.get("id")) == tid:
            if m.get("parked"):
                return True
            break  # marked as the chat's task since it was parked, or never parked here
    return ended(home, sid, tid)


def ended(home: str, sid: str, tid: str | None) -> bool:
    """Whether the thread tid is closed, or a close of it was asked in this chat: over, unlike a park, which can mean
    "not now" (12 Oct). keep_going then carries the chat on to the work it filed (Robin, 29 Nov: a closed thread left
    filed work waiting until he asked why keep going hadn't gone on)."""
    if not tid:
        return False
    return any(r.get("id") == tid for r in pending_closes(home, sid)) or closed(home, tid)


def closed(home: str, tid: str) -> bool:
    """Whether the person closed the thread tid (sessiongate.closed: the one rule the merge gate reads too)."""
    import sessiongate

    return sessiongate.closed(home, tid)
