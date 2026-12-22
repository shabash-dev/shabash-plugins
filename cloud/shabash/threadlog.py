"""One log for each task: its events in the order they happened, one line each.

It's read and written here, safely.

It's in ~/.shabash/threads/<repo>/<16 hex digits>.jsonl for the thread `<repo>/<16 hex digits>`
(docs/THREAD-RECORD.md, step 1): the log records events, and everything else is worked out from them. What a line
holds, and the checks it passes before it's written, are logshapes'.

A line is written at the moment its event already happens, by the code that sees it, beside the file that holds it
today (marks/, the list's own file, commit-marks.jsonl, pr-marks.jsonl), and names what it concerns by ID.
threadrecord.fold_events gives a thread's name, commits, asks and checks from the log alone; its list and its PR are
the log's last `steps` and `pr` lines.

A log is made when its thread is (append_event's new, with the thread's first `named`), or for a thread from before
the log when the app opens (threadmove.move_old_threads, docs/THREAD-RECORD.md step 6). Every other event of a thread with no log is
left out. A log always starts with a `named` line: while it has no line, only a `named` one is
written. A writer waits for the writers ahead of it (levers.THREAD_LOG_WAIT_SECONDS). A line that can't be
written (the lock held past that wait by a writer stopped or slowed, a full disk) is left out and said in errors.log; only a
list's line is written later, at the next hook's read of the list, with that read's time and
place in the log.

A list is kept whole each time a hook's read finds it isn't the log's last (`steps`: every step's words, spec id and
tick), and the last such line is the list. The app's reads of a list write nothing: a list changes through an
agent's tool call, which its hook reads. Nothing in the log says which step of one list is which step of the list
before: that isn't known until the agent says so (the typed calls, docs/THREAD-RECORD.md step 3). When a step with a
spec id was ticked can be read from the first `steps` line of the run that shows it done.

Only a thread whose ID threadid.mint_id made has a log: its file is named by that ID, never by anything read from a
name. The folder is Shabash's own, beside marks/, where an agent can't write; it's still opened one name at a time
without following a link (own.folder_fd, the walk checklist's files are reached by), and only as a plain file with
one name (own.open_made, own.one_file), so a link, a hard link, a pipe or a folder put at threads/ or below it is
never read or written through.

Standalone (the standard library, base, levers, logshapes, own and threadid), so the hooks and the receipt carry a copy
(plugin/hooks/threadlog.py and plugin/scripts/threadlog.py, made by mac/build.sh) and any module can import it:
the hooks hand it a list they read (listwrite.log_steps), prmarks a PR, rewrites a rebased commit's copy, the hooks the
rest.
"""

from __future__ import annotations

import errno, hashlib, json, os

import base  # a lock waited for only so long, a JSON-lines file's records, the time stamp
import logshapes  # what a line holds, and the checks it passes before it's written
import own  # Shabash's own files, never recorded as a read of the person's
import threadid  # which IDs name a thread's file
import levers

TYPE_CHECKING = False  # never true when it runs: the hooks carry this file and load no typing
if TYPE_CHECKING:
    from typing import Callable, Mapping, Sequence

    from typing_extensions import TypeGuard  # typing's own from 3.11 and 3.10

    from logshapes import Event, Step

FOLDER = "threads"


def build_log_path(home: str, tid: object) -> str | None:
    """Return where a task's log is kept, or None for an ID that can't have one.

    It's in the data folder home. None is for an ID threadid.mint_id didn't make, which names no file (an old
    name-made ID, or a mark the hook couldn't place).
    """
    if not threadid.is_minted(tid):
        return None
    repo, _, name = str(tid).partition("/")
    return os.path.join(home, FOLDER, repo, name + ".jsonl")


def _open(home: str, p: str, flags: int, make: bool = False) -> int:
    """Open a log's file safely, never through a link and only as a plain file.

    It's os.open for the file p below the data folder home, reached without following a link and only as a plain file
    with one name (own.folder_fd, own.open_made, own.one_file: the walk and checks checklist's files are opened by),
    so a link, a hard link, a pipe or a folder at its name is refused.

    Make: its folders made when they aren't there. Only the person can read what it makes, whatever the writer's
    umask. Raises OSError.
    """
    names = os.path.relpath(p, home).split(os.sep)
    d = own.folder_fd(home, names[:-1], make, 0o700)
    try:
        # never cut short on opening: a hard link's other name is refused below, untouched
        fd = own.open_made(d, names[-1], flags & ~os.O_TRUNC, 0o600)
    finally:
        os.close(d)
    try:
        own.one_file(fd)
    except OSError:
        os.close(fd)
        raise
    return fd


