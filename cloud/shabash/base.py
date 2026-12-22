"""The smallest pieces Shabash's other modules share, such as its data folder and its error log.

They sit below both reads.py and common.py: where the data folder is, whether the test suite is running, the
real ~/.shabash a test never writes, the time stamp Shabash writes in its files, the line errors.log gets, a
lock that waits a bounded time, and the end every thread Shabash starts keeps (start_thread). A process's is
childprocesses.waited.

Standard library only, and nothing of Shabash's: the hooks (plugin/hooks) and the receipt (plugin/scripts)
carry a byte copy of this file (mac/build.sh), and every hook imports it, so it stays small and imports
nothing at start that a hook doesn't need.
"""

from __future__ import annotations

import json, os, re, sys, threading, time

TYPE_CHECKING = False  # typing.TYPE_CHECKING without importing typing (a hook's start-up time); mypy reads it as True
if TYPE_CHECKING:
    import datetime, subprocess
    from typing import IO, Callable, Iterable, Iterator, Mapping, TypeVar

    Th = TypeVar("Th", bound=threading.Thread)

# the compiled app (and its hooks) never takes a SHABASH_* setting from the environment (rule 2); tests and a checkout do


def root_of(code: str) -> str:
    """Return the folder that holds what Shabash ships beside its code, for a module in the given folder.

    Those are web, looks, playbooks, cloud, plugin and CHANGELOG.md, and code is the module's folder: in the app
    mac/build.sh puts them beside the code itself; in a checkout the code is the repo's engine/ and they're at the
    repo's root; the plugin's copies sit in plugin/hooks and plugin/scripts. A checkout is told by the page's
    source, web/, which only a checkout has (the app ships it built, as app.html), so the app's engine copied
    anywhere, $TMPDIR/engine included, still finds its folders beside it. Each module asks with its own folder,
    never this file's: a test can import the plugin's copy of this one.
    """
    up = os.path.dirname(code)
    return up if os.path.basename(code) == "engine" and os.path.isdir(os.path.join(up, "web")) else code


COMPILED = "__compiled__" in globals()

# IT's Claude Code settings on this Mac (pushed by MDM), which a person's own settings can't override
CLAUDE_MANAGED_SETTINGS = "/Library/Application Support/ClaudeCode/managed-settings.json"


class Misuse(BaseException):
    """A file read that breaks the rules of the read record, raised under the test suite only.

    It's a file read as a folder's that isn't in it, or a person's file read as Shabash's own. A BaseException, so
    a step's own `except Exception` can't hide it from the test that made it.
    """


class Problem(Exception):
    """A failure whose words are for the person: what went wrong and what to do.

    They're said as they are on the page (failures.explain_failure). Never raised itself: a step raises
    ValueProblem or RuntimeProblem where it raised a ValueError or RuntimeError with words, so every `except` that
    caught one catches it exactly as before, and an exception class whose words are for the person
    (account.AccountError, ai.Refused...) names it beside its own base. Anything a step raises that isn't a
    Problem (Python's own KeyError, a library's ValueError) is a bug: its text is never shown, and
    failures.explain_failure writes it to errors.log.
    """


class ValueProblem(Problem, ValueError):
    """A ValueError whose words are for the person: what was asked can't be used, and why."""


class RuntimeProblem(Problem, RuntimeError):
    """A RuntimeError whose words are for the person: what was asked couldn't be done, and what to do."""


class ErrorLog:
    """One of the logs Shabash writes its own failures to.

    It holds the log's file in the data folder, the file it rolls over to once it's past cap bytes (so it stays
    small enough to email), and the part of Shabash that writes it (crashes.PARTS).
    """

    __slots__ = ("name", "old", "cap", "part")

    def __init__(self, name: str, old: str, cap: int, part: str) -> None:
        self.name, self.old, self.cap, self.part = name, old, cap, part


