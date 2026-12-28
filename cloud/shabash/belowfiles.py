"""Read and write files below a root folder without following a link out of it.

Every path is opened one folder at a time from the root with O_NOFOLLOW, so a symlink planted in a person's data
folder can't send a read or a write elsewhere. Standalone, so the hook can use it as is.
"""

from __future__ import annotations

import _thread, contextlib, errno, functools, os, stat
import base, buildkept, own

TYPE_CHECKING = False  # typing.TYPE_CHECKING without importing typing (a hook's start-up time); mypy reads it as True

if TYPE_CHECKING:
    from typing import Callable, IO, Iterator


# Claude may edit the checklists folder (hooks.py's permission), and index.json lives in it, so nothing there is
# trusted to point at a file: not a name in the index ("../", an absolute path), a link (a list linked to ~/.zshenv,
# a folder linked to ~), or a hard link. Every file in it is opened by walking down from the folder one name at a time,
# each opened without following a link (O_NOFOLLOW, with the folder above as dir_fd), so there's no gap between a check
# and the open for a link to be swapped into; and a list is read or written only when it's a plain file with one name.
def names_below(top: str, p: str) -> list[str] | None:
    """Return the names of p's path below the folder top, or None when p isn't below it.

    Any ".." in p is worked out first. The top is tried as given, then as its real path, so a top reached through a
    link still matches."""
    a = os.path.abspath(p) if not os.path.isabs(p) else p  # a relative path moves with the working folder
    # top as given, and only when p isn't below that, top with its links resolved (realpath walks every folder of it)
    names = _split_below(top if os.path.isabs(top) else os.path.abspath(top), a)
    names = names if names is not None else _split_below(os.path.realpath(top), a)
    return list(names) if names is not None else None


@functools.lru_cache(maxsize=65536)  # a build asks for each list's path several times
def _split_below(top: str, p: str) -> tuple[str, ...] | None:
    """Return the names of p's path below top, or None when p isn't below it.

    Both are absolute, and only their text is compared: no file is looked at."""
    a, t = os.path.normpath(p), os.path.normpath(top)
    return tuple(a[len(t) + 1 :].split(os.sep)) if a.startswith(t + os.sep) else None


def folder_fd_below(top: str, p: str, make: bool = False, mode: int = 0o777) -> tuple[int, str]:
    """Open the folder that holds p below the folder top and return its fd with p's own name in it.

    The folder is reached as own.folder_fd does, never through a link; with make, missing folders are made with mode.
    The caller closes the fd. Raises PermissionError when p isn't below the folder top, and OSError when a folder on
    the way can't be opened."""
    names = names_below(top, p)
    if not names:
        raise PermissionError(f"not inside {top}: {p}")
    return own.folder_fd(top, names[:-1], make, mode), names[-1]


def open_fd(
    fd: int, mode: str = "r", *, encoding: str | None = None, errors: str | None = None, newline: str | None = None
) -> IO[str]:
    """Return a file object for fd, closing fd when it can't be opened, so no fd is left behind."""
    try:
        return os.fdopen(fd, mode, encoding=encoding, errors=errors, newline=newline)
    except BaseException:
        os.close(fd)
        raise


def open_below(top: str, p: str, flags: int) -> int:
    """Open a plain file below the folder top and return its fd, never through a link and never blocking.

    Never through a link at p or at any folder on the way (own.folder_fd), and never hanging on a pipe. Raises
    OSError, and PermissionError when p isn't below the folder top."""
    d, name = folder_fd_below(top, p)
    try:
        return own.open_file(d, name, flags)
    finally:
        os.close(d)


# each file read_below has read, by what it was asked: the file's identity then (file_identity), its text and stat. A file
# is read again only when it changed: a build asks for the same file many times, and each read costs the disk
_READ: buildkept.Kept[
    tuple[str, str, int, str, str | None, str | None], tuple[tuple[int, ...], str, os.stat_result]
] = buildkept.Kept()


def file_identity(st: os.stat_result) -> tuple[int, ...]:
    """Return what makes a file the same file with the same text, from its stat.

    That is which file it is, by device and inode, when its text and its own record last changed, and its size."""
    return (st.st_dev, st.st_ino, st.st_mtime_ns, st.st_ctime_ns, st.st_size)


