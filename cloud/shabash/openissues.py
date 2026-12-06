"""The person's open issues as a chat's suggestion is asked from (Robin, 3 Dec: suggested links, rule 3): each one's
key, title, project, whether it's theirs, and for a GitHub issue its repo, in ~/.shabash/open-issues.json.

The engine writes the file each time it reads the trackers' files (build.py: linear.json, jira.json,
github_issues.json and the files of ~/.shabash/trackers, already merged there), so the hook that asks an agent for a
suggestion (issuenote.py) reads one small file and never a tracker. Nothing here reaches a tracker or the network.

Standalone (the standard library, base and own), so the hooks carry a copy (plugin/hooks/openissues.py, made by
mac/build.sh)."""

from __future__ import annotations

import os, re

import base  # obj, listed, text
import own  # Shabash's own files

TYPE_CHECKING = False  # never true when it runs: the hooks carry this file and load no typing
if TYPE_CHECKING:
    from typing import Iterable, Optional, TypedDict

    from typing_extensions import TypeGuard

    from records import ChatProject as Project, TrackerIssue

    class OpenIssue(TypedDict):
        key: str  # ENG-123, PAY-7, owner/repo#12
        title: str
        project: Optional[Project]
        mine: bool  # assigned to the person
        repo: Optional[str]  # a GitHub issue's owner/repo; None for Linear, Jira and a tracker file's
        url: str  # its page at the tracker; "" when it gives none


FILE = "open-issues.json"
# an issue's key: a tracker's (SHA-31) or a GitHub issue's (owner/repo#12)
KEY = re.compile(r"[A-Za-z][A-Za-z0-9]{0,9}-[0-9]{1,7}|[A-Za-z0-9][A-Za-z0-9-]{0,38}/[A-Za-z0-9._-]{1,100}#[0-9]{1,7}")
# the lines Shabash's note has the agent write in a PR's description: "Fixes SHA-31 · Part of SHA-33"
SAID = re.compile(
    r"\b(?:Fixes|Part of) ((?:[A-Za-z][A-Za-z0-9]{0,9}-[0-9]{1,7}|[A-Za-z0-9][A-Za-z0-9-]{0,38}/[A-Za-z0-9._-]{1,100}#[0-9]{1,7})(?:, (?:[A-Za-z][A-Za-z0-9]{0,9}-[0-9]{1,7}|[A-Za-z0-9][A-Za-z0-9-]{0,38}/[A-Za-z0-9._-]{1,100}#[0-9]{1,7}))*)"
)  # KEY, then more after ", "
CLOSED = ("completed", "canceled")  # Linear's state types for work that's over; Jira's and GitHub's are mapped to them


def shaped(issues: Iterable[TrackerIssue]) -> dict[str, object]:
    """The file's contents from the engine's merged issues: the open ones, the person's first, each key once (the
    engine's merge already lets a later key win)."""
    out: list[OpenIssue] = []
    seen: set[str] = set()
    for i in issues:
        key, state = i.get("identifier"), i.get("state") or {}
        if not key or key in seen or state.get("type") in CLOSED:
            continue
        seen.add(key)
        p = i.get("project") or {}
        pid = p.get("id")
        out.append(
            {
                "key": key,
                "title": (i.get("title") or "")[:120],
                "project": {"id": pid, "name": p.get("name") or ""} if pid else None,
                "mine": bool((i.get("assignee") or {}).get("isMe")),
                "repo": (team.get("key") or None) if (team := i.get("team")) and i.get("source") == "github" else None,
                "url": i.get("url") or "",
            }
        )
    out.sort(key=lambda x: not x["mine"])  # stable: the person's first, each tracker's own order kept
    return {"issues": out}


def _is_issue(d: dict[str, object]) -> TypeGuard[OpenIssue]:
    return isinstance(d.get("key"), str) and isinstance(d.get("title"), str) and isinstance(d.get("mine"), bool)


def read(home: str) -> list[OpenIssue]:
    """The open issues the engine last wrote; [] before it wrote any, or for a file that can't be read."""
    try:
        data = own.read_dict(os.path.join(home, FILE)) or {}
    except OSError:
        return []
    return [d for d in (base.obj(x) for x in base.listed(data.get("issues"))) if _is_issue(d)]


def for_chat(issues: list[OpenIssue], repo: str | None, declined: list[str]) -> list[OpenIssue]:
    """The issues a chat in the GitHub repo owner/repo (None when unknown) may be suggested: every Linear, Jira and
    tracker-file issue, a GitHub issue only of that repo, none the person said Not this to for the chat."""
    return [i for i in issues if i["key"] not in declined and (i["repo"] is None or i["repo"] == repo)]


def in_branch(branch: str, known: Iterable[str]) -> list[str]:
    """The keys of known issues a branch's name holds (joe/won-12-fix: WON-12), each as its tracker writes it, in the
    branch's order, each once: matched by the whole key, any case, so "utf-8" in a name is never an issue unless a
    tracker has one with that key. A GitHub issue's number alone (123-fix) names no repo, so it's never one."""
    by = {k.lower(): k for k in known}
    return list(dict.fromkeys(by[t.lower()] for t in KEY.findall(branch or "") if t.lower() in by))


def in_pr(body: object) -> list[str]:
    """The keys a PR's description says it fixes or is part of, in order, each once: "Fixes KEY" and "Part of KEY",
    as the note after a PR has the agent write them (issuenote.linked_note). [] for a description without."""
    return list(dict.fromkeys(k for m in SAID.findall(str(body or "")) for k in KEY.findall(m)))