# the engine's log (failures.log_error, server.py's guard, reads) and the hooks' (agentio.trace): the one table every
# writer and reader of them (tools/morning.py) takes the names and caps from
ENGINE_LOG = ErrorLog("errors.log", "errors.old.log", 2_000_000, "engine")
HOOK_LOG = ErrorLog("hook-errors.log", "hook-errors.log.old", 500_000, "hook")
ERROR_LOGS = (ENGINE_LOG, HOOK_LOG)


def is_under(path: str, top: str) -> bool:
    """Whether a path is a folder or inside it, as the two are spelled: nothing on disk is looked up.

    Give it real paths where a link must not lead outside. flags.is_within also takes two spellings of one folder.
    """
    return path == top or path.startswith(top.rstrip(os.sep) + os.sep)


def data_home(compiled: bool = COMPILED) -> str:
    """Return the path of Shabash's data folder, as the environment names it right now.

    That's ~/.shabash, or $SHABASH_HOME in the tests and a checkout (the one environment variable a hook reads,
    AGENTS.md rule 2). compiled: the caller's own sign of the compiled app (common's, flags'), which never takes
    it from the environment.
    """
    return os.path.expanduser((None if compiled else os.environ.get("SHABASH_HOME")) or "~/.shabash")


# where in the data folder standards.write_guide writes the pages Claude reads
GUIDE_PAGES = (
    "checklists",
    "_guide",
    "standards",
)


def tests_way(compiled: bool = COMPILED) -> str:
    """Return the words that tell the agent how to run tests, pointing at the guide's testing page.

    Shabash says it this way wherever it does: the way that page says (tests.md, or a team's or the person's own
    page of that name in its place: standards.read_guide_pages), never a test command of Shabash's. Everyone's
    tests differ, so Shabash names where theirs are written, not how to run them.
    """
    return f"the way `{shorten_home_path(os.path.join(data_home(compiled), *GUIDE_PAGES, 'tests.md'))}` says"


def in_suite() -> bool:
    """Whether this process is running under the test suite.

    It is when unittest is loaded, and never in the compiled app. The sign every process has, the hooks too (they
    read no environment but SHABASH_HOME); the engine's common.is_testing adds the suite's own SHABASH_TESTING for
    the steps a test starts.
    """
    return not COMPILED and "unittest" in sys.modules


def real_data() -> str:
    """Return the path of the person's real data folder, even while a test points elsewhere.

    It's ~/.shabash, from the user database rather than $HOME (tests point HOME at made-up Macs).
    """
    import pwd  # lazy: start-up

    return os.path.realpath(os.path.join(pwd.getpwuid(os.getuid()).pw_dir, ".shabash"))


def format_local_time(t: float | None = None) -> str:
    """Write a time the way Shabash does in its files: local, to the second.

    It looks like 2026-10-04T09:30:00, and is now when no time is given.
    """
    return time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(time.time() if t is None else t))


def append_error(folder: str, where: str, log: ErrorLog = ENGINE_LOG, words: bool = True) -> None:
    """Append the exception being handled to a log in a folder, as one entry.

    The log is errors.log, else the hooks' hook-errors.log (failures.log_error, server.py, reads, agentio.trace). A
    failure that raised nothing (a hook's step GitHub didn't answer in time) is written with Python's
    "NoneType: None" for its traceback. words False: the error's own words (a path, a command) are left out, and
    only its type and Shabash's lines stay. Raises OSError when it can't be written: the caller says what that
    means.
    """
    import traceback  # lazy: start-up

    if words:
        said = traceback.format_exc()
    else:
        kind, _, tb = sys.exc_info()
        said = "".join(traceback.format_tb(tb)) + (kind.__name__ if kind else "NoneType") + "\n"
    append_entry(folder, where, said, log)


def append_entry(folder: str, where: str, said: str, log: ErrorLog) -> None:
    """Append one entry to a log in a folder, and roll the log over when it's too big.

    The entry is headed by the time and where it happened, then said, which ends in a line break. The log becomes
    its old file once it's past its cap. This is the one writer of both logs, so every entry has one format: an
    exception (append_error), or a program a hook left running that failed (detached.run_program). Raises OSError
    when it can't be written: the caller says what that means.
    """
    p = os.path.join(folder, log.name)
    with open(p, "a") as fh:
        fh.write(f"--- {format_local_time()} {where}\n{said}")
    if os.path.getsize(p) > log.cap:
        os.replace(p, os.path.join(folder, log.old))


