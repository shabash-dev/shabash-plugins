"""Stamp commits and PRs with the thread they're for, and link their branch to the thread's list.

A commit or a new branch links its branch to its thread's list. Part of the session-event hook (session_event.py)."""

from __future__ import annotations

import os, json  # datetime and subprocess load where they're used: after most tool calls neither is needed
import agentio, agents, base, flags, levers, own, programpaths, programruns, reads  # the hooks' shared modules, most of them copies of the engine's
import chat_lines, chat_marks, chat_place, default_branch, shabash_line, tool_call  # the prompt hook's other parts (session_event.py)
from base import json_records, maybe_text, ensure_text

TYPE_CHECKING = False  # never true when it runs: the hook starts on every prompt, so typing isn't loaded
if TYPE_CHECKING:
    import subprocess, logshapes
    from commit_asks import Asks, Changed
    from records_carried import ListFile
    from session_types import Event, ChatPlace, ScriptedCommits
    from typing import Callable, Optional, Tuple, TypedDict

    # a commit as its thread's log gets it: (thread id or None, sha, subject, branch, the repo's key)
    Logged = Tuple[Optional[str], str, str, Optional[str], Optional[str]]

    class PrStamp(TypedDict, total=False):
        """A PR stamped as it opened, one line of the PR stamps file.

        Its thread (task and id), or no_thread when its branch says none (stamp_pr)."""

        number: int
        url: str
        sid: str
        how: str
        task: str
        id: str
        no_thread: bool
        branch: str
        repo: str
        at: str
        cwd: str


def cloud_commits(e: Event) -> list[tuple[str, str, str]] | None:
    """Return the commits a cloud step made, each with its whole commit ID.

    [(full sha, subject, branch)], as cloudinbox.hand_on gives them from the cloud hook (cloud_hook.mjs commitsMade);
    None for any other event, whose commits come from git's reply here."""
    if e.get("cloud") is not True:
        return None
    out: list[tuple[str, str, str]] = []
    for c in e.get("commits") or []:
        sha, subj, br = (c.get("sha"), c.get("subject"), c.get("branch")) if isinstance(c, dict) else (None, None, None)
        if isinstance(sha, str) and len(sha) == 40 and all(ch in "0123456789abcdef" for ch in sha):
            out.append(
                (sha, ensure_text(subj)[:120], br if isinstance(br, str) else "")
            )  # "": none, as git here says it
    return out


def store_commits(home: str, made: list[tuple[str | None, str | None]], repo: str | None = None) -> None:
    """Store the branch of each thread's commits under the thread's ID, with the repo they're in.

    made: (branch, thread id) for each commit; repo: the key of the repo they were made in, None in a folder Shabash
    doesn't know, where nothing is stored (threadstore.record_commit)."""
    import threadstore

    for br, tid in made:
        if br and tid:
            threadstore.record_commit(home, tid, br, repo)


def read_commit(git: Callable[..., str | None], head: str) -> list[str]:
    """Return a commit's whole sha, short sha, time and subject.

    They're as git gives them, each empty when it gives none."""
    last = git(
        "log", "-1", "--format=%H%x09%h%x09%ct%x09%s", head, "--"
    )  # not a shortcut: subject shown, never matched
    long, h, ct, subject = last.split("\t", 3) if last else ("", "", "", "")
    return [long, h, ct, subject.strip()[:120]]


class Made:
    """The commits one command made, and the folder and ref git is asked about them in.

    got: (short sha, subject, branch) each; full: each short sha's whole one, where git or the cloud hook said it;
    readable: git may be asked here (rule 1); quiet: git printed no commit, so the one read back may be stamped already.
    """

    __slots__ = ("given", "got", "cwd", "copy", "at", "head", "full", "readable", "quiet")

    def __init__(self, home: str, sid: str, e: Event, cmd: str, ran: ScriptedCommits | None = None) -> None:
        # a cloud step's, by the IDs git gave them there (cloudinbox.hand_on); a step whose text runs no git commit,
        # those its folder's reflog gained (reflog_commits), whole like the cloud's
        self.given = cloud_commits(e) if ran is None else ran[1]
        self.got = (
            [(sha[:12], subj, br) for sha, subj, br in self.given]
            if self.given is not None
            else [
                (m.group(2)[:12], m.group(3).strip()[:120], m.group(1))
                for m in tool_call.COMMIT_REPLY.finditer(tool_call.reply(e))
            ]
        )
        # where it ran: a work copy, or the chat's folder
        cwd = tool_call.commit_dir(cmd, e.get("cwd") or "") if ran is None else ran[0]
        # a folder only the shell knew (`cd "$W"`) isn't the chat's: git there may say which repo a printed commit is
        # in, by its sha, but the commit at its HEAD is another's
        unsure = ran is None and not tool_call.says_commit_folder(cmd, e.get("cwd") or "")
        self.cwd = cwd
        # a work copy outside the ticked folders is still stamped: git is asked in the ticked repo it belongs to, about
        # its branch, never in the copy itself
        self.copy = (
            chat_place.outside_copy(home, e.get("cwd"), cwd, sid)
            if cwd and not flags.is_folder_ticked(cwd, "chat-tracking")
            else None
        )
        self.at, self.head = (self.copy[0].folder, f"refs/heads/{self.copy[1]}") if self.copy else (cwd, "HEAD")
        # a cloud step's commits come whole, and git here isn't asked about them: they may not be fetched yet
        self.full: dict[str, str] = {sha[:12]: sha for sha, _, _ in self.given} if self.given is not None else {}
        self.readable = (
            (ran is not None or self.given is None)
            and bool(cwd)
            and (bool(self.copy) or flags.is_folder_ticked(cwd, "chat-tracking"))
        )
        # git printed no commit: the one read back (here below, or by the cloud hook) may be one stamped before; the
        # reflog's were each made during the step
        self.quiet = False if ran is not None else e.get("quiet") is True if self.given is not None else not self.got
        # a step that went to the background hadn't committed yet: the commit at HEAD then is the one before it
        if ran is not None:
            pass  # whole already, from git where they were made
        elif not self.got and self.readable and not unsure and agents.find_unsaid_reason(e) != "background":
            self.read_last_commit()
        elif self.got and self.readable:
            self.read_full_shas()
            if unsure and len(self.full) < len(self.got):
                self.cwd, self.readable = "", False  # made in a repo nothing names

    def run_git(self, *a: str) -> subprocess.CompletedProcess[str]:
        """Run git with these arguments where the commits are, and give its whole result."""
        return programruns.run_captured(
            [programpaths.require_program("git"), "-C", self.at, *a], "chat-tracking", timeout=3
        )

    def git(self, *a: str) -> str:
        """Return what git prints for these arguments, run where the commits are."""
        return self.run_git(*a).stdout.strip()

    def read_last_commit(self) -> None:
        """Take the commit git just made here when the command printed none, if it's under two minutes old.

        A quiet commit (-q, an amend) says nothing in git's reply."""
        import time

        long, h, ct, subj = read_commit(self.git, self.head)  # the full sha is the id
        if h and ct.isdigit() and time.time() - int(ct) < 120:
            branch = self.copy[1] if self.copy else self.git("symbolic-ref", "-q", "HEAD").removeprefix("refs/heads/")
            self.got = [(h, subj, branch)]
            self.full[h] = long

    def read_full_shas(self) -> None:
        """Read each printed commit's whole sha from git where it ran.

        A short sha can match another commit later. Without --verify, which takes one name and gives nothing for two,
        rev-parse prints one line for each; any it can't name makes it fail, and then none is taken."""
        names = [f"{h}^{{commit}}" for h, _, _ in self.got]
        r = self.run_git("rev-parse", *names)
        shas = r.stdout.split()
        if r.returncode == 0 and len(shas) == len(self.got):
            self.full = {h: x for (h, _, _), x in zip(self.got, shas)}

    def sha(self, h: str) -> str:
        """Return a printed commit's whole sha where known, else the short one."""
        return self.full.get(h, h)


