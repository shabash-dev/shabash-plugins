"""Record what Shabash reads on this Mac and which programs it runs, each with why.

It covers what Shabash looks at and reads outside its own data folder. It's the one record the app's privacy report
and its "Reading ..." line are made from. The line shows while the first board is
read; every read, those included, is listed in Settings → Activity.

  record_look(path, why)       a check by name that something is there (is_path_there, is_folder): nothing inside it
                               is read
  record_read(path, why)       a file opened and read
  record_folder_read(path, why, n=None, files=None)
                               a folder whose files are read (n of them, else one, or the files given): one record
                               for the folder, never one line per file, with the exact files read in it listed on it
  record_gate(path, why)       a check that a folder is one the person ticked (access.may_open, flags.is_folder_ticked)
  record_listing(path, why)    a folder's names listed, nothing inside it read (the files read are their own lines)
  record_run(argv, why, cwd)   a program run: its name and subcommand ("git status", "gh pr list") and the folder it
                               runs in (git's -C, else cwd), never its other arguments, which can carry the
                               person's text
  is_path_there, is_folder, is_file, is_link, is_path_or_link_there, read_modified_time, read_file_size, read_stat,
  read_link_stat (path, why)   os.path's (or os's) answer, the look recorded first

why is a reason code from reasons.REASONS, the one list of why Shabash reads anything, each with the words the app
shows ("Reading ~/.cursor for your Cursor history"), and each line's kind is one of reasons.KINDS; why is None from a
helper whose caller hasn't said yet; the privacy report shows such a line as having no reason. Paths in the data
folder (~/.shabash) are Shabash's own and never recorded, nor are the playbooks Shabash ships.

Each process keeps a count per (kind, path, why, program) with the first and last time it happened (O(1) a read: a
dict update under a lock), and appends one line per key to ~/.shabash/reads.jsonl when its batch is
levers.READS_BATCH_SECONDS old and when the process exits. The engine and the hooks write together: each batch is one
write at the file's end that waits for no lock (base.append_log_bytes), so a process that hangs holds up no other's,
and none is lost. Writing never compacts: the engine reads the file back and keeps it small (readlog.py,
base.trim_log). A failure to keep the record never breaks the read it records: it is written to errors.log, once a
process.

How a program run is named, and the git and gh subcommands Setup lists, are subcommands.py's.

Standard library only, and only base, levers, reasons and subcommands of Shabash's: the hooks (plugin/hooks) and the
receipt (plugin/scripts) carry a byte copy of this file (mac/build.sh), and flags.py imports it. programruns.py runs a program, recorded here first.
"""

from __future__ import annotations

import atexit, builtins, json, os, re, sys, threading, time
import base, levers, readcover
from base import format_local_time as _stamp
from reasons import KINDS, REASONS
from subcommands import MOST_WORDS, WORD, program_of, is_unlisted

TYPE_CHECKING = False  # typing.TYPE_CHECKING without importing typing (a hook's start-up time); mypy reads it as True

if TYPE_CHECKING:
    import sqlite3, subprocess
    from typing import IO, Callable, Iterable, Iterator, Optional, Sequence, overload

    from typing_extensions import Unpack

    from childprocesses import AnyRun, BytesRun, Ran, TextRun
    from kinds import ReadKind
    from records_session import ReadSaid, ReadSeen, ReadsLine

    _BatchKey = tuple[ReadKind, str, Optional[str], Optional[str]]  # a batch line's (kind, path, why, program)


FILE = "reads.jsonl"


