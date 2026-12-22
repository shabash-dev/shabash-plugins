"""A thread's ID, and the one map from the IDs threads had before to the ones that replaced them.

A thread's ID is `<project slug>/<16 random hex digits>` (secrets.token_hex), made once, by the prompt hook, when the
thread is born, and never changed or worked out again (D67). Before that an ID was the project's slug and a slug of the task's first name, so two threads of one name
were one, and an ID that read like a name invited matching by name. Every thread that had one of those got a random
ID once (migrate_ids.py); the old ID → new ID map is kept in ~/.shabash/thread-ids.json and read as one dict, so an
old ID met anywhere later (an old chat's job text, a stale page) is the same thread in one lookup (resolve_any_id).

Standalone (the standard library and flags), so the hooks carry a copy (plugin/hooks/threadid.py, made by
mac/build.sh)."""

from __future__ import annotations

import json, os, re

import flags  # the data folder, found the way the hooks find it
import own  # its own files, never recorded

TYPE_CHECKING = False  # typing.TYPE_CHECKING without importing typing (a hook's start-up time); mypy reads it as True
if TYPE_CHECKING:
    from typing import Callable

HEX_DIGITS = 16  # 64 random bits: a clash among a person's threads is never expected (birthday bound ~4 billion)
# \Z, not $: $ also matches before a last newline, so an ID with one after it read as minted (and named a second file)
MINTED = re.compile(r"^[a-z0-9][a-z0-9-]*/[0-9a-f]{%d}\Z" % HEX_DIGITS)
MAP_FILE = "thread-ids.json"  # {"version": n, "done": bool, "map": {old id: new id}} (migrate_ids.py writes it)


def mint_id(project_slug: str) -> str:
    """A new thread's ID in the project with this slug: random, never from a name."""
    import secrets  # lazy: start-up, a hook that mints nothing never pays its import

    return f"{project_slug}/{secrets.token_hex(HEX_DIGITS // 2)}"


def is_minted(tid: object) -> bool:
    """Whether an ID is one of the random ones Shabash makes, not an old one made from a name.

    mint_id makes them. Anything else isn't one either.
    """
    return isinstance(tid, str) and MINTED.match(tid) is not None


# The line a PR's description carried its thread's ID in, hidden on GitHub (an HTML comment), written when the PR opened,
# so a PR isn't filed under the chat's previous task. None is written now: a PR is stamped by its number (prmarks), and
# the line is read only to find a PR opened before that
PR_LINE = re.compile(r"<!--\s*shabash-thread:\s*(\S+?)\s*-->")


def pr_line(tid: str) -> str:
    return f"<!-- shabash-thread: {tid} -->"


def in_pr(body: object) -> str | None:
    """Return the task ID a PR's description carries, or None when it has none or more than one.

    It's in pr_line's form, and resolved when it's an old one. With more than one different ID (a description pasted
    from another PR's), which is meant can't be told.
    """
    resolve = load_resolver()
    ids = {resolve(m) for m in PR_LINE.findall(str(body or ""))}
    return ids.pop() if len(ids) == 1 else None


def project_slug(tid: object) -> str | None:
    """Return the slug of the project a task was born in, or None when its ID has none.

    The part of its ID before the slash, set when it was minted.
    """
    return tid.split("/", 1)[0] if isinstance(tid, str) and "/" in tid else None


_READ: dict[str, tuple[tuple[int, int], object]] = {}  # path -> (its mtime_ns and size, what it held): 2 files
# the map as old_to_new and old_ids use it, made once per read of the file: (what the file held, {old: new}, {new: [old]})
_MAP: list[tuple[object, dict[str, str], dict[str, list[str]]]] = []


