"""Take the mark Claude leaves in the task mailbox when its work moves on, and keep its new task.

The mailbox is checklists/_now. Each mark is kept with its thread's ID and list. Part of the session-event hook
(session_event.py)."""

from __future__ import annotations

import os, json, re  # datetime and subprocess load where they're used: after most tool calls neither is needed
import agentio, base, chat_lines, kinds, own, threadid, shabash_line  # the hooks' shared modules, most of them copies of the engine's
from base import shorten_home_path  # a path as Shabash shows one: ~ for your home folder

# the prompt hook's other parts (session_event.py)
import chat_branch, chat_marks, chat_place, commit_stamps, lastbuild, work_level  # parks: for a park or close only

TYPE_CHECKING = False  # never true when it runs: the hook starts on every prompt, so typing isn't loaded
if TYPE_CHECKING:
    from typing import Literal, Mapping, Optional

    import logshapes
    from records_session import LeftOpen, TookMark
    from records_thread import LiveEvent
    from records_carried import ListFile

    Typed = Optional[Mapping[str, object]]  # a typed task's record: save_task's work, asks and questions
    Filed = Literal["short", "id", "follows", "ignored", "after", "repos", "owner", "company", "route", "scope", "todo"]
    from session_types import Event, PlaceFn


def todo_list(home: str, rec: TookMark, cwd: str | None, place: PlaceFn | None = None) -> ListFile | None:
    """Make a new task's to-do list, written with its name, its checklist where the app finds it.

    Filed under its thread (checklists/<company>/thread-<id>.md), and under the branch too when the branch has none. A
    task that has a list keeps it. Returns the list, or None when the folder isn't one Shabash knows (build.py writes it
    then). place: place_of, when the caller has it. From a folder of repos, a task that names its repos (`repos:`) is
    filed under the first, and its list says which (a `Repos:` line). A typed thread (its log has asks) keeps its list
    as its log gives it: a note's steps and ticks change nothing there."""
    w, start = chat_place.list_place(home, rec, cwd, place)
    if not w:
        return None
    p, root, branch, on_main = w
    repos = rec["repos"] if start else None
    tid = chat_marks.thread_of(rec.get("id"))
    if not tid:
        return None  # a mark with no thread: build.py writes its list once a thread holds it
    import listheader, listread, listwrite

    have = listread.find_list(p["key"], key=kinds.thread_key(tid), thread=tid)
    if have:
        return have  # its list is its record's (thread_calls.take_task): a note's steps and ticks change nothing there
    before, _, _ = work_level.list_end(w, None, cwd, tid)
    c = listheader.set_follows(
        listwrite.write_list(
            p["key"], kinds.thread_key(tid), rec["task"], rec["todo"], repos=repos, before=before, thread=tid
        ),
        rec.get("follows"),
    )
    c = listheader.set_owner(c, rec.get("owner"))  # someone else's part: the list says whose
    c = listheader.set_ignored(c, rec.get("ignored"))  # only files git ignores: no branch or PR (thread_branch)
    c = listheader.set_company(c, rec.get("company"))  # which of the person's companies it's in, as Claude picked
    c = listheader.set_short(
        c, rec.get("short")
    )  # its name in a few words, as Claude wrote it (else cut from the name)
    c = listheader.set_route(c, rec.get("route"), rec.get("scope"))
    if c:
        shabash_line.say(chat_lines.STARTED.format(task=rec["task"]))
        listwrite.log_steps(c)  # the list as made, in the thread's own log
    return c  # its branch: thread_branch, for a task the chat starts (never one filed for later)


