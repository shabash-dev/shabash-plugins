"""Bring the work of the agents a chat sends onto its thread's one branch.

One thread is one PR on one branch; an agent's own branch is like a folder of its own, ending in that one branch.

Read from git at each agent's start and finish, matched by Claude Code's agent_id and by commit, never by a branch's
name or a command's words. SubagentStart and SubagentStop both carry the chat's session_id, the agent's agent_id, and
as cwd the agent's own folder, on its own branch made from the chat's commit:

- SubagentStart: the agent is written down with the thread its chat is on now, its folder, branch and starting
  commit, and whether it works on a branch of its own (`on: own`, its folder Claude Code's for it, see _own_folder)
  or one it was given (`on: given`, with the thread that branch is linked to). Its own branch's work is its chat's
  thread's, whatever the chat moves on to; a commit on any other branch counts for the thread that branch is linked
  to: an agent sent to review another thread's PR commits there for that thread. An agent in a folder shared with its
  chat is told, every time, that the chat's other agents may be changing files there too (SHARED), so it never undoes a
  file it didn't change, and commits only the paths it changed.
- SubagentStop: an agent in a folder of its own with changes it never committed is held back once to commit them.
  Then its branch and last commit are written down.
- The chat's Stop (left): each agent whose last line is a stop (a start after it is the agent resumed, working
  again), on a branch of its own, whose last commit is in no thread's branch yet, nor in the chat's branch or the
  default branch they merge on into, by commit, so a deleted or renamed branch never hides work, and work merged on
  asks for nothing. Work rebased on the way is matched by its change, and work seen there is written down as
  landed, so a squash merge that deletes its branch doesn't bring it back. Which thread it's for is the
  chat's to say, not Shabash's: the thread the chat was on when it sent the agent can be another's, as a builder
  sent for one thread while the chat is on another. Work on a given branch, or on a branch linked to a thread when it
  stopped, is that branch's thread's, and asks the chat for nothing. So is work the chat ships as a PR of its own rather than
  merging it into the thread's branch: the branch the agent stopped on has a PR, by the PR's stamp (prmarks: gh
  opened it, or the app filed it by its branch), so it's that PR's task.

Only where the git standard is on (work_level.git_level), for a chat on a thread; elsewhere a workflow's agent has its
folder and chat written down (`worktree`), so the list shows the folder under its chat, and nothing is asked. One line
per event in ~/.shabash/agents.jsonl. Claude Code's agents only: Codex and Cursor send no agent_id."""

from __future__ import annotations

import datetime, os, re

import agentio, base, own, programpaths, programruns

TYPE_CHECKING = False
if TYPE_CHECKING:
    from session_types import Event
    from typing import Callable, Iterable, Mapping, TypedDict

    class Left(TypedDict, total=False):
        """A finished agent's work on no thread's branch, as left lists it.

        Its stop line's agent, head, branch and uncommitted, and its start's place."""

        agent: str
        head: str
        branch: str
        uncommitted: bool
        commits: list[str]  # what its own commits are counted from: where it was sent from, and any that landed
        root: str
        folder: str
        targets: list[str]


FILE = "agents.jsonl"
# what says an agent works on a branch of its own: on_own judges a line's fields by these, and _may_be_own its text
ON_OWN = "own"  # a start line's `on`
AGENT_PREFIX = "agent-"  # the worktree Claude Code makes for the Agent tool's agent: agent-<agent_id>
WORKFLOW_PREFIX = "wf_"  # and for a workflow's, named by the run and a number: wf_c053727c-bd6-14
WORKFLOW_FOLDER = re.compile(WORKFLOW_PREFIX + r"[0-9a-f]+-[0-9a-f]+-\d+")
# said to every agent in a folder shared with its chat: agents sent together start milliseconds apart, so whether
# others are there yet says nothing about whether they will be
SHARED = (
    "Other agents of the chat may be changing files in this folder too: change only your own files, and never "
    "checkout, restore, reset, stash or clean a file you didn't change, since that throws away theirs"
)


def _git(root: str, *a: str) -> tuple[int, str]:
    """Return git's exit code and output for a question asked in a folder Shabash may read.

    (-1, "") when git can't run."""
    r = programpaths.ask_git(root, *a, why="chat-tracking", timeout=2)
    return (-1, "") if r is None else (r.returncode, r.stdout.strip())


