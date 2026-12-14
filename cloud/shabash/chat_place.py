"""Where a chat's folder is in Shabash: its project, repo and branch (where, asked once a run), the folder of repos
or planning repo it started in, the folder a chat works in, and an edit outside the repos its thread names. Part of
the prompt hook (session_event.py)."""

from __future__ import annotations

import os, json, re  # datetime and subprocess load where they're used: after most tool calls neither is needed
import agentio, base, chatfolders, flags, own, reads, threadid, gitplace  # the hooks' shared modules, most of them copies of the engine's
import chat_marks, tool_call, whose_chat  # the session-event hook's other parts (session_event.py)
from session_types import ChatPlace as ChatPlace  # where()'s answer, named here where most callers read it

TYPE_CHECKING = False  # never true when it runs; mypy reads it as True
if TYPE_CHECKING:
    import subprocess
    from typing import Sequence

    from typing_extensions import TypeGuard  # typing's own from 3.10

    from records_carried import ListFile
    from records_setup import PlaceRepo, PlaceStart, StartFound
    from records_thread import Project
    from records_session import TookMark
    from session_types import Callable, Event, PlaceFn


def default_of(p: Project) -> str | None:
    """A project's default branch as Shabash found it (origin, GitHub, or the person), or None when nothing says
    which: never a guess."""
    return (p.get("git") or {}).get("default") or None


def default_now(p: Project, remotes: Sequence[str], git: Callable[..., str | None]) -> set[str]:
    """Name every branch that git or the last build says is the repo's default branch.

    git's own copy of each remote's HEAD (refs/remotes/<remote>/HEAD, which clone and fetch take from the remote)
    and the build's (default_of: GitHub's answer or the person's) each lag in their own way: the build's until a build
    reads the repo again, after a rename or a new remote on this Mac; git's after a rename on GitHub, since fetch keeps
    the copy it has. A branch either names is held as the default, so neither lag lets a push through. A copy whose
    branch is gone (the rename on GitHub, pruned) says nothing. git runs git in the repo's folder, the hold's own way,
    with its own time limit and its own answer to a git that fails."""
    kept = default_of(p)
    return set(git_defaults(remotes, git)) | ({kept} if kept else set())


def git_defaults(remotes: Sequence[str], git: Callable[..., str | None]) -> list[str]:
    """List the default branches git's copies of the remotes name, skipping any whose branch is gone."""
    names = []
    for r in remotes:
        ref = f"refs/remotes/{r}/HEAD"
        name = (git("symbolic-ref", "--short", "-q", ref) or "").strip().removeprefix(f"{r}/")
        if name and git("rev-parse", "-q", "--verify", ref):
            names.append(name)
    return sorted(set(names))


def _here(folder: str) -> tuple[list[str], Callable[..., str | None]]:
    """Give the remotes of the repo checked out in a folder, and a way to run git there.

    A git that fails or runs past two seconds says nothing."""
    import subprocess

    def git(*a: str) -> str | None:
        try:
            r = reads.run_captured([flags.program("git"), "-C", folder, *a], "chat-tracking", timeout=2)
        except (OSError, subprocess.TimeoutExpired):
            return None
        return r.stdout if r.returncode == 0 else None

    return (git("remote") or "").split(), git


def default_here(folder: str, p: Project) -> set[str]:
    """Name every branch git or the build says is the default of the repo checked out in a folder.

    default_now by every remote the repo has, for a hold on a commit, pull or PR there."""
    remotes, git = _here(folder)
    return default_now(p, remotes, git)


def one_default_here(folder: str, p: Project) -> str | None:
    """Name the one default branch of the repo in a folder, or None when nothing says.

    git's live copy when its remotes agree on one, else the build's: git's is the newer whenever it exists, and the
    build's is the answer when git keeps none or its remotes disagree."""
    remotes, git = _here(folder)
    live = git_defaults(remotes, git)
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
            if ghrepo.same(repo, ghrepo.parse_github(url))
        }
    )