def with_record(
    home: str, sid: str, said: TookMark, cwd: str | None, place: PlaceFn | None, typed: Mapping[str, object]
) -> TookMark:
    """Take a typed task's mark all or nothing: its thread's log lines, the mark, and its list.

    said: the mark, with its thread's ID. Its `named` line and its record's lines (save_task's work, asks and
    questions, which Shabash's helper takes in the call) are written in one save to the log of the thread it lands on,
    the mark kept while that log is still this save's, and its list written from them (thread_calls.take_task). No
    tick is carried. The mark gets "saved", what the agent is told (the IDs its asks have), and "list", where its
    list is (none when it couldn't be made yet), neither kept in the mark. Raises thread_calls.Refused, with the line
    the agent is told, when the lines aren't written: then nothing is kept, so the same call sent again is new."""
    import thread_calls

    w, start = chat_place.list_place(home, said, cwd, place)
    tid = chat_marks.thread_of(said.get("id")) if w else None
    if not w or not tid:
        raise thread_calls.Refused(thread_calls.refused([thread_calls.NO_PLACE]))
    rec = chat_marks.stamped(said)
    repos = rec["repos"] if start else None
    kept: list[TookMark] = []

    def keep() -> None:  # the mark, in the save: when it isn't kept, the save's lines are taken back out
        try:
            kept.append(chat_marks.keep_mark(home, sid, rec))
        except OSError as e:
            raise thread_calls.Refused(f"Not saved: the chat's mark wasn't kept ({e.strerror or e}).") from None

    named = named_line(sid, rec)
    c, saved = thread_calls.take_task(
        home, sid, tid, agentio.caller(), rec, typed, w.project["key"], repos, named, keep
    )
    out: TookMark = {**kept[0], "saved": saved}
    if c:
        out["list"] = c["path"]
    return out


def named_line(sid: str, rec: TookMark) -> logshapes.Event:
    """Return a mark as its thread's named line: its name, its short name and the chat.

    The line is threadlog's `named` kind."""
    import logshapes

    e: logshapes.Event = {
        "at": rec["at"],
        "by": logshapes.name_agent(agentio.caller()),
        "kind": "named",
        "title": rec["task"],
        "short": rec.get("short"),
        "sid": sid,
    }
    if rec.get("asked"):
        e["filed"] = True
    return e


def log_named(home: str, sid: str, rec: TookMark, given: object) -> None:
    """Log the mark just kept for a task the agent named in its thread's log, by the thread's ID.

    Written as a `named` line. A thread made by this mark (its ID isn't the one the note gave: with_thread_id made it)
    gets its log with this line; a thread from before the log has none, and this line is left out as its others are. A
    mark with no thread writes none."""
    tid = chat_marks.thread_of(rec.get("id"))
    if not tid:
        return
    import threadlog

    threadlog.note_event(home, tid, named_line(sid, rec), new=tid != chat_marks.thread_of(given))


# What Claude says it's working on. When the conversation moves to different work, Claude writes the new task's name
# to a one-file mailbox inside the checklists folder (the one folder it may already edit, so no new permission). The
# next time this hook runs (after that tool), it takes the file, cleans it, and keeps the mark in
# ~/.shabash/marks/<session>.jsonl, which Claude can't edit. Shabash's build splits the session at the marks (marks.py).
BOX = ("checklists", "_now")  # a company's folder never starts with "_": checklist_text.make_slug makes it "-"


def box_path(home: str, sid: str) -> str:
    return os.path.join(home, *BOX, sid + ".md")


def box_waiting(home: str, sid: str) -> bool:
    """Whether this session's mailbox holds a mark not yet taken.

    Looked for without following a linked folder."""
    if not own.is_path_or_link_there(box_path(home, sid)):
        return False  # one stat, almost always
    import belowfiles

    return belowfiles.exists_below(os.path.join(home, BOX[0]), box_path(home, sid))


# the sessions whose task file, just read, saved nothing, with what the agent is told of it: kept for this hook's run
# only, for the note that says so (unsaved_note)
UNSAVED: dict[str, str] = {}
UNNAMED_SAID = (
    "Shabash: that thread file named no thread, so nothing was filed or changed. Write the thread's name on its first line, "
    "then its other lines (`id:`, `ignored`, `park`, its steps)."
)
# a task file whose record the check refused (thread_calls.Refused): the refusal, and the file's form to write it in
REFUSED_SAID = (
    "Shabash: that thread file wasn't saved, so nothing was filed or changed. {why} Write the file again: its name, "
    "then `work: fix`, `change` or `question`, each `- [ ] step` with its kind on the line under it ({kinds}), and "
    "for a fix or change `before:` and `after:` lines, what the person sees now and once it's done."
)