class _Look:
    """The folders one pass over many lists has looked at, each listed once."""

    def __init__(self) -> None:
        # each folder's entries by path, and their names folded; None when it couldn't be listed
        self._listed: dict[str, tuple[dict[str, os.DirEntry[str]], set[str]] | None] = {}
        self._plain: dict[tuple[str, tuple[str, ...]], bool] = {}

    def _list(self, folder: str) -> tuple[dict[str, os.DirEntry[str]], set[str]] | None:
        if folder not in self._listed:
            try:
                entries = list(own.scan_folder(folder))
                self._listed[folder] = {e.path: e for e in entries}, {_fold(e.name) for e in entries}
            except (FileNotFoundError, NotADirectoryError):
                self._listed[folder] = {}, set()  # nothing can be in it
            except OSError:  # not a shortcut: it can't be listed, so each file in it is looked at by itself
                self._listed[folder] = None
        return self._listed[folder]

    def link_stat(self, p: str) -> os.stat_result:
        """Return p's own details from its folder's listing. Raises FileNotFoundError when nothing is there."""
        folder, last = os.path.split(p)
        listed = self._list(folder) if folder and last.strip(".") else None  # a folder's listing never gives . or ..
        entry = listed[0].get(p) if listed else None
        if entry is not None:
            return entry.stat(follow_symlinks=False)  # one lstat, kept by the entry
        if listed is not None and _fold(last) not in listed[1]:
            raise FileNotFoundError(errno.ENOENT, os.strerror(errno.ENOENT), p)
        return own.read_link_stat(p)  # there by another spelling (the Mac's disk ignores case), or not listed

    def is_plain(self, top: str, names: tuple[str, ...]) -> bool:
        """Whether a folder below top is reached without a link on the way.

        names: the folders to it, in order. Reached as folder_fd_below reaches it."""
        if (top, names) not in self._plain:
            try:
                os.close(own.folder_fd(top, list(names)))
                self._plain[top, names] = True
            except OSError:  # missing, or a link on the way
                self._plain[top, names] = False
        return self._plain[top, names]


def _fold(name: str) -> str:
    """Return a file name as a disk that ignores case and accents' spelling compares it."""
    if name.isascii():
        return name.lower()
    import unicodedata  # lazy: start-up

    return unicodedata.normalize("NFD", unicodedata.normalize("NFD", name).casefold())


# the look each thread is in the middle of, by the thread's number: only the thread that began one uses it
_LOOKS: dict[int, _Look] = {}


@contextlib.contextmanager
def look_once() -> Iterator[None]:
    """List each folder once for the block, in place of a walk and a look for each file in it.

    For a pass over thousands of lists, on this thread. Inside it a file is as it was when its folder was first asked for, and one
    changed after that is seen by the next pass: no answer is kept under an identity newer than what was read. It ends
    early, at end_look, when this thread takes a list's lock, so what's read to be changed is read as it is."""
    _LOOKS[_thread.get_ident()] = _Look()
    try:
        yield
    finally:
        end_look()


def end_look() -> None:
    """Look at every file as it is now from here on, on this thread."""
    _LOOKS.pop(_thread.get_ident(), None)


def link_stat(p: str) -> os.stat_result:
    """Return the details of what's at p itself, never through a link at p.

    As this thread's look_once saw it, inside one. Raises FileNotFoundError when nothing is there, and OSError when it can't be looked at."""
    look = _LOOKS.get(_thread.get_ident())
    return look.link_stat(p) if look else own.read_link_stat(p)