def where(cwd: str | None, home: str, projects: list[Project] | None = None, copies: bool = False) -> ChatPlace | None:
    """(project from data.json, its folder, branch or None, on the default branch) for a folder Shabash knows, else
    None. A repo is found from any of its worktrees; a folder with no git (research, writing) by the project it's in.
    projects: data.json's, when the caller has read them (repo_at); else read here. copies: a work copy of a ticked repo
    outside the folders the person ticked is in that repo too (whose_chat.takes), for the blocks."""
    if not cwd:
        return None
    if not (whose_chat.takes if copies else flags.ticked)(cwd, "chat-tracking"):
        return None  # a folder the person didn't tick in Setup: no git run in it, nothing read
    got = _root_branch(cwd)
    if got is None:
        return None
    root, branch = got
    try:
        projects = data_projects(home) if projects is None else projects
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


def in_git(w: ChatPlace) -> bool:
    """Whether the chat's place is in git: a branch checked out, or its folder inside a repo by git's own files on
    disk (gitplace.outside, as where() asks it: no process). where() always gives a folder, the chat's own where
    there's no repo, so the folder's being there never says it; a detached checkout or a repo with no commit yet has
    no branch and is still in one. Asked of the folder itself, never the project's mark (repo_reads.NO_GIT), which says
    only its first folder, and a project's folders can be some in git and some not."""
    return w.branch is not None or not gitplace.outside(w.folder, "chat-tracking")


def has_changes(w: ChatPlace, cwd: str) -> bool:
    """Whether the chat's place has work for git to carry: it is in a repo (in_git) and the chat's own checkout has
    uncommitted changes, commits no remote has, or a branch ahead of the default branch on origin. A send names a
    commit, push or PR only then, so a session in a folder with no repo, or with nothing changed, is never asked
    to commit, push or open a PR. False where git gives no answer: nothing is asked of work no one can see.
    cwd: the folder the chat works in (the event's, kept by session in chat_cwd), where where() gave w. git runs
    there, never in the repo's folder (w.folder): in a work copy of its own, that folder has another status and HEAD,
    and a chat in a worktree is asked only about its own."""
    if not in_git(w):
        return False
    import subprocess

    def g(*a: str) -> str:
        try:
            r = reads.run_captured([flags.program("git"), "-C", cwd, *a], "chat-tracking", timeout=3)
        except (OSError, subprocess.TimeoutExpired):
            return ""
        return r.stdout.strip() if r.returncode == 0 else ""

    if g("status", "--porcelain", "--untracked-files=normal"):
        return True
    # either count past 0 says yes, so the one a feature branch usually has (ahead of the default branch) is asked
    # first, and the other only when it says no: one git fewer, the same answer
    default = default_of(w.project)
    if (
        default
        and w.branch
        and w.branch != default
        and g("rev-list", "--count", f"origin/{default}..HEAD") not in ("", "0")
    ):
        return True
    return g("rev-list", "--count", "HEAD", "--not", "--remotes") not in ("", "0")


def _root_branch(cwd: str) -> tuple[str | None, str | None] | None:
    """(the repo a ticked repo's folder is in, even from a worktree, or None outside every repo; its branch, None when
    detached), or None when git can't say now (too slow, or missing)."""
    import subprocess

    def g(*a: str) -> subprocess.CompletedProcess[str]:
        return reads.run_captured([flags.program("git"), "-C", cwd, *a], "chat-tracking", timeout=2)

    root: str | None
    branch: str | None
    found = gitplace.find(cwd, "chat-tracking")  # git's own files: no process, so a busy Mac can't make it miss
    if found:
        top, _, common, branch = found
        root = os.path.dirname(common) if common.endswith(".git") else top
    elif gitplace.outside(cwd, "chat-tracking"):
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
    if root and branch in ("", "HEAD"):
        # a detached checkout (a worktree switched to origin/main, a rebase stopped part way) is still its repo, on no
        # branch: its tasks get their IDs and lists, and a close is kept, as in a folder with no git, so a task named
        # there is never a second thread of the same work
        branch = None
    return root, branch


