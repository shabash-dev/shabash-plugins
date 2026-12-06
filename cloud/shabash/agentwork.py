"""The work of the agents a chat sends, brought onto its thread's one branch (Robin, 25 Oct: "1 thread = 1 pr = 1
branch always"; an agent's own branch is "basically the same as folders except just 1 branch at the end").

Read from git at each agent's start and finish, matched by Claude Code's agent_id and by commit, never by a branch's
name or a command's words (25 Oct, seen in a real session: SubagentStart and SubagentStop both carry the chat's
session_id, the agent's agent_id, and as cwd the agent's own folder, on its own branch made from the chat's commit):

- SubagentStart: the agent is written down with the thread its chat is on now, its folder, branch and starting
  commit, and whether it works on a branch of its own (`on: own`, its folder Claude Code's for it, agent-<agent_id>)
  or one it was given (`on: given`, with the thread that branch is linked to). Its own branch's work is its chat's
  thread's, whatever the chat moves on to; a commit on any other branch counts for the thread that branch is linked
  to (Robin, 31 Oct: an agent sent to review another thread's PR commits there for that thread).
- SubagentStop: an agent in a folder of its own with changes it never committed is held back once to commit them.
  Then its branch and last commit are written down.
- The chat's Stop (left): each agent whose last line is a stop (a start after it is the agent resumed, working
  again), on a branch of its own, whose last commit is in no thread's branch yet, nor in the chat's branch or the
  default branch they merge on into, by commit, so a deleted or renamed branch never hides work, and work merged on
  asks for nothing. Which thread it's for is the chat's to say, not Shabash's: the thread the chat was on when it sent
  the agent can be another's (8 Nov: a builder sent for the flags thread was written down under the chat-fix thread,
  and the chat asked to merge it there). Work on a given branch, or on a branch linked to a thread when it stopped,
  is that branch's thread's, and asks the chat for nothing.

Only where the git standard is on (work_level.git_level), for a chat on a thread. One line per event in
~/.shabash/agents.jsonl. Claude Code's agents only: Codex and Cursor send no agent_id."""

from __future__ import annotations

import datetime, json, os

import agentio, base, flags, own

TYPE_CHECKING = False
if TYPE_CHECKING:
    from session_types import Event
    from typing import Mapping, TypedDict

    class Left(TypedDict, total=False):
        """A finished agent's work on no thread's branch (left): its stop line's agent, head, branch and uncommitted,
        and its start's place."""

        agent: str
        head: str
        branch: str
        uncommitted: bool
        root: str
        folder: str
        targets: list[str]


FILE = "agents.jsonl"


def _git(root: str, *a: str) -> tuple[int, str]:
    """(git's exit code, its output) for a question asked in a folder Shabash may read; (-1, "") when git can't run."""
    r = flags.ask_git(root, *a, why="chat-tracking", timeout=2)
    return (-1, "") if r is None else (r.returncode, r.stdout.strip())


def _write(home: str, rec: Mapping[str, object]) -> None:
    os.makedirs(home, exist_ok=True)
    with open(os.path.join(home, FILE), "a") as fh:
        fh.write(json.dumps({**rec, "at": datetime.datetime.now().isoformat(timespec="seconds")}) + "\n")


def records(home: str, sid: str) -> list[dict[str, object]]:
    """This chat's agents' lines, oldest first."""
    import bgjobs

    try:
        with own.open_text(os.path.join(home, FILE)) as fh:
            return [m for m in bgjobs.records(fh) if m.get("sid") == sid]
    except OSError:  # no agent written down yet
        return []


def _own_folder(folder: object, agent: object) -> bool:
    """Whether folder is Claude Code's folder for this agent, named by its ID (agent-<agent_id>, as a real session
    showed 25 Oct), on a new branch made for it."""
    return os.path.basename(os.path.normpath(str(folder))) == f"agent-{agent}"


def on_own(start: Mapping[str, object]) -> bool:
    """Whether a start line's agent works on a branch of its own; a line written before `on` is read by its folder."""
    return start["on"] == "own" if "on" in start else _own_folder(start.get("folder"), start.get("agent"))


