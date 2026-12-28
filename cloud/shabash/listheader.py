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
    as_shown,
    line_in_place,
    repo_list,
    short_of,
)

TYPE_CHECKING = False  # typing.TYPE_CHECKING without importing typing (a hook's start-up time); mypy reads it as True

if TYPE_CHECKING:
    from typing import Callable, Literal

    from records_carried import ListFile, ListHead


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


def names_company(c: ListHead, name: object) -> bool:
    """Whether naming this company would leave the list as it is.

    It would when the list is put away, or there's no name or the same one: set_company then writes nothing."""
    name = _name_kept(name)
    return c["archived"] or not name or c["company"] == name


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
        if now.get("route") not in ("", None, route):
            return c  # its branch base is fixed; changed scope starts a follow-up task

        reason.encode()  # words from a request that aren't text raise here, with nothing written

        def put(text: str) -> list[tuple[int, int, str]]:
            at, scope_at = _find_line(text, ROUTE), _find_line(text, SCOPE)
            if not at:
                return [_under_title(text, f"Route: {route}" + (f"\nScope: {reason}" if reason else ""))]
            edits = [line_in_place(text, at, f"Route: {route}")]
            if reason:
                line = f"Scope: {reason}"
                edits.append(line_in_place(text, scope_at, line) if scope_at else _line_after(text, at[1], line))
            return edits

        listindex.edit_file(c["path"], now["text"], put)
        return listread.read_file(c["path"])


def _find_line(text: str, pattern: re.Pattern[str]) -> tuple[int, int] | None:
    """Return where the first line pattern finds starts and ends, its line ending not counted, or None.

    A line starts after a newline alone, as it does for the patterns when a list is read. It ends at the first line
    break of any kind, as it does for the steps (checklist_text.each_line): what follows a line separator in it can be
    a step."""
    lines = re.finditer(r"(?m)^.*$", text)
    m = next((m for m in lines if pattern.match(as_shown(m.group()))), None)
    if not m:
        return None
    first, rest = m.group().splitlines()[0], m.group().splitlines()[1:]
    return m.start(), m.start() + len(first) if rest else m.end()


def _under_title(text: str, line: str) -> tuple[int, int, str]:
    """Return the edit that puts a new header line under the list's title, or at the top when it has none."""
    title = re.search(r"(?m)^# .*$", text)
    return _line_after(text, title.end(), line) if title else (0, 0, line + "\n")


def _line_after(text: str, end: int, line: str) -> tuple[int, int, str]:
    """Return the edit that puts a new line after the one that ends here, which keeps its own line ending."""
    return (end + 1, end + 1, line + "\n") if end < len(text) else (end, end, "\n" + line)


def _set_name_line(
    c: ListFile | None, name: object, key: Literal["owner", "company"], pattern: re.Pattern[str], label: str
) -> ListFile | None:
    """Write one of the list's name lines, and return the list as read again.

    Write the list's `<label>: <name>` line, and return the list as read again.

    The name is plain text, at most 60 characters. With no list, a list put away, an empty name or the one the list's
    key already holds, the list comes back unchanged and nothing is written.
    """
    name = _name_kept(name)
    if not c or not name:
        return c
    return header_line(c, pattern, lambda now: f"{label}: " + name if now.get(key) != name else False)


def _name_kept(name: object) -> str:
    return base.make_plain_line(name)[:60]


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
        (line or "").encode()  # words from a request that aren't text raise here, with nothing written

        def put(text: str) -> list[tuple[int, int, str]]:
            at = _find_line(text, pattern)
            if line is None:
                return [(at[0], min(at[1] + 1, len(text)), "")] if at else []
            return [line_in_place(text, at, line) if at else _under_title(text, line)]

        listindex.edit_file(c["path"], now["text"], put)
        return listread.read_file(c["path"])


def _now(c: ListFile) -> ListFile:
    """Return the list read again inside its lock.

    When the list has gone since, it's c as the caller read it."""
    return listread.read_file(c["path"]) or c
