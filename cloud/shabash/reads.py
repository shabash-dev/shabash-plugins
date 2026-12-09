"""What Shabash looks at and reads on this Mac outside its own data folder, and the programs it runs, each with why:
the one record the app's privacy report and its "Reading ..." line are made from (Robin, 21 Oct: "you need to say in
the app what shabash is reading when it's happening, always").

  look(path, why)              a check by name that something is there (exists, isdir): nothing inside it is read
  read(path, why)              a file opened and read
  folder(path, why, n=None, files=None)
                               a folder whose files are read (n of them, else one, or the files given): one record
                               for the folder, never one line per file, with the exact files read in it listed on it
  gate(path, why)              a check that a folder is one the person ticked (access.may_open, flags.ticked)
  listed(path, why)            a folder's names listed, nothing inside it read (the files read are their own lines)
  run(argv, why, cwd=None)     a program run: its name and subcommand ("git status", "gh pr list") and the folder it
                               runs in (git's -C, else cwd), never its other arguments, which can carry the
                               person's text
  run_captured(argv, why, ...) the program run, recorded as run does, its output captured as text
  exists, isdir, isfile, islink, lexists, getmtime, getsize, stat, lstat (path, why)
                               os.path's (or os's) answer, the look recorded first

why is a reason code from reasons.REASONS, the one list of why Shabash reads anything, each with the words the app
shows ("Reading ~/.cursor for your Cursor history"), and each line's kind is one of reasons.KINDS; why is None from a
helper whose caller hasn't said yet; the privacy report shows such a line as having no reason. Paths in the data folder (~/.shabash) are Shabash's own and never
recorded, nor are the playbooks Shabash ships.

Each process keeps a count per (kind, path, why, program) with the first and last time it happened (O(1) a read: a
dict update under a lock), and appends one line per key to ~/.shabash/reads.jsonl when its batch is
levers.READS_BATCH_SECONDS old and when the process exits. The engine and the hooks write together: each batch is one
append under an flock, and a batch that finds the file locked mid-read waits for the next read or the exit instead of
blocking (E24); a process ending waits for it levers.READS_EXIT_WAIT_SECONDS at most. Writing never compacts: the
engine reads the file back and keeps it small (readlog.py), under the same lock. A failure to keep the record never
breaks the read it records: it is written to errors.log, once a process.

How a program run is named, and the git and gh subcommands Setup lists, are subcommands.py's.

Standard library only, and only base, levers, reasons and subcommands of Shabash's: the hooks (plugin/hooks) and the receipt
(plugin/scripts) carry a byte copy of this file (mac/build.sh), and flags.py imports it.
"""

from __future__ import annotations

import atexit, json, os, re, threading, time
import base, levers
from base import lock_within, stamp as _stamp
from reasons import KINDS, REASONS
from subcommands import MOST_WORDS, WORD, program_of, unlisted

TYPE_CHECKING = False  # typing.TYPE_CHECKING without importing typing (a hook's start-up time); mypy reads it as True

if TYPE_CHECKING:
    import sqlite3, subprocess
    from collections.abc import Mapping
    from typing import IO, Callable, Iterable, Iterator, Literal, Optional, Sequence, TypedDict, Union, overload

    from typing_extensions import Unpack

    from records import ReadSaid, ReadSeen, ReadsLine

    # subprocess.run's options as run_process takes them: here, not in records.py, as nothing else reads them and the
    # page's types (tools/gen_types.py) have no bytes
    class RunOptions(TypedDict, total=False):
        """subprocess.run's own options a program run through run_process takes, past its cwd."""

        capture_output: bool
        timeout: Optional[float]
        env: Mapping[str, str]
        stdin: Optional[int]  # subprocess.DEVNULL and the like; None, its default
        umask: int
        errors: str
        start_new_session: bool  # a run with no terminal to ask at

    class _TextOn(TypedDict):
        text: Literal[True]  # its output decoded: a CompletedProcess[str]

    class TextRun(RunOptions, _TextOn, total=False):
        """A run whose input and output are text."""

        input: Optional[str]

    class BytesRun(RunOptions, total=False):
        """A run whose input and output are bytes."""

        input: Optional[bytes]

    class AnyRun(RunOptions, total=False):
        """Either kind, as run_process hands it to subprocess.run."""

        text: bool
        input: Union[str, bytes, None]

    class _Wrapper(TypedDict, total=False):
        """run_process's own options, past subprocess.run's (its signature says what each does)."""

        cwd: Optional[str]
        name_only: bool
        under: Sequence[str]
        find: Optional[Callable[[str], str]]

    class TextCall(TextRun, _Wrapper, total=False):
        """A text run_process, all its options."""

    class BytesCall(BytesRun, _Wrapper, total=False):
        """A bytes run_process, all its options."""

    Ran = Union["subprocess.CompletedProcess[str]", "subprocess.CompletedProcess[bytes]"]  # a run of either kind