def read_below(
    top: str,
    p: str,
    limit: int = -1,
    errors: str = "replace",
    encoding: str | None = None,
    newline: str | None = None,
) -> tuple[str, os.stat_result]:
    """Return the text and stat of a plain file with one name below the folder top.

    The file is opened as open_below does, and raises OSError otherwise. A file read before comes back as it was read
    while one lstat of p finds that very file unchanged: a link put there, or a file rewritten or replaced, is
    another identity, and is read again. A path with nothing there raises FileNotFoundError at once, and its cached
    read is dropped. A byte that isn't text in the encoding reads as the replacement character, so one saved by another
    editor, or caught halfway through a letter, never costs its reader the file; errors="strict" is for a reader that
    writes the text somewhere else. newline="" gives each line ending as the file has it (as open's), for a reader
    that writes the text back. Raises PermissionError when p isn't below the folder top."""
    key = (top, p, limit, errors, encoding, newline)
    if not names_below(top, p):
        raise PermissionError(f"not inside {top}: {p}")  # as folder_fd_below says it, before anything at p is looked at
    try:
        now: os.stat_result | None = link_stat(p)
    except FileNotFoundError:
        _READ.drop(key)
        raise  # nothing there: the safe way would find nothing too, after walking every folder to it
    except OSError:  # not a shortcut: unreachable by this look, so read the safe way, which says why
        now = None
    kept = _READ.get(key)
    if kept is not None and now is not None and stat.S_ISREG(now.st_mode) and file_identity(now) == kept[0]:
        return kept[1], kept[2]
    with open_fd(open_below(top, p, os.O_RDONLY), errors=errors, encoding=encoding, newline=newline) as fh:
        st = own.one_file(fh.fileno())
        text = fh.read(limit)
    _READ[key] = (file_identity(st), text, st)
    return text, st


def unlink_below(top: str, p: str) -> None:
    """Delete the name p below the folder top: a link itself, never what it points at.

    Reached as open_below does. Raises PermissionError when p isn't below the folder top, and OSError when it can't
    be removed."""
    d, name = folder_fd_below(top, p)
    try:
        os.unlink(name, dir_fd=d)
    finally:
        os.close(d)


def take_below(top: str, p: str, limit: int = -1, errors: str = "replace") -> str:
    """Take the file p below the folder top, so exactly one reader gets it, and return its text.

    The file is renamed within its folder to a name of this reader's own first, so of readers at once exactly one
    gets it: the mailbox, which a hook and Shabash's helper both take. The taken file is always removed. A link, or
    anything not a plain file with one name, is taken and removed unread, and gives "". Raises FileNotFoundError when
    nothing is there or another reader took it first, and PermissionError when p isn't below the folder top."""
    d, name = folder_fd_below(top, p)
    try:
        mine = f".{name}.{os.urandom(6).hex()}.taking"  # a dot file, which nothing reads as a mailbox
        os.rename(name, mine, src_dir_fd=d, dst_dir_fd=d)
        try:
            with open_fd(own.open_file(d, mine, os.O_RDONLY), errors=errors) as fh:
                own.one_file(fh.fileno())
                return fh.read(limit)
        except OSError:
            return ""  # a link, or not a plain file: taken all the same
        finally:
            os.unlink(mine, dir_fd=d)
    finally:
        os.close(d)


def write_below(
    top: str, p: str, text: str, new: bool = False, private: bool = False, folder_mode: int = 0o777
) -> None:
    """Write text to the file p below the folder top all at once, making its folders.

    Refuses what open(p, "w") through own.open_file would: a link, a hard link, anything but a plain file, and one the
    writer may not write. With new it's as open(p, "x"), which raises FileExistsError when anything is there. private
    makes the file readable by its owner only, 0600, as filewrites.write_atomic does; else a file that's there keeps
    its permissions. Folders are made with folder_mode as os.makedirs would. The text goes in by replace_below, so a
    write that fails leaves the old file whole. Raises OSError."""
    d, name = folder_fd_below(top, p, make=True, mode=folder_mode)
    try:
        there = None
        if not new:
            fd = own.open_file(d, name, os.O_WRONLY)
            try:
                there = os.fstat(fd)
            finally:
                os.close(fd)
            if there.st_nlink > 1:  # none is a file another writer has just replaced, which this one replaces too
                raise PermissionError(errno.EPERM, "not a plain file with one name", p)
    except FileNotFoundError:
        there = None  # a new file
    finally:
        os.close(d)
    if private:
        replace_below(top, p, text, mode=0o600, new=new)
    else:
        replace_below(top, p, text, like=there, new=new)


def write_private_below(top: str, p: str, text: str) -> None:
    """Write a file below the top folder that only its owner can read.

    Folders it makes on the way are its owner's only too."""
    write_below(top, p, text, private=True, folder_mode=0o700)