def repo_at(folder: str | None, home: str) -> ChatPlace | None:
    """The place whose rules hold a git step run in folder: where(folder, home), else the ticked repo folder is in as
    places.json lists it, before any chat was filed under it (docs/SETTINGS.md §2: a chat started in a folder of repos
    runs `cd web && ...`, and web's own rules hold it). Matched by the repo's own path, never by where the chat was
    filed, and from any of its work copies (whose_chat.takes). None for a folder not a ticked repo's, outside every
    repo, or one neither file knows, and while data.json can't be read: places.json names a repo by its folder, which
    data.json may have merged into another name (an alias), so a hold acts on nothing for that call rather than on a
    guessed place."""
    try:
        projects: list[Project] | None = data_projects(home)  # read once: where() and the fallback go by the same read
    except (OSError, ValueError):  # no data.json yet, or mid-write: where() alone, and no fallback for this call
        projects = None
    w = where(folder, home, projects, copies=True)
    if w or projects is None or not folder or not whose_chat.takes(folder, "chat-tracking"):
        return w
    got = _root_branch(folder)
    if not got or not got[0]:
        return None
    root, branch = got
    r = next((r for r in places_repos(home) if os.path.realpath(r["path"]) == root), None)
    return _ticked_place(r, branch) if r else None


REMOTE_SECONDS = 2  # for every ticked folder git is asked about, of the 5 Claude Code gives the hook


class OnGitHub:
    """Which GitHub repo each ticked folder's PRs go to, for the merges in one step. By the address the last build kept
    for it; git is asked only in a ticked folder with none kept (another folder of a project with several, or a repo
    whose remote was added since), once each, every answer in by REMOTE_SECONDS from began."""

    def __init__(self, home: str, began: float) -> None:
        self.home, self.until = home, began + REMOTE_SECONDS
        self._asked: dict[str, str | None] = {}
        self._forks: dict[str, object] | None = None
        self._now: dict[str, str] | None = None

    def folders(self, repo: str) -> list[str]:
        """The ticked folders, of those data.json and places.json name, whose PRs go to this repo (owner/name, in any
        letter case, by any name a merge reaches it by: _is): a merge that names it is held by their blocks wherever
        it's run (mergegate.named_in)."""
        return [f for f, at in self._kept().items() if self._is(f, at or self._pr_repo(f), repo)]

    def _is(self, folder: str, mine: str | None, repo: str) -> bool:
        """Whether repo is mine, the repo folder's PRs go to, by its name or one GitHub gave the same repo, so a
        rename keeps its holds: its names as the last Refresh kept them (ghrepo.known_as), so a
        merge by its name now or an old one is held, but not by a name it got since, nor by an old one a ticked folder's
        repo has now (ghrepo.reached_by): GitHub sends that name to the other repo."""
        import ghrepo

        if self._now is None:
            self._now = {}
            for f, at in self._kept().items():
                names = self._known(f, at or self._pr_repo(f))
                if names:
                    self._now[f] = names[0]
        taken = [n for f, n in self._now.items() if f != folder]
        return any(ghrepo.same(n, repo) for n in ghrepo.reached_by(self._known(folder, mine), taken))

    def _known(self, folder: str, mine: str | None) -> list[str]:
        """Every name GitHub gave mine, the repo folder's PRs go to, as the last Refresh kept them (ghrepo.known_as)."""
        import ghrepo

        if self._forks is None:
            self._forks = own.read_dict(os.path.join(self.home, ghrepo.FORKS_FILE)) or {}
        return ghrepo.known_as(self._forks, folder, mine)

    def names(self) -> tuple[str, ...]:
        """Every name of every ticked folder's repo (_known): what a variable in a merge's words is looked for as
        (ghsteps.spellings)."""
        return tuple(dict.fromkeys(n for f, at in self._kept().items() for n in self._known(f, at or self._pr_repo(f))))

    def _kept(self) -> dict[str, str | None]:
        """Each ticked folder, with the address kept for it."""
        kept = {os.path.realpath(r["path"]): r.get("github") for r in places_repos(self.home)}
        try:
            projects = data_projects(self.home)
        except (OSError, ValueError):  # no data.json yet, or mid-write: the repos places.json has
            projects = []
        for p in projects:
            paths = [os.path.realpath(x) for x in p.get("paths") or [] if flags.ticked(x, "chat-tracking")]
            alone = (p.get("git") or {}).get("github") if len(paths) == 1 else None
            kept.update({x: kept.get(x) or alone for x in paths})
        return {f: at for f, at in kept.items() if flags.ticked(f, "chat-tracking")}

    def judged_there(self, folder: str | None, repo: str) -> bool:
        """Whether a merge run in folder that names repo is judged by another ticked folder's blocks (mergegate.named_in)
        and not by folder's: folder's own repo on GitHub is known and isn't repo by any name (_is), and the address kept
        for a ticked folder is, or one GitHub gave it. Everything else is folder's to hold: a repo that isn't ticked
        may be its own under a name it got since the last Refresh, or its upstream."""
        import ghrepo

        kept = self._kept()
        named = any(ghrepo.same(n, repo) for f, at in kept.items() for n in self._known(f, at))
        w = repo_at(folder, self.home) if named else None
        root = os.path.realpath(w.folder) if w else ""
        mine = kept.get(root) or (self._pr_repo(root) if root else None)
        return mine is not None and not self._is(root, mine, repo)

    def _pr_repo(self, folder: str) -> str | None:
        """The repo folder's PRs go to, decided as the engine decides it (ghrepo.pr_repo, ghrepo_read.github_repo): the
        person's answer in Shabash, else their `gh repo set-default`, which gh itself takes first too (cli/cli
        context.go: a remote's gh-resolved), else the repo it pushes to; git isn't asked when the person answered. None
        when git doesn't answer in time."""
        import ghrepo

        if folder not in self._asked:
            told = ghrepo.told((flags.settings() or {}).get("repos"), folder)
            self._asked[folder] = ghrepo.pr_repo_asked(lambda *ask: self._git(folder, *ask), told)
        return self._asked[folder]

    def _git(self, folder: str, *ask: str) -> str | None:
        """git's answer in folder: "" when it says no (no such setting), None when it doesn't answer by self.until."""
        import time

        left = self.until - time.monotonic()
        r = flags.ask_git(folder, *ask, why="chat-tracking", timeout=left) if left > 0 else None
        return None if r is None else r.stdout if r.returncode == 0 else ""