FILE = "reads.jsonl"


_LOCK = threading.Lock()  # the batch, shared by the engine's threads
# (kind, path, why, program) -> [first, last, count] since the last write
_BATCH: dict[tuple[str, str, str | None, str | None], list[float]] = {}
_FILES: dict[tuple[str, str, str | None, str | None], set[str]] = {}  # a folder's key -> the files read in it, by name
_SINCE = [0.0]  # when the batch's oldest entry came; 0 when it's empty
_SEQ = [0]  # each look, read or run this process made or heard of, numbered in order (latest)
_LATEST: dict[str | None, ReadSeen] = {}  # why -> the latest one for it, with its number: one entry a reason
_HEARD: list[Callable[[str | None], None]] = []  # told each new latest's why, after the lock is let go (on_seen)
_OWN: dict[str | None, tuple[str, ...]] = {}  # $SHABASH_HOME as read -> the data folder's prefixes, as given and real
_FAILED: list[bool] = []  # the record failed once in this process: said in errors.log, never again
_SAY: list[bool] = []  # this process is a refresh's step (say): each new folder, file or program run is said on stdout
# what this step has said: each once, however often it's read
_SAID: set[tuple[tuple[str, str, str | None, str | None], str]] = set()


# the playbooks Shabash ships beside its code: its own, read to show them. Only that folder: a checkout of Shabash is
# also a repo of the person's, and its other files are recorded as any repo's are
SHIPPED = os.path.join(base.root_of(os.path.dirname(os.path.abspath(__file__))), "playbooks")


def _own(path: str) -> bool:
    """Whether path is in the data folder or the playbooks Shabash ships (SHIPPED): Shabash's own, never recorded. O(1): the prefixes are worked out once for each $SHABASH_HOME the process sees."""
    key = base.data_home()
    pre = _OWN.get(key)
    if pre is None:
        roots = (key, SHIPPED)
        pre = _OWN[key] = tuple({p.rstrip(os.sep) + os.sep for r in roots for p in (r, os.path.realpath(r))})
    return (path.rstrip(os.sep) + os.sep).startswith(pre)


def _note(
    kind: str, path: str | None, why: str | None, program: str | None = None, n: int = 1, files: Sequence[str] = ()
) -> None:
    """Count one look, read or run in this process's batch (with the files read in a folder, by their path below
    it), and write the batch once it's a minute old."""
    if why is not None and why not in REASONS and base.in_suite():
        raise KeyError(f"{why!r} isn't a reason in reasons.REASONS")  # the caller's mistake: the suite says so there
    try:
        p = os.fspath(path) if path else ""
        if p and _own(p):
            return
        now = time.time()
        key = (kind, p, why, program)
        with _LOCK:
            hit = _BATCH.get(key)
            if hit is None:
                _BATCH[key] = [now, now, float(n)]
            else:
                hit[1] = now
                hit[2] += n
            names = [os.path.relpath(x, p) if os.path.isabs(x) else x for x in map(os.fspath, files)]
            if names:
                _FILES.setdefault(key, set()).update(names)
            _seen(kind, os.path.join(p, names[-1]) if names else p, why, program)
            if not _SINCE[0]:
                _SINCE[0] = now  # the batch's first entry starts its minute
            due = now - _SINCE[0] >= levers.READS_BATCH_SECONDS
            said: list[str] = []  # what a step says now: each folder, file or program once
            if _SAY and KINDS[kind].said and why is not None and (p or program):
                for x in [os.path.join(p, nm) for nm in names] or [p]:
                    if (key, x) not in _SAID:
                        _SAID.add((key, x))
                        said.append(said_line(program, os.path.abspath(x) if x else "", why))
        for line in said:
            print(line, flush=True)
        _tell(why)
        if due:
            flush(wait=False)
    except Exception:
        _failed()  # the read goes on unrecorded, said once in errors.log


