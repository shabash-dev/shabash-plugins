"""Open, list and run Shabash's own files and programs, checking that each one really is Shabash's.

They're its data folder (~/.shabash, or $SHABASH_HOME in the tests) and its own code beside this file (the
page, the playbooks it ships, its scripts). What's done to them is never recorded in the read record, since
nothing of the person's is read (reads.py records the rest). Every look, read, listing and run of Shabash's
own goes through here, so the check on the code (tools/reads_check.py) is a ban on the standard library's
own calls anywhere else: a read is either reads.*, which records it, or own.*, which says it's Shabash's.

Each call checks its path is Shabash's own (strictly_ours: the data folder, Shabash's code, the app it ships
in or a temp folder Shabash made), and each run that it starts one of Shabash's own programs. Under the test
suite a path of the person's fails (is_own_path); in the app, one that isn't Shabash's is recorded as a read
with no reason and written to errors.log, so it shows in the privacy report and can't pass unseen.

writes_here=True is for the folder a write of Shabash's goes to, which can be the person's own (a file
written into their repo: filewrites.write_their_file), looked at only for that write (its mode, Shabash's
own unfinished temp files), never read; it isn't checked.

Imports the standard library, and only base, childprocesses and reads of Shabash's: the hooks (plugin/hooks) and the receipt
(plugin/scripts) carry a byte copy of this file (mac/build.sh).
"""

from __future__ import annotations

import builtins, functools, json, os, stat, sys, time

import base, childprocesses, reads

TYPE_CHECKING = False  # typing.TYPE_CHECKING without importing typing (a hook's start-up time); mypy reads it as True
if TYPE_CHECKING:
    import gzip, re, subprocess, tarfile
    from typing import IO, Callable, Iterable, Iterator, Mapping, Sequence

CODE = os.path.dirname(os.path.abspath(__file__))  # Shabash's own code: this file's folder, in the app or a checkout
# the app this code ships in: Shabash.app/Contents, whose Resources/engine is CODE and whose MacOS holds its programs
APP = os.path.dirname(os.path.dirname(CODE)) if CODE.endswith(os.path.join("Contents", "Resources", "engine")) else None
ROOT = base.root_of(CODE)  # where the folders Shabash ships beside its code are
# the plugin's copies of this file sit in plugin/hooks and plugin/scripts (mac/build.sh): the whole plugin is Shabash's
SHIPPED = os.path.dirname(CODE) if os.path.basename(CODE) in ("hooks", "scripts") else ROOT


def _under(p: str, roots: Sequence[str]) -> bool:
    return any(base.is_under(p, r) for r in roots)


def is_own_path(path: str) -> bool:
    """Whether a path is safe for a test to touch: Shabash's own, or outside the made-up home.

    It's asked under the suite, where the person's files are those of a made-up home (tests/safe_home.py moves
    HOME): path isn't in that home, or it's in the data folder or Shabash's own code (as given, or after
    following links). A path in the home outside them is the person's.
    """
    p = os.path.normpath(os.path.abspath(os.fspath(path)))
    if _under(p, [os.path.normpath(r) for r in (base.data_home(), SHIPPED)]):
        return True  # in the data folder or the code as given: the answer below, without following links
    paths = {p, os.path.realpath(p)}
    home = os.path.expanduser("~")
    mine = [x for r in (base.data_home(), SHIPPED) for x in (os.path.normpath(r), os.path.realpath(r))]
    return any(not _under(x, (home, os.path.realpath(home))) or _under(x, mine) for x in paths)


# Shabash's own folders after following links, by the path given, worked out once a process: realpath looks at every
# folder on the way (lstat), and every file Shabash opens is checked against them (hundreds of thousands of lstats a
# rebuild of All work otherwise). The data folder, the code and the app don't move while Shabash runs.
_REAL: dict[str, str] = {}


