"""Name a repo's default branch, as git has it now and as Shabash's last build kept it.

The holds on a commit, push, pull and PR ask here, so they all go by one answer. Which repo a folder is in is
chat_place's.
"""

from __future__ import annotations

import re  # subprocess and ghrepo load where they're used: after most tool calls neither is needed
import base, gitplace, programpaths, programruns  # the hooks' shared modules, copies of the engine's

TYPE_CHECKING = False  # never true when it runs; mypy reads it as True
if TYPE_CHECKING:
    from typing import Sequence

    from records_thread import Project
    from session_types import Callable


def default_of(p: Project) -> str | None:
    """Return a project's default branch as Shabash found it, or None when nothing says which.

    It was found from origin, GitHub or the person: never a guess.
    """
    return (p.get("git") or {}).get("default") or None


def default_now(p: Project, remotes: Sequence[str], git: Callable[..., str | None]) -> set[str]:
    """Name every branch that git or the last build says is the repo's default branch.

    git's own copy of each remote's HEAD (refs/remotes/<remote>/HEAD, which clone and fetch take from the remote)
    and the build's (default_of: GitHub's answer or the person's) each lag in their own way: the build's until a build
    reads the repo again, after a rename or a new remote on this Mac; git's after a rename on GitHub, since fetch keeps
    the copy it has. A branch either names is held as the default, so neither lag lets a push through. A copy whose
    branch is gone (the rename on GitHub, pruned) says nothing. git runs git in the repo's folder, the hold's own way,
    with its own time limit and its own answer to a git that fails."""
    return _with_kept(p, git_defaults(remotes, git))


def _with_kept(p: Project, live: Sequence[str]) -> set[str]:
    """Name the branches git names and the one the last build kept, each held as the default."""
    kept = default_of(p)
    return set(live) | ({kept} if kept else set())


def git_defaults(remotes: Sequence[str], git: Callable[..., str | None]) -> list[str]:
    """List the default branches git's copies of the remotes name, skipping any whose branch is gone."""
    return sorted({name for r in remotes if (name := gitplace.head_of(r, git))})


_LIVE: dict[str, list[str]] = {}  # each folder's git_defaults, asked once a hook run (forget_live lets them go)


def _live_defaults(folder: str) -> list[str]:
    """List the default branches git's copies of the remotes name in a folder, asked once a hook run.

    A hold can ask for both default_here and one_default_here. Each git call has its own two seconds, so asking twice
    could pass the hook's own time limit, and the agent's step would then go through unheld. A git that fails says
    nothing; one that can't start or runs past two seconds is in the error log too."""
    import subprocess

    def git(*a: str) -> str | None:
        try:
            r = programruns.run_captured(
                [programpaths.require_program("git"), "-C", folder, *a], "chat-tracking", timeout=2
            )
        except (OSError, subprocess.TimeoutExpired):
            base.log_failure(f"default_branch.git {a[0]}")  # the holds then go by the build's name, or none
            return None
        return r.stdout if r.returncode == 0 else None

    if folder not in _LIVE:
        _LIVE[folder] = git_defaults((git("remote") or "").split(), git)
    return _LIVE[folder]


def default_here(folder: str, p: Project) -> set[str]:
    """Name every branch git or the build says is the default of the repo checked out in a folder.

    default_now by every remote the repo has, for a hold on a commit, pull or PR there."""
    return _with_kept(p, _live_defaults(folder))


def one_default_here(folder: str, p: Project) -> str | None:
    """Name the one default branch of the repo in a folder, or None when nothing says.

    git's live copy when its remotes agree on one, else the build's: git's is the newer whenever it exists, and the
    build's is the answer when git keeps none or its remotes disagree."""
    live = _live_defaults(folder)
    return live[0] if len(live) == 1 else default_of(p)


def fetching(repo: str | None, git: Callable[..., str | None]) -> list[str]:
    """List the remotes that fetch a GitHub repo, by what git says of them.

    repo is owner/name; git is default_now's. Empty for no repo, or none that fetch it."""
    import ghrepo

    if not repo:
        return []
    listed = git("remote", "-v") or ""
    return sorted(
        {
            name
            for name, url in re.findall(r"^(\S+)\t(\S+) \(fetch\)$", listed, re.M)
            if ghrepo.is_same_repo(repo, ghrepo.parse_github(url))
        }
    )


def forget_live() -> None:
    """Forget what git said of each folder's default branches, so the next ask reads afresh."""
    _LIVE.clear()