def _git_place(g: Callable[..., subprocess.CompletedProcess[str]]) -> tuple[str | None, str | None]:
    """where()'s questions asked of git (g runs git in the folder): (the repo, the branch). Raises what g raises."""
    # the three questions in one git: its answers, one line each, when all three have one. Otherwise (no commits
    # yet, inside the .git folder, a bare repo, a path with a line break) each is asked on its own, as git
    # stops at the first it can't answer
    both = g("rev-parse", "--path-format=absolute", "--git-common-dir", "--show-toplevel", "--abbrev-ref", "HEAD")
    lines = both.stdout.split("\n")
    if both.returncode == 0 and len(lines) == 4 and lines[3] == "" and all(x.strip() for x in lines[:3]):
        common, top, branch = (x.strip() for x in lines[:3])
        return (os.path.realpath(os.path.dirname(common)) if common.endswith(".git") else os.path.realpath(top)), branch
    # the repo itself, even from a worktree: the parent of the shared .git folder
    common = g("rev-parse", "--path-format=absolute", "--git-common-dir").stdout.strip() or ""
    top = g("rev-parse", "--show-toplevel").stdout.strip()
    root = (
        os.path.realpath(os.path.dirname(common)) if common.endswith(".git") else os.path.realpath(top) if top else None
    )
    return root, (g("rev-parse", "--abbrev-ref", "HEAD").stdout.strip() if root else None)


# this run's projects, by the data folder: (data.json's and hooks-projects.json's identity then, the projects read). A
# hook asks where a chat is several times in one run (7 on a Stop): the files are parsed again only when either changed
_PROJECTS: dict[str, tuple[tuple[tuple[int, int, int], tuple[int, int, int] | None], list[Project]]] = {}


def _stamp(p: str) -> tuple[int, int, int] | None:
    """The file's (modified time, size, inode), None when it isn't there or can't be looked at."""
    try:
        st = own.stat(p)
    except OSError:
        return None
    return st.st_mtime_ns, st.st_size, st.st_ino


def data_projects(home: str) -> list[Project]:
    """The projects in data.json (what the app last built), [] when it has none. Raises what reading it raises: each
    caller decides what a missing or unreadable file means. From build's copy without the sessions (hooks-projects.json,
    build.save_hooks_index) when it was made from the data.json on disk: the same projects, without parsing a long
    history on every prompt; else data.json itself. Read once a run while neither file changes (_PROJECTS); the
    callers only read what it gives."""
    data = _stamp(os.path.join(home, "data.json"))
    key = (data, _stamp(os.path.join(home, "hooks-projects.json"))) if data else None
    kept = _PROJECTS.get(home)
    if key and kept and kept[0] == key:
        return kept[1]
    got = _read_projects(home)
    if key:
        _PROJECTS[home] = (key, got)
    return got


