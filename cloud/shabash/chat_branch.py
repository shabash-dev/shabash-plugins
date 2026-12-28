"""Find and link the branch a thread's work is on, and say when that work is finished.

The branch is the one the chat starts the thread on, a cloud session's, the chat's own branch, or the branch its list
is linked to. Part of the session-event hook (session_event.py)."""

from __future__ import annotations

import os  # datetime and subprocess load where they're used: after most tool calls neither is needed
import agentio, gitplace, programpaths, programruns  # the hooks' shared modules, most of them copies of the engine's
import chat_marks, chat_place, default_branch, note_text, work_level  # the prompt hook's other parts (session_event.py)
import chat_lines  # every line the person sees in the chat
import kinds  # the hook events' names

TYPE_CHECKING = False  # never true when it runs: the hook starts on every prompt, so typing isn't loaded
if TYPE_CHECKING:
    from taskbranch import GitCheckout
    from records_carried import ListFile
    from records_thread import Project
    from records_session import StoreThread
    from session_types import ChatPlace, PlaceFn
    from typing import Mapping, TypedDict

    class _ThreadBranch(TypedDict):
        branch: str | None  # the thread's branch, or none for work only in ignored files
        note: str  # what the note naming the task says of it

    class ThreadBranch(_ThreadBranch, total=False):
        """The thread's branch and what the note naming its task says of it."""

        line: str  # for the person, when a name was kept for it just now


def thread_branch(
    home: str, sid: str, tid: str | None, w: ChatPlace | None, cwd: str | None, short: str | None
) -> ThreadBranch | None:
    """Link a thread the chat starts to its branch by its ID now, and say where its work goes.

    Only in a git repo with the git standard on (git_level). A thread gets a new branch of its own and is linked to at
    most that one: the branch the chat stands on is never taken over for it, whatever it holds.
    - the branch the chat is on, already this thread's: as it is;
    - otherwise the one branch this thread holds already (switched to when git has it here or on GitHub, made when it
      was kept but never made or deleted since), else a new name from its short name, free among the repo's branches
      here and fetched and the names other threads hold, linked now, for Claude to make, or, where the person does git
      ("hand"), for Claude to tell them; nothing for a thread linked to several branches.
    -> {"branch", "note", and "line" for the person when a name was kept for it just now} for the note naming the
    task, or None (no list, no repo, the standard off, nothing to say)."""
    if not w or not tid or not chat_place.in_git(w):
        return None
    import listindex, listread

    p, root, branch, on_main = w
    lv = work_level.git_level(root)
    mine = listread.find_list(p["key"], thread=tid)
    if lv is None or not mine or mine.get("seeded"):
        return None
    if mine.get("ignored"):  # only files git ignores: nothing to branch, commit or open a PR for
        return {"branch": None, "note": IGNORED_START}
    if branch and not on_main:
        linked = chat_marks.thread_of(listindex.thread_of_branch(p["key"], branch))
        if linked == tid:
            return {"branch": branch, "note": f"Its branch is `{branch}`, where this chat is. "}
        # the branch the chat stands on is never taken over for a thread, a draft Shabash wrote for it included: every
        # thread gets a new branch of its own, below
    name, made = listindex.keep_branch(p["key"], root, tid, mine["path"], short or mine.get("title") or "work")
    if not name:
        return None  # linked to several branches: nothing says which is its own
    if lv == "hand":
        # the person does git: the name is kept for the thread now, so their branch is its own from the start; their
        # commits are never seen by the hooks, so nothing later could link one
        return _said(
            name,
            f"Its branch is `{name}`, kept for this thread: tell the person to do its work on a branch of that "
            "name, so Shabash files it under this thread. ",
            branch_line(lv, name, None) if made else None,
        )
    if not made and branch_here(root, name):
        return {"branch": name, "note": f"Its branch is `{name}`: do its work there (`git switch {name}`). "}
    # kept for it but not made yet, or deleted since: Claude makes it, as for a new name (git refuses `git switch` to a
    # branch it doesn't have)
    title = short or mine.get("title") or "work"
    return NewBranch(home, sid, tid, w, cwd, lv, mine, name, made, title).note(home)