_LOCK = threading.Lock()  # the batch, shared by the engine's threads
_SAYING = threading.Lock()  # stdout, for one said line at a time: its own, so a slow pipe never holds up the batch
# (kind, path, why, program) -> [first, last, count] since the last write
_BATCH: dict[_BatchKey, list[float]] = {}
_FILES: dict[_BatchKey, set[str]] = {}  # a folder's key -> the files read in it, by name
_SINCE = [0.0]  # when the batch's oldest entry came; 0 when it's empty
_SEQ = [0]  # each look, read or run this process made or heard of, numbered in order (find_latest_read)
_LATEST: dict[str | None, ReadSeen] = {}  # why -> the latest one for it, with its number: one entry a reason
_HEARD: list[Callable[[str | None], None]] = []  # told each new latest's why, after the lock is let go (on_seen)
_OWN: dict[str | None, tuple[str, ...]] = {}  # $SHABASH_HOME as read -> the data folder's prefixes, as given and real
_FAILED: list[bool] = []  # the record failed once in this process: said in errors.log, never again
# this process is a refresh's step (say_reads): each new folder, file or program run is said on stdout
_SAY: list[bool] = []
# what this step has said: each once, however often it's read
_SAID: set[tuple[_BatchKey, str]] = set()
# looks and listings made through a place (at) since the last write: (kind, place, the path in it or "", why) ->
# [first, last, count]. Each that no line in the batch covers is a line of its own when it's written
# (readcover.settle_placed)
_PLACED: dict[tuple[ReadKind, str, str, str | None], list[float]] = {}
# what the lines this process wrote say, by kind of look or listing (readcover.settle_placed): (path, why) at or below
# a line's path, and (path, why) of a folder whose line covers what's below it. A scan longer than a batch stats its
# files after their folder's listing was written, and that line already says them. Bounded as _SAID is.
_SAID_AT: dict[str, set[tuple[str, str | None]]] = {"list": set(), "look": set()}
_SAID_ABOVE: dict[str, set[tuple[str, str | None]]] = {"list": set(), "look": set()}
_SAID_MAX = 20_000  # paths kept, emptied whole past it: a read is then said again, and the app's line is the same


# the playbooks Shabash ships beside its code: its own, read to show them. Only that folder: a checkout of Shabash is
# also a repo of the person's, and its other files are recorded as any repo's are
SHIPPED = os.path.join(base.root_of(os.path.dirname(os.path.abspath(__file__))), "playbooks")


def _own(path: str) -> bool:
    """Whether a path is Shabash's own, which is never recorded.

    That's one in the data folder or the playbooks Shabash ships (SHIPPED).

    O(1): the prefixes are worked out once for each $SHABASH_HOME the process sees.
    """
    key = base.data_home()
    pre = _OWN.get(key)
    if pre is None:
        roots = (key, SHIPPED)
        pre = _OWN[key] = tuple({p.rstrip(os.sep) + os.sep for r in roots for p in (r, os.path.realpath(r))})
    return (path.rstrip(os.sep) + os.sep).startswith(pre)


def _check_reason(why: str | None) -> None:
    """Fail under the suite for a reason that isn't in reasons.REASONS, where it was given."""
    if why is not None and why not in REASONS and base.in_suite():
        raise KeyError(f"{why!r} isn't a reason in reasons.REASONS")  # the caller's mistake: the suite says so there


def _add(count: list[float] | None, now: float, n: int = 1) -> list[float]:
    """Return a line's first and last times and its count, with n more counted now.

    The line is [first, last, count]. Called with _LOCK held.
    """
    if not _SINCE[0]:
        _SINCE[0] = now  # the batch's first entry starts its minute
    return [count[0], now, count[2] + n] if count else [now, now, float(n)]


def _note(
    kind: ReadKind, path: str | None, why: str | None, program: str | None = None, n: int = 1, files: Sequence[str] = ()
) -> None:
    """Count one look, read or run in this process's batch, and write the batch once it's a minute old.

    The files read in a folder are kept with it, by their path below it.
    """
    _check_reason(why)
    try:
        p = os.fspath(path) if path else ""
        if p and _own(p):
            return
        now = time.time()
        key = (kind, p, why, program)
        with _LOCK:
            _BATCH[key] = _add(_BATCH.get(key), now, n)
            names = [os.path.relpath(x, p) if os.path.isabs(x) else x for x in map(os.fspath, files)]
            if names:
                _FILES.setdefault(key, set()).update(names)
            _seen(kind, os.path.join(p, names[-1]) if names else p, why, program)
            due = now - _SINCE[0] >= levers.READS_BATCH_SECONDS
            said: list[str] = []  # what a step says now: each folder, file or program once
            if _SAY and KINDS[kind].said and why is not None and (p or program):
                for x in [os.path.join(p, nm) for nm in names] or [p]:
                    if (key, x) not in _SAID:
                        if len(_SAID) >= _SAID_MAX:
                            _SAID.clear()  # bounded: what's read next is said once more
                        _SAID.add((key, x))
                        said.append(said_line(program, os.path.abspath(x) if x else "", why))
        for line in said:
            _say(line)
        _tell(why)
        if due:
            write_batch()
    except Exception:
        _failed()  # the read goes on unrecorded, said once in errors.log


