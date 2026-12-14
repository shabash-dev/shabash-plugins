"""The smallest pieces Shabash's other modules share, below both reads.py and common.py: where the data folder is,
whether the test suite is running, the real ~/.shabash a test never writes, the time stamp Shabash writes in its
files, the line errors.log gets, a lock that waits a bounded time, and the two ends every thread and process Shabash
starts keeps (started, waited).

Standard library only, and nothing of Shabash's: the hooks (plugin/hooks) and the receipt (plugin/scripts) carry a
byte copy of this file (mac/build.sh), and every hook imports it, so it stays small and imports nothing at start
that a hook doesn't need.
"""

from __future__ import annotations

import _thread, os, re, sys, time

TYPE_CHECKING = False  # typing.TYPE_CHECKING without importing typing (a hook's start-up time); mypy reads it as True
if TYPE_CHECKING:
    import datetime, subprocess, threading, types
    from typing import IO, Callable, Iterable, Iterator, Mapping, TypeVar, Union

    Th = TypeVar("Th", bound=threading.Thread)
    Ran = Union["subprocess.CompletedProcess[str]", "subprocess.CompletedProcess[bytes]"]  # a run of either kind

# the compiled app (and its hooks) never takes a SHABASH_* setting from the environment (rule 2); tests and a checkout do


def root_of(code: str) -> str:
    """Where the folders Shabash ships beside its code are (web, looks, playbooks, cloud, plugin, CHANGELOG.md), for
    the module in the folder code: in the app mac/build.sh puts them beside the code itself; in a checkout the code is
    the repo's engine/ and they're at the repo's root; the plugin's copies sit in plugin/hooks and plugin/scripts.
    A checkout is told by the page's source, web/, which only a checkout has (the app ships it built, as app.html), so
    the app's engine copied anywhere, $TMPDIR/engine included, still finds its folders beside it.
    Each module asks with its own folder, never this file's: a test can import the plugin's copy of this one."""
    up = os.path.dirname(code)
    return up if os.path.basename(code) == "engine" and os.path.isdir(os.path.join(up, "web")) else code


COMPILED = "__compiled__" in globals()

# IT's Claude Code settings on this Mac (pushed by MDM), which a person's own settings can't override
CLAUDE_MANAGED_SETTINGS = "/Library/Application Support/ClaudeCode/managed-settings.json"


class Misuse(BaseException):
    """A read made against the record's rules (a file read as a folder's that isn't in it, a person's file read as
    Shabash's own), found under the test suite only. A BaseException, so a step's own `except Exception` can't hide
    it from the test that made it."""


class Problem(Exception):
    """A failure whose words are for the person: what went wrong and what to do, said as it is on the page
    (failures.said). Never raised itself: a step raises ValueProblem or RuntimeProblem where it raised a ValueError or
    RuntimeError with words, so every `except` that caught one catches it exactly as before, and an exception class
    whose words are for the person (account.AccountError, ai.Refused...) names it beside its own base. Anything a
    step raises that isn't a Problem (Python's own KeyError, a library's ValueError) is a bug: its text is never
    shown, and failures.said writes it to errors.log."""


class ValueProblem(Problem, ValueError):
    """A ValueError whose words are for the person: what was asked can't be used, and why."""


class RuntimeProblem(Problem, RuntimeError):
    """A RuntimeError whose words are for the person: what was asked couldn't be done, and what to do."""


class ErrorLog:
    """One of the logs Shabash writes its own failures to: its file in the data folder, the file it rolls over to once
    it's past cap bytes (so it stays small enough to email), and the part of Shabash that writes it (crashes.PARTS)."""

    __slots__ = ("name", "old", "cap", "part")

    def __init__(self, name: str, old: str, cap: int, part: str) -> None:
        self.name, self.old, self.cap, self.part = name, old, cap, part