def say() -> None:
    """This process is one of a refresh's steps (scan, build, digest, Linear, Jira, GitHub Issues): from now on, each
    folder or file it reads and each program it runs is said once on stdout, as "reading <path> for <why>" or
    "running <program> [in <folder>] for <why>", for the app's "Reading ..." line (srv_history.run_step reads them). A
    look by name is never said, and nothing is said without a why. Never in the hooks: their stdout is Claude's."""
    _SAY[:] = [True]


# a step's line saying what it reads (say): what said_line writes, parse_said reads back
SAID_LINE = re.compile(rf"(?:reading (.+)|running (\S+(?: {WORD}){{0,{MOST_WORDS}}})(?: in (.+))?) for ([a-z-]+)")


def said_line(program: str | None, where: str, why: str) -> str:
    """A step's line saying what it reads now: "reading <path> for <why>", or "running <program> [in <folder>] for
    <why>" for a program run (the program as program_of names it)."""
    return f"running {program}{f' in {where}' if where else ''} for {why}" if program else f"reading {where} for {why}"


def parse_said(line: str) -> ReadSaid | None:
    """A step's line read back (said_line): {kind, path, program, why} for a reason in REASONS, else None, for any
    other line a step prints."""
    m = SAID_LINE.fullmatch(line.rstrip("\n"))
    if not m or m.group(4) not in REASONS:
        return None
    return {
        "kind": "run" if m.group(2) else "read",
        "path": m.group(1) or m.group(3),
        "program": m.group(2),
        "why": m.group(4),
    }


def look(path: str | None, why: str | None) -> None:
    """A check by name that path is there (os.path.exists, isdir, isfile): nothing inside it is read."""
    _note("look", path, why)


def read(path: str | None, why: str | None) -> None:
    """A file opened and read."""
    _note("read", path, why)


def folder(path: str | None, why: str | None, n: int | None = None, files: Sequence[str] | None = None) -> None:
    """A folder whose files are read: n of them (else as many as the files given, else one), counted on the folder's
    one record. files: the exact files read in it, listed on that record (the privacy report shows each)."""
    count = n if n is not None else len(files) if files is not None else 1
    _note("folder", path, why, n=count, files=files or ())


def listed(path: str | None, why: str | None) -> None:
    """A folder's names listed (a glob, os.listdir, a walk for names), nothing inside it read here: the files then
    read in it are recorded on their own lines. Counted in times, never as files."""
    _note("list", path, why)


def gate(path: str | None, why: str | None) -> None:
    """A check that path is a folder the person ticked, before anything in it is read (access.may_open,
    flags.ticked): counted in times, its own line, never as files read."""
    _note("gate", path, why)


def checked(path: str | None, why: str | None, paths: Sequence[str]) -> None:
    """Looks by name made for one folder (whether it, its .git, a folder above it or a file in it is there), as one
    line for the folder with every path checked listed on it: nothing inside any of them read."""
    _note("look", path, why, n=1, files=paths)


