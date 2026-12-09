"""A thread's branch: the one the chat starts it on, a cloud session's, the chat's own branch, the branch its list
is linked to, and what's said when its work is finished on it. Part of the prompt hook (session_event.py)."""

from __future__ import annotations

import os  # datetime and subprocess load where they're used: after most tool calls neither is needed
import agentio, flags, reads, gitplace  # the hooks' shared modules, most of them copies of the engine's
import chat_marks, chat_place, note_text, work_level  # the prompt hook's other parts (session_event.py)

TYPE_CHECKING = False  # never true when it runs: the hook starts on every prompt, so typing isn't loaded
if TYPE_CHECKING:
    from gitwho import GitCheckout
    from records import ListFile, Project, StoreThread
    from session_types import Place, PlaceFn
    from typing import Mapping, TypedDict

    class _ThreadBranch(TypedDict):
        branch: str | None  # the thread's branch, or none for work only in ignored files
        note: str  # what the note naming the task says of it

    class ThreadBranch(_ThreadBranch, total=False):
        """thread_branch's answer."""

        line: str  # for the person, when a name was kept for it just now


def thread_branch(
    home: str, sid: str, tid: str | None, w: Place | None, cwd: str | None, short: str | None
) -> ThreadBranch | None:
    """The branch a thread the chat starts is linked to, by its ID, now (Robin, 20 Oct: a branch's thread was worked out
    from which task its chat was on when it was made, and #147's was made 4 s before its chat named its new task).
    Only in a git repo with the git standard on (git_level). A thread gets a new branch of its own and is linked to at
    most that one (Robin, 29 Oct): the branch the chat stands on is never taken over for it, whatever it holds.
    - the branch the chat is on, already this thread's: as it is;
    - otherwise the one branch this thread holds already (switched to when git has it here or on GitHub, made when it
      was kept but never made or deleted since), else a new name from its short name, free among the repo's branches
      here and fetched and the names other threads hold, linked now, for Claude to make, or, where the person does git
      ("hand"), for Claude to tell them; nothing for a thread linked to several branches (data from before the rule).
    -> {"branch", "note", and "line" for the person when a name was kept for it just now} for the note naming the
    task, or None (no list, no repo, the standard off, nothing to say)."""
    if not w or not tid or not chat_place.in_git(w):
        return None
    import checklist, choices, gitwho

    p, root, branch, on_main = w
    lv = work_level.git_level(root)
    mine = checklist.find(p["key"], thread=tid)
    if lv is None or not mine or mine.get("seeded"):
        return None
    if mine.get("ignored"):  # only files git ignores (Robin, 13 Nov): nothing to branch, commit or open a PR for
        return {"branch": None, "note": IGNORED_START}
    if branch and not on_main:
        linked = chat_marks.thread_of(checklist.thread_of_branch(p["key"], branch))
        if linked == tid:
            return {"branch": branch, "note": f"Its branch is `{branch}`, where this chat is. "}
        # the branch the chat stands on is never taken over for a thread, a draft Shabash wrote for it included
        # (Robin, 29 Oct: every thread gets a new branch of its own): the thread gets its own name, below
    name, made = checklist.keep_branch(p["key"], root, tid, mine["path"], short or mine.get("title") or "work")
    if not name:
        return None  # linked to several branches before the rule: nothing says which is its own
    if lv == "hand":
        # the person does git (Robin, 30 Oct): the name is kept for the thread now, so their branch is its own from
        # the start; their commits are never seen by the hooks, so nothing later could link one
        return _said(
            name,
            f"Its branch is `{name}`, kept for this thread: tell the person to do its work on a branch of that "
            "name, so Shabash files it under this thread. ",
            branch_line(lv, name, None) if made else None,
        )
    if not made and _branch_here(root, name):
        return {"branch": name, "note": f"Its branch is `{name}`: do its work there (`git switch {name}`). "}
    # kept for it but not made yet, or deleted since: Claude makes it, as for a new name (git refuses `git switch` to a
    # branch it doesn't have: the review of #354)
    default = chat_place.default_of(p)
    fetch = work_level.may_pull(p, root, lv) is True
    # A scope decision of main is independent work: leave it outside the chat branch. Feature work keeps the stacked route.
    # a Continue chat's new thread goes into the branch of the chat whose thread it carries on (checklist.chat_home)
    home_chat = chat_marks.chat_home(home, p["key"], sid) or sid
    # the person chose each thread's PR into main (Workflow → PR; Robin, 9 Dec): no chat branch is kept, so every new
    # thread takes the independent route; one started before keeps the branch it was told
    into_main = choices.value("thread_prs") == "main"
    direct = mine.get("route") == "main" or into_main
    if direct:
        checklist.release_chat_thread(p["key"], tid)
    chat, new_chat = (
        (None, False)
        if direct
        else checklist.keep_chat_branch(p["key"], root, home_chat, tid, short or mine.get("title") or "work")
    )
    co = gitwho.checkout(cwd, sid, finished=checklist.thread_finished)
    # at the chat's first thread nothing uncommitted here is its own (gitwho.new_work's first)
    how = gitwho.new_work(lv, co, chat or default, fetch=fetch and not chat, first=new_chat)
    how = how.replace("<branch>", name).replace("<folder>", name)
    github = gitwho.on_github(p)
    goes = "its PR goes" if github else "it merges"  # a repo with no GitHub opens no PR: its branch is merged here
    if direct or chat is None:  # an independent task, or a chat whose branch merged, goes to the default
        why = f" Its scope decision: {mine.get('scope')}." if direct and mine.get("scope") else ""
        reason = (
            f"The person chose each thread's PR into the default branch, with no feature branch for the chat, so {goes} "
            if into_main
            else f"This task is independent of the chat's other work, so {goes} "
            if direct
            else f"This chat's branch has merged, so {goes} "
        )
        return _said(
            name,
            f"Its branch is `{name}`, linked to this thread now. {reason}into the default branch.{why} "
            f"Do its work there: {how} {gitwho.draft_first(lv, work_level.team_at(root, p), None, p)}",
            branch_line(lv, name, None) if made else None,
        )
    first = chat_branch_made(lv, chat, default, fetch, github) if new_chat else chat_branch_current(lv, chat, fetch)
    import threadfiles

    if threadfiles.recorded(home, mine["path"]) and not (
        co and (co.get("busy") or co.get("dirty") or gitwho.unseen(co))
    ):
        # a recorded thread's agent is told what it acts on alone: the branch, where its PR goes (in a repo with no
        # GitHub, where it merges: gitwho.on_github), the git steps that make it, its first draft PR in a team's repo
        # on GitHub (gitwho.draft_first) and when it may depend on another thread (the step plan's section 4); a busy
        # or dirty checkout keeps new_work's words for its case. git refuses a fetch into the branch checked out, so
        # there it's brought up to GitHub's another way (chat_branch_here)
        first = chat_branch_made(lv, chat, default, fetch, github, "") if new_chat else first
        first = chat_branch_here(lv, chat, fetch) if branch == chat and not new_chat else first
        return _said(
            name,
            f"{first}Finish this work first, or leave it uncommitted and say so, then `git switch -c {name} {chat}`: "
            f"{goes} into `{chat}`. {gitwho.draft_first(lv, work_level.team_at(root, p), chat, p)}"
            f"{BUILT_ON_SHORT if github else BUILT_ON_HERE_SHORT}",
            branch_line(lv, name, chat) if made else None,
        )
    scope_reason = f"Scope decision: {mine.get('scope')}. " if mine.get("scope") else ""  # first ends with its space
    return _said(
        name,
        f"Its branch is `{name}`, linked to this thread now, and {goes} into this chat's branch `{chat}`. "
        f"{first}{scope_reason}Do its work there: {how} {gitwho.draft_first(lv, work_level.team_at(root, p), chat, p)}{BUILT_ON if github else BUILT_ON_HERE}",
        branch_line(lv, name, chat) if made else None,
    )


