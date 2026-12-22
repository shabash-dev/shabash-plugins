"""One log per session of its issues: what its agent suggested and what the person linked or declined.

Each is one line in ~/.shabash/chats/<repo>/<session id>.jsonl (trust rule 1: a suggested link holds only once you
confirm it). Only the person can read it, and it's never sent.

A chat is one session on one branch, so its issue is the chat's, never each thread's. A line is written when its event
happens, by the code that sees it: the helper's `name_issue` (an agent's suggestion), the app's Link, Not this and
Change (the person), and the read that finds an exact key in the chat's branch, a PR title or the person's own message
(Shabash). Lines are read whole, by the chat's ID; nothing here matches words.

  {"n": 2, "at": "2026-12-03T12:01:09", "by": "you", "kind": "linked", "keys": ["SHA-31"], "source": "you"}

  kind  suggested  keys (one or two) or project, why, pr: the agent's suggestion, `by` the agent (logshapes.name_agent)
        linked     keys and/or project, source: one of FROM: what the chat is on now, replacing what it was on
        declined   keys or project: the person's Not this, remembered for this chat for good
        unlinked   the person's Change to nothing: the chat is on no issue again

The lines are written with the thread log's own writer (threadlog.write_at: its lock, numbering, 0600 files and the
one safe way to open them), so the two logs can't differ in how they're kept. Standalone like threadlog, so the hooks
carry a copy (plugin/hooks/chatlog.py, made by mac/build.sh).
"""

from __future__ import annotations

import os, re

import base  # errors.log for a line that can't be written
import own  # Shabash's own folder, listed for the tally
import logshapes, threadlog  # the writer and the safe read both logs share
import levers

TYPE_CHECKING = False  # never true when it runs: the hooks carry this file and load no typing
if TYPE_CHECKING:
    from typing import List, Optional

    from typing_extensions import TypeGuard

    from records_chats import ChatIssues as Issues, ChatProject as Project, ChatSuggestion as Suggestion

    class Event(logshapes.Line, total=False):
        """One line of a chat's log: threadlog's n, at, by and kind, and the rest by its kind."""

        keys: List[str]  # suggested, linked, declined
        project: Optional[Project]  # suggested, linked, declined
        why: str  # suggested: one line, the agent's
        pr: Optional[int]  # suggested: the PR whose note asked; linked from a PR's title
        source: str  # linked: one of FROM


FOLDER = "chats"
KINDS = ("suggested", "linked", "declined", "unlinked")
FROM = ("you", "branch", "pr-title", "message")  # a Link press, or the exact key's place
SESSION = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{7,79}\Z")  # an agent's session ID: Claude Code's, Codex's, Cursor's
REPO = re.compile(r"^[a-z0-9][a-z0-9-]*\Z")  # a project's key, as a thread ID's first part (threadid.MINTED)


def find_log_path(home: str, repo: object, sid: object) -> str | None:
    """Where chat sid's log is, for the project repo; None for a repo or session ID that names no file."""
    if not (isinstance(repo, str) and REPO.match(repo) and isinstance(sid, str) and SESSION.match(sid)):
        return None
    return os.path.join(home, FOLDER, repo, sid + ".jsonl")


def _is_event(d: dict[str, object]) -> TypeGuard[Event]:
    return logshapes.is_line(d, KINDS)


def read_events(home: str, repo: object, sid: object) -> list[Event]:
    """List a session's issue events in the order written, or nothing for a session with none.

    Raises OSError as threadlog.read_events does.
    """
    p = find_log_path(home, repo, sid)
    return [d for d in threadlog.records_at(home, p) if _is_event(d)] if p else []


def _wrong(event: Event) -> str | None:
    """Name the field that stops an issue event being written, or None when it can be.

    Only the field's name is given, as _wrong in threadlog does.
    """
    kind = event.get("kind")
    first = logshapes.wrong_field(event, KINDS)
    if first:
        return first
    if kind != "unlinked" and not event.get("keys") and not event.get("project"):
        return "keys"
    if kind == "linked" and event.get("source") not in FROM:
        return "source"
    return None


def append_event(home: str, repo: object, sid: object, event: Event) -> int | None:
    """Write one event as the next line of a session's issue log, and return its number.

    The log is made with its first line. None for a chat whose IDs name no file. Raises OSError when it can't be
    written, ValueError naming the field of an event that can't be one.
    """
    wrong = _wrong(event)
    if wrong:
        raise ValueError(f"not a chat event: its `{wrong}`")
    p = find_log_path(home, repo, sid)
    wrote = None if p is None else threadlog.write_at(home, p, True, lambda _log: [event])
    return wrote[0] if wrote else None