# Where macOS keeps temp folders ($TMPDIR is under /private/var/folders; /tmp is /private/tmp): fixed, never read
# from the environment
TEMP_ROOTS = ("/private/tmp", "/private/var/folders")


def shorten_home_path(path: str) -> str:
    """Write a path as Shabash shows one, with a tilde for the person's home folder.

    A path outside the home folder stays as it is (/Users/robin2/x isn't in /Users/robin, so it does too). The one
    way every screen, report and hook says a path.
    """
    home = os.path.expanduser("~").rstrip(os.sep)
    return "~" + path[len(home) :] if path and (path == home or path.startswith(home + os.sep)) else path


# ---------- a value read from JSON (a file, a request, an answer), as its reader needs it ----------
# Each is total: a value of another shape reads as the empty one, never raises. A reader that must refuse a shape no
# writer sends raises beside these, where it reads it.


def make_plain_line(t: object) -> str:
    """Turn a value into one line of plain text, as a checklist step keeps it.

    It has no comment markers (they carry a list file's own flags) and no line breaks, and its spaces are run
    together.
    """
    return re.sub(r"\s+", " ", str(t or "").replace("<!--", "").replace("-->", "")).strip()


def ensure_text(v: object) -> str:
    """v when it's text, else ""."""
    return v if isinstance(v, str) else ""


def maybe_text(v: object) -> str | None:
    """v when it's text, else None: a field its writer leaves out or sets to null."""
    return v if isinstance(v, str) else None


def ensure_object(v: object) -> dict[str, object]:
    """Return a value when it's an object, else an empty one."""
    return v if isinstance(v, dict) else {}


def message_words(d: dict[str, object]) -> str:
    """Return the words of one message in a Grok Build session, or an empty text when it has none.

    They're its content (or message, or text), where a list of parts is joined by lines.
    """
    body = d.get("content") if d.get("content") is not None else d.get("message") or d.get("text")
    if isinstance(body, list):
        parts = [b["text"] if isinstance(b, dict) and isinstance(b.get("text"), str) else b for b in body]
        body = "\n".join(p for p in parts if isinstance(p, str))
    return body if isinstance(body, str) else ""


def grok_reply(d: dict[str, object]) -> bool:
    """Whether a line of a Grok Build session is the agent's reply.

    It is when its type (or role) is assistant or agent_message, or its role is assistant.
    """
    return (d.get("type") or d.get("role")) in ("assistant", "agent_message") or d.get("role") == "assistant"


def ensure_list(v: object) -> list[object]:
    """Return a copy of a value when it's a list, else an empty list.

    A reader checks each item it uses.
    """
    return list(v) if isinstance(v, list) else []


def filter_dicts(v: object) -> list[dict[str, object]]:
    """List the objects in a value that's a list, leaving out anything else in it.

    Each is as it is. A v that isn't a list names none.
    """
    return [x for x in v if isinstance(x, dict)] if isinstance(v, list) else []


def dicts_by_key(v: object) -> dict[str, dict[str, object]]:
    """Return the objects inside an object by their keys, leaving out any other value.

    Each is as it is. A v that isn't an object names none.
    """
    return {k: x for k, x in v.items() if isinstance(x, dict)} if isinstance(v, dict) else {}


def filter_texts(v: object) -> list[str]:
    """List the text items in a value that's a list, leaving out anything else in it.

    Each is as it is. A v that isn't a list names none.
    """
    return [x for x in v if isinstance(x, str)] if isinstance(v, list) else []


def maybe_whole(v: object) -> int | None:
    """Return a value when it's a whole number, else None.

    A JSON true is no number.
    """
    return v if isinstance(v, int) and not isinstance(v, bool) else None


