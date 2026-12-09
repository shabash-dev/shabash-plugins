"""The smallest pieces Shabash's other modules share, below both reads.py and common.py: where the data folder is,
whether the test suite is running, the real ~/.shabash a test never writes, the time stamp Shabash writes in its
files, the line errors.log gets, and a lock that waits a bounded time.

Standard library only, and nothing of Shabash's: the hooks (plugin/hooks) and the receipt (plugin/scripts) carry a
byte copy of this file (mac/build.sh), and every hook imports it, so it stays small and imports nothing at start
that a hook doesn't need.
"""

from __future__ import annotations

import os, re, sys, time

TYPE_CHECKING = False  # typing.TYPE_CHECKING without importing typing (a hook's start-up time); mypy reads it as True
if TYPE_CHECKING:
    import datetime, subprocess
    from typing import IO, Callable, Iterable, Iterator, Mapping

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
    (common.said). Never raised itself: a step raises ValueProblem or RuntimeProblem where it raised a ValueError or
    RuntimeError with words, so every `except` that caught one catches it exactly as before, and an exception class
    whose words are for the person (account.AccountError, ai.Refused...) names it beside its own base. Anything a
    step raises that isn't a Problem (Python's own KeyError, a library's ValueError) is a bug: its text is never
    shown, and common.said writes it to errors.log."""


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


# the engine's log (common.log_error, server.py's guard, reads) and the hooks' (agentio.trace): the one table every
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
    Robin, 9 Nov: everyone's tests differ, so Shabash names where theirs are written, not how to run them."""
    return f"the way `{tilde(os.path.join(data_home(compiled), *GUIDE_PAGES, 'tests.md'))}` says"


def in_suite() -> bool:
    """Running under the test suite: unittest is loaded. The sign every process has, the hooks too (they read no
    environment but SHABASH_HOME); the engine's common.testing adds the suite's own SHABASH_TESTING for the steps a
    test starts."""
    return not COMPILED and "unittest" in sys.modules


def real_data() -> str:
    """Your real ~/.shabash, from the user database rather than $HOME (tests point HOME at made-up Macs)."""
    import pwd

    return os.path.realpath(os.path.join(pwd.getpwuid(os.getuid()).pw_dir, ".shabash"))


def stamp(t: float | None = None) -> str:
    """A time (now, when none is given) the way Shabash writes times in its files: local, to the second,
    2026-10-04T09:30:00."""
    return time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(time.time() if t is None else t))