def _write(home: str, rec: Mapping[str, object]) -> None:
    line = {**rec, "at": datetime.datetime.now().isoformat(timespec="seconds")}
    base.append_lines(os.path.join(home, FILE), [line])


def _lines(home: str, may: Callable[[str], bool]) -> list[dict[str, object]]:
    """Return the agents log's lines whose text a reader can use, oldest first.

    The log is never cut, so only those are parsed, and the reader judges them by their fields. may says which: it's
    given a line's text and looks for text every line it wants has. A string is in its line as it is unless the line has
    a backslash (JSON can write any character as an escape), so a line with one is always parsed. A line whose agent
    isn't text is no agent's."""
    try:
        lines = own.read_lines(os.path.join(home, FILE))
    except OSError:  # no agent written down yet
        return []
    return [m for m in base.json_records(x for x in lines if "\\" in x or may(x)) if isinstance(m.get("agent"), str)]


def records(home: str, sid: str) -> list[dict[str, object]]:
    """Return this chat's agents' lines, oldest first."""
    return [m for m in _lines(home, lambda x: sid in x) if m.get("sid") == sid]


def _started_in(home: str, folder: object) -> list[dict[str, object]]:
    """Return the lines that can say who started first in a workflow's folder.

    For any other folder there are none, and the log isn't read: only a workflow's is settled by them (_own_folder)."""
    path = str(folder)
    if not WORKFLOW_FOLDER.fullmatch(os.path.basename(os.path.normpath(path))):
        return []
    return _lines(home, lambda x: path in x)


def _own_folder(folder: object, agent: object, every: Iterable[Mapping[str, object]] = ()) -> bool:
    """Whether the folder is Claude Code's own folder for this agent, on a new branch made for it.

    The Agent tool's is named by the agent's ID, agent-<agent_id>. A workflow's (WORKFLOW_FOLDER) carries no agent's ID,
    so it's the first agent's that started there, by every's lines (_started_in): one that agent sends starts there
    after it."""
    name = os.path.basename(os.path.normpath(str(folder)))
    if not WORKFLOW_FOLDER.fullmatch(name):
        return name == f"{AGENT_PREFIX}{agent}"
    first = next((m for m in every if m.get("event") == "start" and m.get("folder") == folder), None)
    return first is None or first.get("agent") == agent


def on_own(start: Mapping[str, object]) -> bool:
    """Whether a start line's agent works on a branch of its own.

    A line written before `on` is read by its folder."""
    return start["on"] == ON_OWN if "on" in start else _own_folder(start.get("folder"), start.get("agent"))


def commits_here(root: str) -> bool:
    """Whether the person's settings, as they are now, have a chat's agents commit in this repo.

    Not with Git reminders off, nor where the person does git themselves (whogate.py)."""
    import work_level

    return work_level.git_level(root) not in (None, "hand")