def stamp_commit(
    home: str,
    sid: str,
    e: Event,
    left: list[str] | None = None,
    waiting: str | None = None,
    rerun: list[tuple[str, str, int]] | None = None,
    ran: ScriptedCommits | None = None,
) -> list[tuple[str, str]] | None:
    """Stamp each commit the command made with the session's task, its thread and its repo.

    Each stamp has the task and thread ID, the full sha, the branch git printed it on and the repo's key: what Shabash
    matches the commit on later, by ID. Returns the commits made, as (short sha, subject), or None; with waiting, only
    those left waiting for the task named next. rerun: given, each (thread, check, result line) whose pass before a
    commit wasn't carried to it is added to it (log_commits). ran: the folder and commits HEAD's reflog gained during a
    step whose text runs no git commit (reflog_commits.made), stamped as git made them."""
    cmd = tool_call.command(e)
    said = tool_call.runs_commit(cmd, e.get("cwd") or "")
    if not sid or not (said or ran and ran[1]):
        return None
    made = Made(home, sid, e, cmd, None if said else ran)
    got = made.got
    tasks = chat_marks.session_tasks(home, sid)
    if not got or not (tasks or waiting):
        return None
    task, mid = (None, None) if waiting else tasks[-1]
    w = commit_place(home, made)
    own, linked = commit_owners(home, e, w, made, waiting)
    carry, amends = carried_on_branches(made)
    stored: list[tuple[str | None, str | None]] = []  # (branch, thread id) of each commit, as stamped
    stamped: list[tuple[str, str | None, str | None]] = []  # (short sha, task, thread id) of each, for the line
    logged: list[Logged] = []  # each as its thread's log gets it (log_commits)
    by_ask: dict[str, logshapes.Event] = {}  # each commit's asks, for a typed thread (commit_asks.read_commit_fields)
    changed: dict[str, Changed] = {}  # and what it changed, for a pass to be carried to it (check_runs.carry_passes)
    for h, subj, br in got:
        t, i = (own.get(br) or (None, None)) if own is not None else linked.get(br) or (task, mid)
        sha = made.sha(h)
        by_ask[sha], did = asks_of(home, i, sid, str(made.at) if made.readable else None, sha, sha in carry)
        changed.update({sha: did} if did else {})
        stored.append((br, i))
        stamped.append((h, t, i))
        logged.append((i, sha, subj, br, w.project["key"] if w else None))
        mark = commit_mark(sid, e, made, (h, subj, br), (t, i), own is not None, waiting, tasks, w, left, carry)
        base.append_lines(os.path.join(home, "commit-marks.jsonl"), [{**mark, **by_ask[sha]}])
    store_commits(home, stored, w.project["key"] if w else None)
    # by the agent this event is from; a subagent's says which one made it
    more: logshapes.Event = {"agent": maybe_text(e.get("agent_id"))}
    again = made.quiet
    log_commits(
        home, sid, agents.find_agent(e), logged, more, again, by_ask=by_ask, changed=changed, rerun=rerun, amends=amends
    )
    say_linked(stamped)
    if waiting:  # the commits left waiting for the task named next
        return [(h, subj) for h, subj, br in got if not linked.get(br)]
    if not task or own is not None:  # a subagent's branch keeps the list it has (branch_made)
        return [(h, subj) for h, subj, _ in got]
    with agentio.traced("session_event commit branch"):  # the stamp stands; the branch keeps the list it had
        carried_shas = {h for h, _, _ in got if made.sha(h) in carry}
        branch_to_task(home, made.cwd, mid, shas=[h for h, _, _ in got], w=w, carried_shas=carried_shas)
    return [(h, subj) for h, subj, _ in got]


UNSEEN = (
    "Shabash didn't see that commit ({why}), so it isn't on your thread. Once it's made, name the step it did with "
    "add_decision: `ask` the step, `commit` the commit's ID. Or, once its PR is open: `ask` the step, `pr` the PR's link."
)


def unseen_commit(home: str, sid: str, e: Event) -> str | None:
    """Return what the agent is told when a commit under a task ran where Shabash can't read it.

    None when Shabash could read it.

    Its commit is stamped from git's reply or from git where it ran (Made), so a commit git printed nothing of is never
    seen when the step went to the background (it hadn't happened when the hook ran), its folder is gone (a worktree
    removed in the same command) or only the shell knew its folder (`cd "$W"`). The agent then claims it for its step,
    by its ID or the PR that carries it (claims); what the agent is told stays in its transcript."""
    if not sid or not tool_call.runs_commit(tool_call.command(e), e.get("cwd") or ""):
        return None
    if not chat_marks.session_tasks(home, sid):
        return None
    if agents.find_unsaid_reason(e) == "background":
        why = "it ran in the background"
    elif not tool_call.says_commit_folder(tool_call.command(e), e.get("cwd") or ""):
        why = "its folder was in a variable"
    else:
        if reads.is_folder(tool_call.commit_folder(e), "chat-tracking"):
            return None
        why = "its folder was removed"
    return UNSEEN.format(why=why)


