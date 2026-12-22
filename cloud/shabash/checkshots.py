"""Keep the screenshots and videos an agent saved of each check, beside the task's list.

They're what it saw while it tried the check.

Each typed check has a folder of its own beside its list, named by the check's ID: `<list>.shots/C2/` beside
`<list>.md` (threaddocs.build_sibling_path). Its agent saves there what it saw while it ran that check, and the Testing
tab shows them under that check. They're tied to the check by the folder's name, its ID, never by a file's name or
time, and the folder goes where the list goes when it's archived (listarchive._move_doc).

The checklists folder is Shabash's own (Setup names ~/.shabash), but an agent writes in it, so nothing there is trusted:
a folder or file is opened one name at a time without following a link (own.folder_fd), only a plain file with one
name is read, and only a name of NAME's shape, at most levers.CHECK_SHOTS_AT_MOST of them and each at most
levers.CHECK_SHOT_BYTES_MAX.
"""

from __future__ import annotations

import os, re, stat
import belowfiles, levers, listindex, own, threaddocs

TYPE_CHECKING = False  # typing.TYPE_CHECKING without importing typing (a hook's start-up time); mypy reads it as True

if TYPE_CHECKING:
    from records_carried import CheckShot

FOLDER = ".shots"  # beside a list: the folder of its checks' pictures, one folder a check, named by its ID
CHECK = re.compile(r"C\d{1,6}")  # a typed check's ID, the only name a check's folder has
# a picture's name: letters, digits, dot, dash and underscore, starting with a letter or digit, then its type; nothing
# that could climb out of the folder or hide as a dot file
NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,80}\.(png|jpe?g|gif|webp|mp4|mov|webm)", re.IGNORECASE)
TYPES = {
    "png": "image/png",
    "jpg": "image/jpeg",
    "jpeg": "image/jpeg",
    "gif": "image/gif",
    "webp": "image/webp",
    "mp4": "video/mp4",
    "mov": "video/quicktime",
    "webm": "video/webm",
}


def shots_folder(list_path: str) -> str:
    """Return the folder beside a list that holds its checks' pictures."""
    return threaddocs.build_sibling_path(list_path, FOLDER)


def check_folder(list_path: str, check: str) -> str:
    """Return the folder a check's agent saves its pictures in.

    It's the list's shots folder, then the check's ID."""
    return os.path.join(shots_folder(list_path), check)


def _type_of(name: str) -> str:
    return TYPES[name.rsplit(".", 1)[1].lower()]


def _open_check(list_path: str, check: str) -> int | None:
    """Open a check's folder without following a link on the way, or None when it isn't there or isn't one."""
    names = belowfiles.names_below(listindex.ROOT, check_folder(list_path, check))
    if not names or not CHECK.fullmatch(check):
        return None
    try:
        return own.folder_fd(listindex.ROOT, names)
    except OSError:  # no pictures yet, or a link or a file where the folder should be: none to show
        return None


def _listed(d: int) -> list[CheckShot]:
    """List the pictures in an open check folder, by name and capped.

    Each is a plain file with one name and NAME's shape."""
    out: list[CheckShot] = []
    for name in sorted(own.list_folder(d)):
        if not NAME.fullmatch(name):
            continue
        try:
            st = own.read_stat(name, dir_fd=d, follow_symlinks=False)
        except OSError:  # gone since it was listed
            continue
        if not stat.S_ISREG(st.st_mode) or st.st_nlink != 1 or not 0 < st.st_size <= levers.CHECK_SHOT_BYTES_MAX:
            continue
        out.append({"name": name, "video": _type_of(name).startswith("video/"), "v": f"{st.st_size}-{st.st_mtime_ns}"})
        if len(out) == levers.CHECK_SHOTS_AT_MOST:
            break
    return out


def list_shots(list_path: str, checks: list[str]) -> dict[str, list[CheckShot]]:
    """Return each of these checks' pictures, by the check's ID, leaving out a check with none.

    Each is its name, whether it's a video, and its version (its size and when it changed), which the page keeps its
    copy by."""
    out: dict[str, list[CheckShot]] = {}
    for check in checks:
        d = _open_check(list_path, check)
        if d is None:
            continue
        try:
            got = _listed(d)
        except OSError:  # the folder can't be listed: none to show
            got = []
        finally:
            os.close(d)
        if got:
            out[check] = got
    return out


def read_shot(list_path: str, check: str, name: str) -> tuple[bytes, str] | None:
    """Return one of a check's pictures and its type, or None when its folder holds no such picture.

    Read only by a name of NAME's shape, as a plain file with one name in the check's own folder, never through a
    link, and only within the size cap: what list_shots lists, read by the name it gave."""
    if not NAME.fullmatch(name):
        return None
    d = _open_check(list_path, check)
    if d is None:
        return None
    try:
        data = _read_capped(d, name)
    finally:
        os.close(d)
    return (data, _type_of(name)) if data else None


def _read_capped(d: int, name: str) -> bytes:
    """Return a picture's bytes from an open check folder, or none when it can't be shown.

    None (b"") when it's gone, not a plain file with one name, empty or over levers.CHECK_SHOT_BYTES_MAX."""
    try:
        fd = own.open_file(d, name, os.O_RDONLY)
    except OSError:  # not there, a link, or not a plain file: no picture by that name
        return b""
    try:
        if not 0 < own.one_file(fd).st_size <= levers.CHECK_SHOT_BYTES_MAX:
            return b""
        parts: list[bytes] = []
        while sum(map(len, parts)) <= levers.CHECK_SHOT_BYTES_MAX and (part := os.read(fd, 1 << 20)):
            parts.append(part)
    except OSError:  # a hard link, or it can't be read: refused as list_shots leaves it out
        return b""
    finally:
        os.close(fd)
    data = b"".join(parts)
    return data if len(data) <= levers.CHECK_SHOT_BYTES_MAX else b""


def move_shots(was: str, now: str) -> None:
    """Move the pictures beside the list at was to beside the list at now, as one folder.

    For archive (listarchive._move_doc). Nothing to move is nothing done; a link in the folder's place is left. Raises
    OSError when the folder can't be moved."""
    src, dst = shots_folder(was), shots_folder(now)
    st = belowfiles.stat_below(listindex.ROOT, src)
    if st is None or not stat.S_ISDIR(st.st_mode):
        return
    a, a_name = belowfiles.folder_fd_below(listindex.ROOT, src)
    try:
        b, b_name = belowfiles.folder_fd_below(listindex.ROOT, dst)
        try:
            if belowfiles.stat_below(listindex.ROOT, dst) is not None:
                raise FileExistsError(dst)  # never over another list's pictures
            os.rename(a_name, b_name, src_dir_fd=a, dst_dir_fd=b)
        finally:
            os.close(b)
    finally:
        os.close(a)