def _read_projects(home: str) -> list[Project]:
    """data_projects' read of the files themselves."""
    try:
        st = own.stat(os.path.join(home, "data.json"))
        with own.open_text(os.path.join(home, "hooks-projects.json")) as fh:
            idx: object = json.load(fh)
        projects = idx.get("projects") if isinstance(idx, dict) else None
        if (
            isinstance(idx, dict)
            and idx.get("data") == [st.st_mtime_ns, st.st_size, st.st_ino]
            and isinstance(projects, list)
        ):
            return projects
    except (FileNotFoundError, ValueError):  # no copy, or none for this data.json: data.json is read, raising its own
        pass
    except OSError:
        base.log_failure("chat_place.read_projects")  # anything else is a failure, said; the same fallback follows
    with own.open_text(os.path.join(home, "data.json")) as fh:
        return json.load(fh).get("projects") or []


# ---------- a chat started in a folder of repos, or a planning repo (places.json, docs/WHERE-WORK-LIVES.md) ----------

MANY = ("repos", "planning")  # the kinds of start whose work goes in other repos (kinds.START_KINDS)


_STARTS: dict[tuple[str, str], StartFound | None] = {}  # this run's answers: a prompt asks up to three times


def forget_starts() -> None:
    """start_of's answers are let go: a program that lives longer than one hook run (Shabash's helper) asks afresh."""
    _STARTS.clear()


def start_of(cwd: str | None, home: str) -> StartFound | None:
    """The folder of repos or planning repo this chat started in, as places.json has it, with its repos' records under
    "known"; None in a folder not ticked in Setup, or anywhere else (a repo: as before).
    Read once per run of the hook."""
    if not cwd:
        return None
    if (cwd, home) not in _STARTS:
        _STARTS[(cwd, home)] = _start_of(cwd, home)
    return _STARTS[(cwd, home)]


def _start_of(cwd: str, home: str) -> StartFound | None:
    if not flags.ticked(cwd, "chat-tracking"):
        return None
    d = _places_file(home)
    if d is None:
        return None
    starts, repos = d
    here = os.path.realpath(cwd)
    s = next((s for s in starts if _is_start(s) and s.get("path") == here and s.get("kind") in MANY), None)
    if not s:
        return None
    by = {r["path"]: r for r in repos if _is_repo(r)}
    known = [by[r] for r in s.get("repos") or [] if isinstance(r, str) and r in by]
    return {**s, "known": known, "all": list(by.values())}


def _places_file(home: str) -> tuple[list[object], list[object]] | None:
    """(the starts, the repos) of places.json as the build wrote it, each [] when it has none; None before one was
    written or when it doesn't read as a record."""
    d = own.read_dict(os.path.join(home, "places.json"))
    if d is None:  # no places.json yet (no build since the switch came), or one that doesn't read: nothing known
        return None
    starts, repos = d.get("starts"), d.get("repos")
    return (starts if isinstance(starts, list) else []), (repos if isinstance(repos, list) else [])


def places_repos(home: str) -> list[PlaceRepo]:
    """Every repo places.json lists, [] when there's none to read."""
    d = _places_file(home)
    return [r for r in d[1] if _is_repo(r)] if d else []


def _is_start(s: object) -> TypeGuard[PlaceStart]:
    """A start as the build writes it (places.starts_of): a record."""
    return isinstance(s, dict)


def _is_repo(r: object) -> TypeGuard[PlaceRepo]:
    """A repo as the build writes it (places.repo_record): a record whose folder is named by text. One whose path
    isn't names no folder: it's left out, as one with no path was."""
    return isinstance(r, dict) and isinstance(r.get("path"), str) and bool(r["path"])