def commit_place(home: str, made: Made) -> ChatPlace | None:
    """Return the repo the commits were made in, or None when it can't be told.

    The stamp is still written then, naming no repo."""
    try:
        return made.copy[0] if made.copy else chat_place.where(made.cwd, home)
    except Exception:  # the stamp is still written, without its repo
        agentio.trace("session_event commit where")
        return None


def commit_owners(
    home: str, e: Event, w: ChatPlace | None, made: Made, waiting: str | None
) -> tuple[dict[str, tuple[str, str] | None] | None, dict[str, tuple[str, str] | None]]:
    """Return the thread each commit's branch gives it, for a subagent or a finished task.

    (own, linked). own: for a subagent's commit (Claude Code's agent_id), its branch's thread, None for a branch that
    names none; the hook hears a subagent under the chat's session ID, but nothing ties it to the task the chat is on.
    own is None for the chat's own commits. linked: for a commit made while the chat's task is finished, the thread its
    branch is linked to by ID; the link only, since stamps naming the finished task are new work."""
    branches = {br for _, _, br in made.got}
    own = {br: branch_thread(home, w, br) for br in branches} if e.get("agent_id") else None
    linked = {br: linked_thread(w, br) for br in branches} if waiting and own is None else {}
    return own, linked


def carried_on_branches(made: Made) -> tuple[dict[str, str], dict[str, str]]:
    """Return which commits carry other work onto their branch, and what each amend replaced.

    Both read from each branch's reflog.

    ({sha: how it came}, {amend's sha: the commit it replaced}), as carried gives them for each branch. Read only where
    git may run (rule 1); a failed read leaves them all the session's own."""
    carry: dict[str, str] = {}
    amends: dict[str, str] = {}
    with agentio.traced("session_event commit carried"):  # read as the session's own
        for br in {br for _, _, br in made.got if br} if made.readable else ():
            ops, was = carried(str(made.at), br, [made.sha(h) for h, _, b in made.got if b == br])
            carry.update(ops)
            amends.update(was)
    return carry, amends


def commit_mark(
    sid: str,
    e: Event,
    made: Made,
    commit: tuple[str, str, str],
    thread: tuple[str | None, str | None],
    subagent: bool,
    waiting: str | None,
    tasks: list[tuple[str, str | None]],
    w: ChatPlace | None,
    left: list[str] | None,
    carry: dict[str, str],
) -> dict[str, object]:
    """Return one commit's line of the commit stamps file, without its asks.

    commit: (short sha, subject, branch); thread: (task, thread id) it's stamped with; subagent: a subagent made it."""
    import datetime

    h, subj, br = commit
    t, i = thread
    sha = made.sha(h)
    return {
        "sha": sha,
        "subject": subj,
        "sid": sid,
        # made under a finished task: no task's until the chat names one (claim_waiting); after_id: that finished
        # task's thread, which never claims it back. A subagent's on a branch that names no thread: no thread, now
        # or later
        **(
            {"task": t}
            if t
            else {"no_thread": True}
            if subagent
            else {
                "waiting": True,
                "after": waiting,
                **({"after_id": tasks[-1][1]} if tasks and tasks[-1][1] else {}),
            }
        ),
        **({"id": i} if i else {}),
        # a subagent's commit: which agent made it (agentwork reads its work from git, by this ID)
        **({"agent": str(e["agent_id"])} if subagent else {}),
        "at": datetime.datetime.now().isoformat(timespec="seconds"),
        "cwd": made.cwd,
        **({"branch": br} if br else {}),
        **({"repo": w.project["key"]} if w else {}),
        # the task's steps still open when it was made, but the commit itself: a commit made before the task was
        # finished, which the row says (one task, one commit, made once)
        **({"open": len(left)} if left else {}),
        # another commit's work brought here (a cherry-pick, a rebase), as git's reflog names it: made by this chat,
        # but never proof the branch is this task's
        **({"carried": carry[sha]} if sha in carry else {}),
    }


def asks_of(home: str, tid: str | None, sid: str, folder: str | None, sha: str, carried: bool) -> Asks:
    """Return the asks a commit changed and what it changed, for its stamp and its thread's log.

    (the asks a commit stamped for thread tid changed, kept in its stamp and its log line; what it changed, for a pass
    to be carried to it), as commit_asks.read_commit_fields gives them; ({}, None) for a thread that isn't typed, and
    when git or the log can't say: the commit is then stamped as any other."""
    import commit_asks

    with agentio.traced("session_event commit asks"):  # the stamp still stands, naming no ask
        return commit_asks.read_commit_fields(home, tid, sid, folder, sha, carried)
    return {}, None


def log_commits(
    home: str,
    sid: str,
    who: str,
    made: list[Logged],
    more: logshapes.Event,
    again: bool = False,
    by_ask: dict[str, logshapes.Event] | None = None,
    changed: dict[str, Changed] | None = None,
    rerun: list[tuple[str, str, int]] | None = None,
    amends: dict[str, str] | None = None,
) -> None:
    """Write a commit line to each stamped commit's thread log, then rewrite those threads' files.

    Each line is by its sha, made by the agent who (its name in kinds.AGENTS), and written from the stamp in hand; a
    commit stamped with no thread writes none. more: what only its writer knows (the subagent that made it; that it was
    claimed). again: the commit may have been stamped before for another thread (read back rather than printed by git,
    or a waiting one a task claims): only then are all the stamps read, and that thread gets a line saying the commit
    is taken (note_taken). by_ask, changed, amends: by sha, each commit's asks, what it changed and the commit an amend
    replaced (commit_line). A typed thread's commit line missed before is written first (commit_asks.made_good); after
    each line a dirty pass that stands for it is carried to it (check_runs.carry_passes), and each (thread, check, result
    line) carry didn't carry is added to rerun, when given. Each thread written to has its files written again from its
    log (threadfiles.write_files, which leaves a thread that isn't typed alone)."""
    made = [m for m in made if m[0]]
    if not made:
        return
    import check_runs, commit_asks, threadfiles, threadlog

    # each one's stamps, the one just written last
    before = stamps_of(home, [sha for _, sha, _, _, _ in made]) if again else {}
    wrote = {str(m[0]): [sha for tid, sha, _, _, _ in made if tid == m[0]] for m in made}
    told: list[tuple[str, str, int]] = []
    for thread, shas in wrote.items():
        commit_asks.made_good(home, thread, shas)
    for tid, sha, subject, branch, repo in made:
        e = commit_line(
            who, sid, (sha, subject, branch, repo), more, (by_ask or {}).get(sha, {}), (amends or {}).get(sha)
        )
        threadlog.note_event(home, tid, e)
        told += [(str(tid), c, n) for c, n in check_runs.carry_passes(home, tid, sha, (changed or {}).get(sha))]
        note_taken(home, sid, who, sha, tid, before.get(sha, []), wrote)
    for thread in wrote:
        threadfiles.write_files(home, thread)
    if rerun is not None:
        rerun += told