def _say(line: str) -> None:
    """Write one said line to stdout, whole.

    print writes the text and its newline apart when Python runs with -u, as a refresh's steps do, so another thread's
    line could land between them. With stdout closed there's nobody to tell, as print has it.
    """
    if sys.stdout is None:
        return
    with _SAYING:
        sys.stdout.write(line + "\n")
        sys.stdout.flush()


def _note_placed(kind: ReadKind, place: str, path: str, why: str | None) -> None:
    """Keep a look or a listing made through a place for the batch, to be recorded when no line says it.

    The place is an at. path is the place, or a path in it. The live line never shows one: it's told of what's read, by its own call.
    """
    _check_reason(why)
    try:
        if _own(path):
            return
        now = time.time()
        key = (kind, place, "" if path == place else path, why)
        with _LOCK:
            _PLACED[key] = _add(_PLACED.get(key), now)
            due = now - _SINCE[0] >= levers.READS_BATCH_SECONDS
        if due:
            write_batch()
    except Exception:
        _failed()  # the look goes on unrecorded, said once in errors.log


def say_reads() -> None:
    """Make this process print each thing it reads or runs from now on, for the app to show.

    The process is one of a refresh's steps (scan, build, digest, Linear, Jira, GitHub Issues). Each folder or file it
    reads and each program it runs is said once on stdout, as "reading <path> for <why>" or "running <program> [in
    <folder>] for <why>", for the app's "Reading ..." line (srv_history.run_step reads them).

    A look by name is never said, and nothing is said without a why. Never in the hooks: their stdout is Claude's.
    """
    _SAY[:] = [True]


# a step's line saying what it reads (say_reads): what said_line writes, parse_said reads back
SAID_LINE = re.compile(rf"(?:reading (.+)|running (\S+(?: {WORD}){{0,{MOST_WORDS}}})(?: in (.+))?) for ([a-z-]+)")


def on_one_line(text: str) -> str:
    """Put text from outside Shabash on one line.

    A folder's name can hold a line break, and what follows it would pass for a line the step itself printed. Everything else in the text, spaces included, stays as it is.
    """
    return " ".join(text.splitlines())


def said_line(program: str | None, where: str, why: str) -> str:
    """Write the line a step prints to say what it's reading or running now.

    It's "reading <path> for <why>", or "running <program> [in <folder>] for <why>" for a program run (the program as
    program_of names it).
    """
    where = on_one_line(where)
    return f"running {program}{f' in {where}' if where else ''} for {why}" if program else f"reading {where} for {why}"


def parse_said(line: str) -> ReadSaid | None:
    """Read back a line a step printed about its reading, or return None for any other line.

    said_line wrote it. The answer is {kind, path, program, why}, for a reason in REASONS only.
    """
    m = SAID_LINE.fullmatch(line.rstrip("\n"))
    if not m or m.group(4) not in REASONS:
        return None
    return {
        "kind": "run" if m.group(2) else "read",
        "path": m.group(1) or m.group(3),
        "program": m.group(2),
        "why": m.group(4),
    }


def record_look(path: str | None, why: str | None) -> None:
    """Record a check by name that something is there.

    It's an os.path.exists, isdir or isfile of path: nothing inside it is read.
    """
    _note("look", path, why)


def record_read(path: str | None, why: str | None) -> None:
    """A file opened and read."""
    _note("read", path, why)


def record_folder_read(
    path: str | None, why: str | None, n: int | None = None, files: Sequence[str] | None = None
) -> None:
    """Record a folder whose files are read, as one record however many there are.

    It counts n of them (else as many as the files given, else one).

    Files: the exact files read in it, listed on that record (the privacy report shows each).
    """
    count = n if n is not None else len(files) if files is not None else 1
    _note("folder", path, why, n=count, files=files or ())


def record_listing(path: str | None, why: str | None) -> None:
    """Record that a folder's names were listed, with nothing inside it read.

    It's a glob, os.listdir or a walk for names: the files then read in it are recorded on their own lines. Counted in
    times, never as files.
    """
    _note("list", path, why)


def record_gate(path: str | None, why: str | None) -> None:
    """Record a check that a folder is one the person ticked, made before anything in it is read.

    It's access.may_open's or flags.is_folder_ticked's: counted in times, its own line, never as files read.
    """
    _note("gate", path, why)


def record_checks(path: str | None, why: str | None, paths: Sequence[str]) -> None:
    """Record several looks by name made for one folder as one line.

    They ask whether it, its .git, a folder above it or a file in it is there. The line lists every path checked:
    nothing inside any of them is read.
    """
    _note("look", path, why, n=1, files=paths)