# a thread whose work only changes files git ignores (its list's `Files: ignored by git` line; Robin, 13 Nov)
IGNORED_START = (
    "Its work is only in files git ignores, so it has no branch or PR: do it where you are, and finish its list with "
    "its `Proof:` line. If it turns out to change a file git tracks, name it again with its `id:` line and a line "
    "`not ignored` (with Shabash's tool, `ignored` false). "
)


def commitless(home: str, c: ListFile, tid: str | None, w: Place | None, lv: str | None) -> str:
    """For a finished thread with no commit or PR of its own on record and no `ignored` line: how to close one whose
    work makes no change to the repo (a design, an answer, a page somewhere else), else to commit it (Robin, 6 Dec:
    three design threads sat at "Not saved yet" with Commit in Claude, since the `ignored` way was said only as each
    started). "" for any other thread, and for one with its Proof line: work that makes no commit, done once ticked
    (settle's all-done-proof). Its own words, so a thread whose work is uncommitted is told to commit it. w, lv: the
    chat's place and its repo's git level: "" with no branch to commit to (no git, a detached checkout) or the git
    standard off, and where the person does git the commit is theirs (rule 5)."""
    if not w or w[2] is None or lv is None:
        return ""
    if not tid or c.get("ignored") or c.get("proof") or has_own_work(home, tid):
        return ""
    import base, threadlog

    if threadlog.typed(threadlog.read(home, chat_marks.thread_of(tid))):  # its list is Shabash's, from its record
        how = f"save_task again with `id` `{tid}` and `ignored` true"
    else:
        how = (
            "write its name again with its `id:` line and a line `ignored`, and add a line `Proof: <where it is, a "
            f"link>` under the title of `{base.tilde(c['path'])}`"
        )
    commit = "the person commits it" if lv == "hand" else "commit it"
    return (
        "Nothing of it is committed. If its work makes no change to the repo (a design, an answer, a page somewhere "
        f"else) and `git status` shows no file of its, {how}. Otherwise {commit}. "
    )