def started(e: Event, home: str) -> str | None:
    """SubagentStart: the agent, the thread its chat is on now, and where it starts, written down; and how to work for
    that thread, said to the agent before its first step (Robin, 25 Oct: Shabash "should guide the correct engineering
    decisions"), or None."""
    import checklist
    import chat_marks, chat_place, work_level  # the prompt hook's parts (session_event.py), imported, never handed in

    sid, agent, folder = agentio.session_id(e), e.get("agent_id"), e.get("cwd")
    tasks = chat_marks.session_tasks(home, sid) if sid and agent and folder else []
    tid = tasks[-1][1] if tasks else None
    w = chat_place.place_or_copy(str(folder), None, home) if tid else None  # tid: only for a folder
    if not w or work_level.git_level(w[1], w[0]) in (None, "hand"):
        return None  # the git standard off, or the person does git: no agent is told to commit (whogate.py)
    code, head = _git(str(folder), "rev-parse", "HEAD")  # the agent's own checkout's HEAD, never the repo folder's
    own_folder = _own_folder(folder, agent)
    # a given branch counts for the thread it's linked to, by the index's link (none: no thread's)
    given = None if own_folder else chat_marks.thread_of(checklist.thread_of_branch(w[0]["key"], w[2]))
    _write(
        home,
        {
            "event": "start",
            "sid": sid,
            "agent": str(agent),
            "thread": tid,
            "repo": w[0]["key"],
            "folder": folder,
            "root": w[1],
            "branch": w[2],
            "on": "own" if own_folder else "given",
            **({"given_thread": given} if given else {}),
            **({"base": head} if code == 0 else {}),
        },
    )
    mine = checklist.branches_of_thread(w[0]["key"], tid)
    into = f"its branch `{mine[0]}`" if len(mine) == 1 else "its branch"
    if own_folder:
        how = (
            f"This folder is your own, on a branch of its own: commit your work here as you go. When you finish, the "
            f"chat merges your commits into {into} and pushes that. Commits you're asked to make on another thread's "
            f"branch (a PR you review) go in that branch's own folder, not this one, and count for that thread"
        )
    elif given and given != tid:
        how = (
            f"This folder is the chat's own, shared with it, on `{w[2]}`, another thread's branch: commit the files "
            f"you change here yourself (`git add` only those), since the chat can't commit on another thread's "
            f"branch. That work counts for the thread `{w[2]}` belongs to"
        )
    else:
        how = (
            "This folder is the chat's own, shared with it: change the files you're asked to and leave committing to "
            f"the chat, which commits on {into}"
        )
    return (
        f"Shabash: you're an agent working for a thread of the chat that sent you, and a thread is one branch and one "
        f"PR. {how}. Don't push, open a PR, or switch this folder's branch."
    )


def finished(e: Event, home: str) -> str | None:
    """SubagentStop: why the agent is held back (changes in a folder of its own it never committed), once; else its
    branch and last commit are written down and None."""
    sid, agent = agentio.session_id(e), str(e.get("agent_id") or "")
    start = next((m for m in records(home, sid) if m.get("event") == "start" and m.get("agent") == agent), None)
    if not start:
        return None  # not sent from a thread, or the git standard is off there
    folder = str(start["folder"])
    # in a folder shared with its chat, uncommitted changes may be the chat's: never the agent's to commit
    own_folder = _own_folder(folder, agent)
    code, dirty = _git(folder, "status", "--porcelain") if own_folder else (0, "")
    if code == 0 and dirty and not e.get("stop_hook_active"):
        return (
            "your changes in this folder aren't committed, and the chat that sent you brings your commits onto its "
            "thread's branch. Commit them here (`git add` the files, then `git commit`), and finish. Don't push."
        )
    _, branch = _git(folder, "rev-parse", "--abbrev-ref", "HEAD")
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
    """The branches a thread's branch merges into: its chat's own branch, if the chat has one, and the repo's default
    branch as Shabash knows it (gitstate.default_branch: a fork's parent's, not the fork's)."""
    import checklist, chat_place

    w = chat_place.where(str(start["root"]), home)
    default = chat_place.default_of(w[0]) if w else None
    chat = checklist.chat_branch(str(start["repo"]), base.maybe_text(start.get("thread")))
    return {b for b in (chat, default) if b}