def _json_once(p: str) -> object:
    """Read a JSON file in the data folder, again only when it changes, or return None.

    The files are map_path and marks-ids.json; the hooks ask several times a prompt. None when the file isn't there or
    doesn't read.
    """
    try:
        st = own.read_stat(p)
    except OSError:  # not there yet
        return None
    key = (st.st_mtime_ns, st.st_size)
    hit = _READ.get(p)
    if not hit or hit[0] != key:
        try:
            with own.open_text(p) as fh:
                hit = (key, json.load(fh))
        except (OSError, ValueError):  # half-written or broken: read as none until it reads
            hit = (key, None)
        _READ[p] = hit
    return hit[1]


def _maps() -> tuple[dict[str, str], dict[str, list[str]]]:
    """Return the map from old task IDs to new ones, and the map back.

    They're ({old ID: new ID}, {new ID: its old IDs}), made again only when the map file changes: resolve_id runs once
    per mark and per commit stamp.
    """
    d = _json_once(map_path())
    if not (isinstance(d, dict) and isinstance(d.get("map"), dict)):  # lost or broken: its copy (migrate_ids)
        d = _json_once(map_path() + ".copy")
    if not _MAP or _MAP[0][0] is not d:
        m = d.get("map") if isinstance(d, dict) and d.get("done") else None
        fwd = {str(k): v for k, v in m.items() if isinstance(v, str)} if isinstance(m, dict) else {}
        back: dict[str, list[str]] = {}
        for old, new in sorted(fwd.items()):
            back.setdefault(new, []).append(old)
        _MAP[:] = [(d, fwd, back)]
    return _MAP[0][1], _MAP[0][2]


def map_path() -> str:
    return os.path.join(flags.find_data_home(), MAP_FILE)


def old_to_new() -> dict[str, str]:
    """Return the map from each old task ID to the random one that replaced it.

    It's {old ID: new ID} for every thread the migration gave one.

    {} before it ran, while it runs (until then the files still hold the old IDs, and the hooks go on writing them, to
    be rewritten), or when the file doesn't read (then nothing resolves, and migrate_ids logs why). Read again only
    when the file changes.
    """
    return _maps()[0]


def read_given_ids(sid: str, home: str | None = None) -> dict[str, str]:
    """Return the task IDs Shabash gave one session's marks after they were made, by each mark's time.

    It's {a mark's time in ms: the thread ID} (marks-ids.json, marks.give_ids).

    For a mark from before the hook kept IDs, which the hook reads from the chat's file as it is.
    """
    d = _json_once(os.path.join(home or flags.find_data_home(), "marks-ids.json"))
    per = d.get(sid) if isinstance(d, dict) else None
    return {str(k): v for k, v in per.items() if isinstance(v, str) and v} if isinstance(per, dict) else {}


def old_ids(tid: str) -> list[str]:
    """List the IDs a task had before the migration gave it a random one.

    There's one, at most, unless two names were one thread.

    For a record kept off this Mac under the old one (a thread shared with the team).
    """
    return list(_maps()[1].get(tid, ()))


def resolve_any_id(tid: object) -> str | None:
    """Return a task's ID as it is now, or None for anything that isn't text.

    It's an old ID's replacement, else the ID as given. A loop over many IDs takes a load_resolver() once instead.
    """
    return load_resolver()(tid)


def load_resolver() -> Callable[[object], str | None]:
    """Return a function that resolves task IDs against the map as it is now, for a loop over many IDs.

    The map file is looked at once, here, rather than once an ID (a stat each, ~50 µs), the way git reads its index
    once a command: every ID of one loop is resolved against the same read of the map.
    """
    moved = old_to_new()

    def resolve(tid: object) -> str | None:
        return moved.get(tid, tid) if isinstance(tid, str) else None

    return resolve


def resolve_id(tid: str) -> str:
    """An ID that's text, as it is now: its replacement, else itself."""
    return old_to_new().get(tid, tid)


def resolve_only_id(tids: set[str]) -> str | None:
    """A set's one ID, as it is now; None when the set is empty or holds several."""
    return resolve_id(next(iter(tids))) if len(tids) == 1 else None
