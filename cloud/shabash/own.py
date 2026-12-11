"""Shabash's own files: its data folder (~/.shabash, or $SHABASH_HOME in the tests) and its own code beside this file
(the page, the playbooks it ships, its scripts). What's done to them is never recorded in the read record, since
nothing of the person's is read (reads.py records the rest). Every look, read, listing and run of Shabash's own goes
through here, so the check on the code (tools/reads_check.py) is a ban on the standard library's own calls anywhere
else: a read is either reads.*, which records it, or own.*, which says it's Shabash's.

Each call checks its path is Shabash's own (strictly_ours: the data folder, Shabash's code, the app it ships in or a
temp folder Shabash made), and each run that it starts one of Shabash's own programs. Under the test suite a path of
the person's fails (ours); in the app, one that isn't Shabash's is recorded as a read with no reason and written to
errors.log, so it shows in the privacy report and can't pass unseen. writes_here=True: the folder a write of
Shabash's goes to, which can be the person's own (a file written into their repo: common.write_their_file), looked
at only for that write (its mode, Shabash's own unfinished temp files), never read; it isn't checked.

Standard library only, and only base of Shabash's: the hooks (plugin/hooks) and the receipt (plugin/scripts) carry a
byte copy of this file (mac/build.sh).
"""

from __future__ import annotations

import functools, os

import base

TYPE_CHECKING = False  # typing.TYPE_CHECKING without importing typing (a hook's start-up time); mypy reads it as True
if TYPE_CHECKING:
    import gzip, subprocess, tarfile
    from typing import IO, Callable, Iterable, Iterator, Literal, Mapping, Sequence

CODE = os.path.dirname(os.path.abspath(__file__))  # Shabash's own code: this file's folder, in the app or a checkout
# the app this code ships in: Shabash.app/Contents, whose Resources/engine is CODE and whose MacOS holds its programs
APP = os.path.dirname(os.path.dirname(CODE)) if CODE.endswith(os.path.join("Contents", "Resources", "engine")) else None
ROOT = base.root_of(CODE)  # where the folders Shabash ships beside its code are
# the plugin's copies of this file sit in plugin/hooks and plugin/scripts (mac/build.sh): the whole plugin is Shabash's
SHIPPED = os.path.dirname(CODE) if os.path.basename(CODE) in ("hooks", "scripts") else ROOT


def _under(p: str, roots: Sequence[str]) -> bool:
    return any(p == r or p.startswith(r.rstrip(os.sep) + os.sep) for r in roots)


def ours(path: str) -> bool:
    """Under the suite, where the person's files are those of a made-up home (tests/safe_home.py moves HOME): path
    isn't in that home, or it's in the data folder or Shabash's own code (as given, or after following links). A
    path in the home outside them is the person's."""
    p = os.path.normpath(os.path.abspath(os.fspath(path)))
    if _under(p, [os.path.normpath(r) for r in (base.data_home(), SHIPPED)]):
        return True  # in the data folder or the code as given: the answer below, without following links
    paths = {p, os.path.realpath(p)}
    home = os.path.expanduser("~")
    mine = [x for r in (base.data_home(), SHIPPED) for x in (os.path.normpath(r), os.path.realpath(r))]
    return any(not _under(x, (home, os.path.realpath(home))) or _under(x, mine) for x in paths)


# Shabash's own folders after following links, by the path given, worked out once a process: realpath looks at every
# folder on the way (lstat), and every file Shabash opens is checked against them (25 Oct: about 390,000 lstats a
# rebuild of All work, a third of its CPU). The data folder, the code and the app don't move while Shabash runs.
_REAL: dict[str, str] = {}


def _real(r: str) -> str:
    x = _REAL.get(r)
    if x is None:
        x = _REAL[r] = os.path.realpath(r)
    return x


def _both(paths: Sequence[str]) -> list[str]:
    return [x for r in paths if r for x in (os.path.normpath(r), _real(r))]


