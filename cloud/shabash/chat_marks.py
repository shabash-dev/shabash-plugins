"""What a session keeps of the tasks it has been on and the work it filed for later.

These are its marks (marks/<session>.jsonl), with each thread by its ID.

Part of the session-event hook (session_event.py).
"""

from __future__ import annotations

import os  # datetime and subprocess load where they're used: after most tool calls neither is needed
from typing import NamedTuple  # the hooks that load this module have loaded typing already (gitplace)
import agentio, base, own, taskbox, threadid  # the hooks' shared modules, most of them copies of the engine's

TYPE_CHECKING = False  # never true when it runs: the hook starts on every prompt, so typing isn't loaded
if TYPE_CHECKING:
    from collections.abc import Mapping

    from typing_extensions import TypeGuard  # typing's own from 3.10

    from records_carried import ListFile
    from records_thread import Project
    from records_session import TookMark


def last_mark(home: str, sid: str) -> TookMark | None:
    """Return the session's last mark that names a task, or None with none.

    It has the task's id and the repos it named.
    """
    return taskbox.current_mark(session_marks(home, sid))


def thread_of(mid: object) -> str | None:
    """Return the task a mark is for, by the ID it carries, or None for a mark with none.

    An old ID is resolved to the new one.

    Never from the task's name: two threads may share a name.
    """
    tid = threadid.resolve_any_id(mid) if isinstance(mid, str) and mid else None
    return tid or None


class CurrentTask(NamedTuple):
    """The task a chat is on now, as its marks name it."""

    name: str
    thread_id: str | None  # None: a mark the hook couldn't place in a project


def current_task(home: str, sid: str | None) -> CurrentTask | None:
    """Return the task this session is on now, or None before it names one.

    It's the last it named (session_tasks).
    """
    tasks = session_tasks(home, sid) if sid else []
    return CurrentTask(*tasks[-1]) if tasks else None


def named_the_other_way(home: str, sid: str, task: str, way: str) -> str | None:
    """Return the session's task when it's only named again by the other way of naming one, else None.

    The task is named with no ID. A chat is told of two ways (chat_tools.without): "tool" after its file, or "file"
    after the tool, as its marks keep it. Only under the name just given, and never two by one way, which are two
    tasks: a name alone never joins one. A thread with no way kept (a mark from before they were) is never joined.
    """
    now = current_task(home, sid)
    if not now or not now.thread_id or now.name != task:
        return None
    ways = {m["way"] for m in session_marks(home, sid) if m.get("way") and thread_of(m.get("id")) == now.thread_id}
    return now.thread_id if ways and way not in ways else None


def thread_list(company: str, tid: str | None) -> ListFile | None:
    """Return a task's own checklist in the company, or None with no task or no checklist.

    It's found by the thread's ID (listread.find_list). listread loads only here, once a thread is asked about: it's
    slow to load on every prompt.
    """
    if not tid:
        return None
    import listread

    return listread.find_list(company, thread=tid)


def session_tasks(home: str, sid: str) -> list[tuple[str, str | None]]:
    """List the tasks this session has been on, least recent first.

    Each is (task, thread id or None), each thread once, under the name it was last given here. Work filed for later
    (an "asked" mark) isn't one until a later mark names it: the chat is on the task it went back to. A mark with no
    ID (one the hook couldn't place in a project) is its own entry: nothing says which other mark is the same work.
    """
    hit = _memo(home, sid)
    if hit.tasks is None:
        # one pass: a thread named again leaves its place and goes last; an entry with no ID keeps its own place
        out: dict[object, tuple[str, str | None]] = {}
        for i, m in enumerate(hit.marks):
            if not m.get("asked"):
                tid = thread_of(m.get("id"))
                out.pop(tid or i, None)
                out[tid or i] = (m["task"], tid)
        hit.tasks = list(out.values())
    return list(hit.tasks)


def chat_home(home: str, company: str, sid: str) -> str | None:
    """Return the session whose branch this session's work goes into.

    It's chatbranches.chat_home's answer, from the threads this chat has taken up here in the order it first took each
    up (its marks, oldest first): a chat opened to carry a thread on took that one up first, whatever it was renamed
    to since.
    """
    import chatbranches

    took = [thread_of(m.get("id")) for m in session_marks(home, sid) if not m.get("asked")]
    return chatbranches.chat_home(company, sid, [t for t in dict.fromkeys(took) if t])