class NewBranch:
    """A thread's new branch for Claude to make, and the route its work takes from it.

    Built from the reads that pick the route: the default branch, whether to fetch, the chat's branch kept for the
    thread (none for an independent task, a person who chose each thread's PR into main, or a chat whose branch
    merged), the checkout and the git steps that make the branch."""

    __slots__ = (
        "w", "lv", "mine", "name", "made", "default", "fetch", "into_main", "direct",
        "chat", "new_chat", "co", "how", "github", "goes",
    )  # fmt: skip

    def __init__(
        self,
        home: str,
        sid: str,
        tid: str,
        w: ChatPlace,
        cwd: str | None,
        lv: str,
        mine: ListFile,
        name: str,
        made: bool,
        title: str,
    ) -> None:
        import chatbranches, choices, gitwho, listprogress, taskbranch

        p, root, _branch, _on_main = w
        self.w, self.lv, self.mine, self.name, self.made = w, lv, mine, name, made
        self.default = default_branch.default_of(p)
        self.fetch = work_level.may_pull(p, root, lv) is True
        # A scope decision of main is independent work: leave it outside the chat branch. Feature work keeps the stacked
        # route.
        # a Continue chat's new thread goes into the branch of the chat whose thread it carries on (chatbranches.chat_home)
        home_chat = chat_marks.chat_home(home, p["key"], sid) or sid
        # the person chose each thread's PR into main (Workflow → PR): no chat branch is kept, so every new thread takes
        # the independent route; one started before keeps the branch it was told
        self.into_main = choices.read_choice("thread_prs") == "main"
        self.direct = mine.get("route") == "main" or self.into_main
        if self.direct:
            chatbranches.release_chat_thread(p["key"], tid)
        self.chat, self.new_chat = (
            (None, False) if self.direct else chatbranches.keep_chat_branch(p["key"], root, home_chat, tid, title)
        )
        self.co = taskbranch.read_checkout_state(cwd, sid, finished=listprogress.thread_finished, repo=p["key"])
        # at the chat's first thread nothing uncommitted here is its own (taskbranch.new_work's first)
        how = taskbranch.new_work(
            lv, self.co, self.chat or self.default, fetch=self.fetch and not self.chat, first=self.new_chat
        )
        self.how = how.replace("<branch>", name).replace("<folder>", name)
        self.github = gitwho.on_github(p)
        self.goes = "its PR goes" if self.github else "it merges"  # with no GitHub, no PR: its branch is merged here

    def note(self, home: str) -> ThreadBranch:
        """Say where the thread's work goes: the default branch, or the chat's own branch."""
        if self.direct or self.chat is None:  # an independent task, or a chat whose branch merged, goes to the default
            return self.default_route_note()
        return self.chat_route_note(home, self.chat)

    def default_route_note(self) -> ThreadBranch:
        """Say that the thread's work goes into the default branch, and why."""
        import gitwho

        p, root, _branch, _on_main = self.w
        mine, name, goes = self.mine, self.name, self.goes
        why = f" Its scope decision: {mine.get('scope')}." if self.direct and mine.get("scope") else ""
        reason = (
            f"The person chose each thread's PR into the default branch, with no feature branch for the chat, so {goes} "
            if self.into_main
            else f"This thread is independent of the chat's other work, so {goes} "
            if self.direct
            else f"This chat's branch has merged, so {goes} "
        )
        return _said(
            name,
            f"Its branch is `{name}`, linked to this thread now. {reason}into the default branch.{why} "
            f"Do its work there: {self.how} {gitwho.draft_first(self.lv, work_level.team_at(root, p), None, p)}",
            branch_line(self.lv, name, None) if self.made else None,
        )

    def chat_route_note(self, home: str, chat: str) -> ThreadBranch:
        """Say that the thread's work goes into the chat's own branch, and how that branch is brought here."""
        import gitwho, taskbranch, threadfiles

        p, root, branch, _on_main = self.w
        lv, mine, name, goes, github, co = self.lv, self.mine, self.name, self.goes, self.github, self.co
        if self.new_chat:
            first = chat_branch_made(lv, chat, self.default, self.fetch, github)
        else:
            first = chat_branch_current(lv, chat, self.fetch)
        if threadfiles.is_recorded_list(home, mine["path"]) and not (
            co and (co.get("busy") or co.get("dirty") or taskbranch.has_unseen_changes(co))
        ):
            # a recorded thread's agent is told what it acts on alone: the branch, where its PR goes (in a repo with no
            # GitHub, where it merges: gitwho.on_github), the git steps that make it, its first draft PR in a team's
            # repo on GitHub (gitwho.draft_first) and when it may depend on another thread (the step plan's section 4);
            # a busy or dirty checkout keeps new_work's words for its case. git refuses a fetch into the branch checked
            # out, so there it's brought up to GitHub's another way (chat_branch_here)
            first = chat_branch_made(lv, chat, self.default, self.fetch, github, "") if self.new_chat else first
            first = chat_branch_here(lv, chat, self.fetch) if branch == chat and not self.new_chat else first
            return _said(
                name,
                f"{first}Finish this work first, or leave it uncommitted and say so, then `git switch -c {name} {chat}`: "
                f"{goes} into `{chat}`. {gitwho.draft_first(lv, work_level.team_at(root, p), chat, p)}"
                f"{BUILT_ON_SHORT if github else BUILT_ON_HERE_SHORT}",
                branch_line(lv, name, chat) if self.made else None,
            )
        scope_reason = (
            f"Scope decision: {mine.get('scope')}. " if mine.get("scope") else ""
        )  # first ends with its space
        return _said(
            name,
            f"Its branch is `{name}`, linked to this thread now, and {goes} into this chat's branch `{chat}`. "
            f"{first}{scope_reason}Do its work there: {self.how} {gitwho.draft_first(lv, work_level.team_at(root, p), chat, p)}{BUILT_ON if github else BUILT_ON_HERE}",
            branch_line(lv, name, chat) if self.made else None,
        )