def maybe_number(v: object) -> float | None:
    """Return a value as a decimal when it's a number, whole or not, else None.

    A JSON true is no number.
    """
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def find_value_at(v: object, *keys: str) -> object:
    """Follow keys through nested objects to a value, or None where the path breaks.

    find_value_at(e, "message", "content") is e["message"]["content"]. The path breaks where a step isn't an
    object or lacks its key.
    """
    for k in keys:
        if not isinstance(v, dict):
            return None
        v = v.get(k)
    return v


def cursor_zone(sign: str, hours: str, minutes: str | None) -> datetime.timezone:
    """Return the time zone of a time as Cursor writes one, from the parts of its offset.

    Cursor writes "UTC-4" or "UTC+5:30" (sign, hours, minutes or None). Raises ValueError for an offset no zone
    has (a day or more).
    """
    import datetime  # lazy: start-up

    off = (int(hours) * 60 + int(minutes or 0)) * (1 if sign == "+" else -1)
    return datetime.timezone(datetime.timedelta(minutes=off))


def program_failed(r: subprocess.CompletedProcess[str], program: str) -> RuntimeProblem:
    """Build the error for a program that exited with a failure, in the program's own words.

    They're the end of what it wrote (its errors first), else that it exited with its code.
    """
    return RuntimeProblem((r.stderr or r.stdout or f"{program} exited {r.returncode}").strip()[-300:])


def json_object(line: str | bytes) -> dict[str, object] | None:
    """Read one line of a log as a JSON object, or None when it doesn't hold one.

    That's a line cut off mid-write (its writer is still at it) or JSON of another shape (a list, a string, null).
    Its reader skips it and reads on.
    """

    try:
        d = json.loads(line)
    except ValueError:
        return None
    return d if isinstance(d, dict) else None


def file_text(v: object, sort_keys: bool = False) -> str:
    """Write a value as the text of a JSON file the person's agent is asked to save.

    Shabash hands it to the agent in srv_job.write_by_agent. It's indented, with every character past ASCII and
    every "<" and "&" escaped, so the fence around it changes none of it (fences.neutralize_text) and it reads
    back as the same value.
    """

    t = json.dumps(v, indent=2, sort_keys=sort_keys, ensure_ascii=True)
    return t.replace("<", "\\u003c").replace("&", "\\u0026") + "\n"


def is_compaction(d: dict[str, object]) -> bool:
    """Whether a Claude Code transcript's record marks a compaction: what follows it starts a new prompt."""
    return d.get("type") == "system" and d.get("subtype") == "compact_boundary"


def own_turn(d: Mapping[str, object]) -> bool:
    """Whether a line of a Claude Code transcript is one of the session's own turns.

    That's a user or assistant line, never a subagent's (isSidechain), which ran somewhere else.
    """
    return d.get("type") in ("user", "assistant") and not d.get("isSidechain")


def json_file(opened: Callable[[], IO[str]]) -> object:
    """Read the JSON value in a file, or None when it has none.

    opened() opens the file. None is for no file, one that can't be opened, or one that doesn't parse (cut off
    mid-write, or not JSON). A file that holds JSON null reads the same.
    """

    try:
        with opened() as fh:
            value: object = json.load(fh)
    except (OSError, ValueError):
        return None  # missing, unreadable or not JSON: no value, as the docstring says
    return value


def json_file_object(opened: Callable[[], IO[str]]) -> dict[str, object] | None:
    """Read the JSON object in a file, or None when it has none.

    opened() opens the file. None is for no usable value (json_file), or JSON of another shape (a list, a string),
    so a file cut off mid-write or written by someone else can't crash its reader.
    """
    value = json_file(opened)
    return value if isinstance(value, dict) else None


def json_records(lines: Iterable[str], has: str | None = None) -> Iterator[dict[str, object]]:
    """Yield the JSON object on each line, in order, skipping lines that hold none.

    Each is read by json_object. has: text every wanted line contains, tested before a line is parsed (a big file
    whose wanted lines are rare).
    """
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
    """Add records to the end of a log, one JSON line each, and cut the log back if asked.

    They all go in one write (append_log_bytes). older: path is a log cut back as it's written, past TRIM_AT bytes
    to about its last TRIM_TO, and older(the lines a cut drops, those it keeps) gives the dropped lines to keep
    all the same.
    """

    append_log_bytes(path, b"".join(json.dumps(dict(r)).encode() + b"\n" for r in recs))
    if older:

        def keep_last(raw: bytes) -> bytes:
            at = raw.rfind(b"\n", 0, max(0, len(raw) - TRIM_TO)) + 1
            return older(raw[:at], raw[at:]) + raw[at:]

        trim_log(path, keep_last, over=TRIM_AT)


