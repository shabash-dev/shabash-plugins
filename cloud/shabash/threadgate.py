"""Hold one thread per branch at the command, so no work is filed under a thread its chat has left.

Each thread's branch is linked by
its ID when the chat starts it (chat_branch.thread_branch); these keep it true afterwards, by the checklist
index's links:

- `git commit` on a branch linked to another thread than the chat's is refused, naming the chat's thread's branch.
  A merge, cherry-pick, revert or rebase in progress passes: it finishes work already on the branch. A subagent's
  commit (Claude Code's `agent_id`) on another thread's branch passes: it counts for that branch's thread, as
  an agent sent to review a PR commits on its branch; agentwork.left asks nothing for it. Its commit on the
  default branch is refused while the thread its chat sent it for has a branch of its own.
- `gh pr create` follows the task's saved scope route: `main` must target the default branch; coordinated work in a chat
  with its own branch must target that chat branch. A mismatched base is refused with the branch to use.
- A subagent's (`agent_id`) `git push` or `gh pr create` is refused while its chat is on a thread: only the chat
  pushes the thread's one branch, after merging its agents' work in: one thread is one PR on one branch.

- The chat's `git commit` on a branch linked to no thread, while the chat's thread has a branch of its own, is
  refused, naming that branch: a thread's work stays on its one branch. When that branch was named
  and never made, the branch Claude is on becomes the thread's instead and the commit goes.

- A chore chat Shabash opened (openedchats.chore_chat) has no thread, and is held all the same: its commit on a
  branch linked to a thread, and an agent's push or PR there.

Nothing is refused where any other chat has no task, the folder isn't one Shabash knows, or the person hasn't added the
refusal's block for the repo (blocks.py; none until added): a commit's under own-branch, a PR's base
under right-base, an agent's push or PR under who-does-git. Quoted text (a grep for "gh pr create", a
commit message) is never read as a command. Matched by IDs only, never by names. before_tool.held runs this for a
command that says `commit` or `pr create`; anything else costs that one string test."""

from __future__ import annotations

import re

import base
import agentio
import chat_lines  # the person's words for each hold

TYPE_CHECKING = False
if TYPE_CHECKING:
    from records_thread import Project
    from session_types import Event, ChatPlace
    from rulebook import Said, Yes

# what git leaves in the repo's folder while it's finishing a merge, cherry-pick, revert or rebase
UNDERWAY = ("MERGE_HEAD", "CHERRY_PICK_HEAD", "REVERT_HEAD", "rebase-merge", "rebase-apply")
QUOTED = re.compile(r"'[^']*'|\"(?:\\.|[^\"\\])*\"")


def unquoted(cmd: str) -> str:
    """Return a command with the inside of every quoted string blanked, at the same length.

    So what's said in quotes (a grep's pattern, a commit message) is never read as a command, and positions still
    match the command.
    """
    return QUOTED.sub(lambda m: m.group(0)[0] + " " * (len(m.group(0)) - 2) + m.group(0)[-1], cmd)


def held(e: Event, home: str, ours: bool = True) -> tuple[Said, str] | None:
    """Say why a commit, push or PR that would split a task's work is refused, or None.

    It gives (why this step is refused, as the agent is told, with its rule: an agent's push, PR or commit on the
    default branch (R-agent-pushes, R-agent-commits), else a commit outside its thread's one branch (R-one-branch) or
    a PR into another than its thread's base (R-right-base); the line the person sees), or None. ours: the chat is one
    Shabash is in (whose_chat.ours). Any other has no thread and is no chore chat, so nothing of it is read: only a PR
    it opens from a ticked repo's branch linked to a thread is held, by that repo.
    """
    import chat_marks, tool_call  # the prompt hook's parts (session_event.py), beside it on the path before_tool set

    raw, cwd, sid = tool_call.command(e), e.get("cwd"), agentio.session_id(e)
    run = unquoted(tool_call.shell(raw))
    agent = e.get("agent_id")
    why = _agent(home, run, cwd, sid) if agent and ours else None
    if why:
        return why
    commits = list(tool_call.COMMIT_CMD.finditer(run))
    pr = tool_call.PR_CMD.search(run)
    if not cwd or not sid or not (commits or pr):
        return None
    if not ours:
        return _pr(home, run, pr, cwd) if pr else None
    tasks = chat_marks.session_tasks(home, sid)
    # an agent is held for the thread its chat sent it for (agentwork), whatever the chat is on now; its commit on
    # another thread's branch counts for that thread (_commit)
    chat = sent_for(home, sid, str(agent)) if agent else tasks[-1][1] if tasks else None
    for m in commits:
        d = tool_call.ran_in(run, m, cwd)
        why = _agent_on_default(home, d, chat) if agent and chat and not underway(d) else None
        if why:
            return why
        why = _commit(home, d, chat, bool(agent)) if chat else _chore_commit(home, d, sid)
        if why:
            return why
    return _pr(home, run, pr, cwd) if pr else None