def run(argv: Sequence[str], why: str | None, cwd: str | None = None, name_only: bool = False) -> None:
    """A program run: its name and subcommand (program_of), and the folder it reads (git's -C, else cwd). Never its
    other arguments. name_only: its name alone, whatever it was asked (the Keychain's `security`)."""
    if not argv:
        return
    at = argv[2] if len(argv) > 2 and argv[1] == "-C" else cwd
    program = os.path.basename(str(argv[0])) if name_only else program_of(argv)
    if unlisted(program) and base.in_suite():  # not a shortcut: the suite checks the list
        raise KeyError(
            f"{program!r} isn't in subcommands.RUNS: add it there, and Setup lists it"
        )  # the caller's change
    _note("run", at, why, program=program)


# a look by name, answered: each records the look (look) and gives what os.path or os answers, so a check that
# something is there says so where it's made. Raises what os.stat raises
def exists(path: str, why: str | None) -> bool:
    look(path, why)
    return os.path.exists(path)


def there(path: str, why: str | None) -> bool:
    """exists(), but False only when nothing is known to be there: see at.there."""
    look(path, why)
    return at(path, why).there()


def lexists(path: str, why: str | None) -> bool:
    look(path, why)
    return os.path.lexists(path)


def isdir(path: str, why: str | None) -> bool:
    look(path, why)
    return os.path.isdir(path)


def isfile(path: str, why: str | None) -> bool:
    look(path, why)
    return os.path.isfile(path)


def islink(path: str, why: str | None) -> bool:
    look(path, why)
    return os.path.islink(path)


def getmtime(path: str, why: str | None) -> float:
    look(path, why)
    return os.path.getmtime(path)


def getsize(path: str, why: str | None) -> int:
    look(path, why)
    return os.path.getsize(path)


def stat(path: str, why: str | None, follow_symlinks: bool = True) -> os.stat_result:
    look(path, why)
    return os.stat(path, follow_symlinks=follow_symlinks)


def lstat(path: str, why: str | None) -> os.stat_result:
    look(path, why)
    return os.lstat(path)


def run_captured(
    argv: Sequence[str], why: str | None, timeout: float, cwd: str | None = None
) -> subprocess.CompletedProcess[str]:
    """argv run (never through a shell) with its output captured as text, recorded first (run): the hooks' one way
    of asking git or ps a question. Raises what subprocess.run raises (OSError, TimeoutExpired)."""
    done: subprocess.CompletedProcess[str] = run_process(
        argv, why, cwd=cwd, capture_output=True, text=True, timeout=timeout
    )
    return done


if TYPE_CHECKING:  # the two ways it's called, for the type checker: text in and out, or bytes

    @overload
    def run_process(
        argv: Sequence[str], why: str | None, **kw: Unpack[TextCall]
    ) -> subprocess.CompletedProcess[str]: ...
    @overload
    def run_process(
        argv: Sequence[str], why: str | None, **kw: Unpack[BytesCall]
    ) -> subprocess.CompletedProcess[bytes]: ...


def run_process(
    argv: Sequence[str],
    why: str | None,
    *,
    cwd: str | None = None,
    name_only: bool = False,
    under: Sequence[str] = (),
    find: Callable[[str], str] | None = None,
    **kw: Unpack[AnyRun],
) -> Ran:
    """subprocess.run(argv, cwd=cwd, **kw), never through a shell, recorded first (run). Raises what it raises.
    under: what argv runs under at a lower priority (taskpolicy -b, nice): started first, the record naming argv.
    find: where the program named argv[0] is (flags.program: the path Setup saved), asked once the run is recorded,
    so a run of a program that isn't there is said as asked for, and find's error raised."""
    return _started(argv, why, cwd, name_only, kw, under, find)


def start_process(
    argv: Sequence[str],
    why: str | None,
    *,
    cwd: str | None = None,
    find: Callable[[str], str] | None = None,
    env: Mapping[str, str] | None = None,
) -> subprocess.Popen[str]:
    """A program started that keeps going while Shabash reads what it prints, as text, its errors among it, with no
    input (gh's sign-in, ghsignin.py): never through a shell, recorded first as run_process records a run."""
    import subprocess

    found, env = _prep(argv, why, cwd, False, find, env)
    return subprocess.Popen(
        found, cwd=cwd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, env=env
    )