def has_own_work(home: str, tid: str) -> bool:
    """Whether the thread has a commit stamped with its ID on any branch, or a PR (threadstore): what makes it code
    work. A branch name kept for it and never made is neither."""
    import rewrites

    if any(chat_marks.thread_of(m.get("id")) == tid and m.get("sha") for m in rewrites.current_stamps(home)):
        return True
    return bool(stored(home, tid).get("pr"))


def stored(home: str, tid: str) -> "StoreThread":
    """The thread's entry in threadstore, by its ID as resolved, or {} when it has none."""
    import threadstore

    return threadstore.thread(home, tid)


IGNORED_DONE = "and its work is in files git ignores: it's done, with nothing to commit or push. "


# when a thread needs another open thread's code: one thread is one PR into its chat's branch, so it merges the other
# branch in, and Claude's merge of it waits for the other's (mergestage.after; Robin, 11 Nov, option B)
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
    """chat_branch_current for the chat's branch checked out in this folder, where git refuses `git fetch origin
    <chat>:<chat>`: brought up to GitHub's in the way the person's Merge or Rebase (choices' bring_in, as /pr's words
    read it) allows for a branch on GitHub, which historygate holds from a rebase: a merge, or for Rebase a
    fast-forward, which is neither."""
    if not fetch or lv not in ("pr", "push"):
        return ""
    import choices

    if choices.value("bring_in") == "rebase":
        return f"First bring it up to GitHub's: `git pull --ff-only origin {chat}`. "
    return f"First bring it up to GitHub's: `git fetch origin`, then `git merge origin/{chat}`. "