def _on(w: ChatPlace, rule: str) -> Yes | None:
    """Return a rule's yes in the repo of a place, or None when the rule is off there.

    It's asked of the place w (repotop.due).
    """
    import repotop

    return repotop.due(w.folder).rule(rule)


def _agent(home: str, run: str, cwd: str | None, sid: str | None) -> tuple[Said, str] | None:
    """Return the refusal of a push or PR by an agent the session sent, or None.

    An agent the chat sent never pushes or opens a PR while its chat is on a thread: its commits stay where it made
    them, and the chat merges them into the thread's one branch: one thread is one PR on one branch. The same in a
    chore chat, which has no thread: the chat does its own git, once the person says yes to it. Where the person added
    the who-does-git block for the repo, whatever its value (R-agent-pushes).
    """
    import chat_marks, chat_place, gitcmd, openedchats, tool_call

    push = bool(gitcmd.PUSH_CMD.search(run))
    sends = "push this branch" if push else "open a PR" if tool_call.PR_CMD.search(run) else None
    tasks = chat_marks.session_tasks(home, sid) if sends and cwd and sid else []
    on_thread = bool(tasks and tasks[-1][1])
    chore = bool(sends) and not on_thread and openedchats.chore_chat(sid)
    w = chat_place.where(cwd, home, copies=True) if on_thread or chore else None
    yes = _on(w, "R-agent-pushes") if w else None
    if not yes:
        return None
    if chore:
        return (
            yes.refuse(
                "instead of this, commit your work here and finish: the chat that sent you pushes it or opens its PR, "
                f"if the person said yes to that (you're an agent, so you don't {sends})."
            ),
            chat_lines.AGENT_PUSH_CHAT if push else chat_lines.AGENT_PR_CHAT,
        )
    return (
        yes.refuse(
            "instead of this, commit your work here and finish: the chat that sent you merges it into its thread's "
            f"branch and pushes that, so the thread stays one branch and one PR (you're an agent, so you don't {sends})."
        ),
        chat_lines.AGENT_PUSH if push else chat_lines.AGENT_PR,
    )


def _linked(home: str, d: str | None, rule: str, branch: str | None = None) -> tuple[Yes, Project, str, str] | None:
    """Return the task a folder's branch is linked to, where a rule is on in its repo, or None.

    It gives (the rule's yes, the project, the branch, the thread its link names) for the folder d, when the rule is
    on in its repo and the branch is linked to a thread; else None.
    """
    import chat_marks, chat_place, listindex

    w = chat_place.where(d, home, copies=True) if d else None
    br = branch or (w.branch if w else None)
    yes = _on(w, rule) if w and br else None
    if not w or not br or not yes:
        return None
    tid = chat_marks.thread_of(listindex.thread_of_branch(w.project["key"], br))
    return (yes, w.project, br, tid) if tid else None


def sent_for(home: str, sid: str, agent: str) -> str | None:
    """Return the task an agent was sent for, or None when none was written down.

    It's the thread written when the agent started (agentwork).
    """
    import agentwork

    return next(
        (
            base.maybe_text(m.get("thread"))
            for m in agentwork.records(home, sid)
            if m.get("event") == "start" and m.get("agent") == agent
        ),
        None,
    )


def _chore_commit(home: str, d: str | None, sid: str) -> tuple[Said, str] | None:
    """Return the refusal of a chore session's commit on a task's branch, or None.

    It's a chore chat's commit, or its agent's, on a branch linked to a thread: refused, since that thread's PR would
    carry it. It's told to use a new branch and never to name a task, which would make a thread of it.
    """
    import default_branch, openedchats

    got = _linked(home, d, "R-one-branch") if openedchats.chore_chat(sid) else None
    if not got or underway(d):
        return None
    yes, p, branch, linked = got
    names = _names(p)
    default = default_branch.one_default_here(d, p) if d else default_branch.default_of(p)
    return (
        yes.refuse(
            f"`{branch}` is the branch of other work ({_said(names, linked)}), so this commit would go into its PR. "
            "Make a new branch from the default branch first "
            f"(`git switch -c <a name>{f' {default}' if default else ''}`), in a step of its own, then commit only the "
            "files you changed there. If git won't switch with the changes here, leave them uncommitted and tell the "
            "person."
        ),
        agentio.for_caller(chat_lines.OTHER_BRANCH_NEW).format(branch=branch),
    )


