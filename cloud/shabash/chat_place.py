"""Find where a session's folder is in Shabash: its project, repo and branch.

That's where(), asked once a run. Also the folder of repos or planning repo a chat started in, the
folder it works in, and an edit outside the repos its thread names.

Part of the prompt hook (session_event.py).
"""

from __future__ import annotations

import os, re  # datetime and subprocess load where they're used: after most tool calls neither is needed
import agentio, chatfolders, flags, levers, own, reads, threadid, gitplace, programpaths, programruns  # the hooks' shared modules, most of them copies of the engine's
import chat_marks, default_branch, lastbuild, tool_call, whose_chat  # the session-event hook's other parts (session_event.py)
from base import make_thread_key  # build.py's, for a project's slug
from session_types import ChatPlace as ChatPlace  # where()'s answer, named here where most callers read it

TYPE_CHECKING = False  # never true when it runs; mypy reads it as True
if TYPE_CHECKING:
    import subprocess
    from typing import Sequence

    from records_carried import ListFile
    from records_setup import PlaceRepo, StartFound
    from records_thread import Project
    from records_session import TookMark
    from session_types import Callable, Event, PlaceFn


def where(cwd: str | None, home: str, projects: list[Project] | None = None, copies: bool = False) -> ChatPlace | None:
    """Return the project, repo and branch a folder is in, or None for a folder Shabash doesn't know.

    The answer is (project from data.json, its folder, branch or None, on the default branch).

    A repo is found from any of its worktrees; a folder with no git (research, writing) by the project it's in.
    projects: data.json's, when the caller has read them (repo_at); else read here. copies: a work copy of a ticked
    repo outside the folders the person ticked is in that repo too (whose_chat.takes), for the blocks.
    """
    if not cwd:
        return None
    if not (whose_chat.takes if copies else flags.is_folder_ticked)(cwd, "chat-tracking"):
        return None  # a folder the person didn't tick in Setup: no git run in it, nothing read
    got = _root_branch(cwd)
    if got is None:
        return None
    root, branch = got
    try:
        projects = lastbuild.data_projects(home) if projects is None else projects
    except (OSError, ValueError):  # no data.json yet, or mid-write: not a folder Shabash knows yet
        return None
    if root:
        p = next((p for p in projects if any(os.path.realpath(x) == root for x in p.get("paths") or [])), None)
    else:
        here = os.path.realpath(cwd)
        p = next(
            (
                p
                for p in projects
                if any(
                    here == os.path.realpath(x) or here.startswith(os.path.realpath(x) + os.sep)
                    for x in p.get("paths") or []
                )
            ),
            None,
        )
        root = here
    if not p or not p.get("key"):
        return None
    default = (p.get("git") or {}).get("default")  # what Shabash found (origin, GitHub, or the person); never a guess
    return ChatPlace(p, root, branch, branch is None or (bool(default) and branch == default))


def branch_thread(w: ChatPlace | None) -> str | None:
    """Return the task the branch checked out in a place is linked to, or None.

    It's found by its ID (listindex.thread_of_branch).
    """
    import listindex

    return chat_marks.thread_of(listindex.thread_of_branch(w.project["key"], w.branch)) if w and w.branch else None


def in_git(w: ChatPlace) -> bool:
    """Whether the session's place is in git: on a branch, or in a folder inside a repo.

    The folder is judged by git's own files on disk (gitplace.is_outside_git, as where() asks it: no
    process).

    where() always gives a folder, the chat's own where there's no repo, so the folder's being there never says it; a
    detached checkout or a repo with no commit yet has no branch and is still in one. Asked of the folder itself,
    never the project's mark (repo_reads.NO_GIT), which says only its first folder, and a project's folders can be
    some in git and some not.
    """
    return w.branch is not None or not gitplace.is_outside_git(w.folder, "chat-tracking")