def commit_line(
    who: str,
    sid: str,
    commit: tuple[str, str, str | None, str | None],
    more: logshapes.Event,
    asks: logshapes.Event,
    copy_of: str | None,
) -> logshapes.Event:
    """Return one commit's line for its thread log.

    commit: (sha, subject, branch, repo key). copy_of: the commit an amend replaced, so the thread reads the amend as
    the same commit under a new ID, as a rebase's copy."""
    import logshapes

    sha, subject, branch, repo = commit
    e: logshapes.Event = {
        "by": logshapes.name_agent(who),
        "kind": "commit",
        "sha": sha,
        "subject": subject,
        "sid": sid,
        "branch": branch,
        "repo": repo,
    }
    e.update(more)
    e.update(asks)
    if copy_of:
        e["copy_of"] = copy_of
    return e


def note_taken(
    home: str,
    sid: str,
    who: str,
    sha: str,
    tid: str | None,
    stamps: list[dict[str, object]],
    wrote: dict[str, list[str]],
) -> None:
    """Tell the thread a commit was stamped for before that the commit is another thread's now.

    stamps: the commit's stamps, the one just written last; the latest earlier one that names a thread is the one told.
    That thread is added to wrote, so its files are written again."""
    import logshapes, threadlog

    was = [t for t in (chat_marks.thread_of(m.get("id")) for m in stamps[:-1]) if t]
    if was and was[-1] != tid:
        taken: logshapes.Event = {"by": logshapes.name_agent(who), "kind": "commit", "sha": sha, "taken": True}
        threadlog.note_event(home, was[-1], {**taken, "sid": sid})
        wrote.setdefault(was[-1], [])


def say_linked(stamped: list[tuple[str, str | None, str | None]]) -> None:
    """Say one line for each thread that commits were just stamped with.

    stamped: (short sha, task, thread id) each. A commit stamped with no thread (waiting for one, or a subagent's on a
    branch of none) says nothing."""
    filed: dict[str, tuple[str, list[str]]] = {}
    for h, t, i in stamped:
        if i and t:
            filed.setdefault(i, (t, []))[1].append(h[:7])
    for i, (t, shas) in filed.items():
        what = chat_lines.ONE_COMMIT.format(sha=shas[0]) if len(shas) == 1 else chat_lines.COMMITS.format(n=len(shas))
        shabash_line.say(chat_lines.LINKED.format(what=what, task=thread_name(i, t)))


def thread_name(tid: str, task: str) -> str:
    """A thread as the line names it: its short name, else the task name it was stamped with."""
    import listread

    c = listread.by_id(tid)
    return str((c.get("short") if c else None) or task)


def claim_waiting(home: str, sid: str) -> list[str]:
    """Stamp the commits this chat made under a finished task with the task it has named since.

    Called when the chat names a task. Each commit stamped waiting is stamped again with that task, by its ID, and its
    branch is linked to it (branch_to_task). A commit stamped by a task before, or waiting on the task the chat is
    still on, is left. Returns the shas."""
    tasks = chat_marks.session_tasks(home, sid)
    if not tasks:
        return []
    task, mid = tasks[-1]
    try:  # every stamp, the waiting ones too: jsonl() keeps only those with a task, which is what its readers count
        stamps = json_records(own.read_lines(os.path.join(home, "commit-marks.jsonl")))
    except OSError:  # no commit stamped yet
        return []
    marks = [m for m in stamps if m.get("sid") == sid and maybe_text(m.get("sha"))]
    owned = {m["sha"] for m in marks if m.get("task")}
    waiting = [
        m
        for m in marks
        if m.get("waiting")
        and m["sha"] not in owned
        and not (mid and chat_marks.thread_of(m.get("after_id")) == mid)
        and not (not m.get("after_id") and m.get("after") == task)  # stamped before stamps kept the task's id
    ]
    if not waiting:
        return []
    import datetime

    at = datetime.datetime.now().isoformat(timespec="seconds")
    by_ask: dict[str, logshapes.Event] = {}
    for m in waiting:
        keep = {k: m[k] for k in ("sha", "subject", "cwd", "branch", "repo") if m.get(k)}
        cwd = maybe_text(m.get("cwd"))
        asks, _ = asks_of(  # a commit made before it's claimed: no pass is carried to it
            home,
            mid,
            sid,
            cwd if flags.is_folder_ticked(cwd, "chat-tracking") else None,
            ensure_text(m["sha"]),
            bool(m.get("carried")),
        )
        by_ask[ensure_text(m["sha"])] = asks
        stamp = {**keep, "sid": sid, "task": task, **({"id": mid} if mid else {}), "at": at, **asks}
        base.append_lines(os.path.join(home, "commit-marks.jsonl"), [stamp])
    claimed: list[Logged] = [
        (
            mid,
            ensure_text(m.get("sha")),
            ensure_text(m.get("subject")),
            maybe_text(m.get("branch")),
            maybe_text(m.get("repo")),
        )
        for m in waiting
    ]
    # no event here: the hook's own agent. A waiting commit may have been stamped for another thread by another
    # chat since, so the stamps are read (all of commit-marks.jsonl; a claim is rare) and that thread's log says so
    log_commits(home, sid, agentio.caller(), claimed, {"claimed": True}, again=True, by_ask=by_ask)
    for m in waiting:
        with agentio.traced("session_event claim branch"):  # the stamp stands; the branch keeps the list it had
            branch_to_task(home, maybe_text(m.get("cwd")), mid, shas=[ensure_text(m.get("sha"))])
    return [ensure_text(m.get("sha")) for m in waiting]