def check_closed(home: str, sid: str, task: str) -> None:
    """Refuse an orchestrator a thread nobody selected, or one another session may still work on.

    It's asked when an orchestrator goes to a thread, by save_task (shabash_mcp) and by the mark it leaves, whoever
    wrote it (take_mark). A session on the thread is found by the ID its own marks name, whichever agent runs it.
    One of Claude Code's in the cloud has no window to close, so it's in the way only while its turn goes on. Codex's
    there stays in the way after it: Shabash files a cloud task's prompt once, so it can't see a follow-up start.
    Raises ValueError, the refusal, which also comes where Shabash can't tell whether a session is open.
    """
    import lastheard, orchestrators, threadid, threadstore, work_note

    tid = threadid.resolve_any_id(task)
    now = chat_marks.current_task(home, sid)
    if now and now.thread_id == tid:
        return  # it's on this thread already
    place = chat_place.where(chat_place.kept_folder(home, sid), home)
    if not place:
        raise ValueError("This session isn't in the repo it was started to direct. Nothing was done")
    work_note.known_task(place.project, task)
    if not tid or not set(orchestrators.list_selected(home, sid)).intersection(threadstore.list_sessions(home, tid)):
        raise ValueError("The user didn't select a session on that thread for you to complete, so nothing was saved")
    unclosed = find_unclosed_sessions(home)
    if unclosed is None:
        raise ValueError("Shabash can't tell here whether that thread's session is closed, so nothing was saved")
    for other, e in unclosed.items():
        on = chat_marks.current_task(home, other) if other != sid else None
        if on and on.thread_id == tid and (lastheard.is_going(e) or not other.startswith("cloud-")):
            send = "" if lastheard.in_cloud(other) else "Send it what's left with message_session, or ask"
            raise ValueError(
                f"Session {other} is on that thread, and Shabash hasn't seen it close, so nothing was saved. "
                f"{send or 'Ask'} the user with save_needs to close it"
            )


def find_unclosed_sessions(home: str) -> dict[str, LiveEvent] | None:
    """Return the sessions not known to have closed, or None when it can't be told.

    It can't without the app's engine or a readable event log.
    """
    try:
        import openwindows  # lazy: optional
    except ImportError:  # the plugin's own copy has the hooks' files alone
        return None
    unclosed: dict[str, LiveEvent] | None = openwindows.read_unclosed_sessions(home)
    return unclosed


def _refuse_open_thread(home: str, sid: str, got: TookMark) -> str | None:
    """Say why a repo's orchestrator can't go to the thread its mark names, or None when it can.

    save_task has checked already when it left the mark, but a file here says nothing sure of who wrote it."""
    if not got.get("id") or got.get("later") or got.get("park"):
        return None
    import orchestrators

    if orchestrators.find_project(home, sid) is None:
        return None
    try:
        check_closed(home, sid, str(got["id"]))
    except ValueError as e:
        return f"Shabash: {e}"
    return None


def _named_by_id(home: str, sid: str, text: str) -> TookMark | None:
    """Name a task file that names no task by the thread of this chat whose ID it carries.

    The file is about that thread, under the name on record for it, so `id: …` and `ignored` alone never name a task
    "ignored". None when the file has no
    `id:` line, or its thread isn't one of this chat's: nothing says which task it means."""
    import taskbox

    tid = chat_marks.thread_of(taskbox.id_of(text))
    names = [task for task, t in chat_marks.session_tasks(home, sid) if tid and t == tid]  # each thread once
    return taskbox.parse_mailbox(names[0] + "\n" + text) if names else None


def unsaved_note(sid: str) -> str | None:
    """Return what the agent is told when the task file it just wrote saved nothing.

    It named no task, or its record was refused. None when it was saved."""
    return UNSAVED.get(sid)


def file_record(home: str, got: TookMark, text: str, cwd: str | None, place: PlaceFn | None = None) -> Typed:
    """Return the record a task file saves, as the helper's call with the same fields would.

    That is its `work:` line, its steps as
    asks, each with the kind on the line under it as its type, and its `before:` and `after:` lines (taskbox.read_record).
    Checked when it's taken (with_record) as save_task's is, so a file and a call make the same record.

    None from an agent that can't have the helper (agentio.has_helper): only its calls start and settle a record's
    asks, so its steps are its own list, which it ticks. None for a file with no `work:` line, which is taken as a
    call with no `work` is (its steps the agent's list), for a park or close, and for one from a folder Shabash doesn't track, which has no project to keep a record in
    (its mark is kept unplaced, and said: with_thread_id)."""
    import taskbox

    lines = taskbox.read_record(text) if agentio.has_helper(agentio.caller()) else {}
    if "work" not in lines or got.get("park") or not chat_place.list_place(home, got, cwd, place)[0]:
        return None
    asks = [{"text": s["text"], **({"type": s["type"]} if "type" in s else {})} for s in got.get("todo") or []]
    return {**lines, **({"asks": asks} if asks else {})}


