"""The files each session edits, kept so two sessions that edit one file in one repo are each told so.

A write the person can see and turn off in Settings → Access (playbook/security-review.md): one list of the files each
session edits, in Shabash's own folder. It's one file a session, ~/.shabash/edited/<session>.jsonl (0600, its folder
0700), with a line for each file the session's hook first saw it edit:

  {"repo": the repo's shared git folder, "path": the file's path inside the repo, "at": when}

and a line for each such file its agent was told another session edits too, so it's told once:

  {"told": the other session's ID, "repo": ..., "path": ...}

A file is the same file in two sessions when its repo's shared git folder (git's common dir) and its path inside the
repo are the same, so the worktrees of one repo count as one repo. Sessions are matched by ID alone. The hook writes
only what its agent's event carried (agentio.written) and where git's own files put it (gitplace, no git run), only in
a folder the person chose, and never a file everyone edits (EVERYONE_EDITS: a lockfile says nothing about two
sessions' work).

The list goes by the event that ends it, never on a timer:
  - the session ends (session_end): its file goes, unless it's on a task, whose edits stay until the task is Done;
  - a build of the page (work.py, mark_same_files): the file of a session whose window is closed and that has no open
    task goes, its task Done or archived;
  - the person turns Same-file warnings off in Settings → Access (turn_off): the folder goes, and nothing is kept
    while it's off (is_on).

  record_edits(home, sid, edits)      add the files a step edited, returning the session's records as they are now
  read_all(home)                      every session's edits, by session ID
  find_overlaps(edits, sid, active)   each other session that edits one of sid's files, with those files
  mark_told(home, sid, lines, both)   mark the agent as told of the overlaps it wasn't told before, and return those
  forget_session(home, sid)           the session's file
  keep_only(home, active)             the files of the sessions given, the rest removed
  turn_off(home)                      every file, and the folder

Standard library and the hooks' shared modules only: the hooks carry a byte copy of this file.
"""

from __future__ import annotations

import json, os
import base, flags, own

from typing import NamedTuple  # the hooks that load this module have loaded typing already (gitplace)

TYPE_CHECKING = False  # true only for a type checker: the import below is for hints
if TYPE_CHECKING:
    from collections.abc import Iterable


class Edit(NamedTuple):
    """A file a session edited: its repo's shared git folder, and its path inside the repo."""

    repo: str
    path: str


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


def record_edits(home: str, sid: str, edits: Iterable[Edit]) -> list[dict[str, object]]:
    """Add the files a step edited to the session's list, and return its records with them.

    Each file is added once. Nothing is kept while the person has the list off (is_on). Raises OSError, as base.append_log_bytes does."""
    p = path_of(home, sid)
    if not p or not is_on(home):
        return []
    lines = _lines(p)
    had = set(_edits(lines))
    new = [x for x in dict.fromkeys(edits) if x not in had and os.path.basename(x.path) not in EVERYONE_EDITS]
    if new:
        at = base.format_local_time()
        added: list[dict[str, object]] = [{"repo": x.repo, "path": x.path, "at": at} for x in new]
        _append(p, added)
        lines += added
    return lines


def _append(p: str, records: list[dict[str, object]]) -> None:
    """Add records to a session's file in one write."""
    base.append_log_bytes(p, "".join(json.dumps(x) + "\n" for x in records).encode())


def read_all(home: str) -> dict[str, list[Edit]]:
    """Return every session's edits, by session ID: none while the list is off, or before any was kept."""
    folder = os.path.join(home, FOLDER)
    if not is_on(home) or not own.is_folder(folder):
        return {}
    out = {}
    for name in sorted(own.list_folder(folder)):
        if name.endswith(".jsonl"):
            got = _edits(_lines(os.path.join(folder, name)))
            if got:
                out[name[: -len(".jsonl")]] = got
    return out


def find_overlaps(edits: dict[str, list[Edit]], sid: str, active: Iterable[str]) -> dict[str, list[Edit]]:
    """Return each other active session that edits one of sid's files, with those files, in sid's order."""
    mine = edits.get(sid) or []
    out: dict[str, list[Edit]] = {}
    for other in sorted(set(active) - {sid}):
        theirs = set(edits.get(other) or ())
        both = [x for x in mine if x in theirs]
        if both:
            out[other] = both
    return out


def mark_told(
    home: str, sid: str, lines: list[dict[str, object]], overlaps: dict[str, list[Edit]]
) -> dict[str, list[Edit]]:
    """Mark sid's agent as told of each overlap it wasn't told of before, and return those.

    lines: sid's records (record_edits), which say what it was told, so its list is read once and added to once
    however many files two sessions share. Raises OSError, as base.append_log_bytes does."""
    p = path_of(home, sid)
    told = {(x.get("told"), x.get("repo"), x.get("path")) for x in lines if "told" in x}
    new = {other: [x for x in both if (other, x.repo, x.path) not in told] for other, both in overlaps.items()}
    new = {other: both for other, both in new.items() if both}
    if not p or not new:
        return {}
    _append(p, [{"told": other, "repo": x.repo, "path": x.path} for other, both in new.items() for x in both])
    return new


def forget_session(home: str, sid: str) -> None:
    """Remove a session's list. Raises OSError for a file that's there and can't go."""
    p = path_of(home, sid)
    if p:
        base.remove_if_there(p)


def keep_only(home: str, active: Iterable[str]) -> None:
    """Remove the list of every session not in active. Raises OSError for a file that's there and can't go."""
    folder = os.path.join(home, FOLDER)
    if not own.is_folder(folder):
        return
    keep = {f"{sid}.jsonl" for sid in active}
    for name in own.list_folder(folder):
        if name.endswith(".jsonl") and name not in keep:
            base.remove_if_there(os.path.join(folder, name))


def turn_off(home: str) -> None:
    """Remove every session's list and the folder that holds them. Raises OSError for one that can't go."""
    folder = os.path.join(home, FOLDER)
    keep_only(home, ())
    if own.is_folder(folder):  # never made when nothing was ever kept
        os.rmdir(folder)
