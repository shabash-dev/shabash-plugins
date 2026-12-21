"""Read and write files below a root folder without following a link out of it.

Every path is opened one folder at a time from the root with O_NOFOLLOW, so a symlink planted in a person's data
folder can't send a read or a write elsewhere. Standalone, so the hook can use it as is.
"""

from __future__ import annotations

import errno, os, stat
import base, own

TYPE_CHECKING = False  # typing.TYPE_CHECKING without importing typing (a hook's start-up time); mypy reads it as True

if TYPE_CHECKING:
    from typing import Callable, IO


# Claude may edit the checklists folder (hooks.py's permission), and index.json lives in it, so nothing there is
# trusted to point at a file: not a name in the index ("../", an absolute path), a link (a list linked to ~/.zshenv,
# a folder linked to ~), or a hard link. Every file in it is opened by walking down from the folder one name at a time,
# each opened without following a link (O_NOFOLLOW, with the folder above as dir_fd), so there's no gap between a check
# and the open for a link to be swapped into; and a list is read or written only when it's a plain file with one name.
def names_below(top: str, p: str) -> list[str] | None:
    """Return the names of p's path below the folder top, or None when p isn't below it.

    Any ".." in p is worked out first. The top is tried as given, then as its real path, so a top reached through a
    link still matches."""
    a = os.path.abspath(p)
    # top as given, and only when p isn't below that, top with its links resolved (realpath walks every folder of it:
    # 7,420 calls a build of the list, nearly all answered by the first)
    for t in (os.path.abspath(top), None):
        t = t if t is not None else os.path.realpath(top)
        if a.startswith(t + os.sep):
            return a[len(t) + 1 :].split(os.sep)
    return None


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


def open_below(top: str, p: str, flags: int, mode: int = 0o666, make: bool = False) -> int:
    """Open a plain file below the folder top and return its fd, never through a link and never blocking.

    Never through a link at p or at any folder on the way (own.folder_fd), and never hanging on a pipe. With make,
    the folders on the way are made. Raises OSError, and PermissionError when p isn't below the folder top."""
    d, name = folder_fd_below(top, p, make)
    try:
        return own.open_file(d, name, flags, mode)
    finally:
        os.close(d)


# each file read_below has read, by what it was asked: the file's identity then (file_identity), its text and stat. A file
# is read again only when it changed: a build asks for the same file many times, and each read costs the disk
_READ: dict[tuple[str, str, int, str, str | None], tuple[tuple[int, ...], str, os.stat_result]] = {}
_READ_MAX = 20_000  # files kept: well above a person's lists (1,636 here); the server runs for days


def file_identity(st: os.stat_result) -> tuple[int, ...]:
    """Return what makes a file the same file with the same text, from its stat.

    That is which file it is, by device and inode, when its text and its own record last changed, and its size."""
    return (st.st_dev, st.st_ino, st.st_mtime_ns, st.st_ctime_ns, st.st_size)


def read_below(
    top: str, p: str, limit: int = -1, errors: str = "replace", encoding: str | None = None
) -> tuple[str, os.stat_result]:
    """Return the text and stat of a plain file with one name below the folder top.

    The file is opened as open_below does, and raises OSError otherwise. A file read before comes back as it was read
    while one lstat of p finds that very file unchanged: a link put there, or a file rewritten or replaced, is
    another identity, and is read again. A path with nothing there raises FileNotFoundError at once, and its cached
    read is dropped. A byte that isn't text in the encoding reads as the replacement character, so one saved by another
    editor, or caught halfway through a letter, never costs its reader the file; errors="strict" is for a reader that
    writes the text somewhere else. Raises PermissionError when p isn't below the folder top."""
    key = (top, p, limit, errors, encoding)
    if not names_below(top, p):
        raise PermissionError(f"not inside {top}: {p}")  # as folder_fd_below says it, before anything at p is looked at
    try:
        now: os.stat_result | None = own.read_link_stat(p)
    except FileNotFoundError:
        _READ.pop(key, None)
        raise  # nothing there: the safe way would find nothing too, after walking every folder to it
    except OSError:  # not a shortcut: unreachable by this look, so read the safe way, which says why
        now = None
    kept = _READ.get(key)
    if kept is not None and now is not None and stat.S_ISREG(now.st_mode) and file_identity(now) == kept[0]:
        return kept[1], kept[2]
    with open_fd(open_below(top, p, os.O_RDONLY), errors=errors, encoding=encoding) as fh:
        st = own.one_file(fh.fileno())
        text = fh.read(limit)
    if len(_READ) >= _READ_MAX:
        _READ.clear()  # bounded: what's read next is read the safe way again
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


def write_private_below(top: str, p: str, text: str, folder_mode: int = 0o700) -> None:
    """Write a file below the top folder that only its owner can read.

    Folders it makes on the way get folder_mode."""
    write_below(top, p, text, private=True, folder_mode=folder_mode)


def replace_below(
    top: str,
    p: str,
    text: str,
    mode: int = 0o666,
    encoding: str | None = None,
    like: os.stat_result | None = None,
    still: Callable[[], bool] = lambda: True,
    new: bool = False,
) -> bool:
    """Replace the file p below the folder top with text all at once, and return whether it was replaced.

    A new temp file is written beside it, never through a link, and renamed over p within its folder, so a link or
    hard link at p is replaced, never written through. Its folders are made as os.makedirs would. like: the file it
    replaces, whose permissions it keeps whatever the umask. still: asked once the temp file is written, right before
    the rename; when it says no, nothing is replaced and False is returned. new: p must not be there, and the
    written temp file is linked in at p rather than renamed over it, which raises FileExistsError when anything is
    there (as open's "x"); once it's linked in, p is written, and a temp that can't be removed after is only said
    in errors.log. Either way a reader of p sees no file, or the whole text, never part of it. On any error the temp
    file is removed, and a failure to remove it is said in errors.log. Raises OSError, and the old file stays."""
    d, name = folder_fd_below(top, p, make=True)
    try:
        tmp = f".{name}.{os.urandom(6).hex()}.tmp"  # its own temp (a dot file, which work_sig skips): writers never share one
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, mode, dir_fd=d)
        try:
            with open_fd(fd, "w", encoding=encoding) as fh:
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
    on the way is missing or a link, or it can't be looked at."""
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