def take_mark(
    home: str, sid: str, cwd: str | None = None, place: PlaceFn | None = None, cloud: bool = False
) -> TookMark | None:
    """Take the mark Claude left since this hook last ran, or None when there's none.

    Recorded, and the mailbox emptied so the next one is a new file
    (the Write tool writes a new file without reading it first). A new task's to-do list, written with its name,
    becomes its checklist (todo_list). None when there's none: one stat, almost always. The hook and Shabash's helper
    both take this chat's mailbox (shabash_mcp._chat): taken by one alone (belowfiles.take_below), so a note is never
    taken twice. cloud: a Claude cloud session's event, handed on here (cloudinbox.hand_on), whose branch is the
    cloud's (with_branch)."""
    box = box_path(home, sid)
    if not own.is_path_or_link_there(box):
        return None  # one stat, almost always: no mailbox
    import belowfiles  # takes the mailbox without following a link (Claude may edit this folder)

    top = os.path.join(home, BOX[0])
    if not belowfiles.exists_below(top, box):
        return None  # only through a _now that is a link: never looked into
    try:
        text = belowfiles.take_below(top, box, 4000, errors="ignore")
    except FileNotFoundError:
        return None  # the other taker has it
    import taskbox

    got = taskbox.parse_mailbox(text)  # its "prev_did" is what the task before this one got done, said on leaving it
    if not got:
        got = _named_by_id(home, sid, text)
    if not got:
        UNSAVED.update({sid: UNNAMED_SAID} if text.strip() else {})  # written, and named no task: said at once
        return None
    held = _refuse_open_thread(home, sid, got)
    if held:
        UNSAVED[sid] = held
        return None
    if not got.get("id") and not got.get("later") and not got.get("park"):
        # the task this chat is on, named again the other way (its file after the tool, or the tool after its file)
        again = chat_marks.named_the_other_way(home, sid, got["task"], str(got.get("way") or "file"))
        got = {**got, "id": again} if again else got
    # a cloud session's has no record: its list is the cloud's own (cloudinbox), with no helper there to record with
    typed = None if cloud else file_record(home, got, text, cwd, place)
    import thread_calls

    try:
        took = take_note(home, sid, got, cwd, place, typed, cloud=cloud)
    except thread_calls.Refused as e:
        UNSAVED[sid] = REFUSED_SAID.format(why=e, kinds=", ".join(kinds.STEP_KINDS))
        return None
    if took and took.get("saved") and not took.get("filed") and took.get("id") != got.get("id"):
        shabash_line.say(f"Started a thread: {took['task']}")  # the helper's own takes say it after the call
    return took


def take_note(
    home: str,
    sid: str,
    got: TookMark,
    cwd: str | None,
    place: PlaceFn | None = None,
    typed: Typed = None,
    cloud: bool = False,
) -> TookMark | None:
    """Take a task note: keep its mark, start its thread's log, make its list and link its branch.

    Read by taskbox.parse_mailbox: its mark kept with its thread's ID, its thread's log started or
    added to, its list made, its branch linked. The one taking of a note, whoever read it: the hook, from the mailbox
    an agent wrote (take_mark), and Shabash's helper, in a save_task call that carries `work` (typed: the call's
    work, asks and questions, saved as the thread's record: with_record). cloud: as take_mark's. With typed it raises
    thread_calls.Refused when the record isn't written, and the mark carries "saved": what the agent is told of it."""
    said: TookMark = {**got}  # the mark as the steps below add to it
    if typed is not None:
        said.pop("todo", None)  # its steps are its record's asks, from which its list is written
    if said.get("park"):  # parked or closed here, never the chat's task now; it takes no record (the helper refuses)
        import parks

        w = chat_place.known_place(place, cwd, home)
        return parks.park_later(home, sid, said, w) if said["park"] == "park" else parks.close_mark(home, sid, said, w)
    if said.get("later"):
        return file_later(home, sid, said, cwd, place, typed)
    before = chat_marks.session_tasks(home, sid)
    said.setdefault("way", "file")
    given = said.get("id")
    said = with_thread_id(home, sid, said, cwd, place)
    said = with_follows(said, cwd, home, place)
    if typed is not None:
        rec = with_record(home, sid, said, cwd, place, typed)
    else:
        # a to-do list is kept with the mark too: build.py writes it if this hook couldn't place it
        rec = chat_marks.keep_mark(home, sid, said)
        log_named(home, sid, rec, given)
    if typed is None and said.get("todo"):
        with agentio.traced("session_event todo list"):
            c = todo_list(home, rec, cwd, place=place)
            if c:
                rec = {**rec, "list": c["path"]}  # not kept in the mark: where the list is, for the note to Claude
    mark_ignored(home, said, rec, cwd, place)
    rec = with_branch(home, sid, rec, before, cwd, place, cloud)
    if before and (before[-1][1] is None or before[-1][1] != rec.get("id")):  # left for another thread
        with agentio.traced("session_event left behind"):
            left = left_behind(home, cwd, *before[-1], place=place)
            if left:
                rec = {**rec, "left": left}  # not kept either: for the note to Claude
                note_leaving(home, sid, left)
    notes = joined_notes(home, rec, before)
    return {**rec, "notes": notes} if notes else rec