def append_log_bytes(path: str, text: bytes, seen: bool = False) -> bytes:
    """Add whole lines to the end of a log in one write, without waiting for a lock.

    macOS puts the write whole at the file's end, after whatever another process wrote: nobody waits for a lock, so a
    hook that hangs holds up no other chat's. A cut (trim_log) that replaced the log without reading text leaves it in
    the file it replaced: it's written again in the new one (_held).
    -> when seen, the log through text, in the file that keeps it; else b"".
    """
    os.makedirs(os.path.dirname(path), exist_ok=True)
    while True:
        fd = os.open(path, os.O_RDWR | os.O_APPEND | os.O_CREAT, 0o600)
        try:
            held = _held(path, fd, write_end(fd, path, text), seen)
        finally:
            os.close(fd)
        if held is not None:
            return held


def write_end(fd: int, path: str, text: bytes) -> int:
    """Write lines at the end of an open log in one write, and return where they end.

    fd is the open file and path its name. A line cut short before it (by a full disk) leaves text a line of its
    own.
    """
    size = os.fstat(fd).st_size
    cut_short = size and os.pread(fd, 1, size - 1) != b"\n"
    data = (b"\n" if cut_short else b"") + text
    wrote = os.write(fd, data)
    if wrote != len(data):
        raise OSError(f"{wrote} of {len(data)} bytes written to {path}")
    return os.lseek(fd, 0, os.SEEK_CUR)  # O_APPEND left the offset at the end of this write, wherever it went


def _held(path: str, fd: int, end: int, seen: bool) -> bytes | None:
    """Check that a line just written to a log is still in it, not lost to a cut that replaced the file.

    The line is what fd's file holds through end, and the log is the one at path. -> None when it isn't kept
    there, else (when seen) the log through end, else b"". A cut still being made may have read the log before it:
    taking away its new file stops it (trim_log). Then either the log is still fd's file, or a cut had already
    replaced it, and read through end (its mark after end) or not.
    """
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
    """Yield each whole line of a log's bytes in order, its newline kept.

    A line cut short at the end (still being written) and a cut's mark (CUT_MARK, no part of the log) are left
    out. How every reader of a log a cut makes sees its lines.
    """
    for x in raw.split(b"\n")[:-1]:
        if x + b"\n" != CUT_MARK:
            yield x + b"\n"


def trim_log(path: str, rewrite: Callable[[bytes], bytes], over: int = 0, said: str | None = None) -> bool:
    """Replace a log that's grown too big with a rewritten one, and say whether it was replaced.

    rewrite is given the log's lines and gives the new ones, once the log at path is past over bytes. One cut is
    made at a time: while another process is making one, or hangs making one, this leaves it to a later call. The
    new file is there before the mark that says what was read (CUT_MARK), so a line written after the mark finds
    it and takes it away (_held): the cut is left to a later call, and the line stays. Written whole beside the
    log and renamed over it, so a reader sees the log before or after, never part of either. A writer that locks
    the log itself (an older build's) waits from the mark to the rename. said: a cut left to a later call is
    written to errors.log under it (log_failure), so one put off again and again can be seen there. Only one that failed
    has a traceback: another process writing or cutting the log is the design working.
    """
    import fcntl  # lazy: start-up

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
                    raw = os.pread(fd, write_end(fd, path, CUT_MARK), 0)
                    out.write(rewrite(b"".join(log_lines(raw))))
                    out.flush()
                    os.fsync(out.fileno())  # its bytes on disk before its name is the log's
                os.replace(path + ".tmp", path)
                return True
            finally:
                os.close(fd)  # and its flock, once the new file is the log
    except (BlockingIOError, InterruptedError, FileNotFoundError):  # another's cut is being made, or a line written
        # meanwhile took the new file away (_held): nothing failed, so it's said below, outside the handler, untraced
        said = said and f"{said}: another process was using the log, so a later pass does it"
    except OSError:  # not a shortcut: the log is whole as it is, and a full disk, say, is said with its traceback
        if said:
            log_failure(said)
        return False
    if said:
        log_failure(said)
    return False