# the engine's log (failures.log_error, server.py's guard, reads) and the hooks' (agentio.trace): the one table every
# writer and reader of them (tools/morning.py) takes the names and caps from
ENGINE_LOG = ErrorLog("errors.log", "errors.old.log", 2_000_000, "engine")
HOOK_LOG = ErrorLog("hook-errors.log", "hook-errors.log.old", 500_000, "hook")
ERROR_LOGS = (ENGINE_LOG, HOOK_LOG)


def data_home(compiled: bool = COMPILED) -> str:
    """The data folder as the environment names it right now: ~/.shabash, or $SHABASH_HOME in the tests and a
    checkout (the one environment variable a hook reads, CLAUDE.md rule 2). compiled: the caller's own sign of the
    compiled app (common's, flags'), which never takes it from the environment."""
    return os.path.expanduser((None if compiled else os.environ.get("SHABASH_HOME")) or "~/.shabash")


GUIDE_PAGES = (
    "checklists",
    "_guide",
    "standards",
)  # where in the data folder standards.guide writes the pages Claude reads


def tests_way(compiled: bool = COMPILED) -> str:
    """How Shabash tells Claude to run tests, wherever it does: the way the guide's testing page says (tests.md, or a
    team's or the person's own page of that name in its place: standards.pages), never a test command of Shabash's.
    Everyone's tests differ, so Shabash names where theirs are written, not how to run them."""
    return f"the way `{shorten_home_path(os.path.join(data_home(compiled), *GUIDE_PAGES, 'tests.md'))}` says"


def in_suite() -> bool:
    """Running under the test suite: unittest is loaded. The sign every process has, the hooks too (they read no
    environment but SHABASH_HOME); the engine's common.testing adds the suite's own SHABASH_TESTING for the steps a
    test starts."""
    return not COMPILED and "unittest" in sys.modules


def real_data() -> str:
    """Your real ~/.shabash, from the user database rather than $HOME (tests point HOME at made-up Macs)."""
    import pwd

    return os.path.realpath(os.path.join(pwd.getpwuid(os.getuid()).pw_dir, ".shabash"))


def format_local_time(t: float | None = None) -> str:
    """A time (now, when none is given) the way Shabash writes times in its files: local, to the second,
    2026-10-04T09:30:00."""
    return time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(time.time() if t is None else t))


def append_error(folder: str, where: str, log: ErrorLog = ENGINE_LOG, words: bool = True) -> None:
    """The exception being handled, appended to folder's log (errors.log, else the hooks' hook-errors.log) headed by the
    time and where it happened, and the log rolled over to its old file once it's past its cap: the one writer of both
    logs, so every line has one format (failures.log_error, server.py, reads, agentio.trace). A failure that raised
    nothing (a hook's step GitHub didn't answer in time) is written with Python's "NoneType: None" for its traceback.
    words False: the error's own words (a path, a command) are left out, and only its type and Shabash's lines stay.
    Raises OSError when it can't be written: the caller says what that means."""
    import traceback

    if words:
        said = traceback.format_exc()
    else:
        kind, _, tb = sys.exc_info()
        said = "".join(traceback.format_tb(tb)) + (kind.__name__ if kind else "NoneType") + "\n"
    p = os.path.join(folder, log.name)
    with open(p, "a") as fh:
        fh.write(f"--- {format_local_time()} {where}\n{said}")
    if os.path.getsize(p) > log.cap:
        os.replace(p, os.path.join(folder, log.old))


# Where macOS keeps temp folders ($TMPDIR is under /private/var/folders; /tmp is /private/tmp): fixed, never read
# from the environment
TEMP_ROOTS = ("/private/tmp", "/private/var/folders")


def shorten_home_path(path: str) -> str:
    """A path as Shabash shows one: ~ for your home folder when the path is in it, else as it is (/Users/robin2/x
    isn't in /Users/robin, so it stays as it is). The one way every screen, report and hook says a path."""
    home = os.path.expanduser("~").rstrip(os.sep)
    return "~" + path[len(home) :] if path and (path == home or path.startswith(home + os.sep)) else path