def known_thread(home: str, sid: str | None, p: Project | None, tid: str) -> bool:
    """Whether an ID is one of a task Shabash has.

    That's one of the project's threads (the last refresh), one its to-do lists are filed under, one this chat has
    been on, or one the migration made (thread-ids.json). An ID Claude wrote that is none of these (a slug it made up,
    an ID cut short) names no thread.
    """
    if p and any(isinstance(t, dict) and t.get("id") == tid for t in p.get("threads") or []):
        return True
    if any(thread_of(m.get("id")) == tid for m in session_marks(home, sid)) if sid else False:
        return True
    if tid in set(threadid.old_to_new().values()):
        return True
    import kinds, listindex, listread  # loaded only when the cheaper answers above found nothing

    if p and (listindex.index_of(p["key"]).get(kinds.thread_key(tid)) or listread.find_list(p["key"], thread=tid)):
        return True  # its list, by the index or by its file's name (a list from before the index, or mid-migration)
    return listread.by_id(tid) is not None


def stamped(said: TookMark, t: int | None = None) -> TookMark:
    """Return a mark with the time it counts from.

    That's t, in ms (now), and that time to the second, as keep_mark keeps it; a mark stamped already keeps its own
    (the helper's typed save writes its `named` line at the time its mark is kept).
    """
    import datetime, time

    t = t or int(time.time() * 1000)
    return {"at": datetime.datetime.fromtimestamp(t / 1000).isoformat(timespec="seconds"), "t": t, **said}


def keep_mark(home: str, sid: str, said: TookMark, t: int | None = None) -> TookMark:
    """Save a session's mark with its time, and return it.

    said is the mark: its task, and its id, what the task before got done, its to-do list. It's kept in
    ~/.shabash/marks/<session>.jsonl, where Claude can't edit it. t: when it counts from, in ms (now); a mark stamped
    already keeps its own.
    """
    rec = stamped(said, t)
    if rec.get("asked") and not rec.get("parked"):
        import turns

        if turns.sent_turn(home, sid):  # filed in a turn a Stop send of Shabash's started (status_note.parked)
            rec["sent"] = True
    base.append_lines(os.path.join(home, "marks", sid + ".jsonl"), [rec])
    if isinstance(rec.get("id"), str):  # the chat took up (or filed) this thread, by its ID: the store says so at once
        import threadstore

        (threadstore.record_filed if rec.get("asked") else threadstore.record_taken)(home, sid, rec["id"])
    return rec


def jsonl(path: str) -> list[dict[str, object]]:
    """A JSON-lines file's records with a task, in order: its marks, or the commits stamped with one."""
    try:
        return [m for m in base.json_records(own.read_lines(path)) if isinstance(m.get("task"), str) and m["task"]]
    except OSError:  # none yet
        return []


def current_stamps(home: str) -> list[Mapping[str, object]]:
    """List the commits recorded for tasks, as they are now.

    They're those stamped in commit-marks.jsonl (rewrites.list_current_stamps), each with its task.
    """
    import commitmarks, rewrites

    return rewrites.list_current_stamps(
        m for m in commitmarks.read_stamps(home) if isinstance(m.get("task"), str) and m["task"]
    )


def _is_mark(m: dict[str, object]) -> TypeGuard[TookMark]:
    """Whether a line of a marks file is a mark, with a task named in it.

    It's a record as keep_mark writes it, whose task is non-empty text (jsonl keeps only those); its other fields are
    the hook's own and are trusted.
    """
    return isinstance(m.get("task"), str)


def session_marks(home: str, sid: str) -> list[TookMark]:
    """List this session's marks as kept, oldest first, each with its task's ID.

    The ID is the one it carries, or for a mark from before the hook kept IDs, the one Shabash gave it later
    (marks-ids.json, marks.give_ids), read only then. Each is named as taskbox.earlier_names names it, the engine's
    rule for a mark kept under one of Shabash's own lines.

    Read again only when a file they're made from changed, or another session's were read since (_memo); each caller
    gets its own copies.
    """
    return [m.copy() for m in _memo(home, sid).marks]


class _Marks:
    """A session's marks as last read, with what they were read from.

    Its tasks are kept too, once session_tasks asks for them.
    """

    __slots__ = ("key", "marks", "tasks")

    def __init__(self, key: tuple[object, ...], marks: list[TookMark]) -> None:
        self.key, self.marks = key, marks
        self.tasks: list[tuple[str, str | None]] | None = None


# the last session's marks as read, by (home, session): a prompt asks for them about ten times, and a mark written
# meanwhile (keep_mark appends) changes the marks file's size, so it's read again. One session only: the helper
# (shabash_mcp) lives for days and asks about many, and a hook run asks about one
_MEMO: tuple[tuple[str, str], _Marks] | None = None