def _given_roots(data: str, shipped: str, app: str) -> list[str]:
    """The data folder, Shabash's code and the app it ships in (Shabash.app, the folder above Contents), as given."""
    return [os.path.normpath(r) for r in (data, shipped, os.path.dirname(app) if app else "") if r]


def _roots() -> list[str]:
    """_given_roots, each as given and after following links."""
    return _both(_given_roots(base.data_home(), SHIPPED, APP or ""))


_APP_PATH: list[str] = []  # the app the hooks were installed by, read once a process when it's needed


def _installed_app() -> list[str]:
    """In a hook (its code in the data folder): the app that installed it, as it wrote ~/.shabash/bin/app-path
    (hooks._copy_bin). Read only when a path is in none of the other roots."""
    if not _APP_PATH:
        import builtins

        try:
            with builtins.open(os.path.join(base.data_home(), "bin", "app-path")) as fh:
                _APP_PATH.append(fh.read().strip())
        except OSError:
            _APP_PATH.append("")  # no such file (a checkout): no app to add
    return _both(_APP_PATH)


def _temp(p: str) -> bool:
    """p is in a temp folder Shabash made (tempfile.mkdtemp(prefix="shabash-…"): tools/soak.py's), under
    the folders macOS keeps temp files in (base.TEMP_ROOTS: fixed, nothing read from the environment)."""
    for r in base.TEMP_ROOTS:
        if _under(p, (r,)):
            return any(part.startswith("shabash-") for part in p[len(r) :].split(os.sep))
    return False


# the paths a build of All work checks: 3,862 on 13 Nov (about 1,200 rows), each checked about 20 times
@functools.lru_cache(maxsize=16384)
def _given_ours(path: str, data: str, shipped: str, app: str) -> bool:
    """path (absolute) is in the data folder data, Shabash's code or the app as given, or in a temp folder of
    Shabash's: a question of these strings alone, looking at nothing on disk, so its answer is kept by all of them
    (the suite and a checkout's SHABASH_HOME move the data folder within a process, and a test moves SHIPPED). The
    checks a build makes each normalised the path and the roots again (13 Nov: ~73,700 calls and ~353,000 normpaths a
    build of All work, 1.2 s)."""
    p = os.path.normpath(path)
    return _under(p, _given_roots(data, shipped, app)) or _temp(p)


def strictly_ours(path: str) -> bool:
    """path is in the data folder, Shabash's code, the app it ships in or a temp folder Shabash made, as given or after
    following links."""
    given = os.fspath(path)
    # the path as given in a root as given, or a temp folder of Shabash's: the answer below, without resolving any
    # links (realpath walks the path a folder at a time: 0.09 ms a call, paid per file by a listing's looks, 22 Oct).
    # Kept by the path as given when it's absolute; a relative one is made absolute first (the working folder can move)
    if _given_ours(given if os.path.isabs(given) else os.path.abspath(given), base.data_home(), SHIPPED, APP or ""):
        return True
    p = os.path.normpath(os.path.abspath(given))
    seen = (p, os.path.realpath(p))
    roots = _roots()
    if any(_under(x, roots) or _temp(x) for x in seen):
        return True
    app = _installed_app()
    return bool(app) and any(_under(x, app) for x in seen)


def _stray(what: str, record: Callable[[], object]) -> None:
    """In the app: something not Shabash's went through own. It's recorded (record(), with no reason, so the privacy
    report shows it) and written to errors.log; a log that can't be written leaves the record."""
    record()
    try:
        raise base.Misuse(f"{what} went through own.py but isn't Shabash's: read it through reads.py, with why")
    except base.Misuse:
        try:
            base.append_error(base.data_home(), "own")
        except OSError:
            pass  # the record above already shows it


def _mine(path: str, writes_here: bool = False) -> str:
    """path, checked to be Shabash's own (writes_here: not checked, see the module's docstring)."""
    if writes_here or isinstance(path, int):
        return path
    if base.in_suite():
        if not ours(path):
            raise base.Misuse(f"{path!r} isn't in Shabash's data folder or code: read it through reads.py, with why")
    elif not strictly_ours(path):
        import reads

        _stray(repr(path), lambda: reads.read(os.fspath(path), None))
    return path