def repo_place(home: str, start: StartFound, names: Sequence[str] | None) -> ChatPlace | None:
    """Where a task that names these repos lives: the first named that Shabash knows, by its folder's name. A repo no
    chat has been filed under yet is a company of its own, named as build.py will name it (its folder's name)."""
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
        if not flags.ticked(r["path"], "chat-tracking"):
            continue
        found = gitplace.find(r["path"], "chat-tracking")  # git's own files first, as where() reads them
        if found:
            branch = found.branch
        else:
            import subprocess

            try:
                argv = [flags.program("git"), "-C", r["path"], "rev-parse", "--abbrev-ref", "HEAD"]
                out = reads.run_captured(argv, "chat-tracking", timeout=2)
            except subprocess.TimeoutExpired:  # too slow: not a place Shabash can name now, said in hook-errors.log
                agentio.trace("a repo's place: git didn't answer in time")
                continue
            except OSError:  # git missing: not a place Shabash can name
                continue
            branch = out.stdout.strip() if out.returncode == 0 else None
            branch = None if branch in ("", "HEAD") else branch  # detached: its repo, on no branch (where)
        return _ticked_place(r, branch)
    return None


def _ticked_place(r: PlaceRepo, branch: str | None) -> ChatPlace:
    """A ticked repo no chat has been filed under yet, as a company of its own named as build.py will name it (its
    folder's name), on branch."""
    p: Project = {
        "title": "",
        "sessions": [],
        "commit_days": [],
        "key": r["name"],
        "slug": _slug(r["name"]),
        "paths": [r["path"]],
        "threads": [],
        "git": {"github": r.get("github"), "default": r.get("default")},
    }
    return ChatPlace(p, r["path"], branch, branch is None or branch == r.get("default"))


def session_place(home: str, sid: str | None, start: StartFound) -> ChatPlace | None:
    """Where the task a chat in a folder of repos is on lives: its thread's company (by the id it was joined by), else
    the first repo it named; None before it has a task, or when it named neither."""
    m = chat_marks.last_mark(home, sid) if sid else None
    named = m.get("repos") if m else None  # the repos its task named
    mid = m.get("id") if m else None
    slug = threadid.project_slug(threadid.resolve(mid))  # the project the thread was born in, set in its ID
    if slug:
        try:
            p = next((p for p in data_projects(home) if p.get("slug") == slug), None)
        except (OSError, ValueError):  # no data.json yet: the repos it named, below
            p = None
        root = next((x for x in (p.get("paths") if p else None) or [] if is_folder(x)), None)
        w = where(root, home) if root else None
        if w:
            return w
    return repo_place(home, start, named) if named else None


def is_folder(folder: str) -> bool:
    """Whether a folder of the person's is there (os.path.isdir), the look recorded (reads.py)."""
    return reads.isdir(folder, "chat-tracking")


def stray_repo(e: Event, home: str) -> tuple[str, list[str], ListFile] | None:
    """(the repo an edit is in, the repos its thread names, the thread's list) when a chat from a folder of repos edits
    a repo Shabash knows that its task's `Repos:` line doesn't name; None otherwise: a chat inside a repo, a task with
    no Repos line yet, or a file in none of the known repos."""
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
    """After an edit in a repo the task doesn't name (the guard asked and the person said yes, or the guard is off):
    the repo goes on the task's `Repos:` line, so the record says where its work is."""
    got = stray_repo(e, home)
    if got:
        import listheader, threadfiles

        if not threadfiles.sized(home, got[2]["path"], repos=[got[0]]):  # a typed thread's: a line of its record
            listheader.add_repos(got[2], [got[0]])


def place_of(cwd: str | None, home: str, sid: str | None = None, cloud: tuple[str | None] | None = None) -> PlaceFn:
    """where(cwd, home), asked at most once in this run: a prompt asks it for the note, the checklist and a task the
    session is leaving, and each answer costs git and a read of data.json. Asked only when first wanted, so nothing is
    read sooner; an error isn't kept, so a second ask runs it again and raises as before. In a folder of repos or a
    planning repo (start_of), the place of the task the session is on, when it has one (session_place). cloud: a Claude
    cloud session's event (cloudinbox.hand_on), as (its branch,): its project is this folder's, its branch the one it
    works on in the cloud, never the one checked out here, and never the default branch."""
    got: list[ChatPlace | None] = []

    def place() -> ChatPlace | None:
        if not got and cloud is not None:
            w = where(cwd, home)
            got.append(w._replace(branch=cloud[0], on_default=False) if w else None)
        if not got:
            w = where(cwd, home)
            start = start_of(cwd, home) if sid else None
            got.append((session_place(home, sid, start) or w) if start else w)
        return got[0]

    return place