def replace_below(
    top: str,
    p: str,
    text: str,
    mode: int = 0o666,
    encoding: str | None = None,
    like: os.stat_result | None = None,
    still: Callable[[], bool] = lambda: True,
    new: bool = False,
    errors: str | None = None,
) -> bool:
    """Replace the file p below the folder top with text all at once, and return whether it was replaced.

    A new temp file is written beside it, never through a link, and renamed over p within its folder, so a link or
    hard link at p is replaced, never written through. Its folders are made as os.makedirs would. like: the file it
    replaces, whose permissions it keeps whatever the umask. still: asked once the temp file is written, right before
    the rename; when it says no, nothing is replaced and False is returned. new: p must not be there, and the
    written temp file is linked in at p rather than renamed over it, which raises FileExistsError when anything is
    there (as open's "x"); once it's linked in, p is written, and a temp that can't be removed after is only said
    in errors.log. errors: as open's, for text read with the same. Either way a reader of p sees no file, or the whole
    text, never part of it. On any error the temp file is removed, and a failure to remove it is said in errors.log.
    Raises OSError, and the old file stays."""
    d, name = folder_fd_below(top, p, make=True)
    try:
        tmp = f".{name}.{os.urandom(6).hex()}.tmp"  # its own temp (a dot file, which work_sig skips): writers never share one
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, mode, dir_fd=d)
        try:
            with open_fd(fd, "w", encoding=encoding, errors=errors) as fh:
                if like:
                    os.fchmod(fd, stat.S_IMODE(like.st_mode))
                fh.write(text)
            if not still():
                os.unlink(tmp, dir_fd=d)
                return False
            if new:
                os.link(tmp, name, src_dir_fd=d, dst_dir_fd=d, follow_symlinks=False)
            else:
                os.replace(tmp, name, src_dir_fd=d, dst_dir_fd=d)
                return True
        except BaseException:
            try:
                os.unlink(tmp, dir_fd=d)
            except FileNotFoundError:
                pass  # gone already: nothing is left behind either way
            except OSError:
                base.log_failure(
                    "belowfiles.replace_below"
                )  # anything else is a failure, said; the same fallback follows
            raise
        # linked in at p, so the write is done: a temp that can't be taken out after is said, and p is still written,
        # so a caller never takes a file that's there for one that isn't
        try:
            os.unlink(tmp, dir_fd=d)
        except OSError:
            base.log_failure("belowfiles.replace_below temp")
        return True
    finally:
        os.close(d)


def set_aside(d: int, name: str) -> None:
    """Move whatever is at name in the folder d out of the way, to a hidden name inside that folder.

    So a file of Shabash's own can take its place: a folder can't be removed as a link can. The new name starts with
    a dot, which work_sig skips. Raises OSError."""
    os.rename(name, f".{name.lstrip('.')}.bad-{os.urandom(4).hex()}", src_dir_fd=d, dst_dir_fd=d)


def stat_below(top: str, p: str) -> os.stat_result | None:
    """Return what's at p below the folder top, never looking through a link.

    Neither a link at p nor a linked folder on the way is followed: a link at p is described as a link, its target
    never looked at. None when p isn't below the folder top, a folder
    on the way is missing or a link, or it can't be looked at. As look_once saw it, inside one."""
    look, names = _LOOKS.get(_thread.get_ident()), names_below(top, p)
    if look and names:
        try:
            return look.link_stat(os.path.join(top, *names)) if look.is_plain(top, tuple(names[:-1])) else None
        except OSError:
            return None  # not there
    try:
        d, name = folder_fd_below(top, p)
    except OSError:
        return None  # not below top, or a folder on the way is missing or a link
    try:
        return own.read_stat(name, dir_fd=d, follow_symlinks=False)  # by the folder's fd
    except OSError:
        return None  # not there
    finally:
        os.close(d)


def exists_below(top: str, p: str) -> bool:
    """Whether anything is at p below the folder top, never looking through a linked folder on the way.

    A link at p counts as there, without its target being looked at. False when p isn't below the folder top, a
    folder on the way is missing or a link, or it can't be looked at."""
    return stat_below(top, p) is not None