def cloud_branch(key: str, root: str, mine: ListFile, tid: str, branch: str) -> None:
    """A Claude cloud session's branch, as the cloud reports it with each event (cloudinbox.hand_on), is its thread's
    own: linked when the thread holds no branch, or only one kept for it that git has neither here nor on GitHub (a
    cloud session may name its own branch, so Shabash's kept name was never made: the review of #360). Never a branch
    another list is linked to."""
    import checklist

    held = checklist.branches_of_thread(key, tid)
    if branch in held or any(_branch_here(root, b) for b in held):
        return
    have = checklist.find(key, branch=branch)
    if have and not have.get("seeded"):
        return
    for b in held:
        checklist.unregister_branch(key, b, mine["path"])
    checklist.register(key, mine["path"], branch=branch)


def chat_branch_current(lv: str, chat: str, fetch: bool) -> str:
    """What Claude is told before a chat's next thread or new work starts from the chat's branch: bring it up to GitHub's
    copy first, by its own name (a clone that fetches only main gets it too), where Claude pushes and the chat's earlier
    threads merged into it; a copy that has moved apart from GitHub's is refused by git, never overwritten."""
    if not fetch or lv not in ("pr", "push"):
        return ""
    return f"First bring this chat's branch up to GitHub's, where its earlier threads merged: `git fetch origin {chat}:{chat}`. "


def chat_branch_made(
    lv: str, chat: str, default: str | None, fetch: bool, github: bool, lead: str = "from the latest default branch"
) -> str:
    """What Claude is told to do once, at a chat's first thread: make the chat's branch from the latest default branch
    (from GitHub's when Claude may fetch), and push it where Claude pushes, so its threads' PRs have it to go into.
    github: the repo has GitHub to push to (gitwho.on_github); in one with none, the branch stays here, where its
    threads merge into it (1 Dec: a repo with no remote was told to `git push -u origin` it). lead: the words before
    the commands, "" for a recorded thread's note, whose commands say where it starts."""
    if not default:  # never a guessed name (gitwho.new_work)
        return f"First make this chat's branch `{chat}` from the repo's main branch (ask the person which it is if unsure). "
    base = f"origin/{default}" if fetch else default
    make = f"`git fetch`, then `git branch {chat} {base}`" if fetch else f"`git branch {chat} {base}`"
    push = f", and `git push -u origin {chat}`" if lv in ("pr", "push") and github else ""
    return f"First make this chat's branch{' ' + lead if lead else ''}: {make}{push}. "


def _branch_here(root: str, name: str) -> bool:
    """Whether git has the branch in this repo, here or fetched from GitHub (`git switch <name>` makes a local one from
    GitHub's copy): one git call, asked when a thread's kept name is about to be named."""
    want = (f"refs/heads/{name}", f"refs/remotes/origin/{name}")
    refs = ["for-each-ref", "--format=%(refname)", *want]
    got = reads.run_captured([flags.program("git"), "-C", root, *refs], "chat-tracking", timeout=2).stdout.split()
    return any(r in want for r in got)  # the exact name: a pattern also matches the branches under it (fix/sub)


def never_made(home: str, root: str, key: str, tid: str | None, but: str | None = None) -> str | None:
    """The one branch name a thread was given when nothing was ever made under it: git doesn't have it here or as
    fetched from GitHub, and Shabash has recorded no commit of the thread's on another branch (but: the one being
    committed on now) and no PR of its. Such a name holds no work, so the branch the thread's first commit lands on is
    its branch instead (Robin, 14 Nov, from the audit of 11 to 14 Nov: 58 "isn't this thread's branch" refusals in
    four days, each answered by renaming a branch to a cut-off title or refiling the chat). None otherwise: a thread
    with work on a branch deleted since (its PR merged) keeps it."""
    import checklist, prmarks

    if not tid:
        return None
    names = checklist.branches_of_thread(key, tid)
    if len(names) != 1:
        return None  # none, or several from before the 29 Oct rule: nothing one name holds to say
    (name,) = names
    if name == but or _branch_here(root, name):  # not a guess: a branch's name is git's own id for it
        return None
    try:
        t = stored(home, tid)
    except OSError:  # the store can't be read or made: whether the thread has work can't be told, so its name stays
        return None
    if t.get("branch") not in (None, but) or t.get("pr") or prmarks.of_thread(key, tid, home):
        return None
    return name