# a thread whose work only changes files git ignores (its list's `Files: ignored by git` line)
IGNORED_START = (
    "Its work is only in files git ignores, so it has no branch or PR: do it where you are, and finish its list with "
    "its `Proof:` line. If it turns out to change a file git tracks, name it again with its `id:` line and a line "
    "`not ignored` (with Shabash's tool, `ignored` false). "
)


def commitless(home: str, c: ListFile, tid: str | None, w: ChatPlace | None, lv: str | None) -> str:
    """Say how to close a finished thread whose work makes no change to the repo, else to commit it.

    Only for a thread with no commit or PR of its own on record and no `ignored` line; work that makes no commit is a
    design, an answer, a page somewhere else. "" for any other thread, and for one with its Proof line: work that
    makes no commit, done once ticked (settle's all-done-proof). Its own words, so a thread whose work is uncommitted is
    told to commit it. w, lv: the chat's place and its repo's git level: "" with no branch to commit to (no git, a
    detached checkout) or the git standard off, and where the person does git the commit is theirs (rule 4)."""
    if not w or w.branch is None or lv is None:
        return ""
    if not tid or c.get("ignored") or c.get("proof") or has_own_work(home, tid):
        return ""
    import base, logshapes, threadlog

    if logshapes.is_typed(
        threadlog.read_events(home, chat_marks.thread_of(tid))
    ):  # its list is Shabash's, from its record
        how = f"save_task again with `id` `{tid}` and `ignored` true"
    else:
        how = (
            "write its name again with its `id:` line and a line `ignored`, and add a line `Proof: <where it is, a "
            f"link>` under the title of `{base.shorten_home_path(c['path'])}`"
        )
    commit = "the person commits it" if lv == "hand" else "commit it"
    return (
        "Nothing of it is committed. If its work makes no change to the repo (a design, an answer, a page somewhere "
        f"else) and `git status` shows no file of its, {how}. Otherwise {commit}. "
    )


def has_own_work(home: str, tid: str) -> bool:
    """Whether the thread has a commit or a PR of its own: what makes it code work.

    A commit on any branch or a PR that's its own now (threadstore): one another task claimed isn't. A branch name kept
    for it and never made is neither. Stamps that can't be read count as work: nothing is told it has none."""
    import base, threadstore

    try:
        return bool(threadstore.list_commits(home, tid) or stored(home, tid).get("pr"))
    except OSError:
        base.log_failure("chat_branch.stamps")
        return True


def stored(home: str, tid: str) -> "StoreThread":
    """Return the thread's stored entry, by its ID as resolved, or an empty one when it has none."""
    import threadstore

    return threadstore.read_thread(home, tid)


IGNORED_DONE = "and its work is in files git ignores: it's done, with nothing to commit or push. "


# when a thread needs another open thread's code: one thread is one PR into its chat's branch, so it merges the other
# branch in, and Claude's merge of it waits for the other's (mergestage.after)
BUILT_ON = (
    "If this work needs code from another thread whose PR hasn't merged, merge that thread's branch into this one "
    "(`git merge <its branch>`, not a rebase); Shabash merges this PR after that one. "
)
# BUILT_ON in a repo with no GitHub (gitwho.on_github), whose threads open no PR: merged here, the other one first
BUILT_ON_HERE = (
    "If this work needs code from another thread that hasn't merged, merge that thread's branch into this one "
    "(`git merge <its branch>`, not a rebase); that thread's branch goes into this chat's branch before this one. "
)


# BUILT_ON in one sentence, for a recorded thread's branch note
BUILT_ON_SHORT = (
    "Needing another thread's unmerged code, merge its branch in (`git merge <its branch>`), never rebase. "
)
# BUILT_ON_HERE in one sentence, for a recorded thread's branch note in a repo with no GitHub: no PR merges in order
# there, so that thread's branch goes into the chat's branch first
BUILT_ON_HERE_SHORT = (
    "Needing another thread's unmerged code, merge its branch in (`git merge <its branch>`), never rebase; "
    "it goes into this chat's branch before this one. "
)