def known_place(place: PlaceFn | None, cwd: str | None, home: str) -> ChatPlace | None:
    """The chat's place: the caller's place_of when it has one (asked once a run), else where(cwd, home)."""
    return place() if place else where(cwd, home)


def _slug(s: str | None) -> str:
    return re.sub(r"[^a-z0-9]+", "-", (s or "").lower()).strip("-")  # build.py's, for a project's slug


def project_slug(p: Project) -> str:
    """The slug a project's new thread IDs start with: build.py's for the project (data.json's "slug")."""
    return str(p.get("slug") or _slug(p["key"]))


def list_place(
    home: str, rec: TookMark, cwd: str | None, place: PlaceFn | None = None
) -> tuple[ChatPlace | None, StartFound | None]:
    """Where a task's to-do list goes, and the folder of repos it started in when it names its repos (else None)."""
    start = start_of(cwd, home) if rec.get("repos") else None
    w = repo_place(home, start, rec["repos"]) if start else None
    return w or known_place(place, cwd, home), start


def kept_folder(home: str, sid: str) -> str | None:
    """The folder chat_cwd last kept for a chat: where it last worked outside Shabash's own data folder, and in a ticked
    repo once it has. None with none kept."""
    k = chatfolders.kept(home, sid)
    return k[0] if k else None


def chat_cwd(cwd: str | None, home: str, sid: str | None, keep: bool = True) -> str | None:
    """The folder a chat's work is in: its own folder, kept per session, unless that's Shabash's data folder or its to-do
    lists (~/.shabash/checklists), where no work lives: then the last folder it worked in before, or the nearest folder
    above it still there once it's removed. So a chat that ticks a list there is still in its repo, and one that names
    its next task right after removing its work copy files it under that repo's thread.
    A chat that steps out of a ticked repo into a folder that isn't keeps the repo, which is what makes the chat
    Shabash's (whose_chat.ours): the folder it's in is still what this gives. A work copy of a ticked repo outside the
    ticked folders is kept with that repo. keep: False only says it: the status line runs in a chat with no event, and a
    folder kept means the hooks heard one (live.hooks_heard)."""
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
        tmp = f"{p}.{os.getpid()}"
        with open(tmp, "w") as fh:
            fh.write(cwd if repo in (cwd, None) else f"{cwd}\n{repo}")
        os.replace(tmp, p)  # whole, never half-written for a hook running at once
    except OSError:
        agentio.trace("chat_cwd: keep folder")
    return cwd


def outside_copy(home: str, chat: str | None, folder: str) -> tuple[ChatPlace, str] | None:
    """(the repo's place, the branch) when folder is a work copy of the ticked repo the chat is in, checked out outside
    the folders the person ticked (an agent's worktree in a temp folder, say). Found from the ticked repo's own `git
    worktree list`, so git runs only in the folder the person ticked (rule 1), the way the engine names such copies
    without opening them (checkouts.py). None for any other folder, or a copy with no branch checked out."""
    w = where(chat, home)
    if not w or not in_git(w):
        return None
    real = os.path.realpath(folder)
    for path, b in worktrees(w.folder, 3) or []:  # git can't say: the commit goes unstamped, as before
        if b and os.path.realpath(path) == real:
            return w._replace(branch=b, on_default=b == (w.project.get("git") or {}).get("default")), b
    return None


def linked_copies(root: str) -> list[tuple[str, str | None]] | None:
    """The work copies of the repo at root (worktrees), its own folder left out: each folder and its branch; None when
    git can't say."""
    found = worktrees(root, 2)
    return None if found is None else found[1:]


def worktrees(root: str, seconds: float) -> list[tuple[str, str | None]] | None:
    """Each folder `git worktree list` shows for the repo at root, the repo's own folder first, with the branch
    checked out there (None for a detached one); None when git can't say within seconds. Run in a folder the person
    ticked, or a work copy of one (rule 1)."""
    r = flags.ask_git(root, "worktree", "list", "--porcelain", why="chat-tracking", timeout=seconds)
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


def place_or_copy(cwd: str, near: str | None, home: str) -> ChatPlace | None:
    """where(cwd), or for a work copy outside the ticked folders, its repo's place on the copy's branch (outside_copy)."""
    if flags.ticked(cwd, "chat-tracking"):
        return where(cwd, home)
    copy = outside_copy(home, near, cwd)
    return copy[0] if copy else None
