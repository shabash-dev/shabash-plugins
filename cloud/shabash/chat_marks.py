"""A chat's marks (marks/<session>.jsonl): the threads it has been on, by their IDs, and the work it filed for later.
Part of the session-event hook (session_event.py)."""

from __future__ import annotations

import os, json  # datetime and subprocess load where they're used: after most tool calls neither is needed
from typing import NamedTuple  # the hooks that load this module have loaded typing already (gitplace)
import own, taskbox, threadid  # the hooks' shared modules, most of them copies of the engine's

TYPE_CHECKING = False  # never true when it runs: the hook starts on every prompt, so typing isn't loaded
if TYPE_CHECKING:
    from collections.abc import Mapping

    from typing_extensions import TypeGuard  # typing's own from 3.10

    from records_carried import ListFile
    from records_thread import Project
    from records_session import TookMark


def last_mark(home: str, sid: str) -> TookMark | None:
    """The session's last mark that names a task (None with none): its id and the repos it named."""
    return next((m for m in reversed(session_marks(home, sid)) if not m.get("asked")), None)


def thread_of(mid: object) -> str | None:
    """A mark's thread, by the ID it carries (an old ID resolved to the new one), or None for a mark with none. Never
    from the task's name: two threads may share a name."""
    tid = threadid.resolve(mid) if isinstance(mid, str) and mid else None
    return tid or None


class CurrentTask(NamedTuple):
    """The task a chat is on now, as its marks name it."""

    name: str
    thread_id: str | None  # None: a mark the hook couldn't place in a project


def current_task(home: str, sid: str | None) -> CurrentTask | None:
    """The task this chat is on now: the last it named (session_tasks), or None before it names one."""
    tasks = session_tasks(home, sid) if sid else []
    return CurrentTask(*tasks[-1]) if tasks else None


def named_the_other_way(home: str, sid: str, task: str, way: str) -> str | None:
    """The thread this chat is on, when a task named with no ID is that one again, by the other of the two ways a chat
    is told of (chat_tools.without): "tool" after its file, or "file" after the tool, as its marks keep it. Only under
    the name just given, and never two by one way, which are two tasks: a name alone never joins one. A thread
    with no way kept (a mark from before they were) is never joined."""
    now = current_task(home, sid)
    if not now or not now.thread_id or now.name != task:
        return None
    ways = {m["way"] for m in session_marks(home, sid) if m.get("way") and thread_of(m.get("id")) == now.thread_id}
    return now.thread_id if ways and way not in ways else None


def thread_list(company: str, tid: str | None) -> ListFile | None:
    """A thread's own to-do list in the company (listread.find by its ID), or None with no thread or no list.
    checklist loads only here, once a thread is asked about: it's slow to load on every prompt."""
    if not tid:
        return None
    import listread

    return listread.find(company, thread=tid)


def session_tasks(home: str, sid: str) -> list[tuple[str, str | None]]:
    """[(task, thread id or None)] this session has been on, least recent first, each thread once, under the name it
    was last given here. Work filed for later (an "asked" mark) isn't one until a later mark names it: the chat is on
    the task it went back to. A mark with no ID (one the hook couldn't place in a project) is its own entry: nothing
    says which other mark is the same work."""
    out: list[tuple[str, str | None]] = []
    for m in session_marks(home, sid):
        if not m.get("asked"):
            tid = thread_of(m.get("id"))
            out = [x for x in out if not (tid and x[1] == tid)] + [(m["task"], tid)]
    return out


def chat_home(home: str, company: str, sid: str) -> str | None:
    """The chat whose branch this chat's work goes into (chatbranches.chat_home), from the threads it has taken up here in
    the order it first took each up (its marks, oldest first): a chat opened to carry a thread on took that one up
    first, whatever it was renamed to since."""
    import chatbranches

    took = [thread_of(m.get("id")) for m in session_marks(home, sid) if not m.get("asked")]
    return chatbranches.chat_home(company, sid, [t for t in dict.fromkeys(took) if t])


def known_thread(home: str, sid: str | None, p: Project | None, tid: str) -> bool:
    """Whether tid is a thread Shabash has: one of the project's threads (the last refresh), one its to-do lists are
    filed under, one this chat has been on, or one the migration made (thread-ids.json). An ID Claude wrote that is
    none of these (a slug it made up, an ID cut short) names no thread."""
    if p and any(isinstance(t, dict) and t.get("id") == tid for t in p.get("threads") or []):
        return True
    if any(thread_of(m.get("id")) == tid for m in session_marks(home, sid)) if sid else False:
        return True
    if tid in set(threadid.old_to_new().values()):
        return True
    import kinds, listindex, listread  # loaded only when the cheaper answers above found nothing

    if p and (listindex.index_of(p["key"]).get(kinds.thread_key(tid)) or listread.find(p["key"], thread=tid)):
        return True  # its list, by the index or by its file's name (a list from before the index, or mid-migration)
    return listread.by_id(tid) is not None