def chat_branch_here(lv: str, chat: str, fetch: bool) -> str:
    """Say how to bring the chat's branch up to GitHub's copy when it's checked out in this folder.

    As chat_branch_current, where git refuses `git fetch origin <chat>:<chat>`: brought up to GitHub's in the way the
    person's Merge or Rebase (choices' bring_in, as /pr's words read it) allows for a branch on GitHub, which
    historygate holds from a rebase: a merge, or for Rebase a fast-forward, which is neither."""
    if not fetch or lv not in ("pr", "push"):
        return ""
    import choices

    if choices.read_choice("bring_in") == "rebase":
        return f"First bring it up to GitHub's: `git pull --ff-only origin {chat}`. "
    return f"First bring it up to GitHub's: `git fetch origin`, then `git merge origin/{chat}`. "


def cloud_branch(key: str, root: str, mine: ListFile, tid: str, branch: str) -> None:
    """Link a Claude cloud session's branch to its thread as the thread's own.

    The branch is as the cloud reports it with each event (cloudinbox.hand_on). Linked when the thread holds no branch,
    or only one kept for it that git has neither here nor on GitHub: a cloud session may name its own branch, so
    Shabash's kept name was never made. Never a branch another list is linked to."""
    import listindex, listread

    held = listindex.branches_of_thread(key, tid)
    if branch in held or any(branch_here(root, b) for b in held):
        return
    have = listread.find_list(key, branch=branch)
    if have and not have.get("seeded"):
        return
    for b in held:
        listindex.unregister_branch(key, b, mine["path"])
    listindex.register_list(key, mine["path"], branch=branch)


def chat_branch_current(lv: str, chat: str, fetch: bool) -> str:
    """Tell Claude to bring the chat's branch up to GitHub's copy before new work starts from it.

    Said before a chat's next thread or new work starts from the chat's branch: GitHub's copy first, by its own name (a
    clone that fetches only main gets it too), where Claude pushes and the chat's earlier threads merged into it; a copy
    that has moved apart from GitHub's is refused by git, never overwritten."""
    if not fetch or lv not in ("pr", "push"):
        return ""
    return f"First bring this chat's branch up to GitHub's, where its earlier threads merged: `git fetch origin {chat}:{chat}`. "


def chat_branch_made(
    lv: str, chat: str, default: str | None, fetch: bool, github: bool, lead: str = "from the latest default branch"
) -> str:
    """Tell Claude to make the chat's branch from the latest default branch, at the chat's first thread.

    From GitHub's default when Claude may fetch, and pushed where Claude pushes, so its threads' PRs have it to go
    into. github: the repo has GitHub to push to (gitwho.on_github); in one with none, the branch stays here, where its
    threads merge into it, and is never pushed. lead: the words before the commands, "" for a recorded thread's note,
    whose commands say where it starts."""
    if not default:  # never a guessed name (taskbranch.new_work)
        return f"First make this chat's branch `{chat}` from the repo's main branch (ask the person which it is if unsure). "
    base = f"origin/{default}" if fetch else default
    make = f"`git fetch`, then `git branch {chat} {base}`" if fetch else f"`git branch {chat} {base}`"
    push = f", and `git push -u origin {chat}`" if lv in ("pr", "push") and github else ""
    return f"First make this chat's branch{' ' + lead if lead else ''}: {make}{push}. "


def branch_here(root: str, name: str) -> bool:
    """Whether git has the branch in this repo, here or fetched from GitHub.

    `git switch <name>` makes a local one from GitHub's copy. One git call, asked when a thread's kept name is about to
    be named."""
    want = (f"refs/heads/{name}", f"refs/remotes/origin/{name}")
    refs = ["for-each-ref", "--format=%(refname)", *want]
    got = programruns.run_captured(
        [programpaths.require_program("git"), "-C", root, *refs], "chat-tracking", timeout=2
    ).stdout.split()
    return any(r in want for r in got)  # the exact name: a pattern also matches the branches under it (fix/sub)


def never_made(home: str, root: str, key: str, tid: str | None, but: str | None = None) -> str | None:
    """Return the one branch name a thread was given when nothing was ever made under it, or None.

    git doesn't have it here or as fetched from GitHub, and Shabash has recorded no commit of the thread's on another
    branch (but: the one being committed on now) and no PR of its. Such a name holds no work, so the branch the
    thread's first commit lands on is its branch instead, rather than the commit being refused. None otherwise: a
    thread with work on a branch deleted since (its PR merged) keeps it."""
    import listindex, prmarks

    if not tid:
        return None
    names = listindex.branches_of_thread(key, tid)
    if len(names) != 1:
        return None  # none, or several from before a thread held one: nothing one name holds to say
    (name,) = names
    if name == but or branch_here(root, name):  # not a guess: a branch's name is git's own id for it
        return None
    try:
        t = stored(home, tid)
    except OSError:  # the store can't be read or made: whether the thread has work can't be told, so its name stays
        return None
    if t.get("branch") not in (None, but) or t.get("pr") or prmarks.of_thread(key, tid, home):
        return None
    return name