def stamp_pr(home: str, sid: str, e: Event, head: str | None = None) -> list[PrStamp] | None:
    """Stamp each PR the command just opened with its thread, number, link, branch and repo.

    head: the branch GitHub said the PR is from, when its link was read from GitHub by that branch (background_prs).

    The PR is matched to its thread by these IDs later, never by its title or when it was opened. Its repo is its
    link's (_pr_place). Its branch is the command's --head, else the branch checked out where gh ran, else GitHub's own
    answer (pr_head) when the shell fills the name in, the creates and links don't pair up, or gh ran somewhere the
    command doesn't say. Its thread is pr_thread's. The `gh pr create`s and the links gh
    printed pair up in order only when there are as many of each: a loop's one create prints a link a turn. A PR whose
    branch GitHub can't say gets no stamp. Returns the stamps, or None."""
    # a PR is one by its link, however often gh's output prints it (a create can print it twice)
    creates, urls = tool_call.opened_prs(e), list(dict.fromkeys(tool_call.PR_URL.findall(tool_call.reply(e))))
    tasks = chat_marks.session_tasks(home, sid) if sid else []
    if not creates or not urls or not tasks:
        return None
    import datetime

    said = tool_call.pr_ids(tool_call.command(e), len(creates))
    paired = len(creates) == len(urls)
    import time
    from mergegate import GH_SECONDS  # the hooks' one wait on GitHub

    # every read shares one deadline inside the hook's own time: a loop of slow reads leaves the rest unread for the app
    # to file, never a hook Claude Code stops before it stamps any
    deadline = time.monotonic() + GH_SECONDS
    github = chat_place.OnGitHub(home, time.monotonic())  # which ticked folder a PR's repo is, asked once a command
    out: list[PrStamp] = []
    for i, url in enumerate(urls):
        words, ran = creates[i] if paired else creates[0]
        branch_said = (tool_call.create_flag(words, tool_call.HEAD) or head) if paired else None
        carried = said[i] if paired else None
        d = ran or e.get("cwd") or ""
        w, here = _pr_place(
            home, sid, e, ran, url, bool(paired and tool_call.create_flag(words, tool_call.REPO)), github
        )
        branch = branch_said or (w.branch if paired and w and here else None)
        shas: list[str] | None = None  # the PR's commits, once GitHub is asked; else the branch's own, from git
        if not paired or (w and not here and not branch) or tool_call.expanded(branch):
            got = pr_head(url, d, deadline)
            if not got:
                continue  # unread: no stamp, so the app files it by GitHub's head once it lists it (review.stamp_by_branch)
            # its branch and the ID its own description carries, from GitHub, when the command can't pair them
            branch, carried, shas = got[0], carried or got[1], got[2]
        mine = pr_thread(home, sid, w, carried, branch, shas)
        number = int(url.rsplit("/", 1)[1])
        out.append(
            pr_stamp(number, url, sid, mine, branch, w, d, datetime.datetime.now().isoformat(timespec="seconds"))
        )
        if mine:  # where it goes as its command named it (--base); a link that doesn't pair can't say
            base = tool_call.create_flag(words, tool_call.BASE) if paired else None
            shabash_line.say(pr_line(number, thread_name(mine[1], mine[0]), w, mine[1], base))
    import prmarks, threadstore

    import logshapes

    prmarks.stamp_prs(out, home, by=logshapes.name_agent(agents.find_agent(e)))

    for r in out:  # each thread's PR, in the store by its ID
        if tid := r.get("id"):
            threadstore.pr_opened(home, tid, r["number"])
    return out


def _pr_place(
    home: str, sid: str, e: Event, ran: str | None, url: str, named: bool, github: chat_place.OnGitHub
) -> tuple[ChatPlace | None, bool]:
    """Return the place of the repo a PR was opened in, and whether gh ran in that repo's folder.

    The PR's own link says which repo it's in. ran: the folder the command's words put gh in, None when only the shell
    knew it. Its place is the PR's when Shabash knows it, unless gh was told another repo (named: its --repo) or the
    folder's own repo on GitHub is another one. Any other PR is its link's repo's: the place of the one ticked folder
    whose PRs go there, or None when no ticked folder or several do, and its branch is then never the folder's."""
    # gh run in a work copy outside the ticked folders: its repo and branch from the ticked repo it belongs to
    copy = (
        chat_place.outside_copy(home, e.get("cwd"), ran, sid)
        if ran and not flags.is_folder_ticked(ran, "chat-tracking")
        else None
    )
    w = copy[0] if copy else chat_place.where(ran, home)
    repo = "/".join(url.split("/")[3:5])
    if w and not (named and os.path.realpath(w.folder) not in github.folders(repo)):
        if not github.judged_there(w.folder, repo):
            return w, True
    return repo_place(home, repo, github), False


def repo_place(home: str, repo: str, github: chat_place.OnGitHub) -> ChatPlace | None:
    """Return the place of the one ticked folder whose PRs go to a repo, or None for none or several."""
    folders = github.folders(repo)
    return chat_place.where(folders[0], home) if len(folders) == 1 else None


def pr_thread(
    home: str, sid: str, w: ChatPlace | None, carried: str | None, branch: str | None, shas: list[str] | None = None
) -> tuple[str, str] | None:
    """Return the task and thread a new PR is for, or None when nothing names one.

    The ID its description carries wins when it's one of the repo's threads, whoever opened it. Else its branch's thread
    (branch_thread; shas: the PR's commits, when GitHub was asked), else the chat's own branch's (chat_pr_thread). A branch that says neither gets no thread, never
    the task the chat is on: its row finds its thread by its branch instead."""
    t = (
        next((x for x in w.project.get("threads") or [] if isinstance(x, dict) and x.get("id") == carried), None)
        if w and carried
        else None
    )
    if t:
        return (str(t.get("name") or carried), str(carried))
    return branch_thread(home, w, branch, shas) or chat_pr_thread(home, sid, w, branch)