def started(e: Event, home: str) -> str | None:
    """Record an agent's start, and return how to work for its thread, or None.

    At SubagentStart: the agent, the thread its chat is on now, and where it starts, written down; and how to work for
    that thread, said to the agent before its first step, so Shabash guides its engineering decisions."""
    import listindex
    import chat_marks, chat_place  # the prompt hook's parts (session_event.py), imported, never handed in

    sid, agent, folder = agentio.session_id(e), e.get("agent_id"), e.get("cwd")
    tasks = chat_marks.session_tasks(home, sid) if sid and agent and folder else []
    tid = tasks[-1][1] if tasks else None
    w = chat_place.place_or_copy(str(folder), None, home) if sid and agent and folder else None
    if not w:
        return None
    if not tid or not commits_here(w.folder):
        # nothing is asked of it, but a workflow's folder doesn't say which chat it's from: the list reads it here
        if WORKFLOW_FOLDER.fullmatch(os.path.basename(os.path.normpath(str(folder)))):
            _write(home, {"event": "worktree", "sid": sid, "agent": str(agent), "folder": folder, "root": w.folder})
        return None
    code, head = _git(str(folder), "rev-parse", "HEAD")  # the agent's own checkout's HEAD, never the repo folder's
    own_folder = _own_folder(folder, agent, _started_in(home, folder))
    # a given branch counts for the thread it's linked to, by the index's link (none: no thread's)
    given = None if own_folder else chat_marks.thread_of(listindex.thread_of_branch(w.project["key"], w.branch))
    _write(
        home,
        {
            "event": "start",
            "sid": sid,
            "agent": str(agent),
            "thread": tid,
            "repo": w.project["key"],
            "folder": folder,
            "root": w.folder,
            "branch": w.branch,
            "on": ON_OWN if own_folder else "given",
            **({"given_thread": given} if given else {}),
            **({"base": head} if code == 0 else {}),
        },
    )
    mine = listindex.branches_of_thread(w.project["key"], tid)
    into = f"its branch `{mine[0]}`" if len(mine) == 1 else "its branch"
    if own_folder:
        how = (
            f"This folder is your own, on a branch of its own: commit your work here as you go. When you finish, the "
            f"chat merges your commits into {into} and pushes that. Commits you're asked to make on another thread's "
            f"branch (a PR you review) go in that branch's own folder, not this one, and count for that thread"
        )
    elif given and given != tid:
        how = (
            f"This folder is the chat's own, shared with it, on `{w.branch}`, another thread's branch: commit the files "
            f"you change here yourself, since the chat can't commit on another thread's branch. `git add` only the "
            f"paths you changed and commit them by name (`git commit -- <paths>`), so you never commit another agent's "
            f"half-finished edit. That work counts for the thread `{w.branch}` belongs to"
        )
    else:
        how = (
            "This folder is the chat's own, shared with it: change the files you're asked to and leave committing to "
            f"the chat, which commits on {into}"
        )
    if not own_folder:
        how += f". {SHARED}"
    return (
        f"Shabash: you're an agent working for a thread of the chat that sent you, and a thread is one branch and one "
        f"PR. {how}. Don't push, open a PR, or switch this folder's branch."
    )


def finished(e: Event, home: str) -> str | None:
    """Hold a finished agent back once to commit its changes, else record where it finished.

    At SubagentStop: why the agent is held back (changes in a folder of its own it never committed), once, while the
    person's settings still ask it to commit; else its branch and last commit are written down and None."""
    sid, agent = agentio.session_id(e), str(e.get("agent_id") or "")
    start = next((m for m in records(home, sid) if m.get("event") == "start" and m.get("agent") == agent), None)
    if not start:
        return None  # not sent from a thread, or the git standard is off there
    folder = str(start["folder"])
    # in a folder shared with its chat, uncommitted changes may be the chat's: never the agent's to commit
    own_folder = on_own(start)
    code, dirty = _git(folder, "status", "--porcelain") if own_folder else (0, "")
    if code == 0 and dirty and not e.get("stop_hook_active") and commits_here(str(start["root"])):
        return (
            "your changes in this folder aren't committed, and the chat that sent you brings your commits onto its "
            "thread's branch. Commit them here (`git add` the files, then `git commit`), and finish. Don't push."
        )
    branch = _git(folder, "rev-parse", "--symbolic-full-name", "HEAD")[1].removeprefix("refs/heads/")
    code, head = _git(folder, "rev-parse", "HEAD")
    _write(
        home,
        {
            "event": "stop",
            "sid": sid,
            "agent": agent,
            **({"branch": branch} if branch and branch != "HEAD" else {}),
            **({"head": head} if code == 0 else {}),
            **({"uncommitted": True} if dirty else {}),
        },
    )
    return None


def _onward(home: str, start: Mapping[str, object]) -> set[str]:
    """Return the branches a thread's branch merges into.

    Its chat's own branch, if the chat has one, and the repo's default branch as Shabash knows it
    (defaultbranch.default_branch: a fork's parent's, not the fork's)."""
    import chatbranches, chat_place, default_branch

    w = chat_place.where(str(start["root"]), home)
    default = default_branch.default_of(w.project) if w else None
    chat = chatbranches.chat_branch(str(start["repo"]), base.maybe_text(start.get("thread")))
    return {b for b in (chat, default) if b}


