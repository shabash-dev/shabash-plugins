"""Read the projects, repos and starting folders the app's last build saved.

The hooks find a session's folder from them (chat_place.py). It imports none of the hooks' other modules, so any of
them can ask it.
"""

from __future__ import annotations

import json, os
import base, own  # copies of the engine's

TYPE_CHECKING = False  # never true when it runs; mypy reads it as True
if TYPE_CHECKING:
    from typing_extensions import TypeGuard  # typing's own from 3.10

    from records_setup import PlaceRepo, PlaceStart
    from records_thread import Project


# this run's projects, by the data folder: (data.json's and hooks-projects.json's identity then, the projects read). A
# hook asks where a chat is several times in one run (7 on a Stop): the files are parsed again only when either changed
_PROJECTS: dict[str, tuple[tuple[tuple[int, int, int], tuple[int, int, int] | None], list[Project]]] = {}


def _stamp(p: str) -> tuple[int, int, int] | None:
    """Return a file's modified time, size and inode, or None when it can't be looked at.

    None too when it isn't there.
    """
    try:
        st = own.read_stat(p)
    except OSError:
        return None
    return st.st_mtime_ns, st.st_size, st.st_ino


def data_projects(home: str) -> list[Project]:
    """Return the projects the app last built, none when its data has none.

    They're data.json's. Raises what reading it raises: each caller decides what a missing or unreadable
    file means.

    From build's copy without the sessions (hooks-projects.json, build.save_hooks_index) when it was made from the
    data.json on disk: the same projects, without parsing a long history on every prompt; else data.json itself. Read
    once a run while neither file changes (_PROJECTS); the callers only read what it gives.
    """
    data = _stamp(os.path.join(home, "data.json"))
    key = (data, _stamp(os.path.join(home, "hooks-projects.json"))) if data else None
    kept = _PROJECTS.get(home)
    if key and kept and kept[0] == key:
        return kept[1]
    got = _read_projects(home)
    if key:
        _PROJECTS[home] = (key, got)
    return got


def _read_projects(home: str) -> list[Project]:
    """Read the projects from disk, from the small copy when it matches the app's data, else from the data.

    It's data_projects' read of the files themselves.
    """
    try:
        st = own.read_stat(os.path.join(home, "data.json"))
        with own.open_text(os.path.join(home, "hooks-projects.json")) as fh:
            idx: object = json.load(fh)
        projects = idx.get("projects") if isinstance(idx, dict) else None
        if (
            isinstance(idx, dict)
            and idx.get("data") == [st.st_mtime_ns, st.st_size, st.st_ino]
            and isinstance(projects, list)
        ):
            return projects
    except (FileNotFoundError, ValueError):  # no copy, or none for this data.json: data.json is read, raising its own
        pass
    except OSError:
        base.log_failure("chat_place.read_projects")  # anything else is a failure, said; the same fallback follows
    with own.open_text(os.path.join(home, "data.json")) as fh:
        built: object = json.load(fh)
    projects = built.get("projects") if isinstance(built, dict) else None
    return projects if isinstance(projects, list) else []


def read_places(home: str) -> tuple[list[object], list[object]] | None:
    """Read the starting folders and repos the last build listed, or None when there's no list to read.

    It's (the starts, the repos) of places.json as the build wrote it, each [] when it has none; None before
    one was written or when it doesn't read as a record.
    """
    d = own.read_dict(os.path.join(home, "places.json"))
    if d is None:  # no places.json yet (no build since the switch came), or one that doesn't read: nothing known
        return None
    starts, repos = d.get("starts"), d.get("repos")
    return (starts if isinstance(starts, list) else []), (repos if isinstance(repos, list) else [])


def places_repos(home: str) -> list[PlaceRepo]:
    """List every repo the last build found, none when there's no list to read.

    They're places.json's.
    """
    d = read_places(home)
    return [r for r in d[1] if is_repo(r)] if d else []


def is_start(s: object) -> TypeGuard[PlaceStart]:
    """Whether a value is a starting folder as the build writes it: a record.

    places.starts_of writes them.
    """
    return isinstance(s, dict)


def is_repo(r: object) -> TypeGuard[PlaceRepo]:
    """Whether a value is a repo as the build writes it: a record whose folder is named by text.

    places.repo_record writes them.

    One whose path isn't names no folder: it's left out, as one with no path was.
    """
    return isinstance(r, dict) and isinstance(r.get("path"), str) and bool(r["path"])