# ---------- a value read from JSON (a file, a request, an answer), as its reader needs it ----------
# Each is total: a value of another shape reads as the empty one, never raises. A reader that must refuse a shape no
# writer sends raises beside these, where it reads it.


def make_plain_line(t: object) -> str:
    """One line of plain text, as a list step keeps it: no comment markers (they carry a list file's own flags) and no
    line breaks, its spaces run together."""
    return re.sub(r"\s+", " ", str(t or "").replace("<!--", "").replace("-->", "")).strip()


def ensure_text(v: object) -> str:
    """v when it's text, else ""."""
    return v if isinstance(v, str) else ""


def maybe_text(v: object) -> str | None:
    """v when it's text, else None: a field its writer leaves out or sets to null."""
    return v if isinstance(v, str) else None


def ensure_object(v: object) -> dict[str, object]:
    """v when it's an object, else {}."""
    return v if isinstance(v, dict) else {}


def message_words(d: dict[str, object]) -> str:
    """A chat line's words, as Grok Build writes them: its content (or message, or text), a list of parts joined by
    lines; "" for none."""
    body = d.get("content") if d.get("content") is not None else d.get("message") or d.get("text")
    if isinstance(body, list):
        parts = [b["text"] if isinstance(b, dict) and isinstance(b.get("text"), str) else b for b in body]
        body = "\n".join(p for p in parts if isinstance(p, str))
    return body if isinstance(body, str) else ""


def grok_reply(d: dict[str, object]) -> bool:
    """A Grok Build chat line is the agent's reply: its type (or role) assistant or agent_message, or its role assistant."""
    return (d.get("type") or d.get("role")) in ("assistant", "agent_message") or d.get("role") == "assistant"


def ensure_list(v: object) -> list[object]:
    """A copy of v when it's a list, else []: a reader checks each item it uses."""
    return list(v) if isinstance(v, list) else []


def filter_dicts(v: object) -> list[dict[str, object]]:
    """The objects in v when it's a list, each as it is; anything else in it, or a v that isn't a list, names none."""
    return [x for x in v if isinstance(x, dict)] if isinstance(v, list) else []


def dicts_by_key(v: object) -> dict[str, dict[str, object]]:
    """The objects in v when it's an object, by their keys, each as it is; anything else in it, or a v that isn't an
    object, names none."""
    return {k: x for k, x in v.items() if isinstance(x, dict)} if isinstance(v, dict) else {}


def filter_texts(v: object) -> list[str]:
    """The text items in v when it's a list, each as it is; anything else in it, or a v that isn't a list, names none."""
    return [x for x in v if isinstance(x, str)] if isinstance(v, list) else []


def maybe_whole(v: object) -> int | None:
    """v when it's a whole number (a JSON true is no number), else None."""
    return v if isinstance(v, int) and not isinstance(v, bool) else None


def maybe_number(v: object) -> float | None:
    """v when it's a number, whole or not (a JSON true is no number), else None."""
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def find_value_at(v: object, *keys: str) -> object:
    """The value at keys through nested objects: find_value_at(e, "message", "content") is e["message"]["content"]; None where a
    step isn't an object or lacks its key."""
    for k in keys:
        if not isinstance(v, dict):
            return None
        v = v.get(k)
    return v


def cursor_zone(sign: str, hours: str, minutes: str | None) -> datetime.timezone:
    """The time zone of a time as Cursor writes one, "UTC-4" or "UTC+5:30" (sign, hours, minutes or None); raises
    ValueError for an offset no zone has (a day or more)."""
    import datetime

    off = (int(hours) * 60 + int(minutes or 0)) * (1 if sign == "+" else -1)
    return datetime.timezone(datetime.timedelta(minutes=off))