def record_run(argv: Sequence[str], why: str | None, cwd: str | None = None, name_only: bool = False) -> None:
    """Record a program run by its name and subcommand, never its other arguments.

    The name is program_of's, with the folder it reads (git's -C, else cwd).

    name_only: its name alone, whatever it was asked (the Keychain's `security`).
    """
    if not argv:
        return
    at = argv[2] if len(argv) > 2 and argv[1] == "-C" else cwd
    program = os.path.basename(str(argv[0])) if name_only else program_of(argv)
    if is_unlisted(program) and base.in_suite():  # not a shortcut: the suite checks the list
        raise KeyError(
            f"{program!r} isn't in subcommands.RUNS: add it there, and Setup lists it"
        )  # the caller's change
    _note("run", at, why, program=program)


# a look by name, answered: each records the look (record_look) and gives what os.path or os answers, so a check that
# something is there says so where it's made. Raises what os.stat raises
def is_path_there(path: str, why: str | None) -> bool:
    record_look(path, why)
    return os.path.exists(path)


def is_anything_there(path: str, why: str | None) -> bool:
    """Whether something is there, False only when nothing is known to be there.

    What can't be told raises OSError (at.there).
    """
    record_look(path, why)
    return at(path, why).there()


def is_path_or_link_there(path: str, why: str | None) -> bool:
    record_look(path, why)
    return os.path.lexists(path)


def is_folder(path: str, why: str | None) -> bool:
    record_look(path, why)
    return os.path.isdir(path)


def is_file(path: str, why: str | None) -> bool:
    record_look(path, why)
    return os.path.isfile(path)


def is_link(path: str, why: str | None) -> bool:
    record_look(path, why)
    return os.path.islink(path)


def real_path_in(folder: str, name: str) -> str:
    """Return the real path of a name in a folder whose own path is already real.

    It's os.path.realpath(folder/name) without looking at the folder's parts again: the one look left is the last of
    those realpath makes, so like a realpath it isn't a read of its own to record."""
    path = os.path.join(folder, name)
    return os.path.realpath(path) if os.path.islink(path) else path


def read_modified_time(path: str, why: str | None) -> float:
    record_look(path, why)
    return os.path.getmtime(path)


def read_file_size(path: str, why: str | None) -> int:
    record_look(path, why)
    return os.path.getsize(path)


def read_stat(path: str, why: str | None, follow_symlinks: bool = True) -> os.stat_result:
    record_look(path, why)
    return os.stat(path, follow_symlinks=follow_symlinks)


def read_link_stat(path: str, why: str | None) -> os.stat_result:
    record_look(path, why)
    return os.lstat(path)


# a file read, a folder listed: each records itself (record_read, record_listing), then does what the standard library
# does
def open_text(
    path: str, why: str | None, *, encoding: str | None = None, errors: str | None = None, newline: str | None = None
) -> IO[str]:
    """Open a file to read as text, recorded as read.

    It's as the builtin open(path, "r", ...) does.

    Raises what open raises. A write is never recorded and never comes here.
    """
    return at(path, why).open_text(encoding=encoding, errors=errors, newline=newline)


def open_bytes(path: str, why: str | None) -> IO[bytes]:
    """Open a file to read its bytes, recorded as read.

    It's as the builtin open(path, "rb") does.
    """
    return at(path, why).open_bytes()