def has_changes(w: ChatPlace, cwd: str) -> bool:
    """Whether the session's place has work for git to carry.

    It has when it is in a repo (in_git) and the chat's own checkout has uncommitted changes, commits no
    remote has, or a branch ahead of the default branch on origin.

    A send names a commit, push or PR only then, so a session in a folder with no repo, or with nothing changed, is
    never asked to commit, push or open a PR. False where git gives no answer: nothing is asked of work no one can
    see. cwd: the folder the chat works in (the event's, kept by session in chat_cwd), where where() gave w. git runs
    there, never in the repo's folder (w.folder): in a work copy of its own, that folder has another status and HEAD,
    and a chat in a worktree is asked only about its own.
    """
    if not in_git(w):
        return False
    import subprocess

    def g(*a: str) -> str:
        try:
            r = programruns.run_captured(
                [programpaths.require_program("git"), "-C", cwd, *a], "chat-tracking", timeout=3
            )
        except (OSError, subprocess.TimeoutExpired):
            return ""
        return r.stdout.strip() if r.returncode == 0 else ""

    if g("status", "--porcelain", "--untracked-files=normal"):
        return True
    # either count past 0 says yes, so the one a feature branch usually has (ahead of the default branch) is asked
    # first, and the other only when it says no: one git fewer, the same answer
    default = default_branch.default_of(w.project)
    if (
        default
        and w.branch
        and w.branch != default
        and g("rev-list", "--count", f"origin/{default}..HEAD") not in ("", "0")
    ):
        return True
    return g("rev-list", "--count", "HEAD", "--not", "--remotes", "--") not in ("", "0")


# this run's answers, by folder: one step asks where() of the same folder from several holds and stamps, and nothing in
# a hook run moves a branch. Only answers are kept: a git that didn't answer in time is asked again
_PLACES: dict[str, tuple[str | None, str | None]] = {}


def _root_branch(cwd: str) -> tuple[str | None, str | None] | None:
    """Return the repo a folder is in and its branch, or None when git can't say now.

    The repo is the one a ticked repo's folder is in, even from a worktree, or None outside every repo; the
    branch is None when detached. Git can't say when it's too slow, or missing. Read once per run of the hook
    (forget_starts lets it go).
    """
    if cwd not in _PLACES:
        got = _read_root_branch(cwd)
        if got is None:
            return None
        _PLACES[cwd] = got
    return _PLACES[cwd]


def _read_root_branch(cwd: str) -> tuple[str | None, str | None] | None:
    """Read the repo a folder is in and its branch from git's files or git, or None when git can't say now."""
    import subprocess

    def g(*a: str) -> subprocess.CompletedProcess[str]:
        argv = [programpaths.require_program("git"), "-C", cwd, *a]
        return programruns.run_captured(argv, "chat-tracking", timeout=2)

    root: str | None
    branch: str | None
    # git's own files: no process, so a busy Mac can't make it miss
    found = gitplace.find_checkout(cwd, "chat-tracking")
    if found:
        top, _, common, branch = found
        root = os.path.dirname(common) if common.endswith(".git") else top
    elif gitplace.is_outside_git(cwd, "chat-tracking"):
        root, branch = None, None  # in no repo at all (a folder of research or writing): as git would say
    else:
        # what git's files don't settle the way git would (gitplace: a bare repo, a branch with no commit, ...): git
        try:
            root, branch = _git_place(g)
        except subprocess.TimeoutExpired:  # too slow: not a place Shabash can name now, said in hook-errors.log
            agentio.trace("where: git didn't answer in time")
            return None
        except OSError:  # git missing: not a place Shabash can name
            return None
    # a detached checkout (a worktree switched to origin/main, a rebase stopped part way) is still its repo, on no
    # branch: its tasks get their IDs and lists, and a close is kept, as in a folder with no git, so a task named
    # there is never a second thread of the same work
    return root, (named_branch(branch) if root else branch)


def named_branch(said: str | None) -> str | None:
    """Return the branch git named, or None for a detached checkout.

    `rev-parse --abbrev-ref HEAD` says "HEAD" there, and a cloud session reports the same."""
    return None if said in (None, "", "HEAD") else said