def program_failed(r: subprocess.CompletedProcess[str], program: str) -> RuntimeProblem:
    """The failure of a program that exited non-zero, in its own words: the end of what it wrote (its errors first),
    else that it exited with its code."""
    return RuntimeProblem((r.stderr or r.stdout or f"{program} exited {r.returncode}").strip()[-300:])


def json_object(line: str | bytes) -> dict[str, object] | None:
    """A JSONL line's record, or None for a line that holds none: one cut off mid-write (its writer is still at it) or
    JSON of another shape (a list, a string, null). Its reader skips it and reads on."""
    import json

    try:
        d = json.loads(line)
    except ValueError:
        return None
    return d if isinstance(d, dict) else None


def file_text(v: object, sort_keys: bool = False) -> str:
    """A JSON file's text as Shabash hands it to the person's agent to write (srv_job.write_by_agent): indented, every
    character past ASCII and every "<" and "&" escaped, so the fence around it changes none of it (fences.neutral) and
    it reads back as the same value."""
    import json

    t = json.dumps(v, indent=2, sort_keys=sort_keys, ensure_ascii=True)
    return t.replace("<", "\\u003c").replace("&", "\\u0026") + "\n"


def is_compaction(d: dict[str, object]) -> bool:
    """Whether a Claude Code transcript's record marks a compaction: what follows it starts a new prompt."""
    return d.get("type") == "system" and d.get("subtype") == "compact_boundary"


def own_turn(d: Mapping[str, object]) -> bool:
    """Whether a Claude Code transcript's record is one of the chat's own turns: a user or assistant line, never a
    subagent's (isSidechain), which ran somewhere else."""
    return d.get("type") in ("user", "assistant") and not d.get("isSidechain")


def json_file(opened: Callable[[], IO[str]]) -> object:
    """The JSON value in the file opened() opens, or None when there's none: no file, one that can't be opened, or one
    that doesn't parse (cut off mid-write, or not JSON). A file that holds JSON null reads the same."""
    import json

    try:
        with opened() as fh:
            value: object = json.load(fh)
    except (OSError, ValueError):
        return None  # missing, unreadable or not JSON: no value, as the docstring says
    return value


def json_file_object(opened: Callable[[], IO[str]]) -> dict[str, object] | None:
    """The JSON object in the file opened() opens, or None when there's no usable one (json_file), or it holds JSON of
    another shape (a list, a string), so a file cut off mid-write or written by someone else can't crash its reader."""
    value = json_file(opened)
    return value if isinstance(value, dict) else None


def json_records(lines: Iterable[str], has: str | None = None) -> Iterator[dict[str, object]]:
    """Each line's record (json_object), in order, the lines that hold none skipped and the rest read. has: text every
    wanted line contains, tested before a line is parsed (a big file whose wanted lines are rare)."""
    for line in lines:
        if has is not None and has not in line:
            continue
        d = json_object(line)
        if d is not None:
            yield d


TRIM_AT, TRIM_TO = (
    900_000,
    300_000,
)  # a log cut back as it's written: past the first many bytes, to about its last second

# The line a cut adds at the log's end before it reads the log (cut): the lines before it are the ones it read. No
# record is this line (each is a JSON object), so every reader skips it as a line it can't parse; one stays in the log
# only when its cut was stopped, and the next cut takes it out.
CUT_MARK = b"#cut\n"


def append_lines(
    path: str, recs: Iterable[Mapping[str, object]], older: Callable[[bytes, bytes], bytes] | None = None
) -> None:
    """Each record as one line at the end of path, all in one write (append_log_bytes). older: path is a log cut back
    as it's written, past TRIM_AT bytes to about its last TRIM_TO, and older(the lines a cut drops, those it keeps)
    gives the dropped lines to keep all the same."""
    import json

    append_log_bytes(path, b"".join(json.dumps(dict(r)).encode() + b"\n" for r in recs))
    if older:

        def keep_last(raw: bytes) -> bytes:
            at = raw.rfind(b"\n", 0, max(0, len(raw) - TRIM_TO)) + 1
            return older(raw[:at], raw[at:]) + raw[at:]

        trim_log(path, keep_last, over=TRIM_AT)


