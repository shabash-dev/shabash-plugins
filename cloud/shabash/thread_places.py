"""Say where each of a repo's threads is: its branch, worktree, PRs and sessions.

A repo's orchestrator asks it through the helper's `threads` (shabash_mcp.py), so it can pick up a thread whose session
is closed. Everything is matched by an ID or name Shabash saved as it happened, never by a thread's words: the sessions
are the ones the thread's own log and the hooks' store name, the branch is the one its commits are on, and a worktree is
the folder git says has that branch checked out.

  list_open(project)                      every open thread of the repo's, most recently active first
  describe_threads(home, project, selected, after)  the threads of the sessions selected, a line each, with all of the above: a page at a time
"""

from __future__ import annotations

import sys
import chat_place, levers, listindex, note_text, threadid, threadstore, work_note

TYPE_CHECKING = False  # the hooks never load typing: these names are for the type checker
if TYPE_CHECKING:
    from typing import Tuple

    from records_thread import Project

    Offered = Tuple[str, str, int, int]  # a thread's ID, name, steps done and steps, as work_note.offers gives them

GIT_SECONDS = 5  # `git worktree list` reads the repo's own files: a repo with hundreds answers well within it


def _branches(home: str, project: Project, tid: str) -> list[str]:
    """Return a thread's branches: the one its commits are on, then any other Shabash linked to it."""
    own = threadstore.read_thread(home, tid).get("branch")
    linked = listindex.branches_of_thread(project["key"], tid)
    return list(dict.fromkeys(b for b in [own, *linked] if b))


def _worktrees(project: Project) -> tuple[dict[str, str], bool]:
    """Return each checked-out branch's folder in a repo, and whether git answered.

    It answered when it did for every folder of the repo's."""
    found = [chat_place.worktrees(root, GIT_SECONDS) for root in project.get("paths") or []]
    return {b: folder for listed in found for folder, b in listed or [] if b}, None not in found


def list_open(project: Project) -> list[Offered]:
    """List every open thread of the repo's, most recently active first.

    A new chat is offered only the first few."""
    return [x[1:] for x in work_note.timed_offers(project, sys.maxsize)]


def describe_threads(home: str, project: Project, selected: list[str], after: str = "") -> str:
    """Say where each thread of the sessions selected is, a line each.

    The most recently active open ones, then those just finished.

    after: the ID of the last open thread on the page before, for the next page of open ones. ValueError when it's not
    an open thread's. A thread with a part Shabash saved nothing for says so, so it's never taken for one left out."""
    opened = list_open(project)
    finished = [x[1:] for x in work_note.timed_offers(project, sys.maxsize, True)]
    links = threadstore.link_sessions(home, [x[0] for x in opened + finished])
    theirs = {tid for tid, sids in links.items() if not set(selected).isdisjoint(sids)}
    without = "" if after else _threadless(links, selected)
    listed = [x for x in opened if x[0] in theirs]
    start = 0
    if after:
        tid = threadid.resolve_any_id(after)
        start = next((i + 1 for i, x in enumerate(listed) if x[0] == tid), 0)
        if not start:
            raise ValueError("after must be the ID of an open thread `threads` listed")
    page = listed[start : start + levers.OFFER_LISTED_TASKS]
    left = len(listed) - start - len(page)
    ended = [] if after else [x for x in finished if x[0] in theirs][: levers.OFFER_FINISHED_TASKS]
    if not page and not ended:
        return "They have no more open threads." if after else "The selected sessions have no threads saved." + without
    folders, answered = _worktrees(project)
    lines = [_describe(home, project, x, links[x[0]], folders, answered) for x in page + ended]
    said = "Threads, most recently active first:\n" + "\n".join(lines)
    if not answered:
        said += "\nGit didn't list this repo's worktrees, so a branch may have one not shown."
    said += without
    if left:
        said += (
            f"\n{left} more open, less recently active: call `threads` with `after` `{page[-1][0]}` for the next ones."
        )
    return said


def _threadless(links: dict[str, list[str]], selected: list[str]) -> str:
    """Name the selected sessions with no thread of the repo's, or "" when each has one.

    links: threadstore.link_sessions' answer."""
    linked = {s for sids in links.values() for s in sids}
    without = [s for s in selected if s not in linked]
    return f"\nSelected, with no thread saved: {', '.join(f'`{s}`' for s in without)}." if without else ""


def _describe(
    home: str, project: Project, x: Offered, sessions: list[str], folders: dict[str, str], answered: bool
) -> str:
    """Say one thread's line, with its linked sessions. folders and answered are _worktrees' answer."""
    tid, name, done, total = x
    branches = []
    for b in _branches(home, project, tid):
        where = f" in `{note_text.fence(folders[b])}`" if b in folders else " with no worktree" if answered else ""
        branches.append(f"`{note_text.fence(b)}`{where}")
    prs = [
        f"#{n}" + (f" in `{repo}`" if repo and repo != project["key"] else "")
        for n, repo in threadstore.list_prs(home, tid)
    ]
    told = sessions[-levers.THREAD_SESSIONS_AT_MOST :]
    cut = f" (the latest {len(told)} of {len(sessions)})" if len(told) < len(sessions) else ""
    return (
        f"- {note_text.fence_task_name(name)} (id `{tid}`, "
        f"{'finished' if total and done >= total else f'{done} of {total} done'}). "
        f"Branch: {', '.join(branches) or 'none saved'}. PR: {', '.join(prs) or 'none saved'}. "
        f"Sessions, oldest first{cut}: {', '.join(f'`{s}`' for s in told) or 'none saved'}."
    )