def on_branch(w: ChatPlace, said: str | None) -> ChatPlace:
    """Return the place on the given branch, marked as the default's place when it is that one.

    said is as git or a cloud session names it (named_branch); no branch is the default's place, as where() has it."""
    branch = named_branch(said)
    return w._replace(branch=branch, on_default=branch is None or branch == default_branch.default_of(w.project))


def repo_at(folder: str | None, home: str) -> ChatPlace | None:
    """Return the place whose rules hold a git step run in a folder, or None when Shabash knows none.

    That's where(folder, home), else the ticked repo folder is in as places.json lists it, before any chat
    was filed under it (docs/SETTINGS.md §2: a chat started in a folder of repos runs `cd web && ...`, and
    web's own rules hold it).

    Matched by the repo's own path, never by where the chat was filed, and from any of its work copies
    (whose_chat.takes). None for a folder not a ticked repo's, outside every repo, or one neither file knows, and
    while data.json can't be read: places.json names a repo by its folder, which data.json may have merged into
    another name (an alias), so a hold acts on nothing for that call rather than on a guessed place.
    """
    try:
        projects: list[Project] | None = lastbuild.data_projects(
            home
        )  # read once: where() and the fallback go by the same read
    except (OSError, ValueError):  # no data.json yet, or mid-write: where() alone, and no fallback for this call
        projects = None
    w = where(folder, home, projects, copies=True)
    if w or projects is None or not folder or not whose_chat.takes(folder, "chat-tracking"):
        return w
    got = _root_branch(folder)
    if not got or not got[0]:
        return None
    root, branch = got
    r = next((r for r in lastbuild.places_repos(home) if os.path.realpath(r["path"]) == root), None)
    return _ticked_place(r, branch) if r else None


REMOTE_SECONDS = levers.HOOK_REMOTE_SECONDS  # for every ticked folder git is asked about, all together