def _prep(
    argv: Sequence[str],
    why: str | None,
    cwd: str | None,
    name_only: bool,
    find: Callable[[str], str] | None,
    env: Mapping[str, str] | None,
) -> tuple[list[str], Mapping[str, str] | None]:
    """A program about to run or start, recorded first (run), as it will run: argv with its program found, and the
    environment it gets (env as given, or for git one without the locks it only wants)."""
    run(argv, why, cwd, name_only)
    found = [find(str(argv[0])), *argv[1:]] if find and argv else list(argv)
    if found and os.path.basename(str(found[0])) == "git":
        # git takes no lock it only wants (GIT_OPTIONAL_LOCKS=0), the engine's git and the hooks' alike: a `git
        # status` stopped at its time limit can't leave .git/index.lock behind, which stops every later git in that
        # checkout (8 Nov: an empty lock left in the main checkout stopped its pull for six days). Locks a write needs
        # are still taken
        env = {**(os.environ if env is None else env), "GIT_OPTIONAL_LOCKS": "0"}
    return found, env


def _started(
    argv: Sequence[str],
    why: str | None,
    cwd: str | None,
    name_only: bool,
    kw: AnyRun,
    under: Sequence[str] = (),
    find: Callable[[str], str] | None = None,
) -> Ran:
    import subprocess  # lazily: most processes that record a read never start a program here

    found, env = _prep(argv, why, cwd, name_only, find, kw.get("env"))
    if env is not None:
        kw = {**kw, "env": env}
    return subprocess.run([*under, *found], cwd=cwd, **kw)


# a file read, a folder listed: each records itself (read, listed), then does what the standard library does
def open_text(
    path: str, why: str | None, *, encoding: str | None = None, errors: str | None = None, newline: str | None = None
) -> IO[str]:
    """The file opened to read as text, as the builtin open(path, "r", ...) does, recorded as read. Raises what open
    raises. A write is never recorded and never comes here."""
    return at(path, why).open_text(encoding=encoding, errors=errors, newline=newline)


def open_bytes(path: str, why: str | None) -> IO[bytes]:
    """The file opened to read its bytes, as the builtin open(path, "rb") does, recorded as read."""
    return at(path, why).open_bytes()


def walk(top: str, why: str | None) -> Iterator[tuple[str, list[str], list[str]]]:
    """os.walk(top), recorded as listed: the names under it, nothing inside them read here."""
    listed(top, why)
    return os.walk(top)