def _program(argv: Sequence[str], cwd: str | None = None) -> None:
    """argv starts one of Shabash's own programs: a script or program in its code or the app it ships in (after a
    launcher such as taskpolicy or the Python running it)."""
    import sys

    roots = _roots() + _both([sys.executable] if base.COMPILED else [])  # the data folder holds Shabash's bin
    paths = [a for a in argv if isinstance(a, str) and os.path.isabs(a) and "\n" not in a]
    if base.in_suite():  # a test's stand-in step (sh -c, python -c) is fine; a path of the person's never is
        if any(not ours(a) for a in paths):
            raise base.Misuse(f"{list(argv)!r} names a path of the person's: run it through reads.py, with why")
        return
    if any(_under(os.path.realpath(a), roots) for a in paths):
        return
    import reads

    _stray(repr(list(argv)[:2]), lambda: reads.run(list(argv), None, cwd))


class held:
    """with held(lock, wait): the lock file at lock (one of Shabash's own, made 0600 and never through a link) held
    for the block, so a read, change and write of a file beside it is one writer's at a time and none is lost to
    another's. Waited for at most wait seconds (base.lock_within): raises TimeoutError past it, OSError when the
    lock can't be opened, and then the block never runs."""

    def __init__(self, lock: str, wait: float) -> None:
        self.lock, self.wait, self.fd = lock, wait, -1

    def __enter__(self) -> None:
        fd = os_open(self.lock, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
        if not base.lock_within(fd, self.wait):
            os.close(fd)
            raise TimeoutError(f"the lock stayed held: {self.lock}")
        self.fd = fd

    def __exit__(self, *_: object) -> None:
        os.close(self.fd)  # and its lock


def write_json(path: str, value: object) -> None:
    """One of Shabash's JSON files written whole (replace_through_temp): a reader sees the old file or the new one,
    and two writers, in one process or two, never share a temp file."""
    import json

    replace_through_temp(_mine(path), json.dumps(value), 0o666)


def temp_beside(path: str, mode: int, suffix: str = ".tmp") -> tuple[int, str]:
    """A new file beside path for an all-at-once rewrite, made by this call alone: created new (O_EXCL), never
    through a link (O_NOFOLLOW), with mode cut by the umask. -> (its fd, its path). Its name is hidden (a dot first, so
    a folder's readers that skip dot files skip it, as work_sig does) and random, so two writers of one file never
    share a temp file and one can't rename the other's half-written text into place."""
    folder, name = os.path.split(path)
    sweep_stale_temps(folder, name, suffix)
    while True:
        tmp = os.path.join(folder, f".{name[:200]}.{os.urandom(4).hex()}{suffix}")
        try:
            return os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, mode), tmp
        except FileExistsError:
            continue  # that name is taken (1 in 4 billion): draw another


STALE_TEMP_SECONDS = 600  # a temp file this old was left by a write that never finished (one takes milliseconds)


def sweep_stale_temps(folder: str, name: str, suffix: str) -> None:
    """Removes what writes of name that never finished left beside it (a process killed mid-write): regular files
    named as temp_beside names them, older than STALE_TEMP_SECONDS. Never a link, never anything else. In a repo
    they would be committed with everything else, and in ~/.claude or ~/.codex each holds a whole copy of the
    settings."""
    import stat, time

    head, cut = f".{name[:200]}.", time.time() - STALE_TEMP_SECONDS
    try:
        names = listdir(folder or ".", writes_here=True)  # the folder a write goes to, for its own temp files
    except OSError:
        return  # can't list the folder: the write itself will say what's wrong
    for n in names:
        mid = n[len(head) : -len(suffix)] if n.startswith(head) and n.endswith(suffix) else ""
        if len(mid) != 8 or any(c not in "0123456789abcdef" for c in mid):
            continue
        p = os.path.join(folder, n)
        try:
            st = lstat(p, writes_here=True)  # Shabash's own unfinished temp files, by name
            if stat.S_ISREG(st.st_mode) and st.st_mtime < cut:
                os.unlink(p)
        except OSError:
            pass  # gone already, or not ours to remove: the write goes on