def _refs(root: str) -> list[str]:
    """Return every branch here, and as each remote last showed it, as git names it.

    Named as refs/heads/x and refs/remotes/origin/x; none when git can't say."""
    code, out = _git(root, "for-each-ref", "--format=%(refname)", "refs/heads", "refs/remotes")
    return [] if code else out.splitlines()


def _named(refs: Iterable[str], names: set[str]) -> list[str]:
    """Return the refs that are a branch in names, here or on any remote.

    A fork's parent's main is the upstream remote's. A branch's name is its ID, in git's refs and in the index's
    `branch:<name>` links."""
    out = []
    for ref in refs:
        kind, _, rest = ref.removeprefix("refs/").partition("/")
        if (rest if kind == "heads" else rest.partition("/")[2]) in names:
            out.append(ref)
    return sorted(out)


def _brought_in(root: str, head: str, into: set[str]) -> bool:
    """Whether a branch in into holds head.

    into: the repo's threads' branches and where they merge on."""
    code, out = _git(root, "for-each-ref", "--contains", head, "--format=%(refname)", "refs/heads", "refs/remotes")
    return not code and bool(_named(out.splitlines(), into))  # git can't say (a commit gone, a slow git): left


def _changes(root: str, commits: list[str]) -> dict[str, bytes] | None:
    """Return each commit's change, byte for byte, but for what a copy elsewhere has of its own.

    {commit: its change}, exact to a blank last line, line endings and a file that isn't UTF-8, but for the line
    numbers and file IDs a copy elsewhere has of its own; None when git can't say."""
    import subprocess

    how = ("--no-walk=unsorted", "--format=%x00%H", "-p", "--binary", "--no-color", "--no-ext-diff", "--no-textconv")
    try:
        argv = [programpaths.require_program("git"), "-C", root, "log", *how, *commits]
        r = programruns.run_process(argv, "chat-tracking", capture_output=True, timeout=2)
        r.check_returncode()
    except (OSError, subprocess.SubprocessError):  # git can't say: not known to be a copy
        return None
    asked = {b"\0" + c.encode(): c for c in commits}
    got: dict[str, list[bytes]] = {}
    lines: list[bytes] = []
    for x in r.stdout.split(b"\n"):
        if x in asked:
            lines = got[asked[x]] = []
        elif not x.startswith(b"index "):
            lines.append(b"@@" if x.startswith(b"@@ ") else x)
    # git leaves an empty line between commits; a blank line of a file's has its +, - or space
    return {c: b"\n".join(change).strip(b"\n") for c, change in got.items()}


def _copied_in(root: str, head: str, since: list[str], near: list[str]) -> bool:
    """Whether a ref of near copies each commit the agent made, as a rebase or a cherry-pick does.

    The commits are head's, but for since's. Git's patch IDs find the copies and leave out whitespace, so each is then
    compared byte for byte (_changes). A merge commit has no copy. near is only the chat's own threads' branches and
    where they merge on, since git compares with each."""
    skip = [f"^{c}" for c in since]
    for ref in near:
        code, out = _git(root, "rev-list", "--cherry-mark", "--left-right", f"{ref}...{head}", *skip)
        if code or any(x.startswith(">") for x in out.splitlines()):
            continue  # a commit of the agent's with no copy there
        same = [x[1:] for x in out.splitlines() if x.startswith("=")]
        code, out = _git(root, "rev-list", head, f"^{ref}", *skip)
        mine = set(out.splitlines())
        changes = _changes(root, same) if same and not code else None
        if changes and mine:
            theirs = {change for c, change in changes.items() if c not in mine}
            if all(changes.get(c) in theirs for c in mine):
                return True
    return False