def _memo(home: str, sid: str) -> _Marks:
    """Return a session's marks as kept, read again when their files changed or another session was read.

    Those are the marks file, the IDs Shabash gave old marks (marks-ids.json) and the map of old IDs to new
    (threadid.old_to_new, the same object until its file changes). sid may be as the agent gives it, as the event log
    has it: OpenCode's and Goose's have a "_", which the hooks leave out of a file's name.
    """
    sid = agentio.session_id({"session_id": sid})
    key = (
        own.file_state(os.path.join(home, "marks", sid + ".jsonl")),
        own.file_state(os.path.join(home, "marks-ids.json")),
        threadid.old_to_new(),  # the same object while its file is unchanged: compared by identity first
    )
    global _MEMO
    if _MEMO and _MEMO[0] == (home, sid) and _MEMO[1].key == key:
        return _MEMO[1]
    hit = _Marks(key, _read_marks(home, sid))
    _MEMO = ((home, sid), hit)
    return hit


def _read_marks(home: str, sid: str) -> list[TookMark]:
    """Read a session's marks from their files."""
    ms = [m for m in jsonl(os.path.join(home, "marks", sid + ".jsonl")) if _is_mark(m)]
    if not all(m.get("id") for m in ms):  # the usual case has them all: nothing more read
        given = threadid.read_given_ids(sid, home)

        def at(m: TookMark) -> str:
            return str(int(m["t"])) if isinstance(m.get("t"), (int, float)) else ""

        ms = [{**m, "id": given[at(m)]} if not m.get("id") and at(m) in given else m for m in ms]
    # one named by a line of Shabash's own keeps its thread's name: by the thread's ID as it is now (thread_of), as the
    # engine's reader asks it (marks.load_all), so a thread whose ID changed between two marks is still one thread
    for i, name in taskbox.earlier_names([{"id": thread_of(m.get("id")), "task": m["task"]} for m in ms]).items():
        ms[i]["task"] = name
    return ms


def waiting_here(home: str, sid: str) -> list[tuple[str, str]]:
    """List the work this session filed for later and hasn't started, oldest first.

    Each is (name, thread id), and it's started once this chat has marked it as its task since, by its thread's ID.
    Not work whose latest filing waits for a day still to come (`after:`), not work whose list is finished or put away
    (another task's commit may have finished it), and not work closed since this chat filed it (chatmerge_gate.let_go:
    filed again from another chat, it's that chat's to start; closed, it's never started again here). Filed work with
    no thread ID (made where Shabash knew no project) is left out: nothing but its name would say when it was started.
    """
    import datetime
    import parks, chatmerge_gate  # parks imports this module

    today = datetime.date.today().isoformat()
    last: dict[str, TookMark] = {}  # thread id -> its latest mark in this chat
    for m in session_marks(home, sid):
        tid = thread_of(m.get("id"))
        if tid:
            last[tid] = m
    out = [
        (str(m["task"]), tid)
        for tid, m in last.items()
        if m.get("asked") and not m.get("parked") and str(m.get("after") or "") <= today
    ]
    first: dict[
        str | None, int
    ] = {}  # thread id -> when this chat first filed it: oldest first, as the person asked for them
    for i, m in enumerate(session_marks(home, sid)):
        first.setdefault(thread_of(m.get("id")), i)
    out.sort(key=lambda x: first.get(x[1], 0))
    filed = {tid: float(last[tid].get("t") or 0) / 1000 for _, tid in out}
    over = chatmerge_gate.let_go(home, filed) | {r.get("id") for r in parks.pending_closes(home, sid)}
    return [x for x in out if x[1] not in over and not finished_here(x[1])]


def finished_here(mid: str | None) -> bool:
    """Whether a task's work is finished, as its row says, or its list is put away.

    Finished by the one rule the row and the merge gate use (listprogress.is_work_finished), so a list with only
    Shabash's own steps ticked, or with its doc's boxes open, isn't finished here while its row says it isn't ready.
    It's found by the thread's ID wherever the chat is now, so a chat in ~/.shabash/checklists is never offered a task
    another chat finished.
    mid: the task's mark's ID. False for a task with no thread.
    """
    import listprogress, listread

    tid = thread_of(mid)
    c = listread.by_id(tid) if tid else None
    if c is None:
        return False
    return bool(c.get("archived")) or listprogress.is_work_finished(c)