class at:
    """One place outside the data folder, and why it's read: a file, or a folder whose files are read on its one
    line. What's done through it is recorded as the place's line, by itself:

      open_text(), open_bytes(), open(), os_open(),       the place read, as its read line (open_text and
      gzip_open(), connect(), copy()                      open_bytes say what's read: str or bytes)
      open_text(f), ... (f below a folder)                f read, named on the folder's line (folder, files=[f])
      files(fs)                                           files read some other way, named on the folder's line
      open_text(f, counted=False), ...                    f read and named by files() instead (when the files the
                                                          line names aren't one open each)

    and what goes with reading it is part of that line, recorded by its call when the place is only looked at:

      exists, there, lexists, isdir, isfile, islink, getmtime, getsize, stat, lstat, listdir, scandir, walk, glob
                                                          a look or a listing made to read the place: no line of
                                                          its own (looked() and listed() record one when that is
                                                          all that happens, as when the place isn't there)
      looked(paths=()), listed()                          the place looked for by name (with each path checked for
                                                          it, reads.checked), or its names listed, as its own line

    Under the suite, a path given that isn't the place or below it fails where it's given."""

    __slots__ = ("path", "why")

    def __init__(self, path: str, why: str | None) -> None:
        self.path, self.why = os.fspath(path), why

    def _in(self, f: str | None) -> str:
        """f (the place itself when None), checked under the suite to be the place or below it."""
        if f is None:
            return self.path
        f = os.fspath(f)
        if base.in_suite():
            top, here = os.path.normpath(self.path), os.path.normpath(os.path.join(self.path, f))
            if here != top and not here.startswith(top.rstrip(os.sep) + os.sep):
                raise base.Misuse(f"{f!r} isn't in {self.path!r}: give it a reads.at of its own")
        return os.path.join(self.path, f)

    def _read(self, f: str | None, counted: bool = True) -> str:
        """Record f (or the place) as read, on the place's line: its read line, or the folder's naming f. counted:
        False when the caller names it on the folder's line itself (files), as when that isn't one open a file."""
        p = self._in(f)
        if not counted:
            return p
        if p == self.path:
            read(p, self.why)
        else:
            folder(self.path, self.why, files=[p])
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
        """open(f) to read as text: what it reads is a str."""
        import builtins

        return builtins.open(self._read(f, counted), "r", encoding=encoding, errors=errors, newline=newline)

    def read_dict(self, f: str | None = None, *, counted: bool = True) -> dict[str, object] | None:
        """The JSON object in f, recorded as read, or None when there's no usable one (base.json_file_object)."""
        return base.json_file_object(lambda: self.open_text(f, counted=counted))

    def open_bytes(self, f: str | None = None, *, counted: bool = True) -> IO[bytes]:
        """open(f, "rb"): what it reads is bytes."""
        import builtins

        return builtins.open(self._read(f, counted), "rb")

    def os_open(self, flags: int, f: str | None = None, mode: int = 0o777, *, counted: bool = True) -> int:
        return os.open(self._read(f, counted), flags, mode)

    def gzip_open(self, f: str | None = None, *, counted: bool = True, errors: str | None = None) -> IO[str]:
        """A gzipped file (an archived transcript) opened to read as text."""
        import gzip

        return gzip.open(self._read(f, counted), "rt", errors=errors)

    def connect(self, query: str, timeout: float, f: str | None = None, *, counted: bool = True) -> sqlite3.Connection:
        """The SQLite database opened by its file: URI with query (mode=ro, immutable=1), read-only as it says."""
        import sqlite3, urllib.parse

        path = urllib.parse.quote(self._read(f, counted))
        return sqlite3.connect(f"file:{path}?{query}", uri=True, timeout=timeout)

    def read_only(self, table: str, timeout: float = 3) -> sqlite3.Connection | None:
        """An agent's SQLite database at the place, opened read-only while the agent may be writing it (ro sees its
        latest, immutable is the fallback) and checked to hold table, or None where neither way opens it: one read
        line, whichever way it opens."""
        import sqlite3

        for i, q in enumerate(("mode=ro", "immutable=1")):
            try:
                con = self.connect(q, timeout, counted=i == 0)
                con.execute(f"SELECT 1 FROM {table} LIMIT 1").fetchall()
                return con
            except sqlite3.Error:
                continue  # can't open it this way: the next way
        return None

    def copy(self, dst: str, f: str | None = None, keep_stat: bool = False, *, counted: bool = True) -> str:
        """The file copied to dst (shutil.copy2 when keep_stat, else copyfile): read to copy it."""
        import shutil

        src = self._read(f, counted)
        return shutil.copy2(src, dst) if keep_stat else shutil.copyfile(src, dst)

    if TYPE_CHECKING:  # text in and out, or bytes, as reads.run_process

        @overload
        def run_process(self, argv: Sequence[str], **kw: Unpack[TextRun]) -> subprocess.CompletedProcess[str]: ...
        @overload
        def run_process(self, argv: Sequence[str], **kw: Unpack[BytesRun]) -> subprocess.CompletedProcess[bytes]: ...

    def run_process(self, argv: Sequence[str], **kw: Unpack[AnyRun]) -> Ran:
        """A program given the place (open -a Cursor <folder>), recorded as run in it (run's cwd), and started as
        subprocess.run(argv, **kw) says: where it runs isn't the place, as kw has no cwd."""
        import subprocess

        run(argv, self.why, self.path)
        return subprocess.run(list(argv), **kw)

    def files(self, fs: Sequence[str], n: int | None = None) -> None:
        """Files below the folder read some other way (a program given them), named on its
        line: n of them, else as many as fs."""
        names = [os.fspath(x) for x in fs]
        for x in names:
            self._in(x)  # each checked under the suite to be below the place
        folder(self.path, self.why, n=n, files=names)  # as given: a linked folder keeps its trailing /

    # ---- only looking at it: recorded when that is all
    def looked(self, paths: Sequence[str] = ()) -> None:
        """The place looked for by name, its own line; paths: each path checked for it by name, listed on that line,
        which can be the folders above it as well as in it (a .git looked for as git looks, up from the place)."""
        if paths:
            checked(self.path, self.why, [os.path.join(self.path, os.fspath(x)) for x in paths])
        else:
            look(self.path, self.why)

    def listed(self) -> None:
        listed(self.path, self.why)

    # ---- what goes with reading it: part of its line
    def exists(self, f: str | None = None) -> bool:
        return os.path.exists(self._in(f))

    def there(self, f: str | None = None) -> bool:
        """Whether something is there, as exists() says, for a caller that acts on there being nothing: what can't be
        told (a folder above it can't be opened), which exists() answers False, raises OSError."""
        try:
            os.stat(self._in(f))
        except (FileNotFoundError, NotADirectoryError):
            return False
        return True

    def lexists(self, f: str | None = None) -> bool:
        return os.path.lexists(self._in(f))

    def isdir(self, f: str | None = None) -> bool:
        return os.path.isdir(self._in(f))

    def isfile(self, f: str | None = None) -> bool:
        return os.path.isfile(self._in(f))

    def islink(self, f: str | None = None) -> bool:
        return os.path.islink(self._in(f))

    def getmtime(self, f: str | None = None) -> float:
        return os.path.getmtime(self._in(f))

    def getsize(self, f: str | None = None) -> int:
        return os.path.getsize(self._in(f))

    def stat(self, f: str | None = None, follow_symlinks: bool = True) -> os.stat_result:
        return os.stat(self._in(f), follow_symlinks=follow_symlinks)

    def lstat(self, f: str | None = None) -> os.stat_result:
        return os.lstat(self._in(f))

    def listdir(self, f: str | None = None) -> list[str]:
        return os.listdir(self._in(f))

    def scandir(self, f: str | None = None) -> Iterator[os.DirEntry[str]]:
        return os.scandir(self._in(f))

    def walk(self, f: str | None = None, *, followlinks: bool = False) -> Iterator[tuple[str, list[str], list[str]]]:
        return os.walk(self._in(f), followlinks=followlinks)

    def glob(self, pattern: str, *, recursive: bool = False) -> list[str]:
        """glob.glob of pattern below the place."""
        import glob

        return glob.glob(self._in(pattern), recursive=recursive)