def joined_notes(home: str, rec: TookMark, before: list[tuple[str, str | None]]) -> str | None:
    """Return where an earlier chat's agent notes for a typed thread are, when this chat first takes it up.

    The notes are threaddocs.NOTES; taken up for the first time (no task it was on before is this thread: before) and
    the file is there, looked up by name and never opened; for the note to Claude (list_note). None otherwise: an old
    thread, a thread the chat was on already, no notes written."""
    import belowfiles, listindex, listread, threaddocs, logshapes, threadlog

    tid = chat_marks.thread_of(rec.get("id"))
    if not tid or any(t == tid for _, t in before) or not logshapes.is_typed(threadlog.read_events(home, tid)):
        return None
    c = listread.by_id(tid)
    p = threaddocs.notes_path(c["path"]) if c else None
    return p if p and belowfiles.exists_below(listindex.ROOT, p) else None


def mark_ignored(home: str, said: TookMark, rec: TookMark, cwd: str | None, place: PlaceFn | None) -> None:
    """Mark or unmark a thread's work as only in ignored files, when its task is named again with no list.

    Named with `ignored` or `not ignored`; one with a list gets it in todo_list. Its thread's list gets or loses its
    `Files: ignored by git` line (listheader.set_ignored), or, for a typed thread, a `sized` line of its record that
    says so (threadfiles.save_head_change), from which its list is written. A failure is written down, and the mark goes
    on."""
    flag = said.get("ignored")
    if flag is None or said.get("todo"):
        return
    import listheader, listread, threadfiles

    with agentio.traced("session_event ignored"):
        w = chat_place.known_place(place, cwd, home)
        tid = chat_marks.thread_of(rec.get("id"))
        c = listread.find_list(w.project["key"], thread=tid) if w and tid else None
        if c and not threadfiles.save_head_change(home, c["path"], ignored=flag):
            listheader.set_ignored(c, flag)


def with_branch(
    home: str,
    sid: str,
    rec: TookMark,
    before: list[tuple[str, str | None]],
    cwd: str | None,
    place: PlaceFn | None,
    cloud: bool = False,
) -> TookMark:
    """Add the thread's branch to the mark, when the chat moved to its task.

    "branch_note" (not kept: for the note to Claude) and "branch_line" (for the person), not when the task it's on
    was named again: the branch the thread was linked to now (thread_branch). Never for a cloud session's event
    (cloud): the note can't reach the cloud, so a name kept here would never be made, and its chat would say Branch
    deleted; its thread takes the branch the cloud reports (chat_branch.cloud_branch)."""
    if cloud or (before and before[-1][1] == rec.get("id")):
        return rec
    try:
        w = chat_place.known_place(place, cwd, home)
        got = chat_branch.thread_branch(home, sid, chat_marks.thread_of(rec.get("id")), w, cwd, rec.get("short"))
    except Exception:
        agentio.trace("session_event thread branch")
        return rec
    if not got:
        return rec
    rec = {**rec, "branch_note": got["note"]}
    if got.get("line"):
        rec["branch_line"] = got["line"]
    return rec


