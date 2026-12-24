"""Keep a copy of one of Shabash's own files that can't be read, before a save replaces it."""

from __future__ import annotations

import os, time

import base, own


def keep_beside(path: str) -> None:
    """Keep a broken file under a second name beside it, never writing over one kept before.

    The name is <name>.broken-<when>.json: the first one free, with -2, -3 and so on after the time when one kept in
    the same second has it. It's a second name for the file itself, since one that can't be opened can't be copied, and
    os.link never writes over a file; the save that follows puts a new file at the first name.
    """
    name, n = f"{os.path.splitext(path)[0]}.broken-{time.strftime('%Y%m%d-%H%M%S')}", 1
    while True:
        try:
            os.link(path, f"{name}{f'-{n}' if n > 1 else ''}.json")
            return
        except FileExistsError:  # an earlier one's, which stays: the next number
            n += 1


def keep_unreadable(path: str, shape: type = dict) -> None:
    """Keep a copy of a file whose JSON can't be read, before a save replaces it.

    It's for a file that a save reads, changes and writes back whole, and that holds what nothing else does: one cut
    short or edited into another shape reads as empty, so what it held isn't in what is about to be saved. shape is
    what it holds when whole: values by key, or a list. A file that isn't there has nothing to keep.
    """
    if own.is_path_there(path) and not isinstance(base.json_file(lambda: own.open_text(path)), shape):
        keep_beside(path)


def list_kept_beside(path: str) -> list[str]:
    """List the copies kept of a broken file, for what deletes the file and all it held."""
    stem = os.path.splitext(path)[0] + ".broken-"
    try:
        names = own.list_folder(os.path.dirname(path))
    except FileNotFoundError:
        return []  # no folder yet: nothing was ever kept in it
    return [p for p in (os.path.join(os.path.dirname(path), n) for n in sorted(names)) if p.startswith(stem)]