def append_log_bytes(path: str, text: bytes, seen: bool = False) -> bytes:
    """text, whole lines, at the end of path in one write, which macOS puts whole at the file's end, after whatever
    another process wrote: nobody waits for a lock, so a hook that hangs holds up no other chat's. A cut (cut) that
    replaced the log without reading text leaves it in the file it replaced: it's written again in the new one
    (_held). -> when seen, the log through text, in the file that keeps it; else b""."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    while True:
        fd = os.open(path, os.O_RDWR | os.O_APPEND | os.O_CREAT, 0o600)
        try:
            held = _held(path, fd, _write_end(fd, path, text), seen)
        finally:
            os.close(fd)
        if held is not None:
            return held


def _write_end(fd: int, path: str, text: bytes) -> int:
    """text in one write at the end of fd's file, path's -> where it ends there. A line cut short before it (by a full
    disk) leaves text a line of its own."""
    size = os.fstat(fd).st_size
    cut_short = size and os.pread(fd, 1, size - 1) != b"\n"
    data = (b"\n" if cut_short else b"") + text
    wrote = os.write(fd, data)
    if wrote != len(data):
        raise OSError(f"{wrote} of {len(data)} bytes written to {path}")
    return os.lseek(fd, 0, os.SEEK_CUR)  # O_APPEND left the offset at the end of this write, wherever it went


def _held(path: str, fd: int, end: int, seen: bool) -> bytes | None:
    """Whether what fd's file holds through end is kept in the log at path -> None when it isn't, else (when seen) the
    log through end. A cut still being made may have read the log before it: taking away its new file stops it (cut).
    Then either the log is still fd's file, or a cut had already replaced it, and read through end (its mark after end)
    or not."""
    remove_if_there(path + ".tmp")  # no cut being made is the usual case
    try:
        now = os.stat(path)
    except FileNotFoundError:  # not a shortcut: the log isn't there any more (nothing of Shabash's removes one:
        # the person, or another program, did), so neither is anything in it
        return b""
    if os.path.samestat(now, os.fstat(fd)):
        return os.pread(fd, end, 0) if seen else b""
    raw = os.pread(fd, os.fstat(fd).st_size, 0)
    mark = raw.rfind(b"\n" + CUT_MARK)  # the cut that replaced it: the last to read it (one at a time)
    if mark < 0 or end > mark + 1:
        return None
    return raw[:end] if seen else b""


def log_lines(raw: bytes) -> Iterator[bytes]:
    """Each whole line of a log's bytes, its newline kept, in order: a line cut short at the end (still being written)
    and a cut's mark (CUT_MARK, no part of the log) left out. How every reader of a log a cut makes sees its lines."""
    for x in raw.split(b"\n")[:-1]:
        if x + b"\n" != CUT_MARK:
            yield x + b"\n"


