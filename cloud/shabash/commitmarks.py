"""Read the commit stamps the hooks write, parsing each line once.

commit-marks.jsonl has a line for each commit an agent made, with its session and thread, and only ever grows: a stamp is
taken back by a later line. The readers that need every stamp read it here, so a new commit costs its own line however
many came before it; a hook that looks up a few commits reads the file itself. Imports only modules the hooks carry a
copy of (mac/build.sh copies this one too).
"""

from __future__ import annotations

import os
import base, own

TYPE_CHECKING = False
if TYPE_CHECKING:
    from typing import Mapping

    Marks = tuple[Mapping[str, object], ...]  # every stamp, oldest first; shared by its readers, so never changed
    # the file as last read: its path and version, every stamp, and its whole lines as bytes and as stamps
    Read = tuple[tuple[str, int, int, int], Marks, bytes, Marks]

FILE = "commit-marks.jsonl"
_LAST: list[Read] = []  # the one file last read, replaced whole, so a thread never sees half of a read


def _parse(raw: bytes, path: str, start: int) -> Marks:
    """Parse the stamps in some of the file's bytes, which begin start bytes in.

    A line cut short holds none, nor does one whose commit is a list or an object: its readers look each up by its sha.
    One whose commit is a number is kept, since it names no commit git has, so it holds a merge
    (chatmerge_gate._on_default)."""
    lines = base.json_records(own.text_of(raw, path, start).split("\n"))
    return tuple(m for m in lines if not isinstance(m.get("sha"), (list, dict)))


def read_commit_marks(home: str) -> Marks:
    """Return every commit stamp in a data folder, oldest first.

    The folder is home, and the lines that take a stamp back are among them.

    The same tuple comes back until the file changes, so a caller keeps what it makes of the stamps beside it. When
    the file only grew, only the new lines are parsed: the bytes before them are compared with the ones already
    parsed, so a file changed any other way is parsed whole. A line still being written is parsed again next time.
    There are none with no file yet; one that can't be read raises OSError.
    """
    path = os.path.join(home, FILE)
    last = _LAST[0] if _LAST else None
    try:
        with own.open_bytes(path) as fh:
            st = os.fstat(fh.fileno())
            at = (path, st.st_mtime_ns, st.st_size, st.st_ino)
            if last and last[0] == at:
                return last[1]
            raw = fh.read()
    except FileNotFoundError:  # no commit stamped yet
        return ()
    head, head_marks = (last[2], last[3]) if last and raw.startswith(last[2]) else (b"", ())
    cut = raw.rfind(b"\n") + 1
    whole = head_marks + _parse(raw[len(head) : cut], path, len(head))
    marks = whole + _parse(raw[cut:], path, cut)
    _LAST[:] = [(at, marks, raw[:cut], whole)]
    return marks


def read_stamps(home: str) -> Marks:
    """Read every commit stamp in order, or return none when none is stamped yet or the file can't be read.

    They're the lines of commit-marks.jsonl, the lines a stamp was taken back by included.

    A line cut short is left out.
    """
    try:
        return read_commit_marks(home)
    except OSError:
        return ()