def _lines(home: str, p: str) -> list[Event]:
    try:
        fd = _open(home, p, os.O_RDONLY)
    except FileNotFoundError:  # no event yet
        return []
    try:
        return read_open_events(fd)
    finally:
        os.close(fd)


def read_open_records(log: int) -> list[dict[str, object]]:
    """List every record in an open log in the order written, even those this build can't read.

    read_open_events gives only those it reads. This is for what must see a newer build's lines too
    (threadrecord.mint_ids).
    """
    with os.fdopen(os.dup(log), errors="ignore") as fh:
        fh.seek(0)  # a log open to append still writes at its end
        return list(base.json_records(fh))


def read_open_events(log: int) -> list[Event]:
    """List every event of an open log this build reads, in the order written.

    It's read_events's answer, for a writer that holds the log (append_made's make).

    Each a fresh record its reader may change; each line weighed once (_event_line).
    """
    with os.fdopen(os.dup(log), errors="ignore") as fh:
        fh.seek(0)  # a log open to append still writes at its end
        got: list[Event] = []
        for line in fh:
            d = base.json_object(line)
            if d is not None and _event_line(d, line):
                got.append(d)
        return got


# whether a log's line is an event (_is_event), by its text's hash: a line is weighed once in a process, however many
# readers read its log. A commit's hook reads its thread's log several times (each module reads it for itself),
# and weighing every file of each dirty pass's line (SEEN) each time would cost tens of ms on a large pass
_WEIGHED: dict[bytes, bool] = {}
_WEIGHED_MAX = 4096  # lines kept: above a long thread's log; the server runs for days


def _event_line(d: dict[str, object], line: str) -> TypeGuard[Event]:
    """Whether a line of a log is an event this build reads, remembering the answer for each text.

    It's logshapes.is_event(d) for d, the record read from line:

    A pure answer of the line's text, so it's kept by the text's hash (_WEIGHED), and a line written since, or one
    changed in place, is another text and weighed afresh.
    """

    key = hashlib.blake2b(line.encode("utf-8", "surrogatepass"), digest_size=16).digest()
    known = _WEIGHED.get(key)
    if known is None:
        known = logshapes.is_event(d)
        if len(_WEIGHED) >= _WEIGHED_MAX:
            _WEIGHED.clear()
        _WEIGHED[key] = known
    return known


TAIL = 16384  # bytes of a log's end read first for its last line: longer than any line but a long list's


def _last(fd: int, kind: str | None = None) -> tuple[Event | None, bool]:
    """Return a log's last line, or its last of one kind, and whether the log ends where a line does.

    The line is None for a log with none. It's read from the log's end, so the cost stays the same as the log grows:
    it runs on every prompt, and parsing the whole log for its last number grows with the log.

    The lines of its end are tried from the last, stopping at the first that is such an event: one that isn't (cut off
    by a full disk) is passed over for the one before it, the window doubling until one is found or the whole file is
    read.
    """
    size, window = os.fstat(fd).st_size, TAIL
    while True:
        start = max(0, size - window)
        tail = os.pread(fd, size - start, start)
        lines = tail.decode("utf-8", "ignore").splitlines()
        # the window's first line is whole only when the window starts where the file does
        # any build's line: one of a kind this build doesn't know still holds its number, so the next line's is new
        events = (d for d in base.json_records(reversed(lines[1:] if start else lines)) if logshapes.is_numbered(d))
        last = next((d for d in events if kind is None or d["kind"] == kind), None)
        if last or not start:
            return last, not tail or tail.endswith(b"\n")
        window *= 2


def records_at(home: str, p: str) -> list[dict[str, object]]:
    """List every record of the log at a path, or nothing for a log not made yet.

    p is below the data folder home, and its records are read_open_records', opened as a thread's log is (_open).

    The chat log's read (chatlog.read_events). Raises OSError as read_events does.
    """
    try:
        fd = _open(home, p, os.O_RDONLY)
    except FileNotFoundError:
        return []
    try:
        return read_open_records(fd)
    finally:
        os.close(fd)