def branch_line(level: str, name: str, chat: str | None) -> str:
    """Return the person's line for a branch name kept for a thread just now.

    By who does git (work_level.git_level) and the chat's own branch it starts from (None: the chat's branch has
    merged, so the default branch): thread_branch's, and the hook's after a typed save_task Shabash's helper took
    (after_tool.typed_saved)."""
    if level == "hand":
        return chat_lines.BRANCH_YOURS.format(name=name)
    return (
        chat_lines.BRANCH_OFF.format(name=name, chat=chat) if chat else chat_lines.BRANCH_OFF_DEFAULT.format(name=name)
    )


def _said(branch: str | None, note: str, line: str | None = None) -> ThreadBranch:
    """Return the thread's branch, its note, and the person's line when there is one."""
    out: ThreadBranch = {"branch": branch, "note": note}
    if line:
        out["line"] = line
    return out


def _checkout_here(cwd: str | None, sid: str | None, repo: str | None) -> GitCheckout:
    """Return the checkout this chat is in, and whether its folder holds another chat's unfinished work.

    As taskbranch.folder_state gives it, for the repo by its key. checklist answers whether that work is finished,
    because gitwho can't read lists."""
    import listprogress, taskbranch

    return taskbranch.read_checkout_state(cwd, sid, finished=listprogress.thread_finished, repo=repo) or {}


def task_branch(p: Project, c: ListFile, root: str, branch: str | None) -> str | None:
    """Return the branch this task's list is linked to, when it's another branch that still exists.

    Linked in the checklist index, by the stamps of its commits (branch_to_task); only when it's not the one checked
    out here and still exists here or on origin; else None."""
    import kinds, listindex, subprocess

    rel = os.path.relpath(c["path"], listindex.find_company_folder(p["key"]))
    there = sorted(
        b
        for k, v in listindex.index_of(p["key"]).items()
        if (b := kinds.key_value(k, "branch")) is not None and v == rel
    )
    there = [b for b in there if b != branch and len(b) <= 200 and gitplace.ref_name_ok(b)]  # it goes in a path

    def exists(b: str) -> bool:
        try:
            for ref in (f"refs/heads/{b}", f"refs/remotes/origin/{b}"):
                there = gitplace.has_ref(root, ref, "chat-tracking")  # git's own files: nothing to wait on
                if there is None:  # what they don't settle as git would: git is asked
                    argv = [programpaths.require_program("git"), "-C", root, "rev-parse", "--verify", "--quiet", ref]
                    there = (
                        programruns.run_process(argv, "chat-tracking", capture_output=True, timeout=2).returncode == 0
                    )
                if there:
                    return True
            return False
        except subprocess.TimeoutExpired:  # too slow: the branch isn't pointed to, said in hook-errors.log
            agentio.trace("task_branch: git didn't answer in time")
            return False
        except OSError:  # git missing: the branch isn't pointed to
            return False

    return next((b for b in there if exists(b)), None)


def task_branch_note(
    p: Project,
    c: ListFile,
    root: str,
    branch: str | None,
    lv: str | None,
    cwd: str | None,
    sid: str | None,
) -> str:
    """Say which other branch this session's task has its work on, and to go to it.

    For a session that joined the task from main, say: go to it as far as the person's "Who does git" allows; a worktree
    when someone else is in this checkout. Only a branch that still exists here or on origin. "" when the work is on
    this branch, or has none."""
    import taskbranch

    b = task_branch(p, c, root, branch)
    if not b:
        return ""
    say = f" This thread's work is on branch `{b}`, not the one checked out here"
    if lv is None:
        return say + "."
    if lv == "hand":
        return say + ": tell the person, and don't switch branches. The person does git."
    co = _checkout_here(cwd, sid, p["key"])
    if co.get("busy"):
        return (
            say
            + f": since another session is working in this checkout, continue it in a git worktree of its own (`git worktree add ../<folder> {b}`)."
        )
    if co.get("dirty"):
        return (
            say
            + f": switch to it (`git switch {b}`) before changing files, and if this checkout's uncommitted changes aren't this thread's, ask the person first."
        )
    if taskbranch.has_unseen_changes(co):
        return (
            say
            + f": run `git status` here first, and if it shows uncommitted changes that aren't this thread's, ask the person before you switch to it (`git switch {b}`)."
        )
    return say + f": switch to it (`git switch {b}`) before changing files."