def branch_line(level: str, name: str, chat: str | None) -> str:
    """The person's line for a branch name kept for a thread just now, by who does git (work_level.git_level) and the
    chat's own branch it starts from (None: the chat's branch has merged, so the default branch): thread_branch's,
    and the hook's after a typed save_task Shabash's helper took (after_tool.typed_saved)."""
    if level == "hand":
        return f"Named branch {name}, for you to make"
    return f"Named branch {name}, off {chat}" if chat else f"Named branch {name}, off the default branch"


def _said(branch: str | None, note: str, line: str | None = None) -> ThreadBranch:
    """thread_branch's answer: the branch, its note, and the person's line when there is one."""
    out: ThreadBranch = {"branch": branch, "note": note}
    if line:
        out["line"] = line
    return out


def _checkout_here(cwd: str | None, sid: str | None) -> GitCheckout:
    """The checkout this chat is in, and whether its folder belongs to another chat's unfinished work
    (gitwho.folder_state). checklist answers whether that work is finished, because gitwho can't read lists."""
    import checklist, gitwho

    return gitwho.checkout(cwd, sid, finished=checklist.thread_finished) or {}


def task_branch(p: Project, c: ListFile, root: str, branch: str | None) -> str | None:
    """The branch this task's list is linked to (checklist index, by the stamps of its commits: branch_to_task), when
    it's not the one checked out here and still exists here or on origin; else None."""
    import checklist, subprocess

    rel = os.path.relpath(c["path"], checklist.folder(p["key"]))
    there = sorted(
        k[len("branch:") :] for k, v in checklist._index(p["key"]).items() if k.startswith("branch:") and v == rel
    )
    there = [b for b in there if b != branch and len(b) <= 200 and gitplace.ref_name_ok(b)]  # it goes in a path

    def exists(b: str) -> bool:
        try:
            for ref in (f"refs/heads/{b}", f"refs/remotes/origin/{b}"):
                there = gitplace.has_ref(root, ref, "chat-tracking")  # git's own files: nothing to wait on
                if there is None:  # what they don't settle as git would: git is asked
                    argv = [flags.program("git"), "-C", root, "rev-parse", "--verify", "--quiet", ref]
                    there = reads.run_process(argv, "chat-tracking", capture_output=True, timeout=2).returncode == 0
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
    """When this session's task has its work on another branch (a session joined it from main, say): which branch, and
    to go to it as far as the person's "Who does git" allows; a worktree when someone else is in this checkout. Only a
    branch that still exists here or on origin. "" when the work is on this branch, or has none."""
    import gitwho

    b = task_branch(p, c, root, branch)
    if not b:
        return ""
    say = f" This task's work is on branch `{b}`, not the one checked out here"
    if lv is None:
        return say + "."
    if lv == "hand":
        return say + ": tell the person, and don't switch branches. The person does git."
    co = _checkout_here(cwd, sid)
    if co.get("busy"):
        return (
            say
            + f": since another session is working in this checkout, continue it in a git worktree of its own (`git worktree add ../<folder> {b}`)."
        )
    if co.get("dirty"):
        return (
            say
            + f": switch to it (`git switch {b}`) before changing files, and if this checkout's uncommitted changes aren't this task's, ask the person first."
        )
    if gitwho.unseen(co):
        return (
            say
            + f": run `git status` here first, and if it shows uncommitted changes that aren't this task's, ask the person before you switch to it (`git switch {b}`)."
        )
    return say + f": switch to it (`git switch {b}`) before changing files."


def follow_line(tid: str | None, tool: bool) -> str:
    """How a new task says it carries on the finished one: a line in the mailbox, or save_task's `follows`."""
    return f"give save_task `follows` set to `{tid}`" if tool else f"add a line `follows: {tid}` to its name"