class through_temp:
    """`with own.through_temp(path, mode) as fh:` a new temp file beside path (temp_beside), opened to write bytes, and
    renamed over path when the block ends. A block that raises, or a write that fails, raises; the old file stays and
    the temp file is removed, so no failure leaves one behind (10 Dec: gitwho's cache and archive's copies each left
    theirs). exact_mode sets mode whatever the umask. The one writer through a temp file: replace_through_temp writes
    text through it, and a stream (archive's gzip copies) writes into fh."""

    def __init__(self, path: str, mode: int, suffix: str = ".tmp", exact_mode: bool = False) -> None:
        self.path, self.mode, self.suffix, self.exact_mode = path, mode, suffix, exact_mode

    def __enter__(self) -> IO[bytes]:
        fd, self.tmp = temp_beside(self.path, self.mode, self.suffix)
        self.fh = os.fdopen(fd, "wb")
        try:
            if self.exact_mode:
                os.fchmod(fd, self.mode)
        except BaseException:
            self._drop()
            raise
        return self.fh

    def __exit__(self, kind: type[BaseException] | None, *_: object) -> None:
        try:
            self.fh.close()
            if kind is None:
                os.replace(self.tmp, self.path)
                return
        except BaseException:
            self._drop()
            raise
        self._drop()  # the block's own error goes on

    def _drop(self) -> None:
        self.fh.close()
        try:
            os.unlink(self.tmp)
        except FileNotFoundError:
            pass  # never made it to disk, or already gone: nothing left to clean up
        except OSError:
            base.log_failure("own.drop_temp")  # anything else is a failure, said; the same fallback follows


def replace_through_temp(
    path: str,
    text: str | bytes,
    mode: int,
    suffix: str = ".tmp",
    exact_mode: bool = False,
    last_look: Callable[[], None] | None = None,
) -> None:
    """Writes text into a new temp file beside path, then renames it over path (through_temp). A write that fails
    raises, the old file stays, and the temp file is removed. last_look: run just before the rename, and raises to
    stop it."""
    with through_temp(path, mode, suffix, exact_mode) as fh:
        fh.write(text if isinstance(text, bytes) else text.encode())
        if last_look:
            last_look()


def open(path: str, mode: Literal["w", "a"], encoding: str | None = None) -> IO[str]:
    """A file of Shabash's opened to write text, as the builtin open(path, mode) does. A read uses open_text or
    open_bytes, and a file whose bytes are rewritten in place open_update_bytes."""
    import builtins

    return builtins.open(_mine(path), mode, encoding=encoding)


def open_update_bytes(path: str) -> IO[bytes]:
    """A file of Shabash's opened to read and rewrite its bytes in place, as the builtin open(path, "r+b") does."""
    import builtins

    return builtins.open(_mine(path), "r+b")


def open_text(
    path: str, *, encoding: str | None = None, errors: str | None = None, newline: str | None = None
) -> IO[str]:
    """A file of Shabash's opened to read as text, as the builtin open(path, "r", ...) does."""
    import builtins

    return builtins.open(_mine(path), "r", encoding=encoding, errors=errors, newline=newline)


def read_dict(path: str) -> dict[str, object] | None:
    """The JSON object in one of Shabash's own files, or None when there's no usable one (base.json_file_object)."""
    return base.json_file_object(lambda: open_text(path))


def open_bytes(path: str) -> IO[bytes]:
    """A file of Shabash's opened to read its bytes, as the builtin open(path, "rb") does."""
    import builtins

    return builtins.open(_mine(path), "rb")


def os_open(path: str, flags: int, mode: int = 0o777, *, dir_fd: int | None = None) -> int:
    """os.open; a path relative to a folder's descriptor (dir_fd=) is that folder's, checked where it was opened."""
    return os.open(path if dir_fd is not None else _mine(path), flags, mode, dir_fd=dir_fd)