class at:
    """One place outside the data folder, and why it's read.

    It's a file, or a folder whose files are read on its one line. What's done through it is recorded as the place's
    line, by itself:

      open_text(), open_bytes(), open(), os_open(),       the place read, as its read line (open_text and
      gzip_open(), connect(), copy()                      open_bytes say what's read: str or bytes)
      open_text(f), ... (f below a folder)                f read, named on the folder's line (by
                                                          record_folder_read, files=[f])
      files(fs)                                           files read some other way, named on the folder's line
      open_text(f, counted=False), ...                    f read and named by files() instead (when the files the
                                                          line names aren't one open each)

    and what goes with reading it is part of that line, or a line of its own when nothing else says it
    (readcover.settle_placed), so a place only looked at is never left out:

      exists, there, lexists, isdir, isfile, islink, getmtime, getsize, stat, lstat
                                                          a look by name at the place, or at a path in it
      listdir, scandir, walk, glob                        the names in it listed
      looked(paths=()), listed()                          the place looked for by name (with each path checked for
                                                          it, reads.record_checks), or its names listed, as its own line

    Under the suite, a path given that isn't the place or below it fails where it's given.
    """

    __slots__ = ("path", "why")

    def __init__(self, path: str, why: str | None) -> None:
        self.path, self.why = os.fspath(path), why

    def _in(self, f: str | None) -> str:
        """Return the full path of a file in the place, or of the place itself when none is given.

        Under the suite, f is checked to be the place or below it.
        """
        if f is None:
            return self.path
        f = os.fspath(f)
        if base.in_suite():
            top, here = os.path.normpath(self.path), os.path.normpath(os.path.join(self.path, f))
            if not base.is_under(here, top):
                raise base.Misuse(f"{f!r} isn't in {self.path!r}: give it a reads.at of its own")
        return os.path.join(self.path, f)

    def _read(self, f: str | None, counted: bool = True) -> str:
        """Record a file in the place as read, on the place's line, and return its path.

        With no f it's the place itself: its read line, or the folder's naming f.

        Counted: False when the caller names it on the folder's line itself (files), as when that isn't one open a
        file.
        """
        p = self._in(f)
        if not counted:
            return p
        if p == self.path:
            record_read(p, self.why)
        else:
            record_folder_read(self.path, self.why, files=[p])
        return p

    # ---- reading it: recorded
    def open_text(
        self,
        f: str | None = None,
        *,
        counted: bool = True,
        encoding: str | None = None,
        errors: str | None = None,
        newline: str | None = None,
    ) -> IO[str]:
        """Open the place, or a file in it, to read as text.

        It's open(f): what it reads is a str.
        """

        return builtins.open(self._read(f, counted), "r", encoding=encoding, errors=errors, newline=newline)

    def read_dict(self, f: str | None = None, *, counted: bool = True) -> dict[str, object] | None:
        """Return the JSON object in a file, recorded as read, or None when there's no usable one.

        base.json_file_object reads it.
        """
        return base.json_file_object(lambda: self.open_text(f, counted=counted))

    def open_bytes(self, f: str | None = None, *, counted: bool = True) -> IO[bytes]:
        """Open the place, or a file in it, to read its bytes.

        It's open(f, "rb").
        """

        return builtins.open(self._read(f, counted), "rb")

    def os_open(self, flags: int, f: str | None = None, mode: int = 0o777, *, counted: bool = True) -> int:
        return os.open(self._read(f, counted), flags, mode)

    def gzip_open(self, f: str | None = None, *, counted: bool = True, errors: str | None = None) -> IO[str]:
        """Open a gzipped file to read as text.

        It's an archived transcript.
        """
        import gzip  # lazy: start-up

        return gzip.open(self._read(f, counted), "rt", errors=errors)

    def connect(self, query: str, timeout: float, f: str | None = None, *, counted: bool = True) -> sqlite3.Connection:
        """Open an SQLite database by its file address, read-only as the query says.

        The address is its file: URI with query (mode=ro, immutable=1).
        """
        import sqlite3, urllib.parse  # lazy: start-up

        path = urllib.parse.quote(self._read(f, counted))
        return sqlite3.connect(f"file:{path}?{query}", uri=True, timeout=timeout)

    def read_only(self, table: str, timeout: float = 3) -> sqlite3.Connection | None:
        """Open an agent's database read-only, or return None when it can't be opened or lacks the table.

        It's an SQLite database at the place, opened while the agent may be writing it (ro sees its latest, immutable
        is the fallback) and checked to hold table. It makes one read line, whichever way it opens.
        """
        import sqlite3  # lazy: start-up

        for i, q in enumerate(("mode=ro", "immutable=1")):
            try:
                con = self.connect(q, timeout, counted=i == 0)
                con.execute(f"SELECT 1 FROM {table} LIMIT 1").fetchall()
                return con
            except sqlite3.Error:
                continue  # can't open it this way: the next way
        return None

    def copy(self, dst: str, f: str | None = None, keep_stat: bool = False, *, counted: bool = True) -> str:
        """Copy a file elsewhere, recorded as read.

        It goes to dst, by shutil.copy2 when keep_stat, else copyfile.
        """
        import shutil  # lazy: start-up

        src = self._read(f, counted)
        return shutil.copy2(src, dst) if keep_stat else shutil.copyfile(src, dst)

    if TYPE_CHECKING:  # text in and out, or bytes, as programruns.run_process

        @overload
        def run_process(self, argv: Sequence[str], **kw: Unpack[TextRun]) -> subprocess.CompletedProcess[str]: ...
        @overload
        def run_process(self, argv: Sequence[str], **kw: Unpack[BytesRun]) -> subprocess.CompletedProcess[bytes]: ...

    def run_process(self, argv: Sequence[str], **kw: Unpack[AnyRun]) -> Ran:
        """Run a program that's given the place, recorded as run in it.

        It's one such as open -a Cursor <folder>, the place recorded as run's cwd, and started as subprocess.run(argv,
        **kw) says:

        Where it runs isn't the place, as kw has no cwd.
        """
        import subprocess  # lazy: start-up

        record_run(argv, self.why, self.path)
        return subprocess.run(list(argv), **kw)

    def files(self, fs: Sequence[str], n: int | None = None) -> None:
        """Record files below the folder that were read some other way, on the folder's line.

        A program was given them, say. They're named on the line, and counted as n, else as many as fs.
        """
        names = [os.fspath(x) for x in fs]
        for x in names:
            self._in(x)  # each checked under the suite to be below the place
        record_folder_read(self.path, self.why, n=n, files=names)  # as given: a linked folder keeps its trailing /

    # ---- only looking at it: recorded when that is all
    def looked(self, paths: Sequence[str] = ()) -> None:
        """Record that the place was looked for by name, on a line of its own.

        Paths: each path checked for it by name, listed on that line, which can be the folders above it as well as in
        it (a .git looked for as git looks, up from the place).
        """
        if paths:
            record_checks(self.path, self.why, [os.path.join(self.path, os.fspath(x)) for x in paths])
        else:
            record_look(self.path, self.why)

    def listed(self) -> None:
        record_listing(self.path, self.why)

    # ---- what goes with reading it: part of its line, or a line of its own when none says it
    def _look(self, f: str | None) -> str:
        """Note a look by name at the place, or at a path in it, and return the path."""
        p = self._in(f)
        _note_placed("look", self.path, p, self.why)
        return p

    def _list(self, f: str | None = None) -> str:
        """Note that a folder's names are listed, the place's or one's in it, and return the folder."""
        p = self._in(f)
        _note_placed("list", self.path, p, self.why)
        return p

    def exists(self, f: str | None = None) -> bool:
        return os.path.exists(self._look(f))

    def there(self, f: str | None = None) -> bool:
        """Whether something is there, raising an error when that can't be told.

        It's as exists() says, for a caller that acts on there being nothing: what can't be told (a folder above it
        can't be opened), which exists() answers False, raises OSError.
        """
        try:
            os.stat(self._look(f))
        except (FileNotFoundError, NotADirectoryError):
            return False
        return True

    def lexists(self, f: str | None = None) -> bool:
        return os.path.lexists(self._look(f))

    def isdir(self, f: str | None = None) -> bool:
        return os.path.isdir(self._look(f))

    def isfile(self, f: str | None = None) -> bool:
        return os.path.isfile(self._look(f))

    def islink(self, f: str | None = None) -> bool:
        return os.path.islink(self._look(f))

    def getmtime(self, f: str | None = None) -> float:
        return os.path.getmtime(self._look(f))

    def getsize(self, f: str | None = None) -> int:
        return os.path.getsize(self._look(f))

    def stat(self, f: str | None = None, follow_symlinks: bool = True) -> os.stat_result:
        return os.stat(self._look(f), follow_symlinks=follow_symlinks)

    def lstat(self, f: str | None = None) -> os.stat_result:
        return os.lstat(self._look(f))

    def listdir(self, f: str | None = None) -> list[str]:
        return os.listdir(self._list(f))

    def scandir(self, f: str | None = None) -> Iterator[os.DirEntry[str]]:
        return os.scandir(self._list(f))

    def walk(self, f: str | None = None, *, followlinks: bool = False) -> Iterator[tuple[str, list[str], list[str]]]:
        return os.walk(self._list(f), followlinks=followlinks)

    def glob(self, pattern: str, *, recursive: bool = False) -> list[str]:
        """List the paths below the place that match a pattern.

        It's glob.glob's answer.
        """
        import glob  # lazy: start-up

        self._list()
        return glob.glob(self._in(pattern), recursive=recursive)