def clashes_in(folder: str, work: Left) -> bool:
    """Whether files are stopped on conflicts in this checkout over this agent's work.

    The commit being merged is the agent's last or its branch's, or a clashing file's version being brought in is one
    the agent's own commits wrote, or a file they deleted. Matched by git's IDs, so it's the same for a merge, a squash,
    a cherry-pick or a patch, and for a file the thread's branch has renamed, and not true of anyone else's stopped
    there. The agent's own commits are its last one's, and its branch's as it is now (rebased since), but for those
    already on a branch they go into: main's, when the agent merged main."""
    if not work.get("commits"):
        return False
    code, out = _git(folder, "ls-files", "-u")
    if code or not out:
        return False
    brought: dict[str, str] = {}  # each clashing file: the version being brought in, "" when that side deleted it
    for line in out.splitlines():
        (_, blob, stage), path = line.split("\t")[0].split(), line.partition("\t")[2]
        brought[path] = blob if stage == "3" else brought.get(path, "")
    root = str(work["root"])
    into = _named(_refs(root), set(work.get("targets") or []))
    tips = [str(work["head"]), *([f"refs/heads/{work['branch']}"] if work.get("branch") else [])]
    code, merging = _git(folder, "rev-parse", "--verify", "-q", "MERGE_HEAD")
    if not code and any(_git(root, "rev-parse", "--verify", "-q", t) == (0, merging) for t in tips):
        return True
    # -c: of a merge the agent made, only the files it settled itself
    code, out = _git(
        root, "log", "-c", "--raw", "--no-abbrev", "--no-renames", "--format=", *tips, "--not", *work["commits"], *into
    )
    if code:
        return False
    wrote = set[str]()  # each version they wrote, and the path of each file they deleted
    for line in filter(None, out.splitlines()):
        facts, _, path = line.partition("\t")
        blob = facts.split()[-2]
        wrote.add(blob if blob.strip("0") else path)
    return any((blob or path) in wrote for path, blob in brought.items())


def _may_be_own(line: str) -> bool:
    """Whether a line's text can be a start on the agent's own branch.

    on_own says yes only to one of these. Its `on` is ON_OWN, or it's from before `on` was written, and then its
    folder's name starts with one of the two prefixes."""
    return '"start"' in line and (f'"{ON_OWN}"' in line or AGENT_PREFIX in line or WORKFLOW_PREFIX in line)


def _agents_own(every: list[dict[str, object]]) -> set[str]:
    """Return every branch an agent of any chat started on in a folder of its own.

    From the agents log's start lines (every, with at least the lines _may_be_own picks): the index links these to
    threads too (a commit on one links it), so they're never a thread's branch for left(). A branch an agent stopped on
    isn't one of them: it can be a thread's it switched to (a PR it reviewed)."""
    return {str(m["branch"]) for m in every if m.get("event") == "start" and m.get("branch") and on_own(m)}


def left(home: str, sid: str) -> list[Left]:
    """List each finished agent of this chat on a branch of its own whose work is on no thread's branch.

    Each is {agent, its own branch, head, root, folder, uncommitted, targets (the branches its work can be merged
    into)}. Matched by commit: its last commit is in one of the repo's threads' branches, or in a branch they merge
    into (_onward), where it stays once the thread's PR merged and its branch was deleted; or a branch of the chat's
    own threads, or where they merge on, has a copy of each of its commits (_copied_in); or it made none, and it's
    done. Work seen landed is written down by its commit, once, and is never looked for again: what happens to that
    branch after (a squash merge, a rebase, a merge undone) is its thread's, and git may hold no commit of it to find.
    Work whose commits were changed on the way before any Stop saw them land is still said to be left.
    An agent still working (its last line a start: sent again after it stopped) isn't judged yet. An agent on a given
    branch, or stopped on a thread's branch, isn't either: its commits are that branch's thread's (on_own). Nor is one
    stopped on a branch with a PR of its own (ChatAgents.has_pr): the chat shipped that work as its own task. A thread's
    branch is one the index links to a thread that no agent worked on in a folder of its own (_agents_own)."""
    seen = ChatAgents(home, sid)
    out: list[Left] = []
    for m in seen.last.values():
        x = seen.left_by(m)
        if x is not None:
            out.append(x)
    return out