class OnGitHub:
    """Which GitHub repo each ticked folder's PRs go to, for the merges in one step.

    By the address the last build kept for it; git is asked only in a ticked folder with none kept (another folder of
    a project with several, or a repo whose remote was added since), once each, every answer in by REMOTE_SECONDS from
    began.
    """

    def __init__(self, home: str, began: float) -> None:
        self.home, self.until = home, began + REMOTE_SECONDS
        self._asked: dict[str, str | None] = {}
        self._forks: dict[str, object] | None = None
        self._now: dict[str, str] | None = None

    def folders(self, repo: str) -> list[str]:
        """List the ticked folders whose PRs go to a repo.

        They're of those data.json and places.json name. repo is owner/name, in any letter case, by any name a
        merge reaches it by (_is): a merge that names it is held by their blocks wherever it's run
        (mergegate.named_in).
        """
        return [f for f, at in self._kept().items() if self._is(f, at or self._pr_repo(f), repo)]

    def _is(self, folder: str, mine: str | None, repo: str) -> bool:
        """Whether a name is the repo a folder's PRs go to, by its own name or another GitHub gave it.

        mine is the repo folder's PRs go to. Its other names count so a rename keeps its holds: they're as the
        last Refresh kept them (ghrepo.known_as), so a merge by its name now or an old one is held, but not by a
        name it got since, nor by an old one a ticked folder's repo has now (ghrepo.reached_by): GitHub sends
        that name to the other repo.
        """
        import ghrepo

        if self._now is None:
            self._now = {}
            for f, at in self._kept().items():
                names = self._known(f, at or self._pr_repo(f))
                if names:
                    self._now[f] = names[0]
        taken = [n for f, n in self._now.items() if f != folder]
        return any(ghrepo.is_same_repo(n, repo) for n in ghrepo.reached_by(self._known(folder, mine), taken))

    def _known(self, folder: str, mine: str | None) -> list[str]:
        """List every name GitHub gave the repo a folder's PRs go to.

        mine is that repo; its names are as the last Refresh kept them (ghrepo.known_as).
        """
        import ghrepo

        if self._forks is None:
            self._forks = own.read_dict(os.path.join(self.home, ghrepo.FORKS_FILE)) or {}
        return ghrepo.known_as(self._forks, folder, mine)

    def names(self) -> tuple[str, ...]:
        """List every name of every ticked folder's repo, each once.

        Each repo's are _known's. A variable in a merge's words is looked for as one of them
        (ghsteps.spellings).
        """
        return tuple(dict.fromkeys(n for f, at in self._kept().items() for n in self._known(f, at or self._pr_repo(f))))

    def ticked(self) -> list[str]:
        """List the ticked folders."""
        return list(self._kept())

    def address(self, folder: str) -> str | None:
        """Return the repo a ticked folder's PRs go to, as owner/name, or None when it isn't known."""
        f = os.path.realpath(folder)
        return self._kept().get(f) or self._pr_repo(f)

    def _kept(self) -> dict[str, str | None]:
        """Each ticked folder, with the address kept for it."""
        kept = {os.path.realpath(r["path"]): r.get("github") for r in lastbuild.places_repos(self.home)}
        try:
            projects = lastbuild.data_projects(self.home)
        except (OSError, ValueError):  # no data.json yet, or mid-write: the repos places.json has
            projects = []
        for p in projects:
            paths = [os.path.realpath(x) for x in p.get("paths") or [] if flags.is_folder_ticked(x, "chat-tracking")]
            alone = (p.get("git") or {}).get("github") if len(paths) == 1 else None
            kept.update({x: kept.get(x) or alone for x in paths})
        return {f: at for f, at in kept.items() if flags.is_folder_ticked(f, "chat-tracking")}

    def judged_there(self, folder: str | None, repo: str) -> bool:
        """Whether a merge that names a repo is judged by another ticked folder's blocks, not this folder's.

        The merge runs in folder and names repo (mergegate.named_in). It's judged there when folder's own repo
        on GitHub is known and isn't repo by any name (_is), and the address kept for a ticked folder is, or one
        GitHub gave it.

        Everything else is folder's to hold: a repo that isn't ticked may be its own under a name it got since the
        last Refresh, or its upstream.
        """
        import ghrepo

        kept = self._kept()
        named = any(ghrepo.is_same_repo(n, repo) for f, at in kept.items() for n in self._known(f, at))
        w = repo_at(folder, self.home) if named else None
        root = os.path.realpath(w.folder) if w else ""
        mine = kept.get(root) or (self._pr_repo(root) if root else None)
        return mine is not None and not self._is(root, mine, repo)

    def _pr_repo(self, folder: str) -> str | None:
        """Return the repo a folder's PRs go to, decided as the engine decides it.

        That's as ghrepo.pr_repo and ghrepo_read.github_repo do: the person's answer in Shabash, else their `gh
        repo set-default`, which gh itself takes first too (cli/cli context.go: a remote's gh-resolved), else
        the repo it pushes to; git isn't asked when the person answered. None when git doesn't answer in time.
        """
        import ghrepo

        if folder not in self._asked:
            told = ghrepo.read_told_repo((flags.read_settings() or {}).get("repos"), folder)
            self._asked[folder] = ghrepo.pr_repo_asked(lambda *ask: self._git(folder, *ask), told)
        return self._asked[folder]

    def _git(self, folder: str, *ask: str) -> str | None:
        """Return git's answer in a folder, or None when it doesn't answer in the time left.

        "" when it says no (no such setting). The time ends at self.until.
        """
        import time

        left = self.until - time.monotonic()
        r = programpaths.ask_git(folder, *ask, why="chat-tracking", timeout=left) if left > 0 else None
        return None if r is None else r.stdout if r.returncode == 0 else ""