def _brought_in(root: str, head: str, into: set[str], mine: set[str]) -> bool:
    """Whether a branch named in into (the repo's threads' branches and where they merge on) holds head: here, or as
    any remote last showed it (a fork's parent's main is the upstream remote's). Agents' own branches (mine) never
    count, even when a commit linked one to a thread."""
    code, out = _git(root, "for-each-ref", "--contains", head, "--format=%(refname)", "refs/heads", "refs/remotes")
    if code:
        return False  # git can't say (a commit gone, a slow git): left, as it's said to be
    for ref in out.splitlines():
        kind, _, rest = ref.removeprefix("refs/").partition("/")
        name = rest if kind == "heads" else rest.partition("/")[2]
        # not a shortcut: a branch's name is its ID, in git's refs and in the index's `branch:<name>` links
        if name in into and name not in mine:
            return True
    return False


def _agents_own(home: str) -> set[str]:
    """Every branch an agent of any chat started on in a folder of its own, from agents.jsonl's start lines: the index
    links these to threads too (a commit on one links it), so they're never a thread's branch for left(). A branch an
    agent stopped on isn't one of them: it can be a thread's it switched to (a PR it reviewed)."""
    import bgjobs

    try:
        with own.open_text(os.path.join(home, FILE)) as fh:
            return {
                str(m["branch"])
                for m in bgjobs.records(fh)
                if m.get("event") == "start" and m.get("branch") and on_own(m)
            }
    except OSError:  # no agent written down yet
        return set()


def left(home: str, sid: str) -> list[Left]:
    """Each finished agent of this chat on a branch of its own whose work is on no thread's branch: {agent, its own
    branch, head, root, folder, uncommitted, targets (the branches its work can be merged into)}. Matched by commit: its last commit is in one of the repo's threads'
    branches, or in a branch they merge into (_onward), where it stays once the thread's PR merged and its branch was
    deleted; or it made none, and it's done. A squash merge writes new commits, so its work is still said to be left.
    An agent still working (its last line a start: sent again after it stopped) isn't judged yet. An agent on a given
    branch, or stopped on a thread's branch, isn't either: its commits are that branch's thread's (on_own). A thread's
    branch is one the index links to a thread that no agent worked on in a folder of its own (_agents_own)."""
    import checklist

    recs = records(home, sid)
    starts = {m["agent"]: m for m in recs if m.get("event") == "start"}
    # the commit it was sent from: its first start's, since a start line written when it's sent again has the head it
    # reached by then as its base
    sent_from: dict[object, object] = {}
    for m in recs:
        if m.get("event") == "start" and m["agent"] not in sent_from:
            sent_from[m["agent"]] = m.get("base")
    agents = _agents_own(home)
    # each agent by its last line: a stop is where it finished (an earlier one's uncommitted changes or head say
    # nothing about what it left), a start after it means it's working again
    last = {m.get("agent"): m for m in recs if m.get("event") in ("start", "stop")}
    threads: dict[str, dict[str, str]] = {}  # each repo's threads' branches, from one read of its index
    out: list[Left] = []
    for m in last.values():
        s = starts.get(m.get("agent"))
        if m.get("event") != "stop" or not s or not on_own(s):
            continue  # working, or on a given branch: its commits are that branch's thread's, where they are
        repo = str(s["repo"])
        if repo not in threads:
            threads[repo] = {b: t for b, t in checklist.threads_of_branches(repo).items() if b not in agents}
        stop_at = base.maybe_text(m.get("branch"))
        if stop_at and stop_at != s.get("branch") and stop_at in threads[repo]:
            continue  # it switched to a thread's branch (a PR it reviewed): its work counts for that thread
        head = base.maybe_text(m.get("head"))
        made = bool(head) and head != sent_from.get(m["agent"])
        # its last commit is on a thread's branch, or where they merge on: the chat's branch, the default branch
        into = {*threads[repo], *_onward(home, s)}
        root = str(s["root"])
        if made and _brought_in(root, str(head), into, agents):
            made = False
        if made or m.get("uncommitted"):
            x: Left = {"agent": str(m["agent"]), "root": root, "folder": str(s["folder"]), "targets": sorted(into)}
            if head:
                x["head"] = head
            if m.get("uncommitted"):
                x["uncommitted"] = True
            # its branch while it's still there; once deleted, the work is named by its commit
            if stop_at and not _git(root, "rev-parse", "--verify", "-q", f"refs/heads/{stop_at}")[0]:
                x["branch"] = stop_at
            out.append(x)
    return out