class ChatAgents:
    """This chat's agents as their lines record them, read once for left."""

    __slots__ = ("home", "sid", "starts", "sent_from", "agents", "last", "landed", "ours", "threads", "prs")

    def __init__(self, home: str, sid: str) -> None:
        import chat_marks

        self.home, self.sid = home, sid
        # read once: this chat's lines, and every chat's agents' own branches
        every = _lines(home, lambda x: sid in x or _may_be_own(x))
        recs = [m for m in every if m.get("sid") == sid]
        self.starts = {m["agent"]: m for m in recs if m.get("event") == "start"}
        # the commit it was sent from: its first start's, since a start line written when it's sent again has the head
        # it reached by then as its base
        self.sent_from: dict[object, object] = {}
        for m in recs:
            if m.get("event") == "start" and m["agent"] not in self.sent_from:
                self.sent_from[m["agent"]] = m.get("base")
        self.agents = _agents_own(every)
        # each agent by its last line: a stop is where it finished (an earlier one's uncommitted changes or head say
        # nothing about what it left), a start after it means it's working again
        self.last = {m.get("agent"): m for m in recs if m.get("event") in ("start", "stop")}
        self.landed = {(m.get("agent"), base.maybe_text(m.get("head"))) for m in recs if m.get("event") == "landed"}
        self.ours = {t for _, t in chat_marks.session_tasks(home, sid)}  # the threads this chat has been on
        self.threads: dict[str, dict[str, str]] = {}  # each repo's threads' branches, from one read of its index
        self.prs: set[tuple[str, str]] | None = None  # (repo, branch) of each PR stamped, read when first asked

    def has_pr(self, repo: str, branch: str) -> bool:
        """Whether a PR from this branch in this repo is stamped, by its repo key and branch name.

        The stamps are prmarks' lines. A PR's stamp names the branch it's from, its ID in git and on GitHub, whichever thread it's filed under."""
        if self.prs is None:
            import prmarks

            self.prs = {
                (str(x["repo"]), str(x["branch"]))
                for x in prmarks.read_lines(self.home)
                if x.get("repo") and x.get("branch") and x.get("number")
            }
        return (repo, branch) in self.prs

    def left_by(self, m: dict[str, object]) -> Left | None:
        """Return the work one agent left on no thread's branch, by its last line, or None."""
        import listindex

        s = self.starts.get(m.get("agent"))
        if m.get("event") != "stop" or not s or not on_own(s):
            return None  # working, or on a given branch: its commits are that branch's thread's, where they are
        repo, threads, agents = str(s["repo"]), self.threads, self.agents
        if repo not in threads:
            threads[repo] = {b: t for b, t in listindex.threads_of_branches(repo).items() if b not in agents}
        stop_at = base.maybe_text(m.get("branch"))
        if stop_at and stop_at != s.get("branch") and stop_at in threads[repo]:
            return None  # it switched to a thread's branch (a PR it reviewed): its work counts for that thread
        if stop_at and self.has_pr(repo, stop_at):
            return None  # the chat shipped its branch as a PR of its own: that PR's task, never one to merge into the chat's
        head = base.maybe_text(m.get("head"))
        made = bool(head) and head != self.sent_from.get(m["agent"])
        # its last commit is on a thread's branch, or where they merge on: the chat's branch, the default branch
        onward = _onward(self.home, s)
        into = {*threads[repo], *onward} - agents
        root = str(s["root"])
        was = base.maybe_text(self.sent_from.get(m["agent"]))
        # what its commits are counted from: where it was sent from, and any it made before that landed
        since = [c for c in (was, *sorted(str(h) for a, h in self.landed if a == m["agent"] and h != head)) if c]
        made = made and (m["agent"], head) not in self.landed
        if made:
            near = {b for b, t in threads[repo].items() if t in self.ours or t == s.get("thread")} | (onward - agents)
            if _brought_in(root, str(head), into) or _copied_in(root, str(head), since, _named(_refs(root), near)):
                _write(self.home, {"event": "landed", "sid": self.sid, "agent": m["agent"], "head": head})
                made = False
        if not (made or m.get("uncommitted")):
            return None
        x: Left = {"agent": str(m["agent"]), "root": root, "folder": str(s["folder"]), "targets": sorted(into)}
        if head:
            x["head"] = head
        if made:
            x["commits"] = since
        if m.get("uncommitted"):
            x["uncommitted"] = True
        # its branch while it's still there; once deleted, the work is named by its commit
        if stop_at and not _git(root, "rev-parse", "--verify", "-q", f"refs/heads/{stop_at}")[0]:
            x["branch"] = stop_at
        return x
