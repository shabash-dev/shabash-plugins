"""A thread's ID, and the one map from the IDs threads had before to the ones that replaced them.

A thread's ID is `<project slug>/<16 random hex digits>` (secrets.token_hex), made once, by the prompt hook, when the
thread is born, and never changed or worked out again (D67, Robin, 15 Oct: "we need unique hashes per thread"; "forget name
matching"). Until then an ID was the project's slug and a slug of the task's first name, so two threads of one name
were one, and an ID that read like a name invited matching by name. Every thread that had one of those got a random
ID once (migrate_ids.py); the old ID → new ID map is kept in ~/.shabash/thread-ids.json and read as one dict, so an
old ID met anywhere later (an old chat's job text, a stale page) is the same thread in one lookup (resolve).

Standalone (the standard library and flags), so the hooks carry a copy (plugin/hooks/threadid.py, made by
mac/build.sh)."""

from __future__ import annotations

import json, os, re

import flags  # the data folder, found the way the hooks find it
import own  # its own files, never recorded

HEX_DIGITS = 16  # 64 random bits: a clash among a person's threads is never expected (birthday bound ~4 billion)
# \Z, not $: $ also matches before a last newline, so an ID with one after it read as minted (and named a second file)
MINTED = re.compile(r"^[a-z0-9][a-z0-9-]*/[0-9a-f]{%d}\Z" % HEX_DIGITS)
MAP_FILE = "thread-ids.json"  # {"version": n, "done": bool, "map": {old id: new id}} (migrate_ids.py writes it)


def mint(project_slug: str) -> str:
    """A new thread's ID in the project with this slug: random, never from a name."""
    import secrets  # here, not at the top: a hook that mints nothing never pays its import

    return f"{project_slug}/{secrets.token_hex(HEX_DIGITS // 2)}"


def minted(tid: object) -> bool:
    """Whether tid is an ID made by mint (not a name-made one from before 15 Oct, or anything else)."""
    return isinstance(tid, str) and MINTED.match(tid) is not None


# The line Have Claude test's chat ends its first prompt with (testrun.prompt): the threads it tests, by ID. The prompt
# hook keeps them for the chat, which then has no task of its own and starts no thread (25 Oct: one test chat named
# "Test the In review threads' checks on their own branches" as a thread, and it sat in the finished bar as work)
RUN = "Shabash test run: "


def run_line(tids: list[str]) -> str:
    return RUN + " ".join(tids)


def run_in(prompt: object) -> list[str]:
    """The thread IDs on a prompt's last line when that line is run_line's, each one mint made; [] otherwise."""
    lines = [x for x in str(prompt or "").splitlines() if x.strip()]
    last = lines[-1].strip() if lines else ""
    return [t for t in last[len(RUN) :].split() if minted(t)] if last.startswith(RUN) else []


# The line a PR's description carried its thread's ID in, hidden on GitHub (an HTML comment), written when the PR opened
# (Robin, 20 Oct: "when a PR is created, it needs to be created with the thread's id hash"; #147 was filed under the
# chat's previous task). Since 6 Nov none is written: a PR is stamped by its number (prmarks), and the line is read only
# to find a PR opened before then
PR_LINE = re.compile(r"<!--\s*shabash-thread:\s*(\S+?)\s*-->")


def pr_line(tid: str) -> str:
    return f"<!-- shabash-thread: {tid} -->"


def in_pr(body: object) -> str | None:
    """The thread ID a PR's description carries (pr_line), resolved when it's an old one; None when it carries none,
    or more than one different ID (a description pasted from another PR's: which is meant can't be told)."""
    ids = {resolve(m) for m in PR_LINE.findall(str(body or ""))}
    return ids.pop() if len(ids) == 1 else None


def project_slug(tid: object) -> str | None:
    """The slug of the project a thread was born in: the part of its ID before the slash, set when it was minted."""
    return tid.split("/", 1)[0] if isinstance(tid, str) and "/" in tid else None


_READ: dict[str, tuple[tuple[int, int], object]] = {}  # path -> (its mtime_ns and size, what it held): 2 files
# the map as old_to_new and old_ids use it, made once per read of the file: (what the file held, {old: new}, {new: [old]})
_MAP: list[tuple[object, dict[str, str], dict[str, list[str]]]] = []


def _json_once(p: str) -> object:
    """A JSON file's contents in the data folder (map_path, marks-ids.json), read again only when it changes (the hooks ask several times a prompt); None when it
    isn't there or doesn't read."""
    try:
        st = own.stat(p)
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
    """({old ID: new ID}, {new ID: its old IDs}), made again only when the map file changes: resolve runs once per mark
    and per commit stamp."""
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
    return os.path.join(flags.home(), MAP_FILE)


def old_to_new() -> dict[str, str]:
    """{old ID: new ID} for every thread the migration gave a random ID; {} before it ran, while it runs (until then
    the files still hold the old IDs, and the hooks go on writing them, to be rewritten), or when the file doesn't
    read (then nothing resolves, and migrate_ids logs why). Read again only when the file changes."""
    return _maps()[0]


def given(sid: str, home: str | None = None) -> dict[str, str]:
    """{a mark's time in ms: the thread ID Shabash gave it after it was made} for one chat (marks-ids.json,
    marks.give_ids): for a mark from before the hook kept IDs, which the hook reads from the chat's file as it is."""
    d = _json_once(os.path.join(home or flags.home(), "marks-ids.json"))
    per = d.get(sid) if isinstance(d, dict) else None
    return {str(k): v for k, v in per.items() if isinstance(v, str) and v} if isinstance(per, dict) else {}


def old_ids(tid: str) -> list[str]:
    """The IDs this thread had before the migration (one, at most, unless two names were one thread): for a record
    kept off this Mac under the old one (a thread shared with the team)."""
    return list(_maps()[1].get(tid, ()))


def resolve(tid: object) -> str | None:
    """The thread's ID now: an old ID's replacement, else the ID as given (None, and anything not a string, is None)."""
    return resolve_id(tid) if isinstance(tid, str) else None


def resolve_id(tid: str) -> str:
    """resolve for an ID that's text: its replacement, else itself."""
    return old_to_new().get(tid, tid)