def stamped(said: TookMark, t: int | None = None) -> TookMark:
    """A mark with when it counts from: t, in ms (now), and that time to the second, as keep_mark keeps it; a mark
    stamped already keeps its own (the helper's typed save writes its `named` line at the time its mark is kept)."""
    import datetime, time

    t = t or int(time.time() * 1000)
    return {"at": datetime.datetime.fromtimestamp(t / 1000).isoformat(timespec="seconds"), "t": t, **said}


def keep_mark(home: str, sid: str, said: TookMark, t: int | None = None) -> TookMark:
    """A mark (said: its task, and its id, what the task before got done, its to-do list) kept with the time in
    ~/.shabash/marks/<session>.jsonl, where Claude can't edit it. t: when it counts from, in ms (now); a mark stamped
    already keeps its own. The mark."""
    rec = stamped(said, t)
    if rec.get("asked") and not rec.get("parked"):
        import turns

        if turns.sent_turn(home, sid):  # filed in a turn a Stop send of Shabash's started (status_note.parked)
            rec["sent"] = True
    d = os.path.join(home, "marks")
    os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, sid + ".jsonl"), "a") as fh:
        fh.write(json.dumps(rec) + "\n")
    if isinstance(rec.get("id"), str):  # the chat took up (or filed) this thread, by its ID: the store says so at once
        import threadstore

        (threadstore.filed if rec.get("asked") else threadstore.took)(home, sid, rec["id"])
    return rec


def jsonl(path: str) -> list[dict[str, object]]:
    """A JSON-lines file's records with a task, in order: its marks, or the commits stamped with one."""
    import bgjobs

    try:
        with own.open_text(path) as fh:
            return [m for m in bgjobs.read_json_records(fh) if isinstance(m.get("task"), str) and m["task"]]
    except OSError:  # none yet
        return []


def current_stamps(home: str) -> list[Mapping[str, object]]:
    """The commits stamped in commit-marks.jsonl as they are now (rewrites.current), each with its task (jsonl)."""
    import rewrites

    return rewrites.current(jsonl(os.path.join(home, rewrites.MARKS)))


def _is_mark(m: dict[str, object]) -> TypeGuard[TookMark]:
    """A marks line as keep_mark writes it: a record whose task is non-empty text (jsonl keeps only those); its other
    fields are the hook's own and are trusted."""
    return isinstance(m.get("task"), str)


def session_marks(home: str, sid: str) -> list[TookMark]:
    """This session's marks as kept, oldest first, each with its thread's ID: the one it carries, or for a mark from
    before the hook kept IDs, the one Shabash gave it later (marks-ids.json, marks.give_ids), read only then. Each is
    named as taskbox.earlier_names names it, the engine's rule for a mark kept under one of Shabash's own lines."""
    ms = [m for m in jsonl(os.path.join(home, "marks", sid + ".jsonl")) if _is_mark(m)]
    if not all(m.get("id") for m in ms):  # the usual case has them all: nothing more read
        given = threadid.given(sid, home)

        def at(m: TookMark) -> str:
            return str(int(m["t"])) if isinstance(m.get("t"), (int, float)) else ""

        ms = [{**m, "id": given[at(m)]} if not m.get("id") and at(m) in given else m for m in ms]
    # one named by a line of Shabash's own keeps its thread's name: by the thread's ID as it is now (thread_of), as the
    # engine's reader asks it (marks.load_all), so a thread whose ID changed between two marks is still one thread
    for i, name in taskbox.earlier_names([{"id": thread_of(m.get("id")), "task": m["task"]} for m in ms]).items():
        ms[i]["task"] = name
    return ms


def waiting_here(home: str, sid: str) -> list[tuple[str, str]]:
    """[(name, thread id)] of work this chat filed for later and hasn't marked as its task since, by its thread's ID,
    oldest first; not work whose latest filing waits for a day still to come (`after:`), not work whose list is
    finished or put away (another task's commit may have finished it), and not work closed since this chat filed it
    (chatmerge_gate.let_go: filed again from another chat, it's that chat's to start; closed, it's never started again
    here). Filed work with no thread ID (made where Shabash knew no project) is left out: nothing but its name would say
    when it was started."""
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
    """A task whose to-do list is all ticked or put away, found by its thread's ID wherever the chat is now, so a
    chat in ~/.shabash/checklists is never offered a task another chat finished. mid: the task's mark's ID. False for a task with no
    thread."""
    import listread

    tid = thread_of(mid)
    c = listread.by_id(tid) if tid else None
    if c is None:
        return False
    return bool(c.get("archived")) or bool(c.get("total")) and c["done"] >= c["total"]