def pr_stamp(
    number: int,
    url: str,
    sid: str,
    mine: tuple[str, str] | None,
    branch: str | None,
    w: ChatPlace | None,
    cwd: str,
    at: str,
) -> PrStamp:
    """Return a PR's stamp as it opened.

    It names its thread (task and ID), or says no_thread when nothing names one."""
    rec: PrStamp = {
        "number": number,
        "url": url,
        "sid": sid,
        "how": "opened",  # seen opening: a sure stamp (prmarks.HOWS)
    }
    if mine:
        rec["task"], rec["id"] = mine
    else:
        rec["no_thread"] = True
    if branch:
        rec["branch"] = branch
    if w:
        rec["repo"] = w.project["key"]
    rec["at"] = at
    rec["cwd"] = cwd
    return rec


def pr_line(number: int, name: str, w: ChatPlace | None, tid: str, base: str | None) -> str:
    """The line for a PR stamped with its thread: where it goes, as its command named it."""
    import chatbranches

    if base and w and base == chatbranches.chat_branch(w.project["key"], tid):
        return chat_lines.PR_INTO_CHAT.format(number=number, task=name)
    if base:
        return chat_lines.PR_INTO.format(number=number, task=name, base=base)
    return chat_lines.PR_LINKED.format(number=number, task=name)


def pr_head(url: str, cwd: str, deadline: float) -> tuple[str, str | None, list[str]] | None:
    """Return a PR's branch, the thread its description names and its commits, as GitHub says.

    Read through the person's own gh. None when it can't say by deadline (mergestage.gh_read says why, kept in the
    hook's trace), and with GitHub off, which is the person's choice and no trouble to keep."""
    import mergegate, mergestage, threadid

    if not mergegate.asks_github(flags.find_data_home()):
        return None
    gh = mergegate.gh_path(flags.find_data_home())
    if not gh:
        out, why = None, "gh isn't saved in Setup"
    else:
        out, why = mergestage.gh_read(gh, ["pr", "view", url, "--json", "headRefName,body,commits"], cwd, deadline)
    try:
        pr = json.loads(out or "")
    except ValueError:  # nothing read, or not GitHub's JSON: as unread
        pr, why = None, why or "gh's answer wasn't JSON"
    pr = pr if isinstance(pr, dict) else {}
    head = str(pr.get("headRefName") or "")
    if not head:
        agentio.trace(f"pr head unread for {url}: {why or 'no branch in the answer'}")
        return None
    commits = pr.get("commits")
    shas = [str(c["oid"]) for c in commits if isinstance(c, dict) and c.get("oid")] if isinstance(commits, list) else []
    return head, threadid.in_pr(pr.get("body")), shas


def chat_pr_thread(home: str, sid: str, w: ChatPlace | None, branch: str | None) -> tuple[str, str] | None:
    """Return the task and thread that a chat's own branch's PR is for, or None.

    The chat's current task, while its list is open and it has no PR of its own, so the PR is that thread's and its
    merge finishes it. None for a branch that isn't a chat's, or once the chat's task is finished, has its own PR or
    has a branch of its own: the PR is then the chat's alone."""
    import listindex, prmarks

    if not w or not listindex.is_chat_branch(w.project["key"], branch):
        return None
    now = chat_marks.current_task(home, sid)
    tid = chat_marks.thread_of(now.thread_id) if now else None
    if not now or not tid or chat_marks.finished_here(now.thread_id) or tid in prmarks.by_thread(home):
        return None
    import threadid

    # each branch's thread by its ID as it is now, as the session gate reads the same map
    resolve = threadid.load_resolver()
    if tid in {resolve(o) for o in listindex.threads_of_branches(w.project["key"]).values()}:
        return None  # a thread with a branch of its own lands by its own PR into the chat's branch, never this one
    return (now.name, tid)


def linked_thread(w: ChatPlace | None, branch: str | None) -> tuple[str, str] | None:
    """Return the task and thread a branch's list is linked to in the checklist index, or None."""
    if not w or not branch:
        return None
    import listindex

    known = {t.get("id") for t in w.project.get("threads") or [] if isinstance(t, dict)}
    tid = chat_marks.thread_of(listindex.thread_of_branch(w.project["key"], branch, known))
    if not tid:
        return None
    t = next((t for t in w.project.get("threads") or [] if isinstance(t, dict) and t.get("id") == tid), None)
    return (str((t["name"] if t else None) or tid), tid)


def branch_thread(
    home: str, w: ChatPlace | None, branch: str | None, shas: list[str] | None = None
) -> tuple[str, str] | None:
    """Return the task and thread a branch belongs to, or None.

    The thread its list is linked to in the checklist index (linked_thread), else the one thread its own commits'
    stamps name (own_work; shas: a PR's commits, as GitHub lists them), never on the repo's default branch: every
    task's work lands there, so one task's commits on it say nothing of the next. None when neither says, or when that
    thread's list is put away in done/: a merged thread takes no new PR or commit."""
    if not w or not branch:
        return None
    got = linked_thread(w, branch)
    if not got:
        # two threads' commits name none (its row asks), never the newest
        named = {
            str(chat_marks.thread_of(m.get("id"))): m
            for m in own_work(Stamps(home), w, branch, shas)
            if m.get("task") and chat_marks.thread_of(m.get("id"))
        }
        got = next(((str(m["task"]), tid) for tid, m in named.items()), None) if len(named) == 1 else None
    import listread

    c = listread.find_list(w.project["key"], thread=got[1]) if got else None
    return None if c and c["archived"] else got


def branch_made(home: str, sid: str, e: Event) -> None:
    """Link a branch the chat just made to its current task's list, before any commit.

    The branch is made by a git command or Claude Code's EnterWorktree, and is linked (branch_to_task) when the task
    holds no other branch (holds_branch); otherwise a new work copy's branch would read as work of no thread and get a
    draft list of its own. Not a branch a subagent made: the hook hears it under the chat's session id, but nothing
    ties a subagent to the task the chat is on. Claude Code says which by `agent_id`, set only inside a subagent; such
    a branch takes a list from its commits' stamps instead."""
    if e.get("agent_id"):
        return
    made = tool_call.new_branch_dir(tool_call.command(e), e.get("cwd") or "")
    if e.get("tool_name") == "EnterWorktree":  # Claude Code's own work copy: its answer names the folder and branch
        r = e.get("tool_response")
        r = r if isinstance(r, dict) else {}
        made = (
            (str(r["worktreePath"]), str(r["worktreeBranch"]))
            if r.get("worktreePath") and r.get("worktreeBranch")
            else None
        )
    tasks = chat_marks.session_tasks(home, sid) if made and sid else []
    w = (
        chat_place.place_or_copy(made[0], e.get("cwd"), home, sid)
        if made and tasks and chat_place.is_folder(made[0])
        else None
    )
    if made and w and w.branch == made[1]:  # the folder is on the branch the command named: git made it
        branch_to_task(home, made[0], tasks[-1][1], fresh=True, w=w)