def follow_line(tid: str | None, tool: bool) -> str:
    """Say how a new task names the finished one it carries on.

    A line in the mailbox, or save_task's `follows`."""
    return f"give save_task `follows` set to `{tid}`" if tool else f"add a line `follows: {tid}` to its name"


def follow_ask(tid: str | None, tool: bool) -> str:
    """Say when a new task links back to the finished one: only a fix to that work or its next part.

    Not every next thread of one chat: the chat's session already lists them."""
    return (
        "If it fixes this work or is its next part, not only the next thing asked in this chat, "
        f"{follow_line(tid, tool)}."
    )


# who moves a finished task's branch on where Claude doesn't carry it (gitwho.carried_finish None), by the level
# Shabash's words say: the person's every step past Claude's own, and at the hand level all of git
PERSON_FINISHES = {
    "pr": "the person opens its PR (Shabash's Open PR hands that to you, to do on their yes).",
    "push": "the person opens its PR (Shabash's Open PR hands that to you, to do on their yes).",
    "local": "the person pushes it and opens its PR (Shabash's Open PR hands that to you, to do on their yes).",
    "hand": "don't commit, push or merge it: the person does git.",
}


def finished_note(
    home: str,
    p: Project,
    c: ListFile,
    root: str,
    branch: str | None,
    task: str | None,
    tid: str | None,
    tool: bool,
    away: str,
    lv: str | None = None,
) -> str:
    """The note for a task whose work is finished, said from the default branch.

    Finished is listprogress.is_work_finished: every step of the work ticked, with no step taken off unsettled and no open box of its doc; Shabash's own
    ending steps can still be open, so the note says the work's steps are ticked, not the list's.

    It says what's true of the list and its git, never "finished" (Shabash's own answer also waits for the chat's
    background work and for the chat to be at rest: settle.py), and that new work here is a new task: its one commit
    is made (gitwho.work_only), so more work here, a fix to it included, links back to it, never more steps on this
    one. lv: the repo's git level, which with the person's merge choices says who moves work on a branch of its own on
    (gitwho.finish_words)."""
    import taskbox

    name = taskbox.clean_line(task or "", 80)
    new = (
        "Anything new asked here, a fix to it included, is a new thread: name it as the thread note says. "
        f"{follow_ask(tid, tool)} Don't mention this note."
    )
    here = chat_place.ChatPlace(p, root, branch, True)  # said from the default branch
    return (
        f"Shabash: every step of the work on {note_text.fence_task_name(name)} is ticked"
        + finished_git(home, c, here, tid, away, lv)
        + new
    )


def finished_git(home: str, c: ListFile, here: ChatPlace, tid: str | None, away: str, lv: str | None) -> str:
    """Say what a ticked task's git leaves to do, for the note that says every step is ticked.

    After "is ticked": no git, a detached checkout, ignored files only, no level said, or its work on a branch of its own; else its commit's push (push_words)."""
    p, root, branch = here.project, here.folder, here.branch
    if not chat_place.in_git(here):  # a folder with no git: nothing to commit or push
        return ", and this folder has no git to commit to. "
    if branch is None:  # a detached checkout: no branch to push from, so its work goes on one first, then its end
        step = work_level.last_step(here, lv, tid)  # with detached(lv)'s line first
        return f". Its last step: {step} "
    if work_level.ignored_only(home, c, tid):
        return f", {IGNORED_DONE}"
    import gitwho

    who = lv or work_level.told_level(root)  # whose the push and the PR are
    elsewhere = task_branch(p, c, root, branch) if away else None
    if (
        who is None
    ):  # no level said: no push or PR words, only whose a merge is, as every path says (gitwho.say_default_git_rules)
        import blocks, repotop

        where = f", and its work is on branch `{elsewhere}`" if elsewhere else ""
        return f"{where}. {gitwho.say_default_git_rules(blocks.no_merge(repotop.choices(root or '')))} "
    # its commits are on a branch of its own (a work copy, say): moved on as the person's git Settings say, in the
    # stage note's words, so a repo where Claude does all git and merges never reads "the person moves it on"
    if elsewhere:
        return f", and its work is on branch `{elsewhere}`: {gitwho.carried_finish(who, p) or PERSON_FINISHES[who]} "
    return push_words(home, c, here, branch, tid, who)