def _git_place(g: Callable[..., subprocess.CompletedProcess[str]]) -> tuple[str | None, str | None]:
    """Ask git itself for the repo a folder is in and its branch.

    These are where()'s questions; g runs git in the folder. The answer is (the repo, the branch). Raises
    what g raises.
    """
    # the three questions in one git: its answers, one line each, when all three have one. Otherwise (no commits
    # yet, inside the .git folder, a bare repo, a path with a line break) each is asked on its own, as git
    # stops at the first it can't answer
    both = g(
        "rev-parse", "--path-format=absolute", "--git-common-dir", "--show-toplevel", "--symbolic-full-name", "HEAD"
    )
    lines = both.stdout.split("\n")
    if both.returncode == 0 and len(lines) == 4 and lines[3] == "" and all(x.strip() for x in lines[:3]):
        common, top, branch = (x.strip() for x in lines[:3])
        return (
            os.path.realpath(os.path.dirname(common)) if common.endswith(".git") else os.path.realpath(top)
        ), _plain(branch)
    # the repo itself, even from a worktree: the parent of the shared .git folder
    common = g("rev-parse", "--path-format=absolute", "--git-common-dir").stdout.strip() or ""
    top = g("rev-parse", "--show-toplevel").stdout.strip()
    root = (
        os.path.realpath(os.path.dirname(common)) if common.endswith(".git") else os.path.realpath(top) if top else None
    )
    return root, (_plain(g("rev-parse", "--symbolic-full-name", "HEAD").stdout.strip()) if root else None)


def _plain(ref: str) -> str:
    """Return a branch's own name from its full ref.

    It's never git's short one, longer where a tag has the name too."""
    return ref.removeprefix("refs/heads/")


# ---------- a chat started in a folder of repos, or a planning repo (places.json, docs/WHERE-WORK-LIVES.md) ----------

MANY = ("repos", "planning")  # the kinds of start whose work goes in other repos (kinds.START_KINDS)


_STARTS: dict[tuple[str, str], StartFound | None] = {}  # this run's answers: a prompt asks up to three times


def forget_starts() -> None:
    """Forget the kept session starts, places and default branches, so the next ask reads afresh.

    They're start_of's, _root_branch's and default_branch's, let go for a program that lives longer than one hook run
    (Shabash's helper).
    """
    _STARTS.clear()
    _PLACES.clear()
    default_branch.forget_live()


def start_of(cwd: str | None, home: str) -> StartFound | None:
    """Return the folder of repos or planning repo a session started in, or None for any other folder.

    It's as places.json has it, with its repos' records under "known"; None in a folder not ticked in Setup,
    or anywhere else (a repo: as before). Read once per run of the hook.
    """
    if not cwd:
        return None
    if (cwd, home) not in _STARTS:
        _STARTS[(cwd, home)] = _start_of(cwd, home)
    return _STARTS[(cwd, home)]


def _start_of(cwd: str, home: str) -> StartFound | None:
    if not flags.is_folder_ticked(cwd, "chat-tracking"):
        return None
    d = lastbuild.read_places(home)
    if d is None:
        return None
    starts, repos = d
    here = os.path.realpath(cwd)
    s = next((s for s in starts if lastbuild.is_start(s) and s.get("path") == here and s.get("kind") in MANY), None)
    if not s:
        return None
    by = {r["path"]: r for r in repos if lastbuild.is_repo(r)}
    known = [by[r] for r in s.get("repos") or [] if isinstance(r, str) and r in by]
    return {**s, "known": known, "all": list(by.values())}


def repo_place(home: str, start: StartFound, names: Sequence[str] | None) -> ChatPlace | None:
    """Return where a task that names these repos lives, or None when Shabash knows none of them.

    It's the first named that Shabash knows, by its folder's name.

    A repo no chat has been filed under yet is a company of its own, named as build.py will name it (its folder's
    name).
    """
    import checklist_text

    for name in names or []:
        # names as the mailbox writes them (checklist_text.repo_name), the folder's own repos first
        r = next(
            (
                r
                for r in [*(start.get("known") or []), *(start.get("all") or [])]
                if checklist_text.repo_name(r.get("name")) == name
            ),
            None,
        )
        if not r:
            continue
        w = where(r["path"], home)
        if w:
            return w
        if not flags.is_folder_ticked(r["path"], "chat-tracking"):
            continue
        found = gitplace.find_checkout(r["path"], "chat-tracking")  # git's own files first, as where() reads them
        if found:
            branch = found.branch
        else:
            import subprocess

            try:
                argv = [
                    programpaths.require_program("git"),
                    "-C",
                    r["path"],
                    "rev-parse",
                    "--symbolic-full-name",
                    "HEAD",
                ]
                out = programruns.run_captured(argv, "chat-tracking", timeout=2)
            except subprocess.TimeoutExpired:  # too slow: not a place Shabash can name now, said in hook-errors.log
                agentio.trace("a repo's place: git didn't answer in time")
                continue
            except OSError:  # git missing: not a place Shabash can name
                continue
            branch = named_branch(_plain(out.stdout.strip())) if out.returncode == 0 else None  # detached: no branch
        return _ticked_place(r, branch)
    return None


