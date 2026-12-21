"""Set the lines at the top of a list.

Its repos, owner, company, short name, route and what it follows.
"""

from __future__ import annotations

import re
import base, kinds, levers, listindex, listread
from checklist_text import (
    CARRIES_ON,
    COMPANY,
    IGNORED,
    IGNORED_LINE,
    OWNER,
    REPOS,
    ROUTE,
    SCOPE,
    SHORT,
    repo_list,
    short_of,
)

TYPE_CHECKING = False  # typing.TYPE_CHECKING without importing typing (a hook's start-up time); mypy reads it as True

if TYPE_CHECKING:
    from typing import Callable, Literal

    from records_carried import ListFile


def add_repos(c: ListFile | None, names: object) -> ListFile | None:
    """Add these repos to the list's Repos line after the ones it names, and return the list read again.

    The line is made under the title when it has none, and names at most levers.REPOS_NAMED_MAX repos, as many as a
    read of it keeps: a name past them would be read as missing and written over by the next add. Nothing else in the
    file changes. With no list, a list put away, or no new names that fit, the list comes back unchanged and nothing
    is written."""
    if not c:
        return c

    def make(now: ListFile) -> str | Literal[False]:
        have = list(now.get("repos") or [])
        kept = repo_list(have + repo_list(names))  # the ones a read gives back
        return "Repos: " + ", ".join(kept) if kept != have else False

    return header_line(c, REPOS, make)


def set_follows(c: ListFile | None, tid: object) -> ListFile | None:
    """Write the list's line naming the thread it carries on from, and return the list as read again.

    The `Carries on:` line names the thread, open or merged, made under the title or put in place of the one it has.
    Nothing else in the file changes. The ID is kept to its allowed characters, at most 120. With no list, a list put
    away, an empty ID or the same one, the list comes back unchanged and nothing is written."""
    tid = re.sub(r"[^A-Za-z0-9/._:-]", "", str(tid or ""))[:120]
    if not c or not tid:
        return c
    return header_line(c, CARRIES_ON, lambda now: "Carries on: " + tid if now.get("follows") != tid else False)


def set_owner(c: ListFile | None, name: object) -> ListFile | None:
    """Write the list's Owner line, whose work it is, and return the list as read again.

    Made under the title or put in place of the one it has. With no list, a list put away, an empty name or the same
    one, the list comes back unchanged and nothing is written. The name is plain text, at most 60 characters."""
    return _set_name_line(c, name, "owner", OWNER, "Owner")


def set_ignored(c: ListFile | None, ignored: object) -> ListFile | None:
    """Add or remove the list's line saying its work changes only files git ignores, and return the list.

    The `Files: ignored by git` line is made under the title when Claude named the work as changing only files git
    ignores (its mark's `ignored`), or taken out when it named the work `not ignored` (ignored False): work that
    turned out to change a tracked file. Nothing else in the file changes. Returns the list as read again; with no
    list, a list put away, ignored that isn't True or False, or the line already as asked, the list comes back
    unchanged and nothing is written."""
    if not c or ignored not in (True, False):
        return c
    line = IGNORED_LINE if ignored else None
    return header_line(c, IGNORED, lambda now: line if bool(now.get("ignored")) is not ignored else False)


def set_company(c: ListFile | None, name: object) -> ListFile | None:
    """Write the list's Company line, which of the person's companies the work is in, and return the list.

    Made under the title or put in place of the one it has, and the list returned as read again. With no list, a list
    put away, an empty name or the same one, the list comes back unchanged and nothing is written. The name is plain
    text, at most 60 characters."""
    return _set_name_line(c, name, "company", COMPANY, "Company")


def set_short(c: ListFile | None, name: object) -> ListFile | None:
    """Write the list's Short line, the thread's name in a few words, and return the list as read again.

    As Claude wrote it, made under the title or put in place of the one it has, cut to levers.SHORT_NAME_CHARS. With
    no list, a list put away, an empty name or the same one, the list comes back unchanged and nothing is written."""

    name = base.make_plain_line(name)[: levers.SHORT_NAME_CHARS].strip()
    if not c or not name:
        return c

    # the Short line as the list holds it inside the lock; "" with none, never the same as a name, which isn't empty
    return header_line(c, SHORT, lambda now: False if short_of(now["text"]) == name else "Short: " + name)


