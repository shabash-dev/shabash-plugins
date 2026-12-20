"""Turn a place's looks and listings into lines of the read record, unless a line already says them.

reads.py keeps the looks and listings made through a place (at) and, as it writes its batch, hands them here with the
batch and what the lines it wrote before said. A line for the same reason says a look when it's for that path or one
below it, names it in its files, or is a look or listing of a folder above it. What no line says gets a line of its own.

It holds no state of its own: the batch and the sets of what was said stay in reads.py, so a fresh reads starts clean.
"""

from __future__ import annotations

import os

from reasons import KINDS

TYPE_CHECKING = False  # typing.TYPE_CHECKING without importing typing (a hook's start-up time); mypy reads it as True

if TYPE_CHECKING:
    from typing import Iterator, Optional

    from kinds import ReadKind

    _BatchKey = tuple[ReadKind, str, Optional[str], Optional[str]]  # a batch line's (kind, path, why, program)
    _PlacedKey = tuple[ReadKind, str, str, Optional[str]]  # a look's or listing's (kind, place, path in it, why)
    _Said = dict[str, set[tuple[str, Optional[str]]]]  # by kind of look or listing: (path, why) said


# which kinds of line cover a look or a listing at their path or below it: a look by name never says a folder's names
# were listed, and a program run in a folder looks at nothing
COVERS: dict[str, frozenset[str]] = {
    "list": frozenset({"list", "folder", "read"}),
    "look": frozenset(KINDS) - {"run"},
}
# which kinds cover one anywhere below them
COVERS_BELOW: dict[str, frozenset[str]] = {"list": frozenset({"list"}), "look": frozenset({"look", "list"})}
# the why a look with none is kept under: it's a helper's whose caller records its own line, so a line of any kind but
# a run, for any why, says it
ANY = "\0any"


def folders_above(path: str) -> Iterator[str]:
    """Each folder above a path, nearest first."""
    up = os.path.dirname(path)
    while up and up != path:
        yield up
        path, up = up, os.path.dirname(up)


def settle_placed(
    batch: dict[_BatchKey, list[float]],
    files: dict[_BatchKey, set[str]],
    placed: dict[_PlacedKey, list[float]],
    said_at: _Said,
    said_above: _Said,
    said_max: int,
) -> None:
    """Give each look and listing made through a place a line, unless one in the batch already says it.

    A line for the same reason, in this batch or one this process wrote before (said_at, said_above), says it when it's
    for that path or for one below it (a folder looked at to read in it), names it in its files, or is a look or listing
    of a folder above it (COVERS, COVERS_BELOW); for one with no why, a line of any kind but a run, for any why, does.
    Otherwise a listing is its folder's line, and a look is its place's, naming the path looked for in it, as
    reads.record_checks does.

    Called with reads' lock held. Listings go first, since a folder's listing also says it was looked at. placed is
    emptied, and said_at and said_above are each cleared once they reach said_max paths between them.
    """
    for kind in ("list", "look"):
        at_or_below, above = said_at[kind], said_above[kind]
        if len(at_or_below) + len(above) >= said_max:
            at_or_below.clear()  # bounded: what's looked at next gets a line once more
            above.clear()
        for key in batch:
            line, where, why, _ = key
            if line == "run":
                continue
            p = os.path.normpath(where)
            for w in (why, ANY) if line in COVERS[kind] else (ANY,):
                for x in (p, *(os.path.normpath(os.path.join(p, f)) for f in files.get(key, ()))):
                    at_or_below.add((x, w))
                    at_or_below.update((d, w) for d in folders_above(x))
                if line in COVERS_BELOW[kind]:
                    above.add((p, w))
        kept = [(k, n) for k, n in placed.items() if k[0] == kind]
        kept.sort(key=lambda one: one[0][2] or one[0][1])  # a folder before those in it, whose listing it says
        for (_, place, inside, why), (first, last, count) in kept:
            p, w = os.path.normpath(inside or place), ANY if why is None else why
            if (p, w) in at_or_below or any((d, w) in above for d in folders_above(p)):
                continue
            own: _BatchKey = (kind, (inside or place) if kind == "list" else place, why, None)
            hit = batch.get(own)
            batch[own] = [min(hit[0], first), max(hit[1], last), hit[2] + count] if hit else [first, last, count]
            if kind == "list":
                above.update({(p, why), (p, ANY)})
            else:
                at_or_below.update({(p, why), (p, ANY)})
                if inside:
                    files.setdefault(own, set()).add(os.path.relpath(inside, place))
    placed.clear()
