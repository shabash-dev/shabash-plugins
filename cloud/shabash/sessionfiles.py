"""The files each session edits, kept so two sessions that edit one file in one repo are each told so.

A write the person can see and turn off in Settings → Access (playbook/security-review.md): one list of the files each
session edits, in Shabash's own folder. It's one file a session, ~/.shabash/edited/<session>.jsonl (0600, its folder
0700), with a line for each file the session's hook first saw it edit:

  {"repo": the repo's shared git folder, "path": the file's path inside the repo, "at": when}

and a line for each such file its agent was told another session edits too, so it's told once:

  {"told": the other session's ID, "repo": ..., "path": ...}

and at most one an hour saying when it last edited any file:

  {"last": seconds since 1970}

A file is the same file in two sessions when its repo's shared git folder (git's common dir) and its path inside the
repo are the same, so the worktrees of one repo count as one repo. Sessions are matched by ID alone. The hook writes
only what its agent's event carried (agentio.written) and where git's own files put it (gitplace, no git run), only in
a folder the person chose, and never a file everyone edits (EVERYONE_EDITS: a lockfile says nothing about two
sessions' work).

The list goes at a build of the page (work.py, mark_same_files), or when the person turns it off:
  - a session with a thread whose row isn't Done keeps its file, its window open or not (can_conflict);
  - any other's goes a day after its last edit (levers.SAME_FILE_KEPT_DAYS), a thread with no row's too. Its window closing says nothing, since the
    edits it left in the folder can still conflict. One whose threads all show Done warns nobody meanwhile;
  - the person turns Same-file warnings off in Settings → Access (turn_off): the folder goes, and nothing is kept
    while it's off (is_on).

  record_edits(home, sid, edits)      add the files a step edited, returning the session's records as they are now
  read_all(home)                      every session's edits, by session ID
  find_overlaps(edits, sid, active)   each other session that edits one of sid's files, with those files
  can_conflict(threads, done, lately) whether a session's edits can still conflict with another's
  find_untold(lines, overlaps)        the overlaps a session's agent wasn't told of yet
  mark_told(home, sid, new)           mark the agent as told of those
  forget_sessions(home, sids)         remove the files of the sessions given
  turn_off(home)                      every file, and the folder

Standard library and the hooks' shared modules only: the hooks carry a byte copy of this file.
"""

from __future__ import annotations

import json, os, time
import base, flags, levers, own

from typing import NamedTuple  # the hooks that load this module have loaded typing already (gitplace)

TYPE_CHECKING = False  # true only for a type checker: the import below is for hints
if TYPE_CHECKING:
    from collections.abc import Collection, Iterable, Mapping


class Edit(NamedTuple):
    """A file a session edited: its repo's shared git folder, and its path inside the repo."""

    repo: str
    path: str


class SessionEdits(NamedTuple):
    """The files a session edited, and whether it edited lately.

    files: empty when its list says only what its agent was told. lately: its last edit is within the time a list
    with no unfinished thread is kept (levers.SAME_FILE_KEPT_DAYS)."""

    files: list[Edit]
    lately: bool


# files everyone touches, by name: two sessions or two PRs that share one say nothing about overlapping work
EVERYONE_EDITS = frozenset(
    {
        "package.json",
        "package-lock.json",
        "yarn.lock",
        "pnpm-lock.yaml",
        "bun.lockb",
        "Cargo.lock",
        "go.sum",
        "go.mod",
        "poetry.lock",
        "uv.lock",
        "Gemfile.lock",
        "Pipfile.lock",
        "requirements.txt",
        "CHANGELOG.md",
        ".gitignore",
    }
)
FOLDER = "edited"  # in the data home: one file a session
SWITCH = "same_file"  # the person's switch in Settings → Access, on unless turned off (flags.person_on)


def is_on(data: str | None = None) -> bool:
    """Say whether the person keeps the list, as Same-file warnings in Settings → Access says.

    On unless they turned it off."""
    return flags.person_on(SWITCH, data)


def path_of(home: str, sid: str) -> str | None:
    """Return the file a session's edits are kept in, or None for no usable session ID.

    It's own.session_file's, in FOLDER."""
    return own.session_file(home, FOLDER, sid)


def _lines(p: str) -> list[dict[str, object]]:
    """Return a session file's records, skipping a line cut off mid-write; none when the file isn't there."""
    try:
        raw = own.read_lines(p)
    except FileNotFoundError:
        return []
    out = []
    for line in raw:
        try:
            got = json.loads(line)
        except ValueError:
            continue  # a line cut off mid-write: the next edit of that file adds it again
        if isinstance(got, dict):
            out.append(got)
    return out


def _edits(lines: Iterable[dict[str, object]]) -> list[Edit]:
    """Return the edits a session's records name, each once, in the order they came."""
    out: dict[Edit, None] = {}
    for x in lines:
        repo, path = x.get("repo"), x.get("path")
        if "told" not in x and isinstance(repo, str) and isinstance(path, str):
            out[Edit(repo, path)] = None
    return list(out)