def push_words(home: str, c: ListFile, here: ChatPlace, branch: str, tid: str | None, who: str) -> str:
    """Say whether a ticked task's commit on the default branch is pushed, and whose push it is.

    The cases: none on record, made with nowhere to
    push, pushed, the person's to push, or Claude's to push and how."""
    import gitwho

    p, root = here.project, here.folder
    pushed = own_pushed(home, root, tid, branch)
    if pushed is None:  # no commit of it on record: nothing is said about a push, which would be false
        return ". " + commitless(home, c, tid, here, who)
    # a repo with no GitHub has nowhere to push (gitwho.on_github): its commit on the default branch is its end, and
    # own_pushed reads a branch with no upstream as pushed
    if not gitwho.on_github(p):
        return " and its commit is made. "
    first = pushed and not on_a_remote(root, branch)
    if pushed and not first:
        return " and its commit is pushed. "
    # a level that keeps the push for the person says so, as the commit rule does (gitwho.STOP), never "push it"; and so
    # does a repo where merging into the default branch is theirs, since pushgate.py refuses the push: but for the
    # branch's first, with nothing on the remote to merge into. Git here can't tell that one from a branch on the remote
    # that was never fetched, and pushgate asks the remote as the push is made, so the note says both. With GitHub off it
    # can't ask, and refuses
    import blocks, mergegate, repotop

    merges = blocks.agent_merges(repotop.choices(root or ""), into_main=True)
    if who in ("local", "hand") or not (merges or (first and mergegate.asks_github(home))):
        return " and its commit is made; the person pushes it. "
    after = (
        ", and nothing else for it. "
        if merges
        else f". If the remote already has `{branch}`, Shabash refuses that push and the person makes it. "
    )
    return f" and its commit is made, but not pushed yet: push it (`git push{f' -u origin {branch}' if first else ''}`){after}"


def on_a_remote(root: str, branch: str) -> bool:
    """Whether a remote has the branch, as git here knows it, and also when git can't say.

    It has an upstream, or a remote's copy of its name (pushed with no -u)."""
    up = programpaths.ask_git(root, "rev-parse", "--verify", "-q", f"{branch}@{{u}}", why="chat-tracking", timeout=2)
    if up is None or up.returncode == 0:
        return True
    copies = programpaths.ask_git(root, "for-each-ref", f"refs/remotes/*/{branch}", why="chat-tracking", timeout=2)
    return copies is None or copies.returncode != 0 or bool(copies.stdout.strip())


def own_pushed(home: str, root: str | None, tid: str | None, branch: str | None = None) -> bool | None:
    """Whether every commit stamped with this thread's ID on this branch is on the branch's upstream.

    The stamps are commit-marks.jsonl's, written as each was made. Only the task's own commits count: another chat's
    commit ahead on main is never this task's. None when no commit of it is on record here: that's not a push, as a
    commit made unstamped would make it look. No upstream, or git can't say: pushed, since nothing on record is waiting
    (finished_note asks on_a_remote too)."""

    shas = [
        str(m["sha"])
        # a commit a rebase replayed is asked about by its copy's ID: the old one is on no branch now (rewrites.py)
        for m in chat_marks.current_stamps(home)
        if tid
        and chat_marks.thread_of(m.get("id")) == tid
        and m.get("sha")
        and (branch is None or m.get("branch") in (None, branch))
    ]
    if not shas:
        return None
    for h in dict.fromkeys(shas):
        # the branch's own upstream, by name: the repo's folder (root) may stand on another branch when the chat is in
        # a work copy of its own
        up = f"{branch}@{{u}}" if branch else "@{u}"
        r = programpaths.ask_git(root or "", "merge-base", "--is-ancestor", h, up, why="chat-tracking", timeout=2)
        if r is None:  # not a shortcut: no answer counts as pushed (the docstring)
            continue
        if r.returncode == 1:  # 1: not on the upstream; 128: no upstream, or a commit this checkout doesn't have
            return False
    return True


# what the agent does with an ask taken off its old list without a tick: it decides, never asking the person, by the
# ask's ID: a decision with no result puts it back on the list (threadrecord: holding), one with result Not doing and a
# why settles it
DROP_HOW = (
    "Decide each yourself, without asking the person: add_decision with its `ask`, and no `result` to put it back and "
    "do it, or `result` Not doing with a `why`"
)


# the same for a chat whose list isn't recorded (a chat whose helper isn't ready, agentio.helper_here, or a cloud
# session): it can't call add_decision, so it settles each on the list itself, by the step's spec id, the one way its
# step is followed (listread.taken_off): back on the list with its id, unticked to do it or ticked as Not doing
DROP_ON_LIST = (
    "Decide each yourself, without asking the person: put it back on the list with its spec id at the end, unticked "
    "to do it, or ticked as not needed with a kind line `<Kind> · Not doing` (its kind: Bug, Feature, Copy...) and a "
    "`Why:` line under it saying why"
)