def _seen(kind: str, path: str, why: str | None, program: str | None) -> None:
    """The latest look, read or run for its why, numbered (latest reads them). Called with _LOCK held."""
    _SEQ[0] += 1
    _LATEST[why] = {"kind": kind, "path": path or None, "why": why, "program": program, "seq": _SEQ[0]}


def heard(kind: str, path: str | None, why: str | None, program: str | None = None) -> None:
    """A read another of Shabash's processes said it made (a step's line, say), kept as this process's latest for
    the live line, not recorded again: that process records it."""
    with _LOCK:
        _seen(kind, path or "", why, program)
    _tell(why)


def on_seen(fn: Callable[[str | None], None]) -> None:
    """fn is told the why of each new latest look, read or run (latest), outside this module's lock: the engine's
    live line learns of one as it happens."""
    _HEARD.append(fn)


def _tell(why: str | None) -> None:
    for fn in _HEARD:
        fn(why)


def latest(after: int, skip: Sequence[str] = ()) -> tuple[ReadSeen | None, int]:
    """The newest look, read or run made or heard of here since number after, for a why not in skip, and the newest
    number now: the engine's own reads for the window's live line, asked on each "work" notice (srv_work.get_work_sig)."""
    with _LOCK:
        new = [d for w, d in _LATEST.items() if d["seq"] > after and w not in skip]
        newest = max(new, key=lambda d: d["seq"]) if new else None  # not a shortcut: the line shows what's newest
        return ({**newest} if newest else None), _SEQ[0]