def _last_edit(lines: Iterable[dict[str, object]]) -> float:
    """Return when a session last edited a file, to the hour.

    In seconds since 1970; 0 when its records don't say."""
    return max((float(t) for x in lines if isinstance(t := x.get("last"), (int, float))), default=0.0)


def record_edits(home: str, sid: str, edits: Iterable[Edit]) -> list[dict[str, object]]:
    """Add the files a step edited to the session's list, and return its records with them.

    Each file is added once, and the time of the last edit once an hour. Nothing is kept while the person has
    the list off (is_on). Raises OSError, as base.append_log_bytes does."""
    p = path_of(home, sid)
    if not p or not is_on(home):
        return []
    lines = _lines(p)
    had = set(_edits(lines))
    new = [x for x in dict.fromkeys(edits) if x not in had and os.path.basename(x.path) not in EVERYONE_EDITS]
    at, now = base.format_local_time(), time.time()
    added: list[dict[str, object]] = [{"repo": x.repo, "path": x.path, "at": at} for x in new]
    if (had or new) and now - _last_edit(lines) >= levers.SAME_FILE_LAST_SECONDS:
        added.append({"last": int(now)})
    if added:
        _append(p, added)
        lines += added
    return lines


def _append(p: str, records: list[dict[str, object]]) -> None:
    """Add records to a session's file in one write."""
    base.append_log_bytes(p, "".join(json.dumps(x) + "\n" for x in records).encode())


def read_all(home: str) -> dict[str, SessionEdits]:
    """Return every session's edits, by session ID: none while the list is off, or before any was kept."""
    folder = os.path.join(home, FOLDER)
    if not is_on(home) or not own.is_folder(folder):
        return {}
    out = {}
    since = time.time() - levers.SAME_FILE_KEPT_DAYS * 86400
    for name in sorted(own.list_folder(folder)):
        if name.endswith(".jsonl"):
            lines = _lines(os.path.join(folder, name))
            out[name[: -len(".jsonl")]] = SessionEdits(_edits(lines), _last_edit(lines) > since)
    return out


def find_overlaps(edits: dict[str, SessionEdits], sid: str, active: Iterable[str]) -> dict[str, list[Edit]]:
    """Return each other active session that edits one of sid's files, with those files, in sid's order."""
    mine = edits[sid].files if sid in edits else []
    out: dict[str, list[Edit]] = {}
    for other in sorted(set(active) - {sid}):
        theirs = set(edits[other].files) if other in edits else set()
        both = [x for x in mine if x in theirs]
        if both:
            out[other] = both
    return out


def find_untold(lines: list[dict[str, object]], overlaps: dict[str, list[Edit]]) -> dict[str, list[Edit]]:
    """Return the overlaps a session's agent wasn't told of yet.

    lines: the session's own records, as record_edits returns them."""
    told = {tuple(base.maybe_text(x.get(k)) for k in ("told", "repo", "path")) for x in lines if "told" in x}
    new = {other: [x for x in both if (other, x.repo, x.path) not in told] for other, both in overlaps.items()}
    return {other: both for other, both in new.items() if both}


def mark_told(home: str, sid: str, new: dict[str, list[Edit]]) -> None:
    """Mark sid's agent as told of each overlap given, in one write however many files two sessions share.

    Raises OSError, as base.append_log_bytes does."""
    p = path_of(home, sid)
    if p and new:
        _append(p, [{"told": other, "repo": x.repo, "path": x.path} for other, both in new.items() for x in both])


def can_conflict(threads: Collection[str | None], done: Mapping[str, bool], lately: bool) -> bool:
    """Whether a session's edits can still conflict with another's.

    The page and the agent's note both ask this. threads: those it took up, by ID, None for one with no ID. done:
    whether each thread's row is Done (nextmove.find_done). While a thread's row isn't Done, yes. A thread with no row, or a session on no thread,
    counts while its last edit is under a day old (SessionEdits.lately)."""
    return any(lately if (over := done.get(t or "")) is None else not over for t in threads or (None,))


def forget_sessions(home: str, sids: Iterable[str]) -> None:
    """Remove the lists of the sessions given. Raises OSError for a file that's there and can't go."""
    for sid in sids:
        p = path_of(home, sid)
        if p:
            base.remove_if_there(p)


def turn_off(home: str) -> None:
    """Remove every session's list and the folder that holds them. Raises OSError for one that can't go."""
    folder = os.path.join(home, FOLDER)
    if not own.is_folder(folder):  # never made when nothing was ever kept
        return
    for name in own.list_folder(folder):
        if name.endswith(".jsonl"):
            base.remove_if_there(os.path.join(folder, name))
    os.rmdir(folder)