def note_event(home: str, repo: object, sid: object, event: Event) -> int | None:
    """Write one event to a session's issue log, recording a failure instead of raising it.

    It's append_event, for a hook that goes on whatever happens: a line that can't be written is said in errors.log.
    """
    try:
        return append_event(home, repo, sid, event)
    except (OSError, ValueError):
        base.log_failure(f"chatlog.note {find_log_path(home, repo, sid)}")
        return None


def _ids(e: Event) -> list[str]:
    """An event's keys, and its project's ID: what a Not this declines."""
    project = e.get("project")
    return list(e.get("keys") or []) + ([project["id"]] if project and project.get("id") else [])


def build_issues(events: list[Event]) -> Issues:
    """Work out a session's issues from its events, taken in order.

    The last `linked` or `unlinked` says what it's on; a `suggested` after it waits until Link or Not this, minus what
    was declined; each `declined` stays for good.
    """
    out: Issues = {
        "keys": [],
        "project": None,
        "source": None,
        "suggested_by": None,
        "suggestion": None,
        "declined": [],
    }
    for e in events:
        kind = e["kind"]
        if kind in ("linked", "unlinked"):
            was = out["suggestion"]
            out["keys"] = list(e.get("keys") or [])
            out["project"] = e.get("project")
            out["source"] = e.get("source")
            out["suggested_by"] = was["by"] if was and e.get("source") == "you" else None
            out["suggestion"] = None
        elif kind == "declined":
            out["declined"] += [i for i in _ids(e) if i not in out["declined"]]
            out["suggestion"] = None
        elif kind == "suggested" and not is_on_issue(out):
            out["suggestion"] = _waiting(e, out["declined"])
    return out


def _waiting(e: Event, declined: list[str]) -> Suggestion | None:
    """Return an agent's suggestion as it waits for the person, or None when nothing of it is left.

    It's a `suggested` line without what they declined, and with a project only when no key is left.
    """
    keys = [k for k in e.get("keys") or [] if k not in declined]
    project = e.get("project")
    if keys or (project and project.get("id") not in declined):
        return {
            "keys": keys,
            "project": None if keys else project,
            "why": e.get("why") or "",
            "by": e["by"],
            "pr": e.get("pr"),
        }
    return None


def count_suggestions(events: list[Event]) -> tuple[int, int]:
    """Count the suggestions in one session's log, and how many the person turned down.

    The first is each `suggested`; the second is each Not this, and each Change by the person after they linked an
    agent's suggestion (to other keys or to nothing).
    """
    made = sum(1 for e in events if e["kind"] == "suggested")
    down, from_agent = 0, False
    waiting = False
    for e in events:
        kind = e["kind"]
        if kind == "suggested":
            waiting = True
        elif kind == "declined":
            down += 1
            waiting = False
        elif kind in ("linked", "unlinked") and e["by"] == "you":
            if from_agent:
                down += 1  # a Change after linking what the agent suggested
            from_agent, waiting = waiting and kind == "linked", False
    return made, down


def count_all_suggestions(home: str) -> tuple[int, int]:
    """Count the suggestions across every session's log, and how many the person turned down.

    A log that can't be read is said in errors.log and counts nothing.
    """
    top = os.path.join(home, FOLDER)
    made = down = 0
    if not own.is_folder(top):
        return 0, 0
    for repo in own.list_folder(top):
        if not REPO.match(repo):
            continue
        for name in own.list_folder(os.path.join(top, repo)):
            sid, ext = os.path.splitext(name)
            if ext != ".jsonl":
                continue  # its .lock
            try:
                m, d = count_suggestions(read_events(home, repo, sid))
            except OSError:
                base.log_failure(f"chatlog.tallies {find_log_path(home, repo, sid)}")
                continue
            made, down = made + m, down + d
    return made, down


def too_often(home: str) -> bool:
    """Whether the person turned down too many suggestions for agents to be asked for more.

    The fewest suggestions to judge by and the share turned down are in levers.
    """

    made, down = count_all_suggestions(home)
    return made >= levers.ISSUE_SUGGESTIONS_MIN and down > made * levers.ISSUE_TURNED_DOWN_AT_MOST


def is_on_issue(issues: Issues) -> bool:
    """Whether a session is on an issue or a project.

    When it is, no note asks its agent for a suggestion. After a Not this it isn't: the next PR's note asks again,
    without what was declined.
    """
    return bool(issues["keys"] or issues["project"])