def read_events(home: str, tid: object) -> list[Event]:
    """List a task's events in the order written, or nothing for a task with none.

    Raises OSError for a log that can't be read (a link where the file or one of its folders should be).
    """
    p = build_log_path(home, tid)
    return _lines(home, p) if p else []


def append_event(home: str, tid: object, event: Event, new: bool = False) -> int | None:
    """Write one event as the next line of a task's log, and return the line's number.

    The event has its by, kind and IDs, and its at when its own record carries one. It's numbered and timed, a field
    with nothing in it (None, "") left out. new: the thread is being made, so its log is too; any other event of a
    thread with no log is left out. None when nothing is written (no log, or an ID that names none: build_log_path).

    Raises OSError when it can't be written (TimeoutError when its lock stays held past
    levers.THREAD_LOG_WAIT_SECONDS, a second: a hook waits on a stopped writer only so long), and ValueError naming
    the field of an event that can't be one (logshapes.check_event).
    """
    logshapes.check_event(event)
    return _write(home, tid, new, lambda _log: event)


def append_made(home: str, tid: object, make: Callable[[int], Mapping[str, object] | None]) -> int | None:
    """Write one event that is worked out from the log it joins, and return its line's number.

    It's append_event, with make asked for the event with the open log, once the log is this writer's alone and until
    its line is written (an ID minted from the log's lines, threadrecord.mint_ids: so two writers never mint one), or
    None for no line. The event is of any type: it's written only when it is one (logshapes.check_event), so a caller's words are
    checked here and nowhere trusted. Never makes a log. Raises as append_event does, before anything is written.
    """

    def line(log: int) -> Mapping[str, object] | None:
        event = make(log)
        return None if event is None else logshapes.check_event(event)

    return _write(home, tid, False, line)


def append_all(
    home: str,
    tid: object,
    make: Callable[[int], Sequence[Mapping[str, object]]],
    new: bool = False,
    then: Callable[[], None] | None = None,
) -> list[int] | None:
    """Write several events to a task's log as one save, all of them or none, and return their numbers.

    It's append_made, for lines that are one save (a save_task's name, sizing, asks and questions): make gives them
    all from the open log, every one is checked before any is written, and they're written in one write under one hold
    of the lock, so IDs minted across them are theirs alone. new: a save that starts with the thread's `named` line,
    which makes its log when it has none. then: what the save also keeps elsewhere (the chat's mark), done once the
    lines are written and while the log is still this writer's: when it raises, the lines are taken back out, so the
    save is all of it or none.

    None when nothing is written. Raises as append_event does, or what then raised, with the log as it was: none, when
    it had none.
    """
    return _write_all(home, tid, new, lambda log: [logshapes.check_event(e) for e in make(log)], then)


def _write(home: str, tid: object, new: bool, line: Callable[[int], Mapping[str, object] | None]) -> int | None:
    """Write at most one line to a task's log, and return its number or None.

    It's append_event's write and append_made's.

    Line: asked of the open log once it's this writer's alone, for the event to write, or None for none.
    """

    def lines(log: int) -> list[Mapping[str, object]]:
        event = line(log)
        return [] if event is None else [event]

    wrote = _write_all(home, tid, new, lines)
    return wrote[0] if wrote else None


def _write_all(
    home: str,
    tid: object,
    new: bool,
    lines: Callable[[int], Sequence[Mapping[str, object]]],
    then: Callable[[], None] | None = None,
) -> list[int] | None:
    """Write lines to a task's log, making sure the log starts with the task's name.

    It's every append's write, and gives the lines' numbers.

    Lines: asked of the open log once it's this writer's alone, for the events to write, in order; none for no line. A
    log with no line yet takes only a `named` one first, so a log always starts with its thread's name: where the
    first `named` was left out (its lock held, a full disk, a save refused), the file new made is taken away again
    (_drop_empty), else it is there and empty, and every other event is left out until a `named` starts it.
    """
    p = build_log_path(home, tid)
    return None if p is None else write_at(home, p, new, lines, then, starts="named")