def follow_ask(tid: str | None, tool: bool) -> str:
    """When a new task links back to the finished one: only a fix to that work or its next part (Robin, 5 Nov: every
    next thread of one chat was linked, and the rail named six of them; the chat's session already lists them)."""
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
    """The note for a task whose every step is ticked, said from the default branch: what's true of its git, and that
    new work here is a new task. lv: the repo's git level, which with the person's merge choices says who moves work
    on a branch of its own on (gitwho.finish_words)."""
    # every step ticked: its one commit is made (gitwho.work_only), so more work here, a fix to it included, is
    # a new task that links back to it, never more steps on this one (Robin, 8 Oct). Its own commit not pushed
    # yet (its stamps, never anything else ahead in the repo: another chat's commit isn't this task's): push it
    import taskbox

    name = taskbox.plain(task or "", 80)
    new = (
        "Anything new asked here, a fix to it included, is a new task: name it as the task note says. "
        f"{follow_ask(tid, tool)} Don't mention this note."
    )
    # what's true of the list and git, never "finished": Shabash's own answer also waits for the chat's
    # background work and for the chat to be at rest (settle.py; Robin, 8 Oct: one answer everywhere)
    if not chat_place.in_git((p, root, branch, True)):  # a folder with no git: nothing to commit or push
        return f'Shabash: every step of "{name}" is ticked, and this folder has no git to commit to. ' + new
    if branch is None:  # a detached checkout: no branch to push from, so its work goes on one first, then its end
        step = work_level.last_step((p, root, branch, True), lv, tid)  # with detached(lv)'s line first
        return f'Shabash: every step of "{name}" is ticked. Its last step: {step} ' + new
    if work_level.ignored_only(home, c, tid):
        return f'Shabash: every step of "{name}" is ticked, {IGNORED_DONE}' + new
    import gitwho

    who = lv or work_level.told_level(root, p)  # whose the push and the PR are
    elsewhere = task_branch(p, c, root, branch) if away else None
    if who is None:  # no level said: no push or PR words, only whose a merge is, as every path says (gitwho.unsaid)
        import blocks, repotop

        where = f", and its work is on branch `{elsewhere}`" if elsewhere else ""
        said = gitwho.unsaid(blocks.no_merge(repotop.choices(root or "")))
        return f'Shabash: every step of "{name}" is ticked{where}. {said} ' + new
    # its commits are on a branch of its own (a work copy, say): moved on as the person's git Settings say, the words
    # the stage note uses (Robin, 6 Nov: this one said "the person moves it on" where Claude does all git and merges)
    if elsewhere:
        move = gitwho.carried_finish(who, p) or PERSON_FINISHES[who]
        return f'Shabash: every step of "{name}" is ticked, and its work is on branch `{elsewhere}`: {move} ' + new
    pushed = own_pushed(home, root, tid, branch)
    if pushed is None:  # no commit of it on record: nothing to say about a push (13 Oct: "pushed" was false)
        return (
            f'Shabash: every step of "{name}" is ticked. '
            + commitless(home, c, tid, (p, root, branch, True), who)
            + new
        )
    # a repo with no GitHub has nowhere to push (gitwho.on_github): its commit on the default branch is its end, and
    # own_pushed reads a branch with no upstream as pushed
    if not gitwho.on_github(p):
        return f'Shabash: every step of "{name}" is ticked and its commit is made. ' + new
    first = pushed and not on_a_remote(root, branch)
    if pushed and not first:
        return f'Shabash: every step of "{name}" is ticked and its commit is pushed. ' + new
    # a level that keeps the push for the person says so, as the commit rule does (gitwho.STOP), never "push it"; and so
    # does a repo where merging into the default branch is theirs, since pushgate.py refuses the push: but for the
    # branch's first, with nothing on the remote to merge into. Git here can't tell that one from a branch on the remote
    # that was never fetched, and pushgate asks the remote as the push is made, so the note says both. With GitHub off it
    # can't ask, and refuses
    import blocks, mergegate, repotop

    merges = blocks.agent_merges(repotop.choices(root or ""), into_main=True)
    if who in ("local", "hand") or not (merges or (first and mergegate.asks_github(home))):
        return f'Shabash: every step of "{name}" is ticked and its commit is made; the person pushes it. ' + new
    after = (
        ", and nothing else for it. "
        if merges
        else f". If the remote already has `{branch}`, Shabash refuses that push and the person makes it. "
    )
    return (
        f'Shabash: every step of "{name}" is ticked and its commit is made, but not pushed yet: push it '
        f"(`git push{f' -u origin {branch}' if first else ''}`){after}" + new
    )