def _real(r: str) -> str:
    x = _REAL.get(r)
    if x is None:
        x = _REAL[r] = os.path.realpath(r)
    return x


def _both(paths: Sequence[str]) -> list[str]:
    return [x for r in paths if r for x in (os.path.normpath(r), _real(r))]


def _given_roots(data: str, shipped: str, app: str) -> list[str]:
    """List the folders that are Shabash's own, as given, without following links.

    They're the data folder, Shabash's code and the app it ships in (Shabash.app, the folder above Contents).
    """
    return [os.path.normpath(r) for r in (data, shipped, os.path.dirname(app) if app else "") if r]


def _roots() -> list[str]:
    """_given_roots, each as given and after following links."""
    return _both(_given_roots(base.data_home(), SHIPPED, APP or ""))


_APP_PATH: list[str] = []  # the app the hooks were installed by, read once a process when it's needed


def _installed_app() -> list[str]:
    """Return where the Mac app that installed this hook is, or nothing in a plain checkout.

    It's for a hook, whose code is in the data folder: the app as it wrote ~/.shabash/bin/app-path
    (hookfiles.copy_compiled_engine).

    Read only when a path is in none of the other roots.
    """
    if not _APP_PATH:
        try:
            with builtins.open(os.path.join(base.data_home(), "bin", "app-path")) as fh:
                _APP_PATH.append(fh.read().strip())
        except OSError:
            _APP_PATH.append("")  # no such file (a checkout): no app to add
    return _both(_APP_PATH)


def _temp(p: str) -> bool:
    """Whether a path is in a temp folder that Shabash made.

    That's one from tempfile.mkdtemp(prefix="shabash-…") (tools/soak.py's), under the folders macOS keeps temp
    files in (base.TEMP_ROOTS: fixed, nothing read from the environment).
    """
    for r in base.TEMP_ROOTS:
        if _under(p, (r,)):
            return any(part.startswith("shabash-") for part in p[len(r) :].split(os.sep))
    return False


# the paths a build of All work checks: thousands, each checked many times
@functools.lru_cache(maxsize=16384)
def _given_ours(path: str, data: str, shipped: str, app: str) -> bool:
    """Whether a path is Shabash's own going by its text alone, without looking at the disk.

    path (absolute) is in the data folder data, Shabash's code or the app as given, or in a temp folder of
    Shabash's. It's a question of these strings alone, so its answer is kept by all of them (the suite and a
    checkout's SHABASH_HOME move the data folder within a process, and a test moves SHIPPED).

    The checks a build makes would each normalise the path and the roots again, tens of thousands of calls a build.
    """
    p = os.path.normpath(path)
    return _under(p, _given_roots(data, shipped, app)) or _temp(p)


def strictly_ours(path: str) -> bool:
    """Whether a path is Shabash's own, as given or after following links.

    That's in the data folder, Shabash's code, the app it ships in or a temp folder Shabash made.
    """
    given = os.fspath(path)
    # the path as given in a root as given, or a temp folder of Shabash's: the answer below, without resolving any
    # links (realpath walks the path a folder at a time, paid per file by a listing's looks).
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
    """Record that something not Shabash's was opened or run as if it were, and let it go on.

    It's for the app: something not Shabash's went through own. It's recorded (record(), with no reason, so the
    privacy report shows it) and written to errors.log; a log that can't be written leaves the record.
    """
    record()
    try:
        raise base.Misuse(f"{what} went through own.py but isn't Shabash's: read it through reads.py, with why")
    except base.Misuse:
        try:
            base.append_error(base.data_home(), "own")
        except OSError:
            pass  # the record above already shows it


def _mine(path: str, writes_here: bool = False) -> str:
    """Return a path after checking that it's Shabash's own.

    With writes_here it isn't checked (see the module's docstring).
    """
    if writes_here or isinstance(path, int):
        return path
    if base.in_suite():
        if not is_own_path(path):
            raise base.Misuse(f"{path!r} isn't in Shabash's data folder or code: read it through reads.py, with why")
    elif not strictly_ours(path):
        _stray(repr(path), lambda: reads.record_read(os.fspath(path), None))
    return path