def folder_fd(top: str, names: list[str], make: bool = False, mode: int = 0o777) -> int:
    """An open fd for the folder top/names..., each name below top opened without following a link; made (with mode,
    as os.makedirs would) when make. Raises OSError for a link or anything that isn't a folder. The caller closes it.
    The one walk down from a folder of Shabash's own: the checklists folder's files (checklist.py) and each thread's
    log (threadlog.py) are reached by it."""
    if make:
        os.makedirs(top, exist_ok=True)
    fd = os_open(top, os.O_RDONLY | os.O_DIRECTORY)  # top is Shabash's own, wherever it lives
    for n in names:
        try:
            if make:
                try:
                    os.mkdir(n, mode, dir_fd=fd)
                except FileExistsError:
                    pass  # made already (or not a folder: the open below says so)
            nfd = os_open(n, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)  # under top, ours
        finally:
            os.close(fd)
        fd = nfd
    return fd


def open_file(d: int, name: str, flags: int, mode: int = 0o666) -> int:
    """os.open(name, flags, mode) in the folder d (folder_fd's), for a plain file only: never through a link
    (O_NOFOLLOW), and never left waiting on a pipe (opened O_NONBLOCK, which is cleared once it's known to be a plain
    file)."""
    import errno, fcntl, stat  # here: most hook runs open no file this way

    fd = os_open(name, flags | os.O_NOFOLLOW | os.O_NONBLOCK, mode, dir_fd=d)
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise PermissionError(errno.EPERM, "not a plain file", name)
        fcntl.fcntl(fd, fcntl.F_SETFL, fcntl.fcntl(fd, fcntl.F_GETFL) & ~os.O_NONBLOCK)
    except BaseException:
        os.close(fd)
        raise
    return fd


def one_file(fd: int) -> os.stat_result:
    """The open file's stat, when it's a plain file with one name; raises OSError for a hard link or anything else."""
    import errno, stat

    st = os.fstat(fd)
    if not stat.S_ISREG(st.st_mode) or st.st_nlink != 1:
        raise PermissionError(errno.EPERM, "not a plain file with one name")
    return st


def open_made(d: int, name: str, flags: int, mode: int = 0o666) -> int:
    """open_file for a file that is made when it isn't there (flags with O_CREAT, without O_EXCL): opened as it is,
    which is the usual case and one open; made (O_EXCL) only when it isn't there; and, when another writer made it in
    between, opened as theirs. On macOS an open that may make a file at a folder's fd, without O_EXCL, can raise
    FileNotFoundError while another process is making that same file (26 Nov: three writers on a new thread's log lost
    a line 1 run in 25; 3,952 of 9,000 racing opens); one that only opens, or only makes, can't. The one shape for
    every such open: a thread's log and its lock (threadlog), a company's index lock and a file written below a folder
    (checklist).
    What can happen between its steps: two writers both find nothing, one makes it, the other's make says it's there
    and it opens that one; a writer finds nothing while another has just made it, and its make says so the same way;
    a file there at the first open is opened, whoever made it. Only a file taken away after another writer made it
    (between this writer's make and its last open) raises FileNotFoundError: a list put away in that instant; a lock
    is never removed while it's a plain file."""
    if not flags & os.O_CREAT or flags & os.O_EXCL:
        return open_file(d, name, flags, mode)
    try:
        return open_file(d, name, flags & ~os.O_CREAT, mode)
    except FileNotFoundError:
        pass  # not there: this writer makes it, below
    try:
        return open_file(d, name, flags | os.O_EXCL, mode)
    except FileExistsError:
        return open_file(d, name, flags & ~os.O_CREAT, mode)  # another writer made it since: theirs is opened


def gzip_open(path: str) -> gzip.GzipFile:
    """A gzipped file of Shabash's (an archived transcript) opened to read its bytes."""
    import gzip

    return gzip.open(_mine(path), "rb")


def tarfile_open(path: str) -> tarfile.TarFile:
    import tarfile

    return tarfile.open(_mine(path))


def copy(src: str, dst: str, keep_stat: bool = False) -> str:
    """src copied to dst (shutil.copy2 when keep_stat, else copyfile)."""
    import shutil

    return shutil.copy2(_mine(src), dst) if keep_stat else shutil.copyfile(_mine(src), dst)