# the files (device, inode) a wait past its limit is still parked on, in this process, at most one each, with the
# event set as that wait ends
_LATE: dict[tuple[int, int], threading.Event] = {}


def lock_within(fd: int, seconds: float) -> bool:
    """Take an exclusive lock on an open file, waiting no longer than a limit, and say whether it's held.

    It's waited for until seconds have gone (0: tried once), never longer. On False the caller must close fd and
    never lock it again (a wait past its limit may still take and let go the lock of that open file). The read
    record's (reads.py), and the checklist index's (listindex.py). A held lock is waited for by a blocking flock,
    woken as its holder lets go, on a thread of its own beside the limit (a flock can't be given one). Past the
    limit that thread is parked: it takes the lock when it comes and lets it go at once, on its own copy of fd,
    which it closes, so nothing it holds outlives the other's hold. While one is parked on a file, a call for that
    file's lock that can't have it at once waits, within its own limit, for the parked thread to end, and then
    waits as any other: the parked one holds the lock for a moment as the holder lets go, and a call that met it
    then and gave up said a free lock stayed held. The parked threads stay one a file.
    """
    import fcntl  # lazy: start-up, a process that writes no record never needs them

    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return True
    except BlockingIOError:
        if seconds <= 0:
            return False
    st = os.fstat(fd)
    key = (st.st_dev, st.st_ino)
    done = _LATE.get(key)  # a parked wait's: set as it ends, once the holder let go and it passed through the lock
    if done is not None:
        end = time.monotonic() + seconds
        # timer: L the caller's limit beside the parked wait ending
        return done.wait(seconds) and lock_within(fd, max(0.0, end - time.monotonic()))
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
            _LATE[key] = done
        return state["held"]


def start_thread(thread: Th, undo: Callable[[], object] | None = None) -> Th:
    """Start a thread and return it, undoing what was set up for it if it can't start.

    thread may be a threading.Timer too. When it can't start (RuntimeError: the process is at its thread limit),
    undo runs first and the error goes on to the caller: whatever was set for the thread to end (a running flag, a
    held lock, a process it was to follow) never stays as if it ran. The caller sets that state before calling,
    where no other thread can see it before the start (under its lock), or after this returns.
    """
    try:
        thread.start()
    except BaseException:
        if undo is not None:
            undo()
        raise
    return thread


def log_failure(where: str) -> None:
    """Write the exception being handled to the data folder's error log, and never raise.

    It goes in errors.log under where (append_error), never the real one under the suite. Saying it failed must
    never become a second failure. For the code that runs without the engine's failures.log_error (the receipt in
    plugin/scripts, this module's own lock).
    """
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


def forget_file(path: str) -> None:
    """Delete a file a button forgets, such as a tracker's issues or crashes waiting to be sent.

    Nothing there is nothing to delete. Any other failure raises in words for the person, so the button never says
    it's done while the file stays on the Mac."""
    try:
        remove_if_there(path)  # nothing written yet: nothing to remove
    except OSError as e:
        raise RuntimeProblem(
            f"Couldn't delete {shorten_home_path(path)}: {e.strerror}. Delete it in Finder, then press the button again."
        ) from None


def parse_iso(text: str) -> datetime.datetime:
    """Read an ISO 8601 time, a trailing Z included, as a datetime.

    The Z is read as UTC, since this Python's own reader takes only "+00:00"; a time written with no zone stays naive.
    ValueError when the text doesn't read as a time.
    """
    import datetime  # lazy: start-up

    return datetime.datetime.fromisoformat(text.replace("Z", "+00:00"))


