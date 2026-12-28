"""Read from git what a task's commits changed, and whether one is in another's history."""

from __future__ import annotations

import json, os, re, subprocess
import buildkept, flags, own, programpaths, programruns

TYPE_CHECKING = False  # true only for a type checker: the imports below are for hints, and typing isn't loaded
if TYPE_CHECKING:
    from typing import Mapping, Optional

# each commit's files and what it did to each (git's letter: A, M, D, T), by its ID: a commit never changes
_FILES: buildkept.Kept[str, dict[str, str]] = buildkept.Kept()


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


# a commit's whole ID, the only kind read with others in one git run: git reads each --stdin line as a commit and its
# parents, and names each commit in its answer by its whole ID
_WHOLE_ID = re.compile(r"[0-9a-f]{40}|[0-9a-f]{64}")
# what diff-tree did to a file (A, M, D, T), the first after a newline: no score, as -M isn't given
_LETTER = re.compile(r"\n?[A-Z]")

# whether one commit is in another, by their IDs: a commit and its history never change
_ANCESTRY: buildkept.Kept[tuple[str, str], bool] = buildkept.Kept()


class Outside:
    """What one fold takes from outside its log, and whether that still holds.

    A record is worked out from its log, GitHub's last answer about its PR (heads) and what git says of its commits
    (files, ancestry). One made for each fold (fold_events), which sets the projects whose ticked repos git is asked in
    (_folders). Whoever keeps what a fold gave asks holds() before using it again: the log alone can't say that a job
    in CI finished.

    Each question is asked of git once a fold, and what git can't answer is None: a head that GitHub made and nothing
    fetched yet is in no repo here. A git that timed out or couldn't start hasn't answered, so a fold that met one is
    never kept as one git answered (holds).
    """

    def __init__(self, home: str) -> None:
        self.home = home
        self.projects: frozenset[str] = frozenset()
        self.commits: tuple[str, ...] = ()  # the fold's own commits, whose files are read from git together
        self._told: dict[str, Optional[tuple[str, Mapping[str, str], Mapping[str, str]]]] = {}  # a PR's address -> it
        self._unread: set[tuple[str, ...]] = set()  # the commits no repo answered about
        self._no_answer = False  # git timed out or couldn't start on a commit no other repo answered about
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
        if sha not in _FILES and self.commits:
            self._read_together()
        if sha not in _FILES:
            tree = ("diff-tree", "--no-commit-id", "--name-status", "-z", "-r", "--root")
            r = self._ask((sha,), tree, (0,))
            if r is None:
                return None
            parts = r.stdout.split("\0")  # each file's letter, then its name: no renames, as -M isn't given
            _FILES[sha] = {os.path.normpath(p): s[:1] for s, p in zip(parts[0::2], parts[1::2]) if s and p}
        return _FILES[sha]

    def _read_together(self) -> None:
        """Read the files of the fold's commits not read yet, in one git run for each ticked repo, once a fold.

        A check's file is looked for in every one of the fold's own commits (recordchecks), so they're read the first
        time one is asked, rather than starting git for each: about 30 ms a run. The first repo that has a commit
        answers for it, as _ask.

        A commit no run answered is left for files() to ask of git on its own, which answers it as before: an ID that
        isn't whole is never sent (Codex has recorded commits by their short ID), a line git can't read is left out of
        its answer with nothing said in the exit code (a commit in none of the ticked repos, which a run of its own
        answers with None, or a tag's ID, which it reads as the tag's commit), and a run can fail or time out.
        """
        todo, self.commits = [s for s in dict.fromkeys(self.commits) if s not in _FILES and _WHOLE_ID.fullmatch(s)], ()
        if self._where is None:
            self._where = _folders(self.home, self.projects)
        tree = ("diff-tree", "--stdin", "--always", "--format=%H", "--name-status", "-z", "-r", "--root")
        for folder in self._where:
            if not todo:
                return
            try:
                git = [programpaths.require_program("git"), "-C", folder, *tree]
                r = programruns.run_captured(git, "chat-tracking", timeout=3, input="".join(s + "\n" for s in todo))
            except (OSError, subprocess.SubprocessError):  # git gone, or too slow: each is asked on its own
                continue
            if r.returncode == 0:
                _FILES.update(_by_commit(r.stdout))
                todo = [s for s in todo if s not in _FILES]

    def ancestry(self, old: str, new: str) -> Optional[bool]:
        """Whether commit old is new or in its history, or None when no ticked repo has both."""
        if (old, new) not in _ANCESTRY:
            r = self._ask((old, new), ("merge-base", "--is-ancestor"), (0, 1))  # 128: a commit this repo hasn't got
            if r is None:
                return None
            _ANCESTRY[(old, new)] = not r.returncode
        return _ANCESTRY[(old, new)]

    def holds(self) -> bool:
        """Whether what a fold took still holds: git answered, and GitHub's answers are still its last ones.

        Never starts git. A PR it gives no jobs for now takes nothing back: one that merged leaves the open ones, and
        its jobs' results still stand.
        """
        if self._no_answer:
            return False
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
        silent = False
        for folder in self._where:
            try:
                git = [programpaths.require_program("git"), "-C", folder, *argv, *shas]
                r = programruns.run_captured(git, "chat-tracking", timeout=3)
            except (OSError, subprocess.SubprocessError):  # git gone, or too slow: unread
                silent = True
                continue
            if r.returncode in answers:
                return r
        self._unread.add(shas)
        if silent:
            self._no_answer = True
        return None


def _by_commit(out: str) -> dict[str, dict[str, str]]:
    """Return each commit's files and what it did to each, from git diff-tree --stdin --always -z's answer.

    Each commit's whole ID comes first (with --always, also for one that changed nothing: a merge), then its files as
    their letter and name; the first letter has a newline before it. A line git couldn't read has no commit in it.

    Raises ValueError for an answer laid out any other way: a git that answers so is one this reading doesn't know.
    """
    *each, end = out.split("\0")  # every part ends with a nul, the last too
    if end:
        raise ValueError(f"git diff-tree --stdin's answer ends with no nul, at {end[:60]!r}")
    got: dict[str, dict[str, str]] = {}
    now: Optional[dict[str, str]] = None  # the commit whose files come next
    parts = iter(each)
    for part in parts:
        if _WHOLE_ID.fullmatch(part):  # never a letter: the next commit
            now = got.setdefault(part, {})
        elif now is not None and _LETTER.fullmatch(part) and (name := next(parts, "")):
            now[os.path.normpath(name)] = part.lstrip("\n")
        else:
            raise ValueError(f"git diff-tree --stdin answered in a layout not read here, at {part[:60]!r}")
    return got