def copytree(
    src: str, dst: str, *, symlinks: bool = False, ignore: Callable[[str, list[str]], Iterable[str]] | None = None
) -> str:
    """shutil.copytree: dst, a copy of src's folder."""
    import shutil

    shutil.copytree(_mine(src), dst, symlinks=symlinks, ignore=ignore)
    return dst  # what shutil.copytree gives back


def exists(path: str) -> bool:
    return os.path.exists(_mine(path))


def lexists(path: str, writes_here: bool = False) -> bool:
    return os.path.lexists(_mine(path, writes_here))


def isdir(path: str) -> bool:
    return os.path.isdir(_mine(path))


def isfile(path: str) -> bool:
    return os.path.isfile(_mine(path))


def islink(path: str, writes_here: bool = False) -> bool:
    return os.path.islink(_mine(path, writes_here))


def getmtime(path: str) -> float:
    return os.path.getmtime(_mine(path))


def getsize(path: str) -> int:
    return os.path.getsize(_mine(path))


def stat(
    path: str, writes_here: bool = False, *, dir_fd: int | None = None, follow_symlinks: bool = True
) -> os.stat_result:
    """os.stat; a name relative to a folder's descriptor (dir_fd=) is that folder's, checked where it was opened."""
    return os.stat(
        path if dir_fd is not None else _mine(path, writes_here), dir_fd=dir_fd, follow_symlinks=follow_symlinks
    )


def lstat(path: str, writes_here: bool = False) -> os.stat_result:
    return os.lstat(_mine(path, writes_here))


def listdir(path: str | int = ".", writes_here: bool = False) -> list[str]:
    return os.listdir(path if isinstance(path, int) else _mine(path, writes_here))


def scandir(path: str) -> Iterator[os.DirEntry[str]]:
    return os.scandir(_mine(path))


def walk(top: str) -> Iterator[tuple[str, list[str], list[str]]]:
    return os.walk(_mine(top))


def glob(pattern: str) -> list[str]:
    import glob as _glob

    return _glob.glob(_mine(pattern))


def run_process(
    argv: Sequence[str], *, cwd: str | None = None, timeout: float | None = None, capture_output: bool = False
) -> base.Ran:
    """One of Shabash's own programs or steps run: it records what it reads itself. It has no terminal to ask at, so
    it runs in a session of its own and its time limit ends what it started too (base.run_grouped)."""
    _program(argv, cwd)
    return base.run_grouped(list(argv), cwd=cwd, timeout=timeout, capture_output=capture_output)


def run_text(
    argv: Sequence[str],
    *,
    input: str | None = None,
    cwd: str | None = None,
    timeout: float | None = None,
    env: Mapping[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    """run_process, given input and giving back its output, as text (subprocess.run(capture_output=True,
    text=True))."""
    import subprocess

    _program(argv, cwd)
    return subprocess.run(list(argv), input=input, cwd=cwd, timeout=timeout, env=env, capture_output=True, text=True)


def popen(
    argv: Sequence[str],
    *,
    stdin: int | None = None,
    stdout: int | None = None,
    stderr: int | None = None,
    cwd: str | None = None,
    env: Mapping[str, str] | None = None,
    start_new_session: bool = False,
) -> subprocess.Popen[str]:
    """One of Shabash's own steps started (subprocess.Popen, its output as text): it records what it reads itself."""
    import subprocess

    _program(argv, cwd)
    return subprocess.Popen(
        list(argv),
        stdin=stdin,
        stdout=stdout,
        stderr=stderr,
        cwd=cwd,
        env=env,
        start_new_session=start_new_session,
        text=True,
    )


def detached(argv: Sequence[str], *, env: Mapping[str, str] | None = None) -> subprocess.Popen[str]:
    """One of Shabash's own programs started on its own (popen): no input or output, in a session of its own, so it
    outlives the hook that starts it."""
    import subprocess

    return popen(
        argv,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
        env=env,
    )