def with_follows(said: TookMark, cwd: str | None, home: str, place: PlaceFn | None) -> TookMark:
    """Return the mark with its link back to a thread this project has a list for, from any chat.

    Its `follows`, by its thread's ID: work carries on finished work in a line, wherever that work was done. An id with
    no list, or the task itself, is dropped."""
    if not said.get("follows"):
        return said
    follows = chat_marks.thread_of(said["follows"])
    if follows:
        said = {**said, "follows": follows}
    if not follows or not linkable(said, cwd, home, place):
        said = {**said}
        said.pop("follows")
    return said


def linkable(said: TookMark, cwd: str | None, home: str, place: PlaceFn | None = None) -> bool:
    """Whether a mark's link back names another thread this project has a to-do list for."""
    w = chat_place.known_place(place, cwd, home)
    if not w:
        return False
    import listread

    tid = str(said.get("follows") or "")
    return bool(tid) and tid != said.get("id") and bool(listread.find_list(w.project["key"], thread=tid))


def with_thread_id(
    home: str, sid: str | None, said: TookMark, cwd: str | None, place: PlaceFn | None = None
) -> TookMark:
    """Return the mark with its thread's ID, kept with it so everything after goes by the ID.

    Each thread has its own unique ID, and nothing is matched by name. An `id:` Claude gave names its thread when
    Shabash has that thread (an old ID resolved first); a mark with none, or with one that names no thread, starts a new
    thread with a new random ID (threadid.mint_id), never one made from its name, so two tasks of one name are two
    threads. Outside a folder Shabash knows there's no project to mint in: an ID Shabash has stays, else the mark has
    none and says, as "unplaced", the folder it was placed by."""
    tid = chat_marks.thread_of(said.get("id"))
    try:
        w = chat_place.list_place(home, said, cwd, place)[0]
    except Exception:
        agentio.trace("session_event mark id")
        w = None
    p = w.project if w else None
    if tid and chat_marks.known_thread(home, sid, p, tid):
        return {**said, "id": tid}
    said = {**said}
    said.pop("id", None)
    # no project for this folder: the mark keeps no thread, and says the folder it was placed by, so a chat whose tasks
    # Shabash can't track shows why, never naming tasks that get no thread with no trace of why
    return {**said, "id": threadid.mint_id(chat_place.project_slug(p))} if p else {**said, "unplaced": cwd or ""}


def noted(took: TookMark | None) -> bool:
    """Whether a mark has something Claude is told at once.

    As list_note.list_note says it: a new list, a task left with steps open, work
    filed for later, a park or close, a task kept with no thread (unplaced), the notes of a thread it joins, or a
    record saved from the agent's own file (the helper's call answers with its own)."""
    return bool(
        took
        and (
            took.get("list")
            or took.get("left")
            or took.get("filed")
            or took.get("parked")
            or took.get("unplaced") is not None
            or took.get("notes")
            or took.get("saved")
        )
    )


# Work asked for mid-task, to do after it, is written down at once so it's never forgotten while another task runs. One
# thread is one PR, so it's a new thread at once, linked to this chat: Claude names it with a line `up next` in the
# mailbox, the message that asked is marked as that thread's (its "asked" mark, so All threads has its row and its to-do
# list from then), and at the next message the chat goes back to the task it was on (its "back"), with no word from
# Claude. Every note in the chat lists it until a mark of this chat names it again.


# what a filing keeps of its note, in the order taskbox.parse_mailbox gives them: after, not offered before that day;
# owner, someone else's (a part handed to them)
FILED_KEEPS: tuple[Filed, ...] = (
    "short",
    "id",
    "follows",
    "ignored",
    "after",
    "repos",
    "owner",
    "company",
    "route",
    "scope",
    "todo",
)