def read_epoch(iso: str) -> float | None:
    """Return an ISO time as epoch seconds, or None for one that doesn't parse.

    Claude Code writes its times in UTC, ending in Z. A time with no zone is read as local time, as Shabash writes
    them (format_local_time). For a check that must refuse what it can't read, where parse_epoch's 0 would pass."""
    try:
        t = parse_iso(iso)
    except ValueError:
        return None
    return (t if t.tzinfo else t.astimezone()).timestamp()


def parse_epoch(iso: str) -> float:
    """Return an ISO time as epoch seconds, or 0 for one that doesn't parse.

    read_epoch says None for that, for a caller that must tell the two apart."""
    return read_epoch(iso) or 0.0


def make_thread_key(s: str | None) -> str:
    """Turn a task's name into the key that tasks are matched by.

    It's lower case, every run of other characters one hyphen ("Pitch deck v2" -> "pitch-deck-v2"). Marks, the
    sorter (digest) and build.py match tasks by it, so all must make it the same way.

    A name with nothing a key can hold (a repo folder named in Japanese) gives a short hash of the name, since a
    project's task IDs start with its key and two such names are two keys. Only no name at all gives "". A name that
    keeps some of its characters keeps the key it always had, since saved IDs start with it: "app-" and a word in
    Japanese is "app", whatever the word (make_name_key tells those apart).
    """

    key = re.sub(r"[^a-z0-9]+", "-", (s or "").lower()).strip("-")
    return key or (hash_name(s) if s else "")


def split_words(text: str) -> list[str]:
    """List a text's words in lower case, in any script.

    A word is a run of letters and digits, its accents and vowel signs kept.
    """
    text = text.lower()
    if text.isascii():
        return re.findall(r"[a-z0-9]+", text)
    import unicodedata  # lazy: start-up

    text = unicodedata.normalize("NFC", text)  # a Mac's file names write é as two characters
    return "".join(c if c.isalnum() or unicodedata.category(c)[0] == "M" else " " for c in text).split()


def make_name_key(name: str) -> str:
    """Turn a name into a key of its own.

    It's the name's slug, with a short hash when the slug can't hold every letter of it.

    A name in plain letters keeps its slug alone ("Unit tests" -> "unit-tests"). One in another script, or with no
    letter at all, would otherwise share its slug, often an empty one, with other names.
    """
    words = " ".join(split_words(name))
    slug = make_thread_key(words)
    if slug and words.isascii():
        return slug
    return "-".join(x for x in (slug, hash_name(words or name.strip())) if x)


def hash_name(name: str) -> str:
    """Return a name's short hash: what tells its key from another's when their slugs are the same.

    It's the same in any case, and however macOS spells the name's characters.
    """
    import hashlib, unicodedata  # lazy: start-up

    whole = unicodedata.normalize("NFC", name.lower())
    return hashlib.sha256(whole.encode("utf-8", "surrogateescape")).hexdigest()[:8]


def std_check_id(check: Mapping[str, object]) -> str:
    """Return the ID the app stores a team standard's check under.

    It's "std:" and the check's own id, or its name's key (make_name_key) when the team's hand-written .shabash/checks.json
    gave it none (build.py, srv_checks.py and receipt.py read it alike).
    """
    own = check.get("id")
    if own:
        return "std:" + str(own)
    name = check.get("name") or ""
    if not isinstance(name, str):  # a name that isn't text raises, as it did: its readers keep only checks with one
        raise TypeError(f"a check's name isn't text: {name!r}")
    return "std:" + make_name_key(name)


def team_check_id(check: Mapping[str, object]) -> str:
    """Return the ID of the team check that a check is, so it's never matched by name.

    Yours and the team's are matched by it. A team standard's check as the app stores it ("std:…") is itself; one
    of yours added from a team's keeps the one it came from (`from`); any other of yours is the check a standard
    made from it holds (srv_checks.post_standard keeps its id). A check the Team page shares (its id from
    Shabash's server) is "std:" and that id, as a copy of it records.
    """
    own = str(check.get("id") or "")
    return own if own.startswith("std:") else str(check.get("from") or "std:" + own)