def _append_held(
    log: int,
    p: str,
    lines: Callable[[int], Sequence[Mapping[str, object]]],
    then: Callable[[], None] | None,
    starts: str | None,
) -> list[int] | None:
    """Append lines' events to the open log while this writer holds its lock, and return their numbers.

    None for no line, or for a log with no line yet whose first event isn't of the kind starts names. A line cut short
    is taken off again, so the call fails as a missed line does; so is every line when then raises.
    """

    made = lines(log)
    size = os.fstat(log).st_size
    if not made or (starts and made[0].get("kind") != starts and not size):
        return None
    # a thread's first sizing says its work, but an old thread's moved in with it, whose kind no file of
    # its said (a `moved` line, in this write or before it): a fix or a change once its agent says so, or once
    # it grows past the plan size, a change (before_tool._sized_change)
    sized = [i for i, e in enumerate(made) if e.get("kind") == "sized"]
    unsaid = sized and not made[sized[0]].get("work") and not any(e.get("kind") == "moved" for e in made)
    if unsaid and not any(e["kind"] in ("sized", "moved") for e in read_open_events(log)):
        raise ValueError("not a thread event: its `work`")
    last, whole = _last(log)
    first, at = (last["n"] if last else 0) + 1, base.format_local_time()
    text = ""
    for n, event in enumerate(made, first):
        said = {k: v for k, v in event.items() if v is not None and v != ""}
        text += json.dumps({"n": n, "at": at, **said}) + "\n"
    # a last write cut off mid-line (a full disk) ends here, so this line isn't joined to it
    data = (text if whole else "\n" + text).encode()
    if os.write(log, data) != len(data):
        # part of a line is no line: what landed is taken off again while the log is still this writer's,
        # so the call fails as a missed line does and its number, and any ID minted for it, were never
        # given. Where that fails too, the next writer starts a line of its own after the part (above)
        os.ftruncate(log, size)
        raise OSError(errno.EIO, f"the thread log's line was cut short: {p}")
    if then is not None:
        try:
            then()
        except BaseException:
            os.ftruncate(log, size)  # the save's lines taken back out, as a line cut short is
            raise
    return list(range(first, first + len(made)))


def write_at(
    home: str,
    p: str,
    new: bool,
    lines: Callable[[int], Sequence[Mapping[str, object]]],
    then: Callable[[], None] | None = None,
    starts: str | None = None,
) -> list[int] | None:
    """Write events to the log at a path while holding its lock, and return their numbers.

    The events are lines', and p is below the data folder home.

    It is the thread log's write (_write_all) and the chat log's (chatlog.append_event). starts is the kind a log with
    no line yet must start with (a thread's `named`), or None for any. Raises as append does.
    """
    import fcntl  # lazy: start-up

    try:
        log = _open(home, p, os.O_RDWR | os.O_APPEND | (os.O_CREAT if new else 0), make=new)
    except FileNotFoundError:
        return None  # a thread from before the log: it has none
    try:
        lock = _open(home, p + ".lock", os.O_RDWR | os.O_CREAT)
        try:
            if not base.lock_within(lock, levers.THREAD_LOG_WAIT_SECONDS):
                raise TimeoutError(f"the thread log's lock stayed held: {p}")
            if not os.fstat(log).st_nlink:  # an empty log another writer made and took away while this one waited
                raise FileNotFoundError(errno.ENOENT, "the thread's log was taken away", p)
            try:
                return _append_held(log, p, lines, then, starts)
            finally:
                if new:
                    _drop_empty(home, p, log)
                fcntl.flock(lock, fcntl.LOCK_UN)
        finally:
            os.close(lock)
    finally:
        os.close(log)


def _drop_empty(home: str, p: str, log: int) -> None:
    """Delete a log this write may have made when it holds no line.

    It's done while the log is still this writer's (the save was refused or not written), so a thread whose first save
    failed has no log, as before it.

    Only the file open as log, by its identity; one that can't be taken away stays, empty, which every reader reads as
    no log.
    """
    if os.fstat(log).st_size:
        return
    names = os.path.relpath(p, home).split(os.sep)
    try:
        d = own.folder_fd(home, names[:-1])
        try:
            if own.read_stat(names[-1], dir_fd=d, follow_symlinks=False).st_ino == os.fstat(log).st_ino:
                os.unlink(names[-1], dir_fd=d)
        finally:
            os.close(d)
    except OSError:
        base.log_failure(f"threadlog: an empty log left {p}")


