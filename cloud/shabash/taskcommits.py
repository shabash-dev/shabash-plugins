"""Read from git what a task's commits changed, and whether one is in another's history."""

from __future__ import annotations

import json, os, subprocess
import flags, own, programpaths, programruns

TYPE_CHECKING = False  # true only for a type checker: the imports below are for hints, and typing isn't loaded
if TYPE_CHECKING:
    from typing import Mapping, Optional


# each commit's files and what it did to each (git's letter: A, M, D, T), by its ID: a commit never changes
_FILES: dict[str, dict[str, str]] = {}


def _folders(home: str, keys: frozenset[str]) -> list[str]:
    """List the ticked repos of some projects, where a task's commits are asked of git.

    The projects are keys, and the repos are from places.json, as the last build wrote it. None for no project.
    """

    if not keys:
        return []
    try:
        with own.open_text(os.path.join(home, "places.json")) as fh:
            got = json.load(fh)
    except (OSError, ValueError):  # no build yet, or mid-write: no folder to ask
        return []
    repos = got.get("repos") if isinstance(got, dict) else None
    return [
        str(r["path"])
        for r in repos or []
        if isinstance(r, dict) and r.get("company") in keys and r.get("path")
        if flags.is_folder_ticked(str(r["path"]), "chat-tracking")
    ]


# whether one commit is in another, by their IDs: a commit and its history never change
_ANCESTRY: dict[tuple[str, str], bool] = {}


class Outside:
    """What one fold takes from outside its log, and whether that still holds.

    A record is worked out from its log, GitHub's last answer about its PR (heads) and what git says of its commits
    (files, ancestry). One made for each fold (fold_events), which sets the projects whose ticked repos git is asked in
    (_folders). Whoever keeps what a fold gave asks holds() before using it again: the log alone can't say that a job
    in CI finished.

    Each question is asked of git once a fold, and what git can't answer is None: a head that GitHub made and nothing
    fetched yet is in no repo here.
    """

    def __init__(self, home: str) -> None:
        self.home = home
        self.projects: frozenset[str] = frozenset()
        self._told: dict[str, Optional[tuple[str, Mapping[str, str], Mapping[str, str]]]] = {}  # a PR's address -> it
        self._unread: set[tuple[str, ...]] = set()  # the commits no repo answered about
        self._where: Optional[list[str]] = None  # _folders, read once at the first commit asked

    def heads(self, url: str) -> Optional[tuple[str, Mapping[str, str], Mapping[str, str]]]:
        """Return an open PR's head, its jobs and their pages.

        They're as cistate.pr_heads gives them."""
        import cistate  # lazy: start-up

        if url not in self._told:
            self._told[url] = cistate.pr_heads(self.home)(url)
        return self._told[url]

    def files(self, sha: str) -> Optional[Mapping[str, str]]:
        """Return the files a commit changed and what it did to each, or None when no ticked repo has it."""
        if sha not in _FILES:
            tree = ("diff-tree", "--no-commit-id", "--name-status", "-z", "-r", "--root")
            r = self._ask((sha,), tree, (0,))
            if r is None:
                return None
            parts = r.stdout.split("\0")  # each file's letter, then its name: no renames, as -M isn't given
            _FILES[sha] = {os.path.normpath(p): s[:1] for s, p in zip(parts[0::2], parts[1::2]) if s and p}
        return _FILES[sha]

    def ancestry(self, old: str, new: str) -> Optional[bool]:
        """Whether commit old is new or in its history, or None when no ticked repo has both."""
        if (old, new) not in _ANCESTRY:
            r = self._ask((old, new), ("merge-base", "--is-ancestor"), (0, 1))  # 128: a commit this repo hasn't got
            if r is None:
                return None
            _ANCESTRY[(old, new)] = not r.returncode
        return _ANCESTRY[(old, new)]

    def holds(self) -> bool:
        """Whether GitHub's answers a fold took are still its last ones. Never starts git.

        A PR it gives no jobs for now takes nothing back: one that merged leaves the open ones, and its jobs' results
        still stand.
        """
        now = Outside(self.home)
        return all(now.heads(url) in (was, None) for url, was in self._told.items())

    def _ask(
        self, shas: tuple[str, ...], argv: tuple[str, ...], answers: tuple[int, ...]
    ) -> Optional[subprocess.CompletedProcess[str]]:
        """Return git's answer about some commits from the first ticked repo that has them, or None.

        answers: the exit codes that are one.
        """
        if shas in self._unread:
            return None
        if self._where is None:
            self._where = _folders(self.home, self.projects)
        for folder in self._where:
            git = [programpaths.require_program("git"), "-C", folder, *argv, *shas]
            try:
                r = programruns.run_captured(git, "chat-tracking", timeout=3)
            except (OSError, subprocess.SubprocessError):  # git gone, or too slow: unread
                continue
            if r.returncode in answers:
                return r
        self._unread.add(shas)
        return None