def set_route(c: ListFile | None, route: object, scope: object = "") -> ListFile | None:
    """Save the task's route and scope on its list for resumed sessions, and return the list read again.

    The Route line, with a Scope line giving the reason when one is given, is made under the title, or the Route line
    and Scope line updated in place. A list whose Route line names a different route is left as it is, since its
    branch base is fixed: a changed scope starts a follow-up task. With no list, a list put away, or a route that
    isn't a task route, the list comes back unchanged and nothing is written. Raises OSError when the write fails."""
    if not c or not kinds.is_task_route(route):
        return c
    with listindex.lock_list(c["path"]):  # the list as it is now, inside the lock, not as c was read before it
        now = _now(c)
        if now.get("archived"):
            return now
        reason = base.make_plain_line(scope)[:240]
        lines = now["text"].splitlines()
        at = next((i for i, line in enumerate(lines) if ROUTE.match(line)), None)
        if at is None:
            title = next((i for i, line in enumerate(lines) if line.startswith("# ")), -1)
            lines[title + 1 : title + 1] = [f"Route: {route}"] + ([f"Scope: {reason}"] if reason else [])
        else:
            held = ROUTE.match(lines[at])
            if held and held.group(1).lower() != route:
                return c  # its branch base is fixed; changed scope starts a follow-up task
            lines[at] = f"Route: {route}"
            scope_at = next((i for i, line in enumerate(lines) if SCOPE.match(line)), None)
            if reason:
                if scope_at is None:
                    lines.insert(at + 1, f"Scope: {reason}")
                else:
                    lines[scope_at] = f"Scope: {reason}"
        listindex.write_file(c["path"], "\n".join(lines) + "\n")
        return listread.read_file(c["path"])


def _set_name_line(
    c: ListFile | None, name: object, key: Literal["owner", "company"], pattern: re.Pattern[str], label: str
) -> ListFile | None:
    """Write one of the list's name lines, and return the list as read again.

    Write the list's `<label>: <name>` line, and return the list as read again.

    The name is plain text, at most 60 characters. With no list, a list put away, an empty name or the one the list's
    key already holds, the list comes back unchanged and nothing is written.
    """
    name = base.make_plain_line(name)[:60]
    if not c or not name:
        return c
    return header_line(c, pattern, lambda now: f"{label}: " + name if now.get(key) != name else False)


def header_line(
    c: ListFile, pattern: re.Pattern[str], make: Callable[[ListFile], str | None | Literal[False]]
) -> ListFile | None:
    """Put a header line on the list in place of the one pattern finds, else under its title.

    make is given the list as it is now, read inside the list's lock, so a change another process made since c was
    read is kept: it returns the line to put, None to remove the one found, or False to leave the list as it is. The
    line is such as `Repos:` or `Carries on:`; with none found and no title, it goes at the top. A list put away by
    now, make's False, or None with none found, and the list comes back as it is now with nothing written. Nothing else
    in the file changes. Returns the list as read again. Raises OSError when the write fails."""
    with listindex.lock_list(c["path"]):  # the list as it is now, inside the lock, not as c was read before it
        now = _now(c)
        line = False if now.get("archived") else make(now)
        if line is False:
            return now
        lines = now["text"].splitlines()
        at = next((k for k, l in enumerate(lines) if pattern.match(l)), None)
        if line is None:
            if at is None:
                return now
            del lines[at]
        elif at is not None:
            lines[at] = line
        else:
            title = next((k for k, l in enumerate(lines) if l.startswith("# ")), -1)
            lines.insert(title + 1, line)
        listindex.write_file(c["path"], "\n".join(lines) + "\n")
        return listread.read_file(c["path"])


def _now(c: ListFile) -> ListFile:
    """Return the list read again inside its lock.

    When the list has gone since, it's c as the caller read it."""
    return listread.read_file(c["path"]) or c