def trim_log(path: str, rewrite: Callable[[bytes], bytes], over: int = 0, said: str | None = None) -> bool:
    """The log at path replaced by rewrite(its lines), when it's past over bytes, one cut at a time: while another
    process is making one, or hangs making one, this leaves it to a later call -> whether it was replaced. The new file
    is there before the mark that says what was read (CUT_MARK), so a line written after the mark finds it and takes
    it away (_held): the cut is left to a later call, and the line stays. Written whole beside the log and renamed over
    it, so a reader sees the log before or after, never part of either. A writer that locks the log itself (an older
    build's) waits from the mark to the rename. said: a cut left to a later call is written to
    errors.log under it (log_failure), so one put off again and again can be seen there."""
    import fcntl

    try:
        if os.path.getsize(path) <= over:
            return False
    except FileNotFoundError:  # not a shortcut: the log isn't there any more (nothing of Shabash's removes one: the
        return False  # person, or another program, did), so there's nothing to cut
    try:
        with open(path + ".lock", "w") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            fd = os.open(path, os.O_RDWR | os.O_APPEND)
            try:
                # older builds wrote the read record under the log's own flock, and a hook of one can still be
                # running as the app is updated: held from the mark to the rename, it waits for the new file and writes
                # its line there. This build's writers take no lock, so it holds none of them up
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                if not os.path.samestat(os.fstat(fd), os.stat(path)):
                    raise InterruptedError(f"{path} was replaced as its cut began")  # by such a build's compaction
                with os.fdopen(os.open(path + ".tmp", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "wb") as out:
                    raw = os.pread(fd, _write_end(fd, path, CUT_MARK), 0)
                    out.write(rewrite(b"".join(log_lines(raw))))
                    out.flush()
                    os.fsync(out.fileno())  # its bytes on disk before its name is the log's
                os.replace(path + ".tmp", path)
                return True
            finally:
                os.close(fd)  # and its flock, once the new file is the log
    except OSError:  # not a shortcut: the log is whole as it is. Another's cut is being made, a line stopped this one,
        if said:  # or the disk is full: a later call's cut comes
            log_failure(said)
        return False


# the files (device, inode) a wait past its limit is still parked on, in this process: at most one each
_LATE: dict[tuple[int, int], bool] = {}


def lock_within(fd: int, seconds: float) -> bool:
    """An exclusive lock on fd, waited for until seconds have gone (0: tried once), never longer: True when held. On
    False the caller must close fd and never lock it again (a wait past its limit may still take and let go the lock
    of that open file). The read record's (reads.py), and the checklist index's (listindex.py).
    A held lock is waited for by a blocking flock, woken as its holder lets go, on a thread of its own beside the limit
    (a flock can't be given one). Past the limit that thread is parked: it takes the lock when it comes and lets it go
    at once, on its own copy of fd, which it closes, so nothing it holds outlives the other's hold. While one is parked
    on a file, a call for that file's lock that can't have it at once says False without waiting: the lock has
    already stayed held past a whole limit, and the parked threads stay one a file."""
    import fcntl, threading  # lazily: a process that writes no record never needs them

    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return True
    except BlockingIOError:
        if seconds <= 0:
            return False
    st = os.fstat(fd)
    key = (st.st_dev, st.st_ino)
    if key in _LATE:
        return False
    mine = os.dup(fd)  # the same open file, so its lock is fd's, on an fd the caller never closes or reuses
    state, turn, done = {"held": False, "late": False, "ended": False}, threading.Lock(), threading.Event()

    def take() -> None:
        try:
            fcntl.flock(mine, fcntl.LOCK_EX)
            with turn:
                state["held"] = not state["late"]
                if state["late"]:
                    fcntl.flock(mine, fcntl.LOCK_UN)
        except Exception:  # not a shortcut: said by name; the lock isn't held, and the caller hears False
            log_failure("base.lock_within")
        finally:
            with turn:
                state["ended"] = True  # a caller past its limit after this parks nothing
                if state["late"]:
                    _LATE.pop(key, None)  # unparked, however its flock ended
            os.close(mine)
            done.set()

    start_thread(threading.Thread(target=take, daemon=True, name="lock_within"), lambda: os.close(mine))
    # timer: L the caller's limit beside the holder letting go
    done.wait(seconds)
    with turn:
        state["late"] = not state["held"] and not state["ended"]
        if state["late"]:
            _LATE[key] = True
        return state["held"]


def start_thread(thread: Th, undo: Callable[[], object] | None = None) -> Th:
    """thread (or threading.Timer) started, and given back. When it can't start (RuntimeError: the process is at its
    thread limit), undo runs first and the error goes on to the caller: whatever was set for the thread to end (a
    running flag, a held lock, a process it was to follow) never stays as if it ran. The caller sets that state before
    calling, where no other thread can see it before the start (under its lock), or after this returns."""
    try:
        thread.start()
    except BaseException:
        if undo is not None:
            undo()
        raise
    return thread


# every started process Shabash waits on now (waited, run_grouped), so the engine's end stops them all (stop_waited)
_WAITED: set[subprocess.Popen[str] | subprocess.Popen[bytes]] = set()
_WAITED_LOCK = _thread.allocate_lock()  # _thread: a builtin module, so a hook's start imports nothing more


def _waiting(p: subprocess.Popen[str] | subprocess.Popen[bytes], on: bool) -> None:
    with _WAITED_LOCK:
        if on:
            _WAITED.add(p)
        else:
            _WAITED.discard(p)


def stop_waited() -> None:
    """Kill every started process this process waits on now.

    Each goes with what it started in a session of its own (kill_process_group). For the engine's end
    (server.end_on_term), so a background run or an AI call never outlives the app; each waiter then ends as a killed
    process makes it end."""
    with _WAITED_LOCK:
        live = list(_WAITED)
    for p in live:
        kill_process_group(p)


class waited:
    """A started process, used as `with waited(p) as p:` (p from own.popen, reads.start_process): at the block's end,
    on every path, its pipes are closed and it is waited for (Popen's own with), and when the block raises it is killed
    first, as subprocess.run does, so a step whose output handling fails is never left running or unreaped. While the
    block runs the engine's end stops it (stop_waited)."""

    def __init__(self, p: subprocess.Popen[str]) -> None:
        self.p = p

    def __enter__(self) -> subprocess.Popen[str]:
        _waiting(self.p, True)
        return self.p

    def __exit__(
        self, kind: type[BaseException] | None, err: BaseException | None, tb: types.TracebackType | None
    ) -> None:
        try:
            if kind is not None:
                kill_process_group(self.p)
            self.p.__exit__(kind, err, tb)
        finally:
            _waiting(self.p, False)


def stop_process(p: subprocess.Popen[str]) -> None:
    """A started process ended now: killed (kill_process_group), its pipes closed and waited for (waited's end, on a
    raise)."""
    kill_process_group(p)
    with waited(p):
        pass


def kill_process_group(p: subprocess.Popen[str] | subprocess.Popen[bytes]) -> None:
    """p killed, and with it every program it started in turn when p leads a process group of its own (started with
    start_new_session): Popen.kill reaches only p, so a program p started (an agent's tool, a compressor) would keep
    running and keep p's output open (Python's subprocess docs; os.killpg). Every kill of a started process comes
    here. A p that already ended has no group to reach: it's killed as Popen.kill does, which does nothing then."""
    import signal

    if p.returncode is not None:
        return  # waited for already: its pid may be another program's now (Popen.send_signal's own check)
    try:
        if os.getpgid(p.pid) == p.pid:
            os.killpg(p.pid, signal.SIGKILL)
            return
    except OSError:  # gone already (ProcessLookupError): no group left to reach
        if p.poll() is not None:
            return
    p.kill()


def run_grouped(
    argv: list[str],
    *,
    timeout: float | None = None,
    input: str | bytes | None = None,
    capture_output: bool = False,
    cwd: str | None = None,
    env: Mapping[str, str] | None = None,
    stdin: int | None = None,
    umask: int = -1,
    text: bool = False,
    errors: str | None = None,
) -> Ran:
    """subprocess.run(argv, ...) for a run with no terminal to ask at, in a session of its own (start_new_session),
    so when its time runs out, or the wait for it raises, every program it started goes with it (kill_process_group):
    subprocess.run kills only the program it started. Raises TimeoutExpired as subprocess.run does. reads.run_process
    and own's runs come here for a run given start_new_session."""
    import subprocess

    out_to = subprocess.PIPE if capture_output else None
    with subprocess.Popen(
        argv,
        stdin=subprocess.PIPE if input is not None else stdin,
        stdout=out_to,
        stderr=out_to,
        cwd=cwd,
        env=env,
        umask=umask,
        text=text,
        errors=errors,
        start_new_session=True,
    ) as p:
        _waiting(p, True)  # the engine's end stops it (stop_waited)
        try:
            out, err = p.communicate(input, timeout=timeout)
        except BaseException:
            kill_process_group(p)
            p.wait()
            raise
        finally:
            _waiting(p, False)
        return subprocess.CompletedProcess(p.args, p.returncode, out, err)


def log_failure(where: str) -> None:
    """The exception being handled, in the data folder's errors.log under where (append_error), never the real one
    under the suite. Never raises: saying it failed must never become a second failure. For the code that runs
    without the engine's failures.log_error (the receipt in plugin/scripts, this module's own lock)."""
    try:
        data = data_home()
        if os.path.isdir(data) and not (in_suite() and os.path.realpath(data) == real_data()):
            append_error(data, where)
    except OSError:
        pass  # see the docstring


def remove_if_there(path: str, failure: str | None = None) -> None:
    """Remove a file, and count one that's already gone as removed.

    A file never made, or removed a moment ago, is what removing it was for. Any other OSError is said in errors.log
    under failure (log_failure) when one is named, and raised when not.
    """
    try:
        os.remove(path)
    except FileNotFoundError:
        pass  # gone already: what removing it was for
    except OSError:
        if failure is None:
            raise
        log_failure(failure)  # anything else is a failure, said; the caller goes on as it would have


def parse_iso(text: str) -> datetime.datetime:
    """Read an ISO 8601 time, a trailing Z included, as a datetime.

    The Z is read as UTC, since this Python's own reader takes only "+00:00"; a time written with no zone stays naive.
    ValueError when the text doesn't read as a time.
    """
    import datetime

    return datetime.datetime.fromisoformat(text.replace("Z", "+00:00"))


def parse_epoch(iso: str) -> float:
    """Return an ISO time as epoch seconds; 0 for one that doesn't parse.

    Claude Code writes its times in UTC, ending in Z. A time with no zone is read as local time, as Shabash writes
    them (format_local_time)."""
    try:
        t = parse_iso(iso)
    except ValueError:
        return 0.0
    return (t if t.tzinfo else t.astimezone()).timestamp()


def make_thread_key(s: str | None) -> str:
    """A task's name as its thread key: lower case, every run of other characters one hyphen ("Pitch deck v2" ->
    "pitch-deck-v2"). marks, the sorter (digest) and build.py match tasks by it, so all must make it the same way."""
    import re

    return re.sub(r"[^a-z0-9]+", "-", (s or "").lower()).strip("-")


def std_check_id(check: Mapping[str, object]) -> str:
    """A team-standard check's ID as the app stores it: "std:" and the check's own id, or its name as a slug when the
    team's hand-written .shabash/checks.json gave it none (build.py, srv_checks.py and receipt.py read it alike)."""
    own = check.get("id")
    if own:
        return "std:" + str(own)
    name = check.get("name") or ""
    if not isinstance(name, str):  # a name that isn't text raises, as it did: its readers keep only checks with one
        raise TypeError(f"a check's name isn't text: {name!r}")
    return "std:" + make_thread_key(name)


def team_check_id(check: Mapping[str, object]) -> str:
    """The team check a check is, by ID, so yours and the team's are matched by it and never by name: a team standard's
    check as the app stores it ("std:…") is itself; one of yours added from a team's keeps the one it came from
    (`from`); any other of yours is the check a standard made from it holds (srv_checks.post_standard keeps its id).
    A check the Team page shares (its id from Shabash's server) is "std:" and that id, as a copy of it records."""
    own = str(check.get("id") or "")
    return own if own.startswith("std:") else str(check.get("from") or "std:" + own)
