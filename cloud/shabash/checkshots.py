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

They're kept on this Mac levers.CHECK_SHOTS_KEPT_DAYS after their agent saved them: the app's opening deletes older
ones (delete_old_shots), and Settings → Activity lists every task's (kept_shots) with a Delete for each (delete_shots).
Only the pictures go: the comment's words and its saved ID (shotpost.py) stay, so a later Add to PR still updates the
one comment.
"""

from __future__ import annotations

import errno, os, re, stat, time
import base, belowfiles, levers, listindex, own, threaddocs
from checklist_text import title_of

TYPE_CHECKING = False  # typing.TYPE_CHECKING without importing typing (a hook's start-up time); mypy reads it as True

if TYPE_CHECKING:
    from records_carried import CheckShot
    from records_settings import ShotsKept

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

    Each is a picture (_pictures) of at most levers.CHECK_SHOT_BYTES_MAX, and at most levers.CHECK_SHOTS_AT_MOST."""
    out: list[CheckShot] = []
    for name, st in _pictures(d):
        if not 0 < st.st_size <= levers.CHECK_SHOT_BYTES_MAX:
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


def _pictures(d: int) -> list[tuple[str, os.stat_result]]:
    """Return each picture in an open check folder, with its stat.

    A picture is a plain file with one name and NAME's shape. What Settings counts and what a delete takes; anything else in the folder is left as it is."""
    out = []
    for name in sorted(own.list_folder(d)):
        if not NAME.fullmatch(name):
            continue
        try:
            st = own.read_stat(name, dir_fd=d, follow_symlinks=False)
        except OSError:  # gone since it was listed
            continue
        if stat.S_ISREG(st.st_mode) and st.st_nlink == 1:
            out.append((name, st))
    return out


def _check_ids(list_path: str) -> list[str]:
    """Return the IDs of the checks with a folder beside this list, in order."""
    names = belowfiles.names_below(listindex.ROOT, shots_folder(list_path))
    if not names:
        return []
    try:
        d = own.folder_fd(listindex.ROOT, names)
    except OSError:  # no shots folder, or a link in its place: nothing kept
        return []
    try:
        return sorted(n for n in own.list_folder(d) if CHECK.fullmatch(n))
    finally:
        os.close(d)


def _each_check(list_path: str) -> list[tuple[str, int, list[tuple[str, os.stat_result]]]]:
    """Return each of this list's check folders by its ID, open, with its pictures.

    The caller closes every fd."""
    out = []
    for check in _check_ids(list_path):
        d = _open_check(list_path, check)
        if d is None:
            continue
        try:
            out.append((check, d, _pictures(d)))
        except OSError:  # the folder can't be listed: nothing of it counted or taken
            os.close(d)
    return out


def _lists_with_shots() -> list[str]:
    """Return the path of every list, open or put away, that has a shots folder."""
    try:
        companies = sorted(own.list_folder(listindex.ROOT))
    except OSError:  # no checklists folder yet: nothing kept
        return []
    out = []
    for company in companies:
        for names in ([company], [company, "done"]):
            try:
                d = own.folder_fd(listindex.ROOT, names)
            except OSError:  # a file, a link, or no done/ folder: no lists there
                continue
            try:
                out += [
                    os.path.join(listindex.ROOT, *names, n[: -len(FOLDER)] + ".md")
                    for n in sorted(own.list_folder(d))
                    if n.endswith(FOLDER) and len(n) > len(FOLDER)
                ]
            finally:
                os.close(d)
    return out


def _title(list_path: str) -> str:
    """Return the task's name as its list has it, else the list's file name.

    The file name is for a list deleted with its pictures left."""
    try:
        text = belowfiles.read_below(listindex.ROOT, list_path, limit=4096)[0]
    except OSError:  # no list beside the pictures: they're named by its file
        text = ""
    return title_of(text) or os.path.basename(list_path)[:-3]


def kept_shots() -> list[ShotsKept]:
    """Return every task whose checks' pictures are kept on this Mac, for Settings, newest first.

    Each is its list (from the checklists folder, which is how Delete names it), the task's name, how many pictures
    and how many bytes, and when the newest was saved. A list whose check folders hold no picture isn't one."""
    out: list[ShotsKept] = []
    for list_path in _lists_with_shots():
        checks = _each_check(list_path)
        try:
            stats = [st for _, _, pics in checks for _, st in pics]
        finally:
            for _, d, _ in checks:
                os.close(d)
        if stats:
            out.append(
                {
                    "list": os.path.relpath(list_path, listindex.ROOT),
                    "title": _title(list_path),
                    "files": len(stats),
                    "bytes": sum(st.st_size for st in stats),
                    "at": max(st.st_mtime for st in stats),
                }
            )
    return sorted(out, key=lambda k: -k["at"])


def delete_shots(list_path: str, before: float | None = None) -> int:
    """Delete this list's checks' pictures, or only those saved before a time, and return how many went.

    Each check folder left empty goes too. The comment's words and its saved ID beside them stay (shotpost.py), as
    does anything in a check's folder that isn't a picture. A picture or folder that can't be deleted raises, so the
    caller says so."""
    gone, emptied = 0, []
    for check, d, pics in _each_check(list_path):
        try:
            for name, st in pics:
                if before is not None and st.st_mtime >= before:
                    continue
                try:
                    os.unlink(name, dir_fd=d)
                except FileNotFoundError:  # deleted since it was listed: not counted
                    continue
                gone += 1
            if not own.list_folder(d):
                emptied.append(check)
        finally:
            os.close(d)
    for check in emptied:
        try:
            parent, name = belowfiles.folder_fd_below(listindex.ROOT, check_folder(list_path, check))
        except OSError:  # the shots folder is gone or a link now: nothing to take out
            continue
        try:
            os.rmdir(name, dir_fd=parent)
        except OSError as e:
            if e.errno != errno.ENOTEMPTY:  # not empty: something was saved in it since, so it stays
                raise
        finally:
            os.close(parent)
    return gone


def delete_old_shots() -> int:
    """Delete every picture saved longer ago than the days kept, and return how many went.

    The days are levers.CHECK_SHOTS_KEPT_DAYS, and it runs as the app opens. By each file's own time, so a check tried
    again keeps its new pictures. A list whose pictures can't be deleted is logged, and the others still go."""
    before, gone = time.time() - levers.CHECK_SHOTS_KEPT_DAYS * 86400, 0
    for p in _lists_with_shots():
        try:
            gone += delete_shots(p, before)
        except OSError:
            base.log_failure("checkshots: delete_old_shots")
    return gone


def delete_task_shots(rel: object) -> bool:
    """Delete one task's pictures as Settings names it, and return whether it was one listed.

    The name is kept_shots' list. Only a list kept_shots lists is taken, so a name the page sends can never reach
    another folder."""
    if not isinstance(rel, str) or rel not in {k["list"] for k in kept_shots()}:
        return False
    delete_shots(os.path.join(listindex.ROOT, rel))
    return True