def _line(
    key: tuple[str, str, str | None, str | None], first: float, last: float, count: float, files: Iterable[str] = ()
) -> str:
    kind, path, why, program = key
    d: ReadsLine = {"kind": kind, "path": os.path.abspath(path) if path else None, "why": why}
    if program:
        d["program"] = program
    d.update({"first": _stamp(first), "last": _stamp(last), "count": int(count)})
    if files:
        d["files"] = sorted(files)
    return json.dumps(d)


def refused(data: str) -> bool:
    """A test never writes your real ~/.shabash (common.refuse_real_data's rule): under the suite, a data folder that
    is the real one is left alone."""
    return base.in_suite() and os.path.realpath(data) == base.real_data()


def flush(wait: bool = True) -> None:
    """Append this process's batch to reads.jsonl and start a new one. wait: take the file's lock even when another
    process holds it (at exit); otherwise a held lock leaves the batch for the next read."""
    with _LOCK:
        if not _BATCH:
            return
        batch, names = dict(_BATCH), dict(_FILES)
        _BATCH.clear()
        _FILES.clear()
        since, _SINCE[0] = _SINCE[0], 0.0
    try:
        text = "".join(_line(k, v[0], v[1], v[2], names.get(k, ())) + "\n" for k, v in batch.items())
        if _append(text, wait):
            return
        if wait:  # the process is ending and the lock stayed held past READS_EXIT_WAIT_SECONDS: said, never hung
            raise TimeoutError(
                f"{FILE} stayed locked for {levers.READS_EXIT_WAIT_SECONDS}s: {len(batch)} lines dropped"
            )
    except Exception:
        _failed()
        return  # the batch is dropped with the error said: kept, a broken folder would grow it without end
    with _LOCK:  # the file was locked: the batch goes back, merged with what came meanwhile
        for k, (first, last, count) in batch.items():
            hit = _BATCH.get(k)
            _BATCH[k] = [first, max(last, hit[1]), count + hit[2]] if hit else [first, last, count]
        for k, fs in names.items():
            _FILES.setdefault(k, set()).update(fs)
        _SINCE[0] = min(since, _SINCE[0]) if _SINCE[0] else since


def _append(text: str, wait: bool) -> bool:
    """text appended to reads.jsonl under its lock: True when written (or nothing is to be kept), False when the
    lock was held (past READS_EXIT_WAIT_SECONDS when wait). Never compacts: the engine does (readlog.compact_if_due)."""
    data = base.data_home()
    if not os.path.isdir(data) or refused(data):
        return True  # no data folder (Shabash not set up, or taken away), or a test's real one: nothing to keep it in
    p = os.path.join(data, FILE)
    end = time.monotonic() + (levers.READS_EXIT_WAIT_SECONDS if wait else 0)  # the wait, across every try below
    for _ in range(3):  # a compaction in another process can replace the file between open and lock: at most twice
        fd = os.open(p, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
        try:
            if not lock_within(fd, max(0.0, end - time.monotonic())):
                return False
            if os.fstat(fd).st_ino != os.stat(p).st_ino:
                continue  # replaced by a compaction while this waited: write to the new file
            os.write(fd, text.encode())
            return True
        finally:
            os.close(fd)  # and its lock
    raise OSError(f"{p} kept being replaced while a batch was written")


def _failed() -> None:
    """The record couldn't be kept: the error, said once a process in errors.log as common.log_error writes it. Never
    raises: the read it was recording goes on."""
    if _FAILED:
        return
    _FAILED.append(True)
    try:
        data = base.data_home()
        if os.path.isdir(data) and not refused(data):
            base.append_error(data, "reads")
    except Exception:  # not a shortcut: this is where failures are written down, and that must never fail its caller
        pass  # see the docstring: saying the record failed must never become a second failure


atexit.register(flush)  # what's left in the batch, when the process ends (the hooks end after each event)