def _seen(kind: ReadKind, path: str, why: str | None, program: str | None) -> None:
    """Keep the latest look, read or run for its reason, with a number that goes up each time.

    find_latest_read reads them.

    Called with _LOCK held.
    """
    _SEQ[0] += 1
    _LATEST[why] = {"kind": kind, "path": path or None, "why": why, "program": program, "seq": _SEQ[0]}


def note_heard_read(kind: ReadKind, path: str | None, why: str | None, program: str | None = None) -> None:
    """Keep a read another Shabash process made as the latest for the live line, without recording it.

    That process said it made it (a step's line, say_reads), and records it.
    """
    with _LOCK:
        _seen(kind, path or "", why, program)
    _tell(why)


def on_seen(fn: Callable[[str | None], None]) -> None:
    """Register a function to be told the reason for each new look, read or run.

    fn is given the why of the latest (find_latest_read), outside this module's lock:

    The engine's live line learns of one as it happens.
    """
    _HEARD.append(fn)


def _tell(why: str | None) -> None:
    for fn in _HEARD:
        fn(why)


def find_latest_read(after: int, skip: Sequence[str] = ()) -> tuple[ReadSeen | None, int]:
    """Return the newest look, read or run since a number, and the newest number now.

    It's one made or heard of here since number after, for a why not in skip, None when there's none:

    The engine's own reads for the window's live line, asked on each "reading" notice (livereading.get_reading).
    """
    with _LOCK:
        new = [d for w, d in _LATEST.items() if d["seq"] > after and w not in skip]
        newest = max(new, key=lambda d: d["seq"]) if new else None  # not a shortcut: the line shows what's newest
        return ({**newest} if newest else None), _SEQ[0]