def _ticked_place(r: PlaceRepo, branch: str | None) -> ChatPlace:
    """Return the place of a ticked repo no session has been filed under yet, on the branch given.

    It's a company of its own, named as build.py will name it (its folder's name).
    """
    p: Project = {
        "title": "",
        "sessions": [],
        "commit_days": [],
        "key": r["name"],
        "slug": make_thread_key(r["name"]),
        "paths": [r["path"]],
        "threads": [],
        "git": {"github": r.get("github"), "default": r.get("default")},
    }
    return ChatPlace(p, r["path"], branch, branch is None or branch == r.get("default"))


def session_place(home: str, sid: str | None, start: StartFound) -> ChatPlace | None:
    """Return where the task of a session in a folder of repos lives, or None when nothing says.

    That's its thread's company (by the id it was joined by), else the first repo it named; None before it
    has a task, or when it named neither.
    """
    m = chat_marks.last_mark(home, sid) if sid else None
    named = m.get("repos") if m else None  # the repos its task named
    mid = m.get("id") if m else None
    slug = threadid.project_slug(threadid.resolve_any_id(mid))  # the project the thread was born in, set in its ID
    if slug:
        try:
            p = next((p for p in lastbuild.data_projects(home) if p.get("slug") == slug), None)
        except (OSError, ValueError):  # no data.json yet: the repos it named, below
            p = None
        root = next((x for x in (p.get("paths") if p else None) or [] if is_folder(x)), None)
        w = where(root, home) if root else None
        if w:
            return w
    return repo_place(home, start, named) if named else None


def is_folder(folder: str) -> bool:
    """Whether a folder of the person's is there, with the look recorded.

    It's os.path.isdir's answer; reads.py records the look.
    """
    return reads.is_folder(folder, "chat-tracking")


def stray_repo(e: Event, home: str) -> tuple[str, list[str], ListFile] | None:
    """Return the repo an edit is in when the session's task doesn't name it, or None.

    The answer is (the repo, the repos its thread names, the thread's list), when a chat from a folder of
    repos edits a repo Shabash knows that its task's `Repos:` line doesn't name.

    None otherwise: a chat inside a repo, a task with no Repos line yet, or a file in none of the known repos.
    """
    path = tool_call.edited_path(e)
    start = start_of(e.get("cwd"), home) if path else None
    sid = agentio.session_id(e)
    if not (path and start and sid):  # no path, no start
        return None
    tasks = chat_marks.session_tasks(home, sid)
    w = session_place(home, sid, start) if tasks else None
    if not w:
        return None
    import checklist_text

    tid = chat_marks.thread_of(tasks[-1][1])
    c = chat_marks.thread_list(w.project["key"], tid)
    if not c or not c["repos"]:
        return None
    names = c["repos"]
    repo = next(
        (
            r
            for r in [*(start.get("known") or []), *(start.get("all") or [])]
            if r.get("path") and (path == r["path"] or path.startswith(r["path"] + os.sep))
        ),
        None,
    )
    name = checklist_text.repo_name((repo or {}).get("name"))
    if not name or name in names:
        return None
    return name, names, c


def note_stray_edit(e: Event, home: str) -> None:
    """Add a repo to the task's list of repos after an edit there that the task didn't name.

    The guard asked and the person said yes, or the guard is off: the repo goes on the task's `Repos:` line,
    so the record says where its work is.
    """
    got = stray_repo(e, home)
    if got:
        import listheader, threadfiles

        if not threadfiles.save_head_change(
            home, got[2]["path"], repos=[got[0]]
        ):  # a typed thread's: a line of its record
            listheader.add_repos(got[2], [got[0]])