def _program(argv: Sequence[str], cwd: str | None = None) -> None:
    """Check that a command starts one of Shabash's own programs.

    That's a script or program in its code or the app it ships in (after a launcher such as taskpolicy or the
    Python running it).
    """

    roots = _roots() + _both([sys.executable] if base.COMPILED else [])  # the data folder holds Shabash's bin
    paths = [a for a in argv if isinstance(a, str) and os.path.isabs(a) and "\n" not in a]
    if base.in_suite():  # a test's stand-in step (sh -c, python -c) is fine; a path of the person's never is
        if any(not is_own_path(a) for a in paths):
            raise base.Misuse(f"{list(argv)!r} names a path of the person's: run it through reads.py, with why")
        return
    if any(_under(os.path.realpath(a), roots) for a in paths):
        return

    _stray(repr(list(argv)[:2]), lambda: reads.record_run(list(argv), None, cwd))


class held:
    """Hold a lock file for the length of a block, so only one writer changes a file at a time.

    `with held(lock, wait):` holds the lock file at lock (one of Shabash's own, made 0600 and never through a
    link), so a read, change and write of a file beside it is one writer's at a time and none is lost to
    another's.

    Waited for at most wait seconds (base.lock_within): raises TimeoutError past it, OSError when the lock can't be
    opened, and then the block never runs.

    A lock file its holder took away (remove_with_lock) is opened again, within the same wait: a waiter that took the
    lock of the removed file would hold it beside one holding the new file at that path (systemd's make_lock_file
    checks st_nlink after its lock the same way).
    """

    def __init__(self, lock: str, wait: float) -> None:
        self.lock, self.wait, self.fd = lock, wait, -1

    def __enter__(self) -> None:
        end = time.monotonic() + self.wait
        while True:
            fd = os_open(self.lock, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
            if not base.lock_within(fd, max(0.0, end - time.monotonic())):
                os.close(fd)
                raise TimeoutError(f"the lock stayed held: {self.lock}")
            if os.fstat(fd).st_nlink:
                break
            os.close(fd)  # its holder took the file away: the lock is the one at the path now
        self.fd = fd

    def __exit__(self, *_: object) -> None:
        os.close(self.fd)  # and its lock


def remove_with_lock(lock: str, wait: float, *paths: str) -> None:
    """Delete files a lock guards, then the lock file itself, while holding that lock.

    It's for records that end with what they record (a session's, at its end), so neither they nor their lock file is
    left behind. A writer waiting on the lock meanwhile opens the path again (held) and finds the records gone. A file
    already gone is fine. Raises as held does, and OSError when one can't be deleted.
    """
    with held(lock, wait):
        for p in (*paths, lock):
            base.remove_if_there(_mine(p))  # never written, or already gone: nothing to take away


def write_json(path: str, value: object) -> None:
    """Write one of Shabash's JSON files whole, so a reader sees the old file or the new one.

    Two writers, in one process or two, never share a temp file (replace_through_temp).
    """

    write_text(path, json.dumps(value))


def write_text(path: str, text: str) -> None:
    """Write one of Shabash's own files whole.

    A full disk or a stopped process leaves the old file as it was.     Raises OSError when it can't be written.
    """
    replace_through_temp(_mine(path), utf8_of(text), 0o666)


def utf8_of(text: str) -> bytes:
    """Return text's bytes for one of Shabash's own files, with "?" for half of an emoji cut in two.

    Chat text can hold one: an agent's JSON writes it as an escape, and no UTF-8 file can hold it.
    """
    return text.encode("utf-8", "replace")


def temp_beside(path: str, mode: int, suffix: str = ".tmp") -> tuple[int, str]:
    """Create a new temp file next to a file that's about to be rewritten all at once.

    It's made by this call alone: created new (O_EXCL), never through a link (O_NOFOLLOW), with mode cut by the
    umask. Returns its fd and its path.

    Its name is hidden (a dot first, so a folder's readers that skip dot files skip it, as work_sig does) and random,
    so two writers of one file never share a temp file and one can't rename the other's half-written text into place.
    """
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
    """Remove old temp files left beside a file by writes that never finished.

    A process killed mid-write leaves one. They're regular files named as temp_beside names them for name, older
    than STALE_TEMP_SECONDS: never a link, never anything else.

    In a repo they would be committed with everything else, and in ~/.claude or ~/.codex each holds a whole copy of
    the settings.
    """

    head, cut = f".{name[:200]}.", time.time() - STALE_TEMP_SECONDS
    try:
        names = list_folder(folder or ".", writes_here=True)  # the folder a write goes to, for its own temp files
    except OSError:
        return  # can't list the folder: the write itself will say what's wrong
    for n in names:
        mid = n[len(head) : -len(suffix)] if n.startswith(head) and n.endswith(suffix) else ""
        if len(mid) != 8 or any(c not in "0123456789abcdef" for c in mid):
            continue
        p = os.path.join(folder, n)
        try:
            st = read_link_stat(p, writes_here=True)  # Shabash's own unfinished temp files, by name
            if stat.S_ISREG(st.st_mode) and st.st_mtime < cut:
                os.unlink(p)
        except OSError:
            pass  # gone already, or not ours to remove: the write goes on


class through_temp:
    """Write a file through a temp file that replaces it only once the whole write has worked.

    `with own.through_temp(path, mode) as fh:` gives a new temp file beside path (temp_beside), opened to write
    bytes, and renamed over path when the block ends.

    A block that raises, or a write that fails, raises; the old file stays and the temp file is removed, so no failure
    leaves one behind. exact_mode sets mode whatever the umask. The one writer through a temp file:
    replace_through_temp writes text through it, and a stream (archive's gzip copies) writes into fh.
    """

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
        # never made it to disk, or already gone: nothing left to clean up
        base.remove_if_there(self.tmp, "own.drop_temp")


def replace_through_temp(
    path: str,
    text: str | bytes,
    mode: int,
    suffix: str = ".tmp",
    exact_mode: bool = False,
    last_look: Callable[[], None] | None = None,
) -> None:
    """Replace a file's contents all at once, leaving the old file as it was if the write fails.

    It writes text into a new temp file beside path, then renames it over path (through_temp). A write that
    fails raises, and the temp file is removed. last_look is run just before the rename, and raises to stop it.
    """
    with through_temp(path, mode, suffix, exact_mode) as fh:
        fh.write(text if isinstance(text, bytes) else text.encode())
        if last_look:
            last_look()


def open_update_bytes(path: str) -> IO[bytes]:
    """Open one of Shabash's own files to read and rewrite its bytes in place.

    It's as the builtin open(path, "r+b") does.
    """

    return builtins.open(_mine(path), "r+b")


def open_text(
    path: str, *, encoding: str | None = None, errors: str | None = None, newline: str | None = None
) -> IO[str]:
    """Open one of Shabash's own files to read as text.

    It's as the builtin open(path, "r", ...) does.
    """

    return builtins.open(_mine(path), "r", encoding=encoding, errors=errors, newline=newline)


def read_dict(path: str) -> dict[str, object] | None:
    """Return the JSON object in one of Shabash's own files, or None when there's no usable one.

    It's read by base.json_file_object.
    """
    return base.json_file_object(lambda: open_text(path))


def open_bytes(path: str) -> IO[bytes]:
    """Open one of Shabash's own files to read its bytes.

    It's as the builtin open(path, "rb") does.
    """

    return builtins.open(_mine(path), "rb")


_DAMAGE_SAID: set[str] = set()  # the damage this process has looked for in errors.log: said there already, or now


def _is_logged(where: str) -> bool:
    """Say whether the error log already has an entry for this place. One that can't be read has none."""
    try:
        with open_bytes(os.path.join(base.data_home(), base.ENGINE_LOG.name)) as fh:
            return f" {where}\n".encode() in fh.read()
    except OSError:
        return False


def _say_damage(path: str, at: int) -> None:
    """Write to the error log that a file holds a byte that isn't text, once however often it's read.

    It's called while the decoding error is handled, at the byte's place in the file. Every hook is a new process and
    each reads these files again, so the log itself is asked whether it has the line: only a damaged file costs that.
    """
    if f"{path} byte {at}" in _DAMAGE_SAID:
        return
    _DAMAGE_SAID.add(f"{path} byte {at}")
    where = f"own.read_lines {os.path.relpath(path, base.data_home())} byte {at}"
    if not _is_logged(where):
        base.log_failure(where)


def text_of(raw: bytes, path: str, start: int = 0) -> str:
    """Decode bytes read from one of Shabash's own files, leaving out any that aren't text.

    One damaged byte costs only itself: the rest of its line and every other line are kept, and errors.log says which
    file and where its first such byte is. start is where in the file raw begins.
    """
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError as e:
        _say_damage(path, start + e.start)
        return raw.decode("utf-8", "ignore")


def read_lines(path: str) -> list[str]:
    """Read every line of one of Shabash's files that holds a record a line, without their line ends.

    The one way such a file is read, so a byte that isn't text never stops its reader (text_of). A line it leaves
    that isn't a record is the reader's to skip, as one cut off mid-write is. Raises OSError when the file can't be
    read.
    """
    with open_bytes(path) as fh:
        return split_lines(fh.read(), path, 0)


def split_lines(raw: bytes, path: str, start: int) -> list[str]:
    """Split a file's bytes from start to its end into lines, as text without their line ends."""
    lines = text_of(raw, path, start).replace("\r\n", "\n").split("\n")
    return lines if lines[-1] else lines[:-1]  # the last line's own end starts no line


def os_open(path: str, flags: int, mode: int = 0o777, *, dir_fd: int | None = None) -> int:
    """Open one of Shabash's own files at the system level, and return its file descriptor.

    It's os.open; a path relative to a folder's descriptor (dir_fd=) is that folder's, checked where it was
    opened.
    """
    return os.open(path if dir_fd is not None else _mine(path), flags, mode, dir_fd=dir_fd)


def folder_fd(top: str, names: list[str], make: bool = False, mode: int = 0o777) -> int:
    """Open a folder inside one of Shabash's own, never following a link on the way down.

    It returns an open fd for the folder top/names..., each name below top opened without following a link; made
    (with mode, as os.makedirs would) when make.

    Raises OSError for a link or anything that isn't a folder. The caller closes it. The one walk down from a folder
    of Shabash's own: the checklists folder's files (listindex.py) and each thread's log (threadlog.py) are reached by
    it.
    """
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
    """Open a plain file in a folder that's already open, refusing a link, a pipe or anything else.

    It's os.open(name, flags, mode) in the folder d (folder_fd's): never through a link (O_NOFOLLOW), and never
    left waiting on a pipe (opened O_NONBLOCK, which is cleared once it's known to be a plain file).
    """
    import errno, fcntl  # lazy: start-up, most hook runs open no file this way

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
    """Return an open file's details, refusing one that isn't a plain file with a single name.

    They're its stat; it raises OSError for a hard link or anything else.
    """
    import errno  # lazy: start-up

    st = os.fstat(fd)
    if not stat.S_ISREG(st.st_mode) or st.st_nlink != 1:
        raise PermissionError(errno.EPERM, "not a plain file with one name")
    return st


def open_made(d: int, name: str, flags: int, mode: int = 0o666) -> int:
    """Open a file, making it when it isn't there, safely while other processes do the same.

    It's open_file for a file that is made when it isn't there (flags with O_CREAT, without O_EXCL): opened as
    it is, which is the usual case and one open; made (O_EXCL) only when it isn't there; and, when another
    writer made it in between, opened as theirs. On macOS an open that may make a file at a folder's fd, without
    O_EXCL, can raise FileNotFoundError while another process is making that same file (racing writers on a new
    thread's log lose a line); one that only opens, or only makes, can't. The one shape for every such open: a
    thread's log and its lock (threadlog), and a company's index lock (listindex).

    What can happen between its steps: two writers both find nothing, one makes it, the other's make says it's there
    and it opens that one; a writer finds nothing while another has just made it, and its make says so the same way; a
    file there at the first open is opened, whoever made it. Only a file taken away after another writer made it
    (between this writer's make and its last open) raises FileNotFoundError: a list put away in that instant; a lock
    is never removed while it's a plain file.
    """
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
    """Open one of Shabash's own gzipped files to read its bytes, such as an archived transcript."""
    import gzip  # lazy: start-up

    return gzip.open(_mine(path), "rb")


def tarfile_open(path: str) -> tarfile.TarFile:
    import tarfile  # lazy: start-up

    return tarfile.open(_mine(path))


def copy_file(src: str, dst: str) -> str:
    """Copy one of Shabash's own files to another path: its text alone, never its dates or permissions."""
    import shutil  # lazy: start-up

    return shutil.copyfile(_mine(src), dst)


def copy_folder(
    src: str, dst: str, *, symlinks: bool = False, ignore: Callable[[str, list[str]], Iterable[str]] | None = None
) -> str:
    """Copy one of Shabash's own folders, with everything in it, and return the copy's path.

    It's shutil.copytree, from src to dst.
    """
    import shutil  # lazy: start-up

    shutil.copytree(_mine(src), dst, symlinks=symlinks, ignore=ignore)
    return dst  # what shutil.copytree gives back


def is_path_there(path: str) -> bool:
    return os.path.exists(_mine(path))


def is_path_or_link_there(path: str, writes_here: bool = False) -> bool:
    return os.path.lexists(_mine(path, writes_here))


def is_folder(path: str) -> bool:
    return os.path.isdir(_mine(path))


def is_file(path: str) -> bool:
    return os.path.isfile(_mine(path))


def is_link(path: str, writes_here: bool = False) -> bool:
    return os.path.islink(_mine(path, writes_here))


def read_modified_time(path: str) -> float:
    return os.path.getmtime(_mine(path))


def read_file_size(path: str) -> int:
    return os.path.getsize(_mine(path))


def read_stat(
    path: str, writes_here: bool = False, *, dir_fd: int | None = None, follow_symlinks: bool = True
) -> os.stat_result:
    """Return the size, times and other details the system keeps for one of Shabash's own files.

    It's os.stat; a name relative to a folder's descriptor (dir_fd=) is that folder's, checked where it was
    opened.
    """
    return os.stat(
        path if dir_fd is not None else _mine(path, writes_here), dir_fd=dir_fd, follow_symlinks=follow_symlinks
    )


def file_state(path: str) -> tuple[int, int, int] | None:
    """Return what says one of Shabash's own files changed, or None when it isn't there.

    It's the file's inode, size and time.

    A memo read again when this differs gives what a fresh read would: an append grows the file, and a file written
    whole and moved into place is another inode.
    """
    try:
        st = read_stat(path)
    except OSError:  # not there: its own state, read again once it is
        return None
    return st.st_ino, st.st_size, st.st_mtime_ns


def read_link_stat(path: str, writes_here: bool = False) -> os.stat_result:
    return os.lstat(_mine(path, writes_here))


def list_folder(path: str | int = ".", writes_here: bool = False) -> list[str]:
    return os.listdir(path if isinstance(path, int) else _mine(path, writes_here))


def list_named_files(folder: str, name: re.Pattern[str]) -> list[tuple[str, str]]:
    """List the files whose whole name fits a pattern, each as the ID its first group holds and its path.

    None when the folder isn't there: nothing has been kept in it yet.
    """
    try:
        names = list_folder(folder)
    except FileNotFoundError:
        return []
    return [(m.group(1), os.path.join(folder, n)) for n in sorted(names) if (m := name.fullmatch(n))]


def scan_folder(path: str) -> Iterator[os.DirEntry[str]]:
    return os.scandir(_mine(path))


def walk_folder(top: str) -> Iterator[tuple[str, list[str], list[str]]]:
    return os.walk(_mine(top))


def find_matching_paths(pattern: str) -> list[str]:
    import glob as _glob  # lazy: start-up

    return _glob.glob(_mine(pattern))


def run_process(
    argv: Sequence[str], *, cwd: str | None = None, timeout: float | None = None, capture_output: bool = False
) -> childprocesses.Ran:
    """Run one of Shabash's own programs and wait for it to end.

    It records what it reads itself.

    It has no terminal to ask at, so it runs in a session of its own and its time limit ends what it started too
    (childprocesses.run_grouped).
    """
    _program(argv, cwd)
    return childprocesses.run_grouped(list(argv), cwd=cwd, timeout=timeout, capture_output=capture_output)


def run_text(
    argv: Sequence[str],
    *,
    input: str | None = None,
    cwd: str | None = None,
    timeout: float | None = None,
    env: Mapping[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    """Run one of Shabash's own programs with the input given, and return its output as text.

    It's as subprocess.run(capture_output=True, text=True) does.
    """
    import subprocess  # lazy: start-up

    _program(argv, cwd)
    return subprocess.run(list(argv), input=input, cwd=cwd, timeout=timeout, env=env, capture_output=True, text=True)


def start_process(
    argv: Sequence[str],
    *,
    stdin: int | None = None,
    stdout: int | None = None,
    stderr: int | None = None,
    cwd: str | None = None,
    env: Mapping[str, str] | None = None,
    start_new_session: bool = False,
    errors: str | None = None,
) -> subprocess.Popen[str]:
    """Start one of Shabash's own programs without waiting for it to end.

    It's subprocess.Popen, its output as text (errors: how bytes that aren't text are read, as open's); the program
    records what it reads itself.
    """
    import subprocess  # lazy: start-up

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
        errors=errors,
    )


def start_detached_process(argv: Sequence[str], *, env: Mapping[str, str] | None = None) -> subprocess.Popen[str]:
    """Start one of Shabash's own programs so that it goes on after the hook that started it ends.

    It's started by start_process under detached (detached.py), in a session of its own with no input or output.
    The hook returns at once, so detached waits for the program in its place and writes one that fails to
    hook-errors.log, as launchd does for a job with a StandardErrorPath (detached.run_program).
    """
    import subprocess  # lazy: start-up

    waits = [os.path.join(CODE, "detached")] if base.COMPILED else [sys.executable, os.path.join(CODE, "detached.py")]
    return start_process(
        waits + list(argv),
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
        env=env,
    )


def replace_process(argv: Sequence[str]) -> None:
    """Run one of Shabash's own programs in this process's place, keeping its open input and output.

    It returns only by raising OSError, when the program can't start.
    """
    _program(argv)
    whole = list(argv) if base.COMPILED else [sys.executable, *argv]
    os.execv(whole[0], whole)


def session_file(home: str, folder: str, sid: str) -> str | None:
    """Return a session's own file in one of the data home's folders, or None for no usable session ID.

    sid is agentio.session_id's: letters, digits and "-" alone, so it names a file and never a path."""
    return os.path.join(home, folder, sid + ".jsonl") if sid and os.path.basename(sid) == sid else None