def _commit(home: str, d: str | None, chat: str, agent: bool = False) -> tuple[Said, str] | None:
    """Return the refusal of a commit that would put a task's work outside its one branch, or None.

    It's the chat's commit in d, and it gives (why, the person's line). None, too, for an agent's: on the default
    branch it's held before this (_agent_on_default).
    """
    import listindex

    got = _linked(home, d, "R-one-branch")
    if not got and not agent and not underway(d):
        return _off_thread(home, d, chat)
    if not got or got[3] == chat or agent or underway(d):
        return None  # an agent's commit on another thread's branch counts for that thread
    yes, p, branch, linked = got
    names = _names(p)
    mine = listindex.branches_of_thread(p["key"], chat)
    go = (
        f"its branch is `{mine[0]}`: `git switch {mine[0]}` if it's here, else `git switch -c {mine[0]}` from the "
        "default branch"
        if len(mine) == 1
        else "make it a branch of its own from the default branch and commit there"
    )
    return (
        yes.refuse(
            f"`{branch}` is the branch of another thread ({_said(names, linked)}), and this chat is on "
            f"{_said(names, chat)}, so this commit would file that thread's work under the wrong one. For "
            f"{_said(names, chat)}, {go}. If this work is for {_said(names, linked)}, name that thread again (its name "
            f"and a line `id: {linked}` as the chat's thread file) and commit."
        ),
        agentio.for_caller(chat_lines.OTHER_BRANCH_USE).format(mine=mine[0])
        if len(mine) == 1
        else chat_lines.OTHER_BRANCH,
    )


def _off_thread(home: str, d: str | None, chat: str) -> tuple[Said, str] | None:
    """Return the refusal of a commit on a branch of no task, when the session's task has its own, or None.

    It's the chat's commit on a branch linked to no thread, refused so the thread's work never lands outside its one
    branch: Shabash refuses it rather than only asking. When that one branch was named and never made
    (chat_branch.never_made), the commit passes, unless the chat is on the default branch or a chat's own, and the
    branch it lands on becomes the thread's after it. A thread with no branch yet passes: its first commit links the
    branch it's on (commit_stamps.branch_to_task), and so does a finished one (its list put away): the work here is
    the chat's next task, which the notes ask it to name. Commits already made here for the thread go across one by
    one (`git cherry-pick`), never the whole branch.
    """
    import chat_branch, chat_place, chatbranches, commit_stamps, listindex, listread

    w = chat_place.where(d, home, copies=True) if d else None
    yes = _on(w, "R-one-branch") if w and w.branch else None
    if not w or not yes:
        return None
    mine = listindex.branches_of_thread(w.project["key"], chat)
    c = listread.by_id(chat) if mine and w.branch not in mine else None
    if not c or c.get("archived"):
        return None
    here = len(mine) == 1 and chat_branch.branch_here(w.folder, mine[0])
    if not here and commit_stamps.takes_unmade(commit_stamps.Stamps(home), w, chat, c):
        # the thread's branch was named and never made, and the linker will make this branch the thread's once the
        # commit lands (commit_stamps.takes_unmade, the one test both use): the commit goes. Nothing is written here,
        # before git runs, so a commit that fails or doesn't run links nothing
        return None
    names = {t.get("id"): t.get("name") for t in w.project.get("threads") or [] if isinstance(t, dict)}
    across = "commits already made here for it go across with `git cherry-pick <commit>`"
    if len(mine) > 1:  # linked to several by an older Shabash, before one branch a thread
        go = "commit on one of its branches: " + ", ".join(f"`{b}`" for b in mine)
    elif here:
        go = f"`git switch {mine[0]}` and commit there; {across}"
    else:
        # made from the chat's branch, which its PR goes into, else from here
        base = chatbranches.chat_branch(w.project["key"], chat)
        go = f"make it (`git switch -c {mine[0]}{f' {base}' if base else ''}`) and commit there; {across}"
    return (
        yes.refuse(
            f"`{w.branch}` isn't this thread's branch: {_said(names, chat)} has "
            f"{f'`{mine[0]}`' if len(mine) == 1 else 'branches of its own'}, and a commit here would leave its work "
            f"outside it. Instead, {go}."
        ),
        agentio.for_caller(chat_lines.NOT_ITS_BRANCH_USE).format(branch=w.branch, mine=mine[0])
        if len(mine) == 1
        else chat_lines.NOT_ITS_BRANCH.format(branch=w.branch),
    )


def on_default(home: str, d: str | None, chat: str) -> tuple[str, list[str]] | None:
    """Return the default branch and a task's own branches, when work in a folder would miss them, or None.

    It gives (the default branch, the thread's branches) when folder d is on its repo's default branch under the git
    standard and thread chat has branches of its own, none of them the default: work here lands outside its thread's
    branch. None otherwise, a thread whose work lands on the default branch (a repo you're alone on) among them.
    """
    import chat_place, work_level

    w = chat_place.where(d, home) if d else None
    return _on_default(w, chat) if w and work_level.git_level(w.folder) else None