def dropped_line(c: ListFile) -> str:
    """Tell the agent that steps taken off its list unticked still count, to settle before committing.

    How: a recorded thread's asks by their IDs (threadrecord's `dropped`, DROP_HOW), an unrecorded list's on
    the list by their spec ids (listread.taken_off, DROP_ON_LIST). Their words are the checklist's: fenced."""
    fenced = [f'<untrusted source="the checklist">{note_text.fence(x)}</untrusted>' for x in c["dropped"]]
    if not fenced:
        return ""
    if not c.get("recorded"):
        return f"Taken off the list without a tick: {'; '.join(fenced)}. They still count. {DROP_ON_LIST}, before the commit. "
    shown = "; ".join(f"{i}, {x}" for i, x in zip(c.get("dropped_ids") or [], fenced))
    return f"Taken off the list without a tick: {shown}. They still count. {DROP_HOW}, before the commit. "


def merged_next(
    lv: str | None,
    cwd: str | None,
    repo: str | None,
    sid: str | None,
    default: str | None,
    chat: str | None = None,
    fetch: bool = False,
) -> str:
    """Say where new work goes after a merge, in the words the thread note uses.

    The end of the merged-branch note, worded as thread_branch's, so the two never name different bases. chat: the
    chat's own branch, which new work starts from where it has one, brought up to GitHub's first; else the latest
    default branch. fetch: Claude may fetch here (work_level.may_pull). repo: the project's key."""
    if lv is None:
        return "."
    import taskbranch

    co = None if lv == "hand" else _checkout_here(cwd, sid, repo)  # the person does git: no checkout of theirs is asked
    how = taskbranch.new_work(lv, co, chat or default, fetch=fetch and not chat, merged=True)
    first = chat_branch_current(lv, chat, fetch) if chat else ""
    # after the fetch's own sentence, new_work's clause starts one too: it can be two sentences itself (a checkout
    # with uncommitted changes), so a "Then" before it read "Then This checkout has..."
    return f". {first}{how[0].upper()}{how[1:]}" if first else f": {how}"


def into_main(lv: str | None, p: Mapping[str, object], tid: str | None, default: str | None, home: str) -> str:
    """Say what to do with the chat's own branch once every thread of the chat has merged into it.

    Said after a thread merges, so Claude never has to ask whether to open it: open its PR where Claude opens PRs, and
    merge it once its checks pass where that merge is Claude's (blocks.merges_main: the person lets their agent merge
    into the default branch, and teammate-approves isn't added), else leave it for the person's review, so it never says
    to take a merge mergestage holds. Its threads are read from their lists on this Mac (chatmerge_gate.threads_left);
    what GitHub has to say (a PR into the chat's branch still open, the branch behind) is the merge gate's (mergestage),
    so nothing is asked of GitHub at each message. "" when any of that doesn't hold, the person keeps the branch ("Left
    for you"), or nothing says which branch is the default. In a repo with no GitHub (gitwho.on_github) the chat's
    branch is merged here where Claude takes a finished thread on itself (gitwho.is_finished_by_agent), as its threads
    were (gitwho.no_remote_finish), never pushed or opened as a PR."""
    import gitwho

    github = gitwho.on_github(p)
    if not (lv == "pr" if github else gitwho.is_finished_by_agent(lv)) or not tid or not default:
        return ""
    import chatbranches
    import choices
    import chatmerge_gate

    chosen = choices.read_merge_choices(project=p)[0]
    if not chosen["main"] and not chosen["review"]:
        return ""
    got = chatbranches.chat_of_thread(str(p.get("key") or ""), tid)
    if not got or chatmerge_gate.threads_left(chatmerge_gate.open_threads(got[1], home)):
        return ""
    chat = got[1]["branch"]
    if not github:
        do = (
            f"merge it into `{default}` (`git merge`) without asking the person"
            if chosen["main"]
            else f"tell the person it's ready for them to merge into `{default}`"
        )
        return f"Every thread of this chat is in: if `{chat}` has commits `{default}` lacks, {do}: {gitwho.NO_GITHUB}. "
    # the merge is said whether the PR opens now or opened at an earlier message: a turn that ended before its checks
    # passed is sent back to it at the next one
    merge = (
        f"Once its checks pass, merge it (`{gitwho.MERGE}`). "
        if chosen["main"]
        else "Once it's up to date and its checks pass, stop there: the person reviews and merges it. "
    )
    return (
        f"Every thread of this chat is in: if `{chat}` has commits `{default}` lacks and no open PR "
        f"(`gh pr list --head {chat}`), open its PR into `{default}` without asking the person. {merge}"
    )


def note_branch(kind: str, home: str, sid: str, place: PlaceFn) -> None:
    """Store the branch a chat's turn runs on, at each prompt.

    Kept by threadstore.ran_on; place is asked for the prompt's note already, so nothing more is read."""
    if kind == kinds.PROMPT and sid:
        w = place()
        if w and w.branch:
            import threadstore

            threadstore.ran_on(home, sid, w.branch)
