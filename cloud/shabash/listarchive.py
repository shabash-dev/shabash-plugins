"""Move a merged thread's list and the files beside it to done/, and back if that's undone."""

from __future__ import annotations

import datetime, os
import base, belowfiles, checkshots, listindex, listread, threaddocs
from checklist_text import MERGED_LINE

TYPE_CHECKING = False  # typing.TYPE_CHECKING without importing typing (a hook's start-up time); mypy reads it as True

if TYPE_CHECKING:
    from typing import Mapping
    from records_carried import ListFile


def archive_list(company: str, c: ListFile | None, pr: Mapping[str, object] | None = None) -> ListFile | None:
    """Move a merged list into done/ with the PR it shipped in, so every name still finds it there.

    Under the company's lock, which every writer of a list holds: the list is read as it is now, so a step added
    since c was read goes with it, and written to a new dated name in done/, with the PR's line when given; its index
    entries are repointed, then the old file and the files beside it are moved. Returns the list as read from done/.
    With no list, or one already put away, c comes back unchanged. None when the list is gone from where c was read,
    as when another build put it away first: the next read finds it by its names. When the copy can't be written, or
    the lock or the index can't be had, which leaves no copy behind, the list stays open where it was and c comes back
    unchanged, for the next build to try again. A failure to remove a file is said in errors.log."""
    if not c or c.get("archived"):
        return c
    try:
        with listindex.lock_list(c["path"]):
            now = listread.read_file(c["path"])
            return _put_away(company, now, pr) if now else None
    except OSError:
        return c


def _put_away(company: str, c: ListFile, pr: Mapping[str, object] | None) -> ListFile | None:
    """Write a list's copy in done/, repoint its names and move its files, with the company's lock held.

    Raises OSError, with the list still open where it was, when the copy or the index can't be written."""
    folder = listindex.find_company_folder(company)
    today = datetime.date.today().isoformat()
    stem = os.path.join(folder, "done", f"{today}-{os.path.basename(c['path'])[:-3]}")
    # a name no list has in done/ (two lists of the same name merged the same day): one archive never replaces another
    dst = next(
        x
        for x in (f"{stem}{'' if n < 2 else f'-{n}'}.md" for n in range(1, 10_000))
        if not belowfiles.exists_below(listindex.ROOT, x)
    )
    # done/'s copy, then the index, then the old file: a step that fails (done/ or the list's folder is a link, the
    # disk is full) leaves the list open where it was, still found by every name
    merged = "\n\n" + MERGED_LINE.format(number=pr["number"], day=today) if pr else ""
    listindex.write_file(dst, c["text"].rstrip("\n") + merged + "\n", new=True)  # makes done/
    old, new = (os.path.relpath(x, folder) for x in (c["path"], dst))
    try:
        listindex.save_index(company, {k: new if v == old else v for k, v in listindex.index_of(company).items()})
    except OSError:
        try:
            belowfiles.unlink_below(listindex.ROOT, dst)
        except OSError:
            # done/'s copy can't be taken back: the index still names the open list, which wins
            base.log_failure("listarchive.archive undo")
        raise
    try:
        belowfiles.unlink_below(listindex.ROOT, c["path"])
    except OSError:
        # the old file stays beside its archived copy: every name already finds the archived one
        base.log_failure("listarchive.archive unlink")
    _move_doc(c["path"], dst)
    return listread.read_file(dst)


def _move_doc(was: str, now: str) -> None:
    """Move the files kept beside a list along with it: each copied to its new place, the old removed.

    Its spec, its plan, its PR's description and the agent's notes (MOVED_WITH), then its checks' screenshots as one
    folder (checkshots.move_shots), for archive_list. A file that can't be read is left; a failure is said in
    errors.log."""
    for src, dst in (
        (threaddocs.build_sibling_path(was, x), threaddocs.build_sibling_path(now, x)) for x in threaddocs.MOVED_WITH
    ):
        try:
            text, _ = belowfiles.read_below(listindex.ROOT, src, errors="strict")
        except OSError:  # not written: an older list with no doc, a spec with no plan, no PR yet
            continue
        except UnicodeDecodeError:  # not text as it stands: left where it is, never moved with a letter lost
            base.log_failure(f"listarchive._move_doc {src}")
            continue
        try:
            listindex.write_file(dst, text, new=True)
            belowfiles.unlink_below(listindex.ROOT, src)
        except OSError:  # the file stays by the old path, or both copies stay: the archived list is found either way
            base.log_failure("listarchive._move_doc")
    try:
        checkshots.move_shots(was, now)
    except OSError:  # its checks' pictures stay by the old path: the archived list shows none, nothing else is lost
        base.log_failure("listarchive._move_doc shots")