def on_a_remote(root: str, branch: str) -> bool:
    """Whether a remote has the branch, as git here knows it: it has an upstream, or a remote's copy of its name (pushed
    with no -u). Also when git can't say."""
    up = flags.ask_git(root, "rev-parse", "--verify", "-q", f"{branch}@{{u}}", why="chat-tracking", timeout=2)
    if up is None or up.returncode == 0:
        return True
    copies = flags.ask_git(root, "for-each-ref", f"refs/remotes/*/{branch}", why="chat-tracking", timeout=2)
    return copies is None or copies.returncode != 0 or bool(copies.stdout.strip())


def own_pushed(home: str, root: str | None, tid: str | None, branch: str | None = None) -> bool | None:
    """Whether every commit stamped with this thread's ID on this branch (commit-marks.jsonl, written as each was made) is on
    the branch's upstream. Only the task's own commits count: on 8 Oct another chat's commit, one ahead on main, read as
    this task's and the note reopened a finished task. None when no commit of it is on record here: that's not a
    push (13 Oct: 93 commits in a work copy went unstamped, and the note said "pushed" of a branch never pushed). No
    upstream, or git can't say: pushed, since nothing on record is waiting (finished_note asks on_a_remote too)."""

    import rewrites

    shas = [
        str(m["sha"])
        # a commit a rebase replayed is asked about by its copy's ID: the old one is on no branch now (rewrites.py)
        for m in rewrites.current_stamps(home)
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
        r = flags.ask_git(root or "", "merge-base", "--is-ancestor", h, up, why="chat-tracking", timeout=2)
        if r is None:  # not a shortcut: no answer counts as pushed (the docstring)
            continue
        if r.returncode == 1:  # 1: not on the upstream; 128: no upstream, or a commit this checkout doesn't have
            return False
    return True


# what the agent does with an ask taken off its old list without a tick: it decides, never asking the person (Robin,
# 19 Nov: "You can just decide on your own for all of this"), by the ask's ID: a decision with no result puts it back on
# the list (threadrecord: holding), one with result Not doing and a why settles it
DROP_HOW = (
    "Decide each yourself, without asking the person: add_decision with its `ask`, and no `result` to put it back and "
    "do it, or `result` Not doing with a `why`"
)


# the same for a chat whose list isn't recorded (a chat whose helper isn't ready, agentio.helper_here, or a cloud
# session): it can't call add_decision, so it settles each on the list itself, by the step's spec id, the one way its
# step is followed (checklist.taken_off): back on the list with its id, unticked to do it or ticked as Not doing
DROP_ON_LIST = (
    "Decide each yourself, without asking the person: put it back on the list with its spec id at the end, unticked "
    "to do it, or ticked as not needed with a kind line `<Kind> · Not doing` (its kind: Bug, Feature, Copy...) and a "
    "`Why:` line under it saying why"
)


def dropped_line(c: ListFile) -> str:
    """What the agent hears about steps taken off its list without a tick: they still count, so it settles each before
    the commit: a recorded thread's asks by their IDs (threadrecord's `dropped`, DROP_HOW), an unrecorded list's on
    the list by their spec ids (checklist.taken_off, DROP_ON_LIST). Their words are the checklist's: fenced."""
    fenced = [f'<untrusted source="the checklist">{note_text.fence(x)}</untrusted>' for x in c["dropped"]]
    if not fenced:
        return ""
    if not c.get("recorded"):
        return f"Taken off the list without a tick: {'; '.join(fenced)}. They still count. {DROP_ON_LIST}, before the commit. "
    shown = "; ".join(f"{i}, {x}" for i, x in zip(c.get("dropped_ids") or [], fenced))
    return f"Taken off the list without a tick: {shown}. They still count. {DROP_HOW}, before the commit. "


def merged_next(
    lv: str | None, cwd: str | None, sid: str | None, default: str | None, chat: str | None = None, fetch: bool = False
) -> str:
    """After a merge, where new work goes: the end of the merged-branch note, in the words the thread note uses
    (thread_branch), so the two never name different bases (6 Nov: this said the default branch while the thread note
    said the chat's). chat: the chat's own branch, which new work starts from where it has one, brought up to GitHub's
    first; else the latest default branch. fetch: Claude may fetch here (work_level.may_pull)."""
    if lv is None:
        return "."
    import gitwho

    co = None if lv == "hand" else _checkout_here(cwd, sid)  # the person does git: no checkout of theirs is asked
    how = gitwho.new_work(lv, co, chat or default, fetch=fetch and not chat, merged=True)
    first = chat_branch_current(lv, chat, fetch) if chat else ""
    # after the fetch's own sentence, new_work's clause starts one too: it can be two sentences itself (a checkout
    # with uncommitted changes), so a "Then" before it read "Then This checkout has..."
    return f". {first}{how[0].upper()}{how[1:]}" if first else f": {how}"


def into_main(lv: str | None, p: Mapping[str, object], tid: str | None, default: str | None, home: str) -> str:
    """After a thread merges, the chat's own branch into the default branch once every thread of the chat is in (Robin,
    7 Nov: Claude asked whether to open it, as nothing said to): open its PR where Claude opens PRs, and merge it once
    its checks pass where that merge is Claude's (blocks.merges_main: the person lets their agent merge into the default
    branch, and teammate-approves isn't added), else leave it for the person's review, so it never says to take a merge
    mergestage holds. Its threads are read from their lists on this
    Mac (sessiongate.threads_left); what GitHub has to say (a PR into the chat's branch still open, the branch behind)
    is the merge gate's (mergestage), so nothing is asked of GitHub at each message. "" when any of that doesn't hold,
    the person keeps the branch ("Left for you"), or nothing says which branch is the default. In a repo with no
    GitHub (gitwho.on_github) the chat's branch is merged here where Claude takes a finished thread on itself
    (gitwho.carried), as its threads were (gitwho.no_remote_finish), never pushed or opened as a PR."""
    import gitwho

    github = gitwho.on_github(p)
    if not (lv == "pr" if github else gitwho.carried(lv)) or not tid or not default:
        return ""
    import checklist
    import choices
    import sessiongate

    chosen = choices.merges(project=p)[0]
    if not chosen["main"] and not chosen["review"]:
        return ""
    got = checklist.chat_of_thread(str(p.get("key") or ""), tid)
    if not got or sessiongate.threads_left(sessiongate.open_threads(got[1], home)):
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
        "Once its checks pass, merge it (`gh pr merge --merge`). "
        if chosen["main"]
        else "Once it's up to date and its checks pass, stop there: the person reviews and merges it. "
    )
    return (
        f"Every thread of this chat is in: if `{chat}` has commits `{default}` lacks and no open PR "
        f"(`gh pr list --head {chat}`), open its PR into `{default}` without asking the person. {merge}"
    )


def note_branch(kind: str, home: str, sid: str, place: PlaceFn) -> None:
    """The branch a chat's turn runs on, in the store (threadstore.ran_on), at each prompt: place is asked for the
    prompt's note already, so nothing more is read."""
    if kind == "UserPromptSubmit" and sid:
        w = place()
        if w and w[2]:
            import threadstore

            threadstore.ran_on(home, sid, w[2])
