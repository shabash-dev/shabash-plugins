"""Move a merged thread's list and the files beside it to done/, and back if that's undone."""

from __future__ import annotations

import datetime, os
import base, belowfiles, listindex, listread, threaddocs
from checklist_text import MERGED_LINE

TYPE_CHECKING = False  # typing.TYPE_CHECKING without importing typing (a hook's start-up time); mypy reads it as True

if TYPE_CHECKING:
    from typing import Mapping
    from records_carried import ListFile


def archive_list(company: str, c: ListFile | None, pr: Mapping[str, object] | None = None) -> ListFile | None:
    """Move a merged list into done/ with the PR it shipped in, so every name still finds it there.

    A new dated name is picked in done/ and the list written there, with the PR's line when given; its index entries
    are repointed under the company's lock, then the old file and the files beside it are moved. Returns the list as
    read from done/. With no list, or one already put away, it comes back unchanged. When the copy can't be written,
    or the index can't be saved, which takes the copy back out, the list stays open where it was and comes back
    unchanged, for the next build to try again. A failure to remove a file is said in errors.log."""
    if not c or c.get("archived"):
        return c
    d = os.path.join(listindex.find_company_folder(company), "done")
    today = datetime.date.today().isoformat()
    stem = f"{today}-{os.path.basename(c['path'])[:-3]}"
    # a name no list has in done/ (two lists of the same name merged the same day): one archive never replaces another
    dst = next(
        x
        for x in (os.path.join(d, f"{stem}{'' if n < 2 else f'-{n}'}.md") for n in range(1, 10_000))
        if not belowfiles.exists_below(listindex.ROOT, x)
    )
    # done/'s copy, then the index, then the old file: a step that fails (done/ or the list's folder is a link, the
    # disk is full) leaves the list open where it was, still found by every name, and the build that archives it goes
    # on; the next one tries again
    try:
        listindex.write_file(
            dst,
            c["text"].rstrip("\n")
            + ("\n\n" + MERGED_LINE.format(number=pr["number"], day=today) + "\n" if pr else "\n"),
            new=True,  # a name picked as free: another archive given it meanwhile is never replaced
        )  # makes done/
    except OSError:
        return c
    try:
        with listindex.locked(company):
            idx, old = listindex.index_of(company), os.path.relpath(c["path"], listindex.find_company_folder(company))
            for k, v in list(idx.items()):
                if v == old:
                    idx[k] = os.path.relpath(dst, listindex.find_company_folder(company))
            listindex.save_index(company, idx)
    except OSError:
        try:
            belowfiles.unlink_below(listindex.ROOT, dst)
        except OSError:
            # done/'s copy can't be taken back: the index still names the open list, which wins
            base.log_failure("listarchive.archive undo")
        return c
    try:
        belowfiles.unlink_below(listindex.ROOT, c["path"])
    except OSError:
        # the old file stays beside its archived copy: every name already finds the archived one
        base.log_failure("listarchive.archive unlink")
    _move_doc(c["path"], dst)

    return listread.read_file(dst)


def _move_doc(was: str, now: str) -> None:
    """Move the files kept beside a list along with it: each copied to its new place, the old removed.

    Its spec, its plan, its PR's description and the agent's notes (MOVED_WITH), for archive_list. A file that can't be
    read is left; a failure is said in errors.log."""
    for src, dst in (
        (threaddocs.build_sibling_path(was, x), threaddocs.build_sibling_path(now, x)) for x in threaddocs.MOVED_WITH
    ):
        try:
            text, _ = belowfiles.read_below(listindex.ROOT, src)
        except OSError:  # not written: an older list with no doc, a spec with no plan, no PR yet
            continue
        try:
            listindex.write_file(dst, text, new=True)
            belowfiles.unlink_below(listindex.ROOT, src)
        except OSError:  # the file stays by the old path, or both copies stay: the archived list is found either way
            base.log_failure("listarchive._move_doc")