def _on_default(w: ChatPlace, chat: str) -> tuple[str, list[str]] | None:
    """Return the default branch and a task's own branches, when a place is on the default one, or None.

    It's on_default for the place w, whatever turns it on: the git standard for the notes (on_default), the own-branch
    block for the refusal (_agent_on_default).
    """
    import default_branch, listindex

    if w.branch not in default_branch.default_here(w.folder, w.project):
        return None
    default = w.branch
    mine = listindex.branches_of_thread(w.project["key"], chat)
    return (default, mine) if mine and default not in mine else None


def _agent_on_default(home: str, d: str | None, chat: str) -> tuple[Said, str] | None:
    """Return the refusal of an agent's commit on the default branch when its task has its own, or None.

    It's the thread the agent was sent for that has a branch of its own: refused, so its work never lands outside that
    thread's branch, as when an agent sent with no folder of its own, its chat's folder on main, would commit there.
    Where the person added the own-branch block for the repo.
    """
    import chat_place

    w = chat_place.where(d, home, copies=True) if d else None
    yes = _on(w, "R-agent-commits") if w else None
    off = _on_default(w, chat) if w and yes else None
    if not yes or not off:
        return None
    default, mine = off
    return (
        yes.refuse(
            "make a branch of your own first (`git switch -c <a name>`), then commit there: this folder is on "
            f"`{default}`, the default branch, and the chat that sent you merges your branch into its thread's branch "
            f"`{mine[0]}`."
        ),
        chat_lines.AGENT_ON_DEFAULT.format(default=default),
    )


def _pr(home: str, run: str, m: re.Match[str], cwd: str) -> tuple[Said, str] | None:
    import chat_place, default_branch, chatbranches, listread, tool_call

    d = tool_call.ran_in(run, m, cwd) or cwd
    w = chat_place.where(d, home, copies=True)
    got = _linked(home, d, "R-right-base", tool_call.pr_branch(run, m, w))
    if not got:
        return None
    yes, p, branch, tid = got
    # Feature work stays stacked; independent work goes to the default branch, as its checklist records.
    chat = chatbranches.chat_branch(p["key"], tid)
    base = tool_call.pr_base(run, m)
    task = listread.find_list(p["key"], thread=tid)
    defaults = default_branch.default_here(d, p)
    if task and task.get("route") == "main" and base not in defaults:
        default = default_branch.one_default_here(d, p)
        if not default:  # nothing says which
            return (
                yes.refuse(
                    "This thread's scope routes it to the default branch, but Shabash can't tell which branch that is. "
                    "Check the repo's GitHub setup before opening the PR."
                ),
                chat_lines.NO_DEFAULT_PR,
            )
        return (
            yes.refuse(
                f"This thread is independent and its recorded scope routes it to the default branch `{default}`. Open its "
                f"PR there with `--base {default}`."
            ),
            agentio.for_caller(chat_lines.INTO_DEFAULT).format(base=base or "an unknown base", default=default),
        )
    if chat and base != chat:
        return (
            yes.refuse(
                f"`{branch}` is a thread of this chat, whose work goes into the chat's branch `{chat}`: open its PR "
                f"there with `--base {chat}`. The chat's branch reaches the default branch in one PR of its own."
            ),
            agentio.for_caller(chat_lines.INTO_CHAT).format(base=base or "the default branch", chat=chat),
        )
    return None  # its thread is stamped by its number once gh prints it (commit_stamps.stamp_pr)


def underway(d: str | None) -> bool | None:
    """Whether git is in the middle of a merge, cherry-pick, revert or rebase in a checkout.

    It's the checkout at d; None when git names no folder of its own there (the holds here read that as not underway;
    before_tool._step_first holds nothing).
    """
    import programpaths, programruns, reads

    argv = [programpaths.require_program("git"), "-C", d or ".", "rev-parse", "--path-format=absolute", "--git-dir"]
    r = programruns.run_captured(argv, "chat-tracking", timeout=2)
    gd = r.stdout.strip()
    if not gd:
        return None
    git_dir = reads.at(gd, "chat-tracking")
    git_dir.looked()  # git's folder, checked by name for what it's finishing
    return any(git_dir.exists(x) for x in UNDERWAY)


def _names(p: Project) -> dict[str | None, str | None]:
    """The project's threads' names, by ID."""
    return {t.get("id"): t.get("name") for t in p.get("threads") or [] if isinstance(t, dict)}


def _said(names: dict[str | None, str | None], tid: str | None) -> str:
    import note_text  # lazy: only a refusal says a name

    n = names.get(tid)
    return f"{note_text.fence_task_name(n)} ({tid})" if n else f"`{tid}`"