ASK_LINE = b'"kind": "ask"'  # an `ask` line as _write_all writes one (json.dumps): only a line's own key reads so
MOVED_LINE = b'"kind": "moved"'  # and a `moved` one


def _has_ask(log: int) -> bool:
    """Whether an open log is a typed task's, told by searching its bytes without parsing them.

    It's is_typed's answer: whether the bytes hold an `ask` or a `moved` line's kind.

    A text an agent or a person gave can't hold those bytes: inside a JSON text each `"` is written `\\"`. Cost: one
    read of the file, 1 ms at 2,000 long lines, where parsing them took 40 (tests/test_speed_budgets.py).
    """
    said = os.pread(log, os.fstat(log).st_size, 0)
    return ASK_LINE in said or MOVED_LINE in said


DIRTY_LINE = b'"dirty": true'  # a result's dirty field as _write_all writes it (json.dumps)


def has_field(home: str, tid: object, line: bytes) -> bool:
    """Whether a task's log holds a field, told by searching its bytes without parsing them.

    line is the field as _write_all writes one (ASK_LINE, DIRTY_LINE), as _has_ask looks for:

    Inside a JSON text each `"` is written `\\"`, so no text holds those bytes. False for a thread with no log. Raises
    OSError for one that can't be read.
    """
    p = build_log_path(home, tid)
    if p is None:
        return False
    try:
        fd = _open(home, p, os.O_RDONLY)
    except FileNotFoundError:
        return False
    try:
        return line in os.pread(fd, os.fstat(fd).st_size, 0)
    finally:
        os.close(fd)


def _has(log: int, steps: list[Step]) -> bool:
    """Whether a checklist is the one the log last kept.

    That's the log's last `steps` line.
    """
    last = _last(log, "steps")[0]
    return last is not None and last.get("steps") == steps


def keep_list(
    home: str, tid: object, steps: list[Step], again: Callable[[], list[Step] | None] | None = None
) -> int | None:
    """Keep a task's checklist in its log when it changed since the log last kept it.

    It's the list as a hook's read just found it, kept as a `steps` line when it isn't the log's last one: so a step
    added, reworded, moved, taken off, ticked or unticked each leaves the whole list, a read that finds nothing new
    leaves nothing, and a line left out once (the lock held, a full disk) is written by the next read.

    A typed thread's list is never kept: Shabash writes it from the log (threadfiles). By Shabash: a read saw the
    list, never who changed it. The list is held against the log's own last `steps` line, read from the log's end.
    When it differs, the list is read from its file once more (again; None: no list to keep) once the log is this
    writer's alone, and that is what's written: so two readers at once write it once, and a reader holding an older
    read never writes it over a newer line. Never raises: what stops it is said in errors.log. -> the line's number,
    or None when nothing is written.
    """
    p = build_log_path(home, tid)
    if p is None:
        return None

    def line(log: int) -> Event | None:
        if _has_ask(log):
            return None  # became typed since the look below
        now = steps if _has(log, steps) or again is None else again()
        return None if now is None or _has(log, now) else {"by": logshapes.SHABASH, "kind": "steps", "steps": now}

    try:
        fd = _open(home, p, os.O_RDONLY)
    except FileNotFoundError:
        return None  # no log: a thread from before it
    except OSError:
        base.log_failure(f"threadlog.keep_list {p}")
        return None
    try:
        # most reads find the log has it: one open and one read of its end, no lock. A typed thread's log is the
        # source of its list, so the file, a copy, is never kept back: told by one search of the log's bytes
        had = _has(fd, steps) or _has_ask(fd)
    finally:
        os.close(fd)
    try:
        return None if had else _write(home, tid, False, line)
    except OSError:
        base.log_failure(f"threadlog.keep_list {p}")
        return None


def note_event(home: str, tid: object, event: Event, new: bool = False) -> int | None:
    """Write one event to a task's log, recording a failure instead of raising it.

    It's append_event, for a writer that goes on whatever happens to the log: a hook, a read of a list.

    A log that can't be written (a full disk, a link in its place, a lock held past the wait) or an event that can't
    be one is said in errors.log, None is given, and the event is still in the file that holds it today.
    """
    try:
        return append_event(home, tid, event, new)
    except (OSError, ValueError):
        # by the log's file: which thread's line is missing
        base.log_failure(f"threadlog.note {build_log_path(home, tid)}")
        return None
