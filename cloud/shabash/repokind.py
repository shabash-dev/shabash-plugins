"""Tell a team's repo from the person's own.

A repo is a team's when the person pressed Team repo for it, when it's on their Shabash team's repo list, or when
GitHub says others work in it. Each fact is one Shabash already keeps in its data folder: nothing here asks GitHub.
"""

from __future__ import annotations

import os

TYPE_CHECKING = False  # typing.TYPE_CHECKING without importing typing (a hook's start-up time); mypy reads it as True
import flags
from base import ensure_list

if TYPE_CHECKING:
    from typing import Iterable, Mapping, TypedDict

    from kinds import RepoWhy
    from records_thread import Project

    class KnownKinds(TypedDict):
        """Everything Shabash knows that tells a team's repo from the person's own.

        It's known_kinds' answer: the team list's keys, repo-choices.json, gh-forks.json's {folder: [address, repo,
        parent]} and gh-access.json's {folder: [address, repo, the people with write access]} and you on GitHub
        (gh-user.json's login, "" when not known).
        """

        listed: set[str]
        pressed: dict[str, object]
        forks: dict[str, object]
        access: dict[str, object]
        me: str


# in the data folder: {"projects": [keys]}, the person's projects whose repo is on their Shabash team's repo list, kept
# each time the Team page reads that list (srv_account.get_team), so a hook needs no call to the server
TEAM_REPOS = "team-repos.json"


def team_project(p: Mapping[str, object], known: KnownKinds | None = None) -> bool:
    """Whether a project's repo is a team's, rather than the person's own.

    It's repo_kind's answer (known: known_kinds, read once for many projects).
    """
    return repo_kind(p, known)[0]


def mark_teams(projects: Iterable[Project]) -> None:
    """Mark each project with whether its repo is a team's, for the page to show.

    It sets each one's team_repo, worked out as it's asked and never kept in data.json, since a press in
    Settings changes it.
    """
    known = known_kinds()
    for p in projects:
        p["team_repo"] = team_project(p, known)


def repo_kind(p: Mapping[str, object], known: KnownKinds | None = None) -> tuple[bool, RepoWhy, str]:
    """Return whether a repo is a team's, what that comes from, and the repo it's a fork of.

    That's (team, why, the repo it's a fork of or ""): the kind the person pressed in Settings for the project's
    folders (repochoices.kind_set: "you"), else the kind Shabash works out (worked_kind). docs/SETTINGS.md §4.4.
    """
    import repochoices  # lazy: start-up

    k = known_kinds() if known is None else known
    pressed = repochoices.kind_set(k["pressed"], p.get("paths"))
    return (pressed == "team", "you", "") if pressed else worked_kind(p, k)


def kind_known(p: Mapping[str, object], why: RepoWhy) -> bool:
    """Whether Shabash really knows a repo is a team's or the person's own, rather than assuming it.

    why is repo_kind's. "alone" with nobody's commits read (build.py's team is None) is only what Shabash takes
    a repo for until it knows.
    """
    return why != "alone" or isinstance(p.get("team"), dict)


def worked_kind(p: Mapping[str, object], known: KnownKinds | None = None) -> tuple[bool, RepoWhy, str]:
    """Work out from a repo's own facts whether it's a team's, when the person hasn't said.

    It's repo_kind's answer, the first of these that applies: on the person's Shabash team's repo list
    (team_projects: "list"), a fork as GitHub last said (gh-forks.json, kept for a ticked folder: "fork"), who
    GitHub says has access to it (gh-access.json, ghrepo_read.access_people, you left out by your login:
    "access" when someone else does, "only_you" when no one does), and only where GitHub hasn't said, others
    commit to its default branch (build.py's team.others: "others"); else the person's own ("alone").

    Access decides over commits: a tool that commits under a name of its own (Claude, T3 Code) is never a teammate.
    """
    k = known_kinds() if known is None else known
    if p.get("key") in k["listed"]:
        return True, "list", ""
    for path in ensure_list(p.get("paths")):
        got = k["forks"].get(os.path.realpath(path)) if isinstance(path, str) else None
        parent = got[2].get("parent") if isinstance(got, list) and len(got) == 3 and isinstance(got[2], dict) else None
        if isinstance(parent, str) and parent:
            return True, "fork", parent
    said = [
        got[2]
        for path in ensure_list(p.get("paths"))
        if isinstance(path, str)
        and isinstance(got := k["access"].get(os.path.realpath(path)), list)
        and len(got) == 3
        and isinstance(got[2], list)
    ]
    if said and k["me"]:  # GitHub said who has access to one of its folders: someone else there makes it a team's
        import gates  # lazy: start-up

        others = [gates.others_with_access([x for x in people if isinstance(x, str)], k["me"]) for people in said]
        return (True, "access", "") if any(others) else (False, "only_you", "")
    team = p.get("team")
    return (True, "others", "") if isinstance(team, dict) and team.get("others") else (False, "alone", "")


def known_kinds() -> KnownKinds:
    """Read everything that tells a team's repo from the person's own, each file once.

    It's what repo_kind reads: the team list, the person's presses, and what GitHub said of each repo (whether
    it's a fork, who has access).
    """
    import ghrepo, repochoices  # lazy: start-up

    def kept(name: str) -> dict[str, object]:
        try:
            d = flags.own_json(os.path.join(flags.find_data_home(), name))
        except (OSError, ValueError):  # never asked, or a file that doesn't parse: nothing GitHub said known
            return {}
        return d if isinstance(d, dict) else {}

    return {
        "listed": team_projects(),
        "pressed": repochoices.saved_all(),
        "forks": kept(ghrepo.FORKS_FILE),
        "access": kept(ghrepo.ACCESS_FILE),
        "me": str(kept("gh-user.json").get("login") or ""),
    }


def team_projects() -> set[str]:
    """List the person's projects that are on their team's repo list, by key.

    The list is as the Team page last read it (TEAM_REPOS); none when it never has, or the file doesn't read.
    """

    try:
        d = flags.own_json(os.path.join(flags.find_data_home(), TEAM_REPOS))
    except (OSError, ValueError):  # never read, or a file that doesn't parse: no team repos known
        return set()
    keys = d.get("projects") if isinstance(d, dict) else None
    return {k for k in keys if isinstance(k, str)} if isinstance(keys, list) else set()