def append_error(folder: str, where: str, log: ErrorLog = ENGINE_LOG, words: bool = True) -> None:
    """The exception being handled, appended to folder's log (errors.log, else the hooks' hook-errors.log) headed by the
    time and where it happened, and the log rolled over to its old file once it's past its cap: the one writer of both
    logs, so every line has one format (common.log_error, server.py, reads, agentio.trace). A failure that raised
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
        fh.write(f"--- {stamp()} {where}\n{said}")
    if os.path.getsize(p) > log.cap:
        os.replace(p, os.path.join(folder, log.old))


# Where macOS keeps temp folders ($TMPDIR is under /private/var/folders; /tmp is /private/tmp): fixed, never read
# from the environment
TEMP_ROOTS = ("/private/tmp", "/private/var/folders")


def tilde(path: str) -> str:
    """A path as Shabash shows one: ~ for your home folder when the path is in it, else as it is (/Users/robin2/x
    isn't in /Users/robin, so it stays as it is). The one way every screen, report and hook says a path."""
    home = os.path.expanduser("~").rstrip(os.sep)
    return "~" + path[len(home) :] if path and (path == home or path.startswith(home + os.sep)) else path


# ---------- a value read from JSON (a file, a request, an answer), as its reader needs it ----------
# Each is total: a value of another shape reads as the empty one, never raises. A reader that must refuse a shape no
# writer sends raises beside these, where it reads it.


def plain(t: object) -> str:
    """One line of plain text, as a list step keeps it: no comment markers (they carry a list file's own flags) and no
    line breaks, its spaces run together."""
    return re.sub(r"\s+", " ", str(t or "").replace("<!--", "").replace("-->", "")).strip()


def text(v: object) -> str:
    """v when it's text, else ""."""
    return v if isinstance(v, str) else ""


def maybe_text(v: object) -> str | None:
    """v when it's text, else None: a field its writer leaves out or sets to null."""
    return v if isinstance(v, str) else None


def obj(v: object) -> dict[str, object]:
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


def listed(v: object) -> list[object]:
    """A copy of v when it's a list, else []: a reader checks each item it uses."""
    return list(v) if isinstance(v, list) else []


def dicts(v: object) -> list[dict[str, object]]:
    """The objects in v when it's a list, each as it is; anything else in it, or a v that isn't a list, names none."""
    return [x for x in v if isinstance(x, dict)] if isinstance(v, list) else []


def dicts_by_key(v: object) -> dict[str, dict[str, object]]:
    """The objects in v when it's an object, by their keys, each as it is; anything else in it, or a v that isn't an
    object, names none."""
    return {k: x for k, x in v.items() if isinstance(x, dict)} if isinstance(v, dict) else {}


def texts(v: object) -> list[str]:
    """The text items in v when it's a list, each as it is; anything else in it, or a v that isn't a list, names none."""
    return [x for x in v if isinstance(x, str)] if isinstance(v, list) else []


def whole(v: object) -> int | None:
    """v when it's a whole number (a JSON true is no number), else None."""
    return v if isinstance(v, int) and not isinstance(v, bool) else None


def number(v: object) -> float | None:
    """v when it's a number, whole or not (a JSON true is no number), else None."""
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def at(v: object, *keys: str) -> object:
    """The value at keys through nested objects: at(e, "message", "content") is e["message"]["content"]; None where a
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


def compaction(d: dict[str, object]) -> bool:
    """Whether a Claude Code transcript's record marks a compaction: what follows it starts a new prompt."""
    return d.get("type") == "system" and d.get("subtype") == "compact_boundary"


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


def append_lines(
    path: str, recs: Iterable[Mapping[str, object]], older: Callable[[bytes, bytes], bytes] | None = None
) -> None:
    """Each record as one line at the end of path, all in one write, which macOS puts whole at the file's end, after
    whatever another process wrote: nobody waits for a lock, so a hook that hangs holds up no other chat's.
    older: path is a log cut back as it's written (_trim), and older(the lines a cut drops, those it keeps) gives the
    dropped lines to keep all the same. Each of its records carries an ID of its own, which tells its line from every
    other: a line the cut left behind is written again in the file that took its place (_left_behind)."""
    import json

    os.makedirs(os.path.dirname(path), exist_ok=True)
    lines = [json.dumps(dict(r)).encode() + b"\n" for r in recs]
    while lines:
        fd = os.open(path, os.O_RDWR | os.O_APPEND | os.O_CREAT, 0o600)
        try:
            size = os.fstat(fd).st_size
            cut_short = size and os.pread(fd, 1, size - 1) != b"\n"  # by a full disk: these start a line of their own
            text = (b"\n" if cut_short else b"") + b"".join(lines)
            wrote = os.write(fd, text)
            if wrote != len(text):
                raise OSError(f"{wrote} of {len(text)} bytes written to {path}")
            lines = _left_behind(path, fd, lines) if older else []
        finally:
            os.close(fd)
    if older:
        _trim(path, older)


def _left_behind(path: str, fd: int, lines: list[bytes]) -> list[bytes]:
    """The lines just written to fd that a cut left out of the log now at path. A cut still being made may have read
    the log before they were there: taking away its new file stops it (_trim). Then either the log is still the file
    they're in, or a cut had already replaced it, and they're in the new one or they aren't."""
    try:
        os.unlink(path + ".tmp")
    except FileNotFoundError:  # not a shortcut: no cut is being made, the usual case
        pass
    try:
        now = os.stat(path)
    except FileNotFoundError:  # not a shortcut: the log isn't there any more (nothing of Shabash's removes one:
        # the person, or another program, did), so neither are these lines
        return []
    if os.path.samestat(now, os.fstat(fd)):
        return []
    with open(path, "rb") as fh:
        kept = fh.read()
    return [x for x in lines if x not in kept]


def _trim(path: str, older: Callable[[bytes, bytes], bytes]) -> None:
    """The log at path past TRIM_AT bytes cut to about its last TRIM_TO, with what older keeps of the rest first. One
    cut at a time: while another process is making one, or hangs making one, this leaves it to a later line's. The new
    file is there before the log is read, so any line written after the read finds it and takes it away
    (_left_behind), and the cut is left to a later line's."""
    import fcntl

    try:
        if os.path.getsize(path) <= TRIM_AT:
            return
        with open(path + ".lock", "w") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            with open(path + ".tmp", "wb") as out, open(path, "rb") as fh:
                raw = fh.read()
                cut = raw.rfind(b"\n", 0, max(0, len(raw) - TRIM_TO)) + 1
                out.write(older(raw[:cut], raw[cut:]) + raw[cut:])
            os.replace(path + ".tmp", path)
    except OSError:  # not a shortcut: the line is written. Another's cut is being made, a line stopped this one, or the
        return  # disk is full: the log is whole as it is, and a later line's cut comes


# the files (device, inode) a wait past its limit is still parked on, in this process: at most one each
_LATE: dict[tuple[int, int], bool] = {}


def lock_within(fd: int, seconds: float) -> bool:
    """An exclusive lock on fd, waited for until seconds have gone (0: tried once), never longer: True when held. On
    False the caller must close fd and never lock it again (a wait past its limit may still take and let go the lock
    of that open file). The read record's (reads.py), and the checklist index's (checklist.py).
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

    try:
        threading.Thread(target=take, daemon=True, name="lock_within").start()
    except BaseException:
        os.close(mine)
        raise
    # timer: L the caller's limit beside the holder letting go
    done.wait(seconds)
    with turn:
        state["late"] = not state["held"] and not state["ended"]
        if state["late"]:
            _LATE[key] = True
        return state["held"]


def log_failure(where: str) -> None:
    """The exception being handled, in the data folder's errors.log under where (append_error), never the real one
    under the suite. Never raises: saying it failed must never become a second failure. For the code that runs
    without the engine's common.log_error (the receipt in plugin/scripts, this module's own lock)."""
    try:
        data = data_home()
        if os.path.isdir(data) and not (in_suite() and os.path.realpath(data) == real_data()):
            append_error(data, where)
    except OSError:
        pass  # see the docstring


def slug(s: str | None) -> str:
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
    return "std:" + slug(name)


def team_check_id(check: Mapping[str, object]) -> str:
    """The team check a check is, by ID, so yours and the team's are matched by it and never by name: a team standard's
    check as the app stores it ("std:…") is itself; one of yours added from a team's keeps the one it came from
    (`from`); any other of yours is the check a standard made from it holds (srv_checks.post_standard keeps its id).
    A check the Team page shares (its id from Shabash's server) is "std:" and that id, as a copy of it records."""
    own = str(check.get("id") or "")
    return own if own.startswith("std:") else str(check.get("from") or "std:" + own)