def place_of(cwd: str | None, home: str, sid: str | None = None, cloud: tuple[str | None] | None = None) -> PlaceFn:
    """Return a function that gives the session's place, worked out at most once in this run.

    It asks where(cwd, home): a prompt asks it for the note, the checklist and a task the session is
    leaving, and each answer costs git and a read of data.json.

    Asked only when first wanted, so nothing is read sooner; an error isn't kept, so a second ask runs it again and
    raises as before. In a folder of repos or a planning repo (start_of), the place of the task the session is on,
    when it has one (session_place). cloud: a Claude cloud session's event (cloudinbox.hand_on), as (its branch,): its
    project is this folder's, its branch the one it works on in the cloud, never the one checked out here. A cloud
    session on the default branch, or detached there ("HEAD"), is on the default's place, as a local one is (on_branch):
    its thread never takes that branch.
    """
    got: list[ChatPlace | None] = []

    def place() -> ChatPlace | None:
        if not got and cloud is not None:
            w = where(cwd, home)
            got.append(on_branch(w, cloud[0]) if w else None)
        if not got:
            w = where(cwd, home)
            start = start_of(cwd, home) if sid else None
            got.append((session_place(home, sid, start) or w) if start else w)
        return got[0]

    return place


def known_place(place: PlaceFn | None, cwd: str | None, home: str) -> ChatPlace | None:
    """Return the session's place, from the caller's kept answer when it has one.

    That's the caller's place_of (asked once a run), else where(cwd, home).
    """
    return place() if place else where(cwd, home)


def project_slug(p: Project) -> str:
    """Return the slug a project's new task IDs start with.

    It's build.py's for the project (data.json's "slug"), else one made from its key.
    """
    return str(p.get("slug") or make_thread_key(p["key"]))


def list_place(
    home: str, rec: TookMark, cwd: str | None, place: PlaceFn | None = None
) -> tuple[ChatPlace | None, StartFound | None]:
    """Return where a task's checklist goes, and the folder of repos it started in.

    That folder is given only when the task names its repos, else None.
    """
    start = start_of(cwd, home) if rec.get("repos") else None
    w = repo_place(home, start, rec["repos"]) if start else None
    return w or known_place(place, cwd, home), start


def kept_folder(home: str, sid: str) -> str | None:
    """Return the folder last kept for a session, or None with none kept.

    chat_cwd kept it: where the chat last worked outside Shabash's own data folder, and in a ticked repo
    once it has.
    """
    k = chatfolders.read_kept_folder(home, sid)
    return k[0] if k else None


def chat_cwd(cwd: str | None, home: str, sid: str | None, keep: bool = True) -> str | None:
    """Return the folder a session's work is in, and keep it for later events.

    It's the chat's own folder, kept per session, unless that's Shabash's data folder or its to-do lists
    (~/.shabash/checklists), where no work lives: then the last folder it worked in before, or the nearest
    folder above it still there once it's removed.

    So a chat that ticks a list there is still in its repo, and one that names its next task right after removing its
    work copy files it under that repo's thread. A chat that steps out of a ticked repo into a folder that isn't keeps
    the repo, which is what makes the chat Shabash's (whose_chat.ours): the folder it's in is still what this gives. A
    work copy of a ticked repo outside the ticked folders is kept with that repo. keep: False only says it: the status
    line runs in a chat with no event, and a folder kept means the hooks heard one (live.hooks_heard).
    """
    if not cwd or not sid or not re.fullmatch(r"[A-Za-z0-9_-]+", sid):
        return cwd  # a session id that can't be a file name: its own folder, as before
    real, top = os.path.realpath(cwd), os.path.realpath(home)
    lists = os.path.join(top, "checklists")
    p = os.path.join(home, chatfolders.KEPT, sid)
    if real in (top, lists) or real.startswith(lists + os.sep):
        kept = kept_folder(home, sid)
        if kept is None:  # never worked anywhere else: its own folder, as before
            return cwd
        # a kept folder since removed (a work copy taken out after its merge) is in the folder above it
        while kept and not is_folder(kept) and os.path.dirname(kept) != kept:
            kept = os.path.dirname(kept)
        return kept if kept and is_folder(kept) else cwd
    if not keep or kept_folder(home, sid) == cwd:
        return cwd
    allowed = flags.allowed_folders()
    repo = cwd if flags.in_folders(cwd, allowed) else whose_chat.copy_of(cwd)
    if not repo and chatfolders.still_kept(home, sid, allowed):
        return cwd
    try:
        os.makedirs(os.path.dirname(p), exist_ok=True)
        own.write_text(p, cwd if repo in (cwd, None) else f"{cwd}\n{repo}")
    except OSError:
        agentio.trace("chat_cwd: keep folder")
    return cwd