def _line(key: _BatchKey, first: float, last: float, count: float, files: Iterable[str] = ()) -> str:
    kind, path, why, program = key
    d: ReadsLine = {"kind": kind, "path": os.path.abspath(path) if path else None, "why": why}
    if program:
        d["program"] = program
    d.update({"first": _stamp(first), "last": _stamp(last), "count": int(count)})
    if files:
        d["files"] = sorted(files)
    return json.dumps(d)


def is_real_data_in_tests(data: str) -> bool:
    """Whether the tests are running and a data folder is the person's real one.

    A test never writes your real ~/.shabash (common.refuse_real_data's rule): under the suite, a data folder that is
    the real one is left alone.
    """
    return base.in_suite() and os.path.realpath(data) == base.real_data()


def write_batch() -> None:
    """Append this process's batch to the record, and start a new one.

    It goes to reads.jsonl in one write that waits for nobody (base.append_log_bytes).
    """
    with _LOCK:
        readcover.settle_placed(_BATCH, _FILES, _PLACED, _SAID_AT, _SAID_ABOVE, _SAID_MAX)
        if not _BATCH:
            _SINCE[0] = 0.0
            return
        batch, names = dict(_BATCH), dict(_FILES)
        _BATCH.clear()
        _FILES.clear()
        _SINCE[0] = 0.0
    try:
        _append("".join(_line(k, v[0], v[1], v[2], names.get(k, ())) + "\n" for k, v in batch.items()))
    except Exception:
        _failed()  # the batch is dropped with the error said: kept, a broken folder would grow it without end


def _append(text: str) -> None:
    """Add text at the end of the record of reads, or nothing when there's no data folder.

    The file is reads.jsonl. Nothing is added to a test's real data folder either.

    Never compacts: the engine does (readlog.compact_if_due), and a line written while it does is in what it keeps or
    written again after (base.append_log_bytes).
    """
    data = base.data_home()
    if not os.path.isdir(data) or is_real_data_in_tests(data):
        return  # no data folder (Shabash not set up, or taken away), or a test's real one: nothing to keep it in
    base.append_log_bytes(os.path.join(data, FILE), text.encode())


def _failed() -> None:
    """Write down, once a process, that the record of reads couldn't be kept.

    The error goes in errors.log as failures.log_error writes it.

    Never raises: the read it was recording goes on.
    """
    if _FAILED:
        return
    _FAILED.append(True)
    try:
        data = base.data_home()
        if os.path.isdir(data) and not is_real_data_in_tests(data):
            base.append_error(data, "reads")
    except Exception:  # not a shortcut: this is where failures are written down, and that must never fail its caller
        pass  # see the docstring: saying the record failed must never become a second failure


atexit.register(write_batch)  # what's left in the batch, when the process ends (the hooks end after each event)