# what git's reflog calls an update that brings another commit's work onto a branch, rather than this chat's own:
# git's own names for its operations (a fixed vocabulary it writes before the ":"), never a commit's message
CARRIED_OPS = ("cherry-pick", "commit (cherry-pick)", "rebase", "pull", "branch", "reset")


def carried(at: str, branch: str, shas: list[str]) -> tuple[dict[str, str], dict[str, str]]:
    """Return which commits carry another commit's work onto the branch, and what each amend replaced.

    ({sha: git's name for how it came}, {sha: the commit it replaced}), by the branch's reflog, in one git call. A
    cherry-pick, a rebase, or an amend of one carries; such a commit is never proof the branch is the chat's task's.
    A commit the reflog doesn't list (reflogs off) is read as the chat's own. An amend's replaced commit is the
    reflog's entry before it, never the command's words."""

    argv = [
        programpaths.require_program("git"),
        "-C",
        at,
        "reflog",
        "show",
        "--format=%H%x09%gs",
        "-n",
        "50",
        f"refs/heads/{branch}",
        "--",
    ]
    log = programruns.run_captured(
        argv, "chat-tracking", timeout=3
    ).stdout.splitlines()  # recorded, then run (reads.py)
    rows = [(x.split("\t", 1) + [""])[:2] for x in log]
    out, amends = {}, {}
    for sha in shas:
        i = next((i for i, (h, _) in enumerate(rows) if sha and h.startswith(sha)), None)
        if i is not None and i + 1 < len(rows) and rows[i][1].startswith("commit (amend):") and rows[i + 1][0]:
            amends[sha] = rows[i + 1][0]
        while i is not None and i < len(rows) and rows[i][1].startswith("commit (amend):"):
            i += 1  # an amend carries whatever the commit it replaced carried
        op = rows[i][1].split(":", 1)[0] if i is not None and i < len(rows) else ""
        if op.startswith(CARRIED_OPS):
            out[sha] = op
    return out, amends


def _own_commits(w: ChatPlace, merges: bool = True) -> list[str] | None:
    """Return the branch's own commits, those its default branch doesn't have, newest first.

    At most levers.BRANCH_COMMITS_READ_MAX; merge commits left out when merges is False. None when it can't be told
    (no branch, folder or default branch known, or git didn't answer)."""
    p, root, branch, _ = w
    default = (p.get("git") or {}).get("default")
    if not branch or not default or not root:
        return None

    most = ("--ignore-missing", "-n", str(levers.BRANCH_COMMITS_READ_MAX), *([] if merges else ["--no-merges"]))
    but = ("--not", f"refs/heads/{default}", f"refs/remotes/origin/{default}")
    argv = [programpaths.require_program("git"), "-C", root, "rev-list", *most, f"refs/heads/{branch}", *but, "--"]
    r = programruns.run_captured(argv, "chat-tracking", timeout=3)  # recorded, then run (reads.py)
    return r.stdout.split() if r.returncode == 0 else None


class Stamps:
    """The commits' stamps, read once when first asked and kept for one decision.

    They're those in the home's commit-marks.jsonl. A link decision (branch_to_task) asks about the branch's commits
    several times, and the file is read once for it. Made for each decision, never kept longer: each commit stamped
    since is read by the next one's."""

    def __init__(self, home: str) -> None:
        self.home = home
        # each stamp with the sha it was read with, by its first 7 characters
        self._by7: dict[str, list[tuple[str, dict[str, object]]]] | None = None

    def of(self, shas: list[str]) -> dict[str, list[dict[str, object]]]:
        """Return each of these commits' stamps, matched by full sha.

        {sha: its stamps in commit-marks.jsonl}."""
        if self._by7 is None:
            self._by7 = {}
            for m in chat_marks.jsonl(os.path.join(self.home, "commit-marks.jsonl")):
                if isinstance(sha := m.get("sha"), str) and len(sha) >= 7:
                    self._by7.setdefault(sha[:7], []).append((sha, m))
        by7 = self._by7
        return {c: [m for sha, m in by7.get(c[:7], []) if c.startswith(sha)] for c in shas}


def stamps_of(home: str, shas: list[str]) -> dict[str, list[dict[str, object]]]:
    """Return each of these commits' stamps, matched by full sha.

    {sha: its stamps in commit-marks.jsonl}, read now."""
    return Stamps(home).of(shas)


def others_work(stamps: Stamps, w: ChatPlace, tid: str) -> bool:
    """Whether the branch's own commits show it's another thread's work.

    One is stamped for another thread, or carried here (CARRIED_OPS), and none is stamped as this thread's own; own
    commits are those its default branch doesn't have. Matched by
    full sha against the stamps, never by message. False when nothing says (no commits of its own yet, none stamped,
    no default branch known): a branch the chat just made is its task's until its commits say otherwise. The check
    before a branch is linked to a chat's task because the chat made it or is on it."""
    ahead = _own_commits(w)
    if not ahead:
        return False
    other = False
    for ms in stamps.of(ahead).values():
        for m in ms:
            if not m.get("carried") and chat_marks.thread_of(m.get("id")) == tid:
                return False  # a commit of this thread's own: the branch is its
            other = True
    return other


def own_work(
    stamps: Stamps, w: ChatPlace | None, branch: str | None, shas: list[str] | None = None
) -> list[dict[str, object]]:
    """Return the stamps of a branch's own work, matched to its commits by ID, newest commit first.

    The commits are shas (a PR's, as GitHub lists them), else the branch's own as git here has them: those its default
    branch doesn't have, merges left out (_own_commits). A branch's name is never the match: a name used again for new
    work would take the old branch's stamps. Each commit's stamp in force is its newest line; one taken back (unfiled),
    one carried from other work (a cherry-pick, a rebase) and one made on another branch are left out: a branch made
    from another feature branch (stacked PRs) lists that branch's commits as its own too, and they were stamped on it.
    A stamp with no branch counts. [] on the default branch, with no place or branch, or when git can't say."""
    if not w or not branch or branch == default_branch.default_of(w.project):
        return []
    if shas is None:
        shas = _own_commits(w._replace(branch=branch), merges=False) or []
    out: list[dict[str, object]] = []
    for ms in stamps.of(shas).values():
        m = ms[-1] if ms else None
        if m and not m.get("unfiled") and not m.get("carried") and m.get("branch") in (None, branch):
            out.append(m)
    return out