def outside_copy(home: str, chat: str | None, folder: str, sid: str | None = None) -> tuple[ChatPlace, str] | None:
    """Return the place and branch of a worktree outside the ticked folders, or None for any other folder.

    It's (the repo's place, the branch) when folder is a work copy of a ticked repo, checked out outside the folders
    the person ticked (an agent's worktree in a temp folder, say, or Codex's under ~/.codex/worktrees), whichever ticked
    repo it was made from, not only the one the chat is in.

    The repo is the one whose .git/worktrees names the copy (whose_chat.copy_of, as git itself links a worktree to its
    repo), else the chat's own (a repo the app's last build doesn't know yet); the branch is from that repo's
    `git worktree list`, so git runs only in the folder the person ticked (rule 1), the way the engine names such copies
    without opening them (checkouts.py). If the shell starts outside a selected repo, use the session's saved folder.
    None for any other folder, or a copy with no branch checked out.
    """
    if sid and not flags.is_folder_ticked(chat, "chat-tracking"):
        chat = kept_folder(home, sid)
    w = where(whose_chat.copy_of(folder) or chat, home)
    if not w or not in_git(w):
        return None
    real = os.path.realpath(folder)
    for path, b in worktrees(w.folder, 3) or []:  # git can't say: the commit goes unstamped, as before
        if b and os.path.realpath(path) == real:
            return on_branch(w, b), b
    return None


def linked_copies(root: str) -> list[tuple[str, str | None]] | None:
    """List the worktrees of a repo without its own folder, or None when git can't say.

    Each is a folder and its branch (worktrees), for the repo at root.
    """
    found = worktrees(root, 2)
    return None if found is None else found[1:]


def worktrees(root: str, seconds: float) -> list[tuple[str, str | None]] | None:
    """List each worktree of a repo with its branch, or None when git can't say in time.

    They're the folders `git worktree list` shows for the repo at root, the repo's own folder first, with
    the branch checked out there (None for a detached one). seconds is how long git gets.

    Run in a folder the person ticked, or a work copy of one (rule 1).
    """
    r = programpaths.ask_git(root, "worktree", "list", "--porcelain", why="chat-tracking", timeout=seconds)
    if r is None:
        return None
    if r.returncode:
        return None  # not a repo, or git refused: nothing it showed
    out: list[tuple[str, str | None]] = []
    for line in r.stdout.splitlines():
        if line.startswith("worktree "):
            out.append((line[len("worktree ") :], None))
        elif line.startswith("branch refs/heads/") and out:
            out[-1] = (out[-1][0], line[len("branch refs/heads/") :])
    return out


def place_or_copy(cwd: str, near: str | None, home: str, sid: str | None = None) -> ChatPlace | None:
    """Return a folder's place, found through its repo for a worktree outside the ticked folders.

    That's where(cwd), or for such a work copy its repo's place on the copy's branch (outside_copy).
    """
    if flags.is_folder_ticked(cwd, "chat-tracking"):
        return where(cwd, home)
    copy = outside_copy(home, near, cwd, sid)
    return copy[0] if copy else None
