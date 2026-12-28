"""Keep the person's open issues in one small file a chat's suggestion is asked from.

The person's open issues as a chat's suggestion is asked from (suggested links, rule 3): each one's
key, title, project, whether it's theirs, and for a GitHub issue its repo, in ~/.shabash/open-issues.json. Beside them
is the prefix of every issue read, closed ones too (ENG), which tells a ticket's key from an ordinary word.

The engine writes the file each time it reads the trackers' files (build.py: linear.json, jira.json,
github_issues.json and the files of ~/.shabash/trackers, already merged there), so the hook that asks an agent for a
suggestion (issuenote.py) reads one small file and never a tracker. Nothing here reaches a tracker or the network.

Standalone (the standard library, base, ghrepo and own), so the hooks carry a copy (plugin/hooks/openissues.py, made by
mac/build.sh)."""

from __future__ import annotations

import os

import base  # obj, listed, text
import ghrepo
import issuekeys
import own  # Shabash's own files

TYPE_CHECKING = False  # never true when it runs: the hooks carry this file and load no typing
if TYPE_CHECKING:
    from typing import Iterable, Mapping, Optional, TypedDict

    from typing_extensions import TypeGuard

    from records_chats import ChatProject as Project, TrackerIssue

    class OpenIssue(TypedDict):
        key: str  # ENG-123, PAY-7, owner/repo#12
        title: str
        project: Optional[Project]
        mine: bool  # assigned to the person
        repo: Optional[str]  # a GitHub issue's owner/repo; None for Linear, Jira and a tracker file's
        url: str  # its page at the tracker; "" when it gives none


FILE = "open-issues.json"
CLOSED = ("completed", "canceled")  # Linear's state types for work that's over; Jira's and GitHub's are mapped to them


def shape_open_issues(issues: Iterable[TrackerIssue]) -> dict[str, object]:
    """Return the file's contents from the engine's merged issues.

    The file's contents from the engine's merged issues: the open ones, the person's first, each key once (the
    engine's merge already lets a later key win), and every issue's prefix, a closed one's too, so a team's key is
    still known once its last open issue is done (read_with_prefixes)."""
    out: list[OpenIssue] = []
    seen: set[str] = set()
    prefixes: set[str] = set()
    for i in issues:
        key, state = i.get("identifier"), i.get("state") or {}
        prefixes.add(issuekeys.prefix_of(key or ""))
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
    return {"issues": out, "prefixes": sorted(prefixes - {""})}


def _is_project(p: object) -> bool:
    """Say whether an entry's project has an ID and a name, as Shabash writes it."""
    return isinstance(p, dict) and bool(p.get("id")) and isinstance(p.get("name"), str)


def _is_issue(d: dict[str, object]) -> TypeGuard[OpenIssue]:
    """Say whether an entry has the fields its readers rely on, as Shabash writes them."""
    return (
        isinstance(d.get("key"), str)
        and isinstance(d.get("title"), str)
        and isinstance(d.get("mine"), bool)
        and ("project" in d and (d["project"] is None or _is_project(d["project"])))
        and ("repo" in d and (d["repo"] is None or isinstance(d["repo"], str)))
    )


def read_open_issues(home: str) -> list[OpenIssue]:
    """Return the open issues the engine last wrote.

    The open issues the engine last wrote; [] before it wrote any, or for a file that can't be read."""
    return read_with_prefixes(home)[0]


def read_with_prefixes(home: str) -> tuple[list[OpenIssue], set[str]]:
    """Return the open issues the engine last wrote, and the prefix of every issue it read, in one read.

    The prefixes are in capitals, a closed issue's too. Both are empty as read_open_issues says."""
    try:
        data = own.read_dict(os.path.join(home, FILE)) or {}
    except OSError:
        return [], set()
    issues = [d for d in (base.ensure_object(x) for x in base.ensure_list(data.get("issues"))) if _is_issue(d)]
    return issues, {p for p in base.ensure_list(data.get("prefixes")) if isinstance(p, str)}


def for_chat(
    issues: list[OpenIssue], repo: str | None, declined: list[str], names: Mapping[str, str]
) -> list[OpenIssue]:
    """Return the issues a chat in a repo may be suggested.

    The issues a chat in the GitHub repo owner/repo (None when unknown) may be suggested: every Linear, Jira and
    tracker-file issue, a GitHub issue only of that repo (in any case, or
    by a name it had before a rename: ghrepo.names_now), none the person said Not this to for the chat."""
    return [
        i
        for i in issues
        if i["key"] not in declined and (i["repo"] is None or ghrepo.is_one_repo(i["repo"], repo, names))
    ]


def by_lower_key(known: Iterable[str]) -> dict[str, str]:
    """Return each known issue key as its tracker writes it, by its lowercase.

    What in_branch matches a branch against, built once for a board's every branch rather than per branch."""
    return {k.lower(): k for k in known}


def in_branch(branch: str, by: Mapping[str, str]) -> list[str]:
    """Return the keys of known issues a branch's name holds.

    The keys of known issues (by: by_lower_key's) a branch's name holds (joe/won-12-fix: WON-12), each as its tracker
    writes it, in the branch's order, each once: matched by the whole key, any case, so "utf-8" in a name is never an
    issue unless a tracker has one with that key. A GitHub issue's number alone (123-fix) names no repo, so it's never
    one."""
    return list(dict.fromkeys(by[t.lower()] for t in issuekeys.ANY_ISSUE_KEY.findall(branch or "") if t.lower() in by))


def in_pr(body: object) -> list[str]:
    """Return the keys a PR's description says it fixes or is part of.

    The keys a PR's description says it fixes or is part of, in order, each once: "Fixes KEY" and "Part of KEY",
    as the note after a PR has the agent write them (issuenote.linked_note). [] for a description without."""
    return list(
        dict.fromkeys(
            k for m in issuekeys.FIXES_OR_PART_OF.findall(str(body or "")) for k in issuekeys.ANY_ISSUE_KEY.findall(m)
        )
    )