def file_later(
    home: str,
    sid: str,
    said: TookMark,
    cwd: str | None,
    place: PlaceFn | None = None,
    typed: Typed = None,
) -> TookMark:
    """File work to do after the current task as its own thread, with its to-do list.

    From the message that asked. The chat's
    task comes back at the next message (resume_after_ask). The mark, with "filed" and "list" for the note."""
    before = chat_marks.session_tasks(home, sid)
    keep: TookMark = {"task": said["task"]}
    for k in FILED_KEEPS:
        if k in said:
            keep[k] = said[k]
    keep = with_thread_id(home, sid, keep, cwd, place)  # started under another name with that id, it's still started
    new: TookMark = {**keep, "asked": True}
    if before:
        new["back"] = list(before[-1])
    if typed is not None:
        return {**with_record(home, sid, new, cwd, place, typed), "filed": True}
    rec: TookMark = {**chat_marks.keep_mark(home, sid, new), "filed": True}
    log_named(home, sid, rec, said.get("id"))
    if said.get("todo"):
        with agentio.traced("session_event up next list"):
            c = todo_list(home, rec, cwd, place=place)
            if c:
                rec["list"] = c["path"]
    return rec


def resume_after_ask(home: str, sid: str) -> TookMark | None:
    """Put the chat back on the task it was on, at the message after work was filed for later.

    Marked a moment after
    this message so the filed thread keeps only the message that asked. None when the last mark isn't a filing."""
    ms = chat_marks.session_marks(home, sid)
    last = ms[-1] if ms else None
    if not last or not last.get("asked") or not isinstance(last.get("back"), list) or not last["back"]:
        return None
    task, tid = (last["back"] + [None])[:2]
    if not isinstance(task, str) or not task:
        return None
    import time

    back: TookMark = {"task": task}
    if tid:
        back["id"] = tid
    return {**chat_marks.keep_mark(home, sid, back, t=int(time.time() * 1000) + 2000), "resumed": True}


HANDOFF_LINE = "Hand-off: <where it stands and what's next>"  # checklist_text.HANDOFF reads it back


def leaving_path(home: str, sid: str) -> str:
    """Return where the thread this chat left with steps open is kept, until the next Stop checks it.

    Kept by its id, for left_open."""
    return os.path.join(home, "leaving", sid)


def note_leaving(home: str, sid: str, left: LeftOpen) -> None:
    """Keep the thread this chat just moved on from with steps open for the next Stop, by its id.

    As left_behind finds it."""
    if not left.get("thread"):
        return  # no id: nothing to find its list by, and never by its name (E1)
    try:
        os.makedirs(os.path.dirname(leaving_path(home, sid)), exist_ok=True)
        own.write_json(leaving_path(home, sid), {"thread": left["thread"], "task": left["task"]})
    except OSError:  # not kept: the note on the move still names the steps, only the Stop's check is lost
        agentio.trace("session_event leaving")


def forget_leaving(home: str, sid: str) -> None:
    base.remove_if_there(leaving_path(home, sid), "mark_box.forget_leaving")  # nothing kept: the usual case


def left_behind(
    home: str, cwd: str | None, task: str, tid: str | None = None, place: PlaceFn | None = None
) -> LeftOpen | None:
    """Return the task a session is leaving when its list still has steps not ticked.

    {task, list, open}, so a task's last steps, such as a check for the person and the commit, aren't left unticked
    once the chat moves on. place: place_of, when the caller has it."""
    w = chat_place.known_place(place, cwd, home)
    if not w:
        return None
    tid = chat_marks.thread_of(tid)
    if not tid:
        return None  # no thread: no list to find (thread_list)
    c = chat_marks.thread_list(w.project["key"], tid)
    if not c or c.get("archived"):
        return None
    open_ = [i["text"] for i in c["items"] if not i["done"]]
    return {"task": task, "thread": tid, "list": c["path"], "open": open_[:6]} if open_ else None


def join_from_prompt(home: str, sid: str, prompt: str) -> TookMark | None:
    """Put a session on the task whose checklist its first prompt names, as if Claude had marked it.

    Continue's job names one, in the terminal, the Claude and Codex apps, or pasted. The session joins the task's own
    row and list, never a second task under whatever words Claude names it with. Only before the session has a task,
    and only for a path to exactly one task. Returns the mark, or None."""
    if not sid or not prompt or chat_marks.session_tasks(home, sid) or box_waiting(home, sid):
        return None
    root = os.path.join(home, "checklists")
    found = lists_named(root, prompt)
    if not found:
        return None  # no list named: nothing to read (and checklist not imported)
    tids = threads_listed(root, found)
    if len(tids) != 1:
        return None
    tid = tids.pop()
    task = joined_name(home, root, tid, found)
    import taskbox

    task = taskbox.clean_line(task or "", 80)
    if not task:
        return None
    return chat_marks.keep_mark(home, sid, {"task": task, "id": tid})