def two_threads(stamps: Stamps, w: ChatPlace) -> list[str]:
    """Return the threads whose own work the branch's commits are, when there is more than one.

    Read from own_work. Such a branch is linked to neither; its row asks which thread, never one picked. [] for one
    thread or none, or when git can't say."""
    ids = {str(t) for m in own_work(stamps, w, w.branch) if (t := chat_marks.thread_of(m.get("id")))}
    return sorted(ids) if len(ids) > 1 else []


def branch_to_task(
    home: str,
    cwd: str | None,
    mid: str | None,
    fresh: bool = False,
    shas: list[str] | None = None,
    w: ChatPlace | None = None,
    carried_shas: set[str] | frozenset[str] = frozenset(),
) -> None:
    """Link the branch a commit was made on to its task's list, when the branch has none of its own.

    The stamp is the one sure link from a branch to its task: a chat that made its commits in a work copy never had a
    prompt there under that task. A list Claude wrote for the branch stays, unless no commit on it is that list's
    thread's own and one is this one's (others_work): then the link came only from a chat being on the branch. fresh:
    git has just made the branch (branch_made), so a list filed under its name is a deleted branch's, and a fresh
    branch is linked only while its commits don't show it's another thread's. shas: the commits stamped; when every
    one is a merge or carried, no link is made, since it carries other work. w: where(cwd), when the caller has it.
    carried_shas: those of shas that bring another commit's work here (carried); when all are, a link the branch got
    only by the chat making it is taken back once no commit on it is this task's own. A branch is linked only to a
    task that holds no other branch (link_branch)."""
    w = w or chat_place.where(cwd, home)
    if not w:
        return
    p, _root, branch, on_main = w
    if not branch or on_main:
        return
    import listindex, listread

    tid = chat_marks.thread_of(mid)
    mine = chat_marks.thread_list(p["key"], tid)
    if not tid or not mine or mine["seeded"]:
        return
    stamps = Stamps(home)  # read once for this decision, when it first needs them
    if shas and all(h in carried_shas for h in shas):
        if others_work(stamps, w, tid):
            listindex.unregister_branch(p["key"], branch, mine["path"])
        return
    have = listread.find_list(p["key"], branch=branch)
    if not fresh and two_threads(stamps, w):  # two threads' work on one branch: linked to neither, asked on its row
        if have and not have["seeded"]:
            listindex.unregister_branch(p["key"], branch, have["path"])
        return
    was = listindex.thread_of_branch(p["key"], branch) if have and not have["seeded"] and not fresh else None
    # linked to another thread's list only because a chat was on the branch under that task, and no commit on it is
    # that thread's: its commits say whose it is
    stale = bool(was and was != tid and have and have["path"] != mine["path"] and others_work(stamps, w, was))
    if have and not have["seeded"] and not fresh and not stale:
        return
    if shas and all(h in carried_shas or merge_commit(_root, h) for h in shas):
        return
    if fresh and others_work(stamps, w, tid):
        return  # made at another thread's commit: its commits say whose it is, not the chat that made it
    link_branch(stamps, w, branch, tid, mine, have, fresh, stale)


def link_branch(
    stamps: Stamps, w: ChatPlace, branch: str, tid: str, mine: ListFile, have: ListFile | None, fresh: bool, stale: bool
) -> None:
    """Link the branch to the thread's list, unless the thread holds another branch already.

    A thread is linked to at most one branch, so for one that holds another the commit's stamp stands and the branch
    stays unlinked; a branch git just made under a deleted one's name drops the link left under that name. A commit's
    branch, never one just made, takes the link of the thread's branch name that was never made (takes_unmade). have:
    the list the branch is linked to now; stale: that link is dropped first. branch: w's own. stamps: the home's."""
    import listindex

    p = w.project
    # a commit only, never a branch just made: the commit is what shows where the thread's work lands
    unmade = None if fresh else takes_unmade(stamps, w, tid, mine)
    if unmade:  # its one branch name was never made: this branch, its first commit's, is its branch now
        listindex.unregister_branch(p["key"], unmade, mine["path"])
    if holds_branch(p["key"], tid, branch):
        if fresh and have and not have["seeded"] and have["path"] != mine["path"]:
            listindex.unregister_branch(p["key"], branch, have["path"])
        return
    if stale and have:
        listindex.unregister_branch(p["key"], branch, have["path"])
    listindex.register_list(p["key"], mine["path"], branch=branch)


def takes_unmade(stamps: Stamps, w: ChatPlace, tid: str | None, mine: ListFile | None) -> str | None:
    """Return the thread's never-made branch name that a commit here takes the link from, or None.

    The name is chat_branch.never_made's, given when the linker (link_branch) will link this branch: it isn't the
    default or a chat's own, is linked to no list, holds no two threads' work, and the thread's list is its own, not
    Shabash's draft. threadgate lets the commit go on the same test, so a commit it lets through on another branch is
    one this links; a gate that passed where the linker declined would leave the thread's work outside its branch."""
    import chat_branch, default_branch, listindex, listread

    p, root, branch, on_main = w
    if not tid or not branch or on_main or not mine or mine.get("seeded"):
        return None
    if branch == default_branch.default_of(p) or listindex.is_chat_branch(p["key"], branch):
        return None
    if listread.find_list(p["key"], branch=branch) or two_threads(stamps, w):
        return None
    return chat_branch.never_made(stamps.home, root, p["key"], tid, branch)


def holds_branch(key: str, tid: str | None, but: str | None = None) -> bool:
    """Whether the thread is linked to a branch other than but already.

    A thread is linked to at most one branch, its own, at its first event, so no later one is linked to it."""
    import listindex

    return any(b != but for b in listindex.branches_of_thread(key, tid))


def merge_commit(root: str, sha: str) -> bool:
    """Whether a commit has a second parent: one git call, made only when a branch is about to be linked."""
    argv = [programpaths.require_program("git"), "-C", root, "rev-parse", "-q", "--verify", f"{sha}^2"]
    r = programruns.run_captured(argv, "chat-tracking", timeout=3)
    return r.returncode == 0