def lists_named(root: str, prompt: str) -> set[tuple[str, str]]:
    """Return each checklist file the prompt names by its path, as its company folder and file name."""
    forms = {root, shorten_home_path(root)}
    found: set[tuple[str, str]] = set()
    for f in forms:  # checklist_text.make_slug keeps a company folder and a file name to these characters
        found |= set(re.findall(re.escape(f) + r"/([A-Za-z0-9._-]+)/([A-Za-z0-9._-]+\.md)", prompt))
    return found


def threads_listed(root: str, found: set[tuple[str, str]]) -> set[str]:
    """Return the IDs of the threads each company's index links to the named lists."""
    import belowfiles  # reads the index and the list without following a link (Claude may edit this folder)

    tids = set()
    for company, name in found:
        if company.startswith(("_", ".")):
            continue  # the task mailbox, never a list
        try:
            idx = json.loads(belowfiles.read_below(root, os.path.join(root, company, "index.json"))[0])
        except (OSError, ValueError):  # no index for that company (or a linked one): no task there to join
            continue
        tids |= {
            str(chat_marks.thread_of(t))
            for k, v in (idx if isinstance(idx, dict) else {}).items()
            if (t := kinds.thread_of_key(k)) is not None and v == name
        }
    return tids


def joined_name(home: str, root: str, tid: str, found: set[tuple[str, str]]) -> str | None:
    """Return the joined task's name as the app shows it, else its list's heading, else None."""
    import belowfiles

    task = None
    try:  # the task's name as the app shows it
        projects = lastbuild.data_projects(home)
        task = next(
            (
                t.get("name")
                for p in projects
                for t in p.get("threads") or []
                if isinstance(t, dict) and t.get("id") == tid
            ),
            None,
        )
    except (FileNotFoundError, ValueError, AttributeError):  # no data.json yet: the list's heading below names it
        pass
    except OSError:
        base.log_failure("mark_box.join_task_name")  # anything else is a failure, said; the same fallback follows
    # a task no refresh has read yet: its list's heading, which is its name (a path to more than one list: no name,
    # so no join)
    if not task and len(found) == 1:
        company, name = next(iter(found))
        try:
            text = belowfiles.read_below(root, os.path.join(root, company, name), 4000, errors="ignore")[0]
            task = next((l.lstrip("#").strip() for l in text.splitlines() if l.startswith("# ")), None)
        except OSError:  # the list is gone: no name, so no join
            task = None
    return task


def take_task(e: Event, kind: str, home: str, sid: str, place: PlaceFn) -> TookMark | None:
    """Take the task this session moved to since the hook last ran, or None.

    The mark Claude left (take_mark), or, on a prompt that
    names one task's checklist, that task (join_from_prompt). None when neither; a failure is written down.

    A step of an agent the session sent takes none: it runs in a folder of its own, and the note is the session's, for
    its next step to take in the session's folder."""
    if e.get("agent_id"):
        return None
    took = None
    with agentio.traced("session_event mark"):
        took = take_mark(home, sid, e.get("cwd"), place=place, cloud=e.get("cloud") is True) if sid else None
    if kind == kinds.PROMPT and sid and not took:
        with agentio.traced("session_event join"):
            took = join_from_prompt(home, sid, str(e.get("prompt") or ""))
    if kind == kinds.PROMPT and sid and not took:
        with agentio.traced("session_event resume"):
            took = resume_after_ask(home, sid)
    settle(home, sid, took)
    return took


def log_task(home: str, sid: object, took: TookMark | None) -> None:
    """Log a task a chat took up in the events log, never work filed for later, or parked.

    sid: as the event gave it."""
    if took and not took.get("filed") and not took.get("parked"):
        import event_log

        event_log.log(home, {"sid": sid, "event": "Task", "at": took["at"], "task": took["task"]})


def settle(home: str, sid: str, took: TookMark | None) -> None:
    """Give the task just taken the commits the chat made under its finished task before naming it.

    After a task is taken, by the hook or by the helper's own taking: those commits are this one's (never for work filed
    for later, or parked)."""
    if took and not took.get("filed") and not took.get("parked"):
        with agentio.traced("session_event claim"):  # they keep waiting; the next task named claims them
            commit_stamps.claim_waiting(home, sid)
