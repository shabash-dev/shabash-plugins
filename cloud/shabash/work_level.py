"""Find how far Claude takes work in git in a repo, and say the git standard for that level.

The level comes from the person's choice and Claude Code's permissions. The standard covers how a list ends, where the
thread is in the flow, the branch rules and keeping up with main. Part of the session-event hook (session_event.py)."""

from __future__ import annotations

import agentio, flags, levers  # the hooks' shared modules, most of them copies of the engine's
import chat_place, default_branch, note_text  # the prompt hook's other parts (session_event.py)

TYPE_CHECKING = False  # never true when it runs: the hook starts on every prompt, so typing isn't loaded
if TYPE_CHECKING:
    from records_carried import ListFile
    from records_thread import Project
    from rulebook import Due, Said  # which rules are on; a note's words and their rule
    from typing import Mapping
    from session_types import ChatPlace
    from kinds import GitLevel


def list_end(
    w: ChatPlace, lv: str | None, cwd: str | None, tid: str | None = None
) -> tuple[list[str], list[str], list[str]]:
    """Return what the repo's answers on how it ships, and the person's checks for it, add to a list here.

    From repo_rules.tail_at: its review steps (the checks, the deploy); what Claude is told (the migration applied
    with the commit); the lines it never crosses, repo_rules.never_told, or that the answers can't be read,
    repo_rules.unread_told, said as P0. The steps and what's told go only where the person's setup ends lists with a
    step (last_step isn't ""); the lines never crossed go wherever repo rules are on, a safety line never hanging on
    how a list ends. tid: the thread the list is for (merges_own)."""
    import repo_rules, repotop

    if not repotop.due().rule("R-repo-ships"):  # off until the person turns Repo rules on
        return [], [], []
    try:
        tail = repo_rules.tail_at(w.folder, cwd)
        never = repo_rules.unread_told(w.folder) + tail["never"]
    except Exception:  # the list goes without them, said in hook-errors.log
        agentio.trace("session_event list_end")
        return [], [], []
    if last_step(w, lv, tid) == "":
        return [], [], never
    return tail["before"], tail["told"], never


def git_level(root: str | None, project: Project | None = None) -> str | None:
    """Return how far Claude takes work in this repo, or None when the git standard is switched off.

    As choices.git_level gives it: its who-does-git value and what Claude Code's permissions allow. With None the
    notes say nothing about git.
    project: the repo's project where the caller has its place, else it's looked up (team_at)."""
    with agentio.traced("session_event git level"):  # the notes then say nothing about git
        import choices

        import repotop

        return choices.git_level(root, team=team_at(root, project), c=repotop.choices(root or ""))[0]
    return None


def who_level(root: str | None) -> str:
    """Return how far the person lets Claude take git in this repo, whether the git standard is on or not.

    As gitwho.who_level gives it: its who-does-git value, read for whichever checkout of it root is
    (repotop.choices), capped by Claude Code's permissions. What a who-does-git block holds to (whogate.py)."""
    import gitwho, repotop

    return gitwho.who_level(root, repotop.choices(root or ""))[0]


def told_level(root: str | None, project: Project | None = None) -> GitLevel | None:
    """Return how far a send's or note's words take Claude in git in this repo.

    As choices.told_level gives it: git_level, and with Git reminders off the level of the who-does-git they added for
    the repo, or None without it."""
    import choices, repotop

    return choices.told_level(root, team_at(root, project), repotop.choices(root or ""))


# the person's own git, at the levels where they move finished work on (local): Shabash runs no command that
# changes git or GitHub
PERSON_MOVES = (
    "Commit each piece on the task's branch as you finish it; don't push, open a PR or merge: the person moves finished "
    "work on from Shabash."
)


def git_ask(lv: str | None, w: ChatPlace) -> str:
    """Say what a send or a note asks of git in a chat's repo, at the level its words say.

    w is the chat's place; the level is told_level's. Nothing at the hand level but the code; where the agent carries
    finished work on, what it does (gitwho.carried_finish, by the person's Who merges); at a level that stops before a
    push, every move on the person's; and with no level, the commits alone and only the merges Who merges keeps the
    person's (gitwho.say_default_git_rules). The Stop hook's send and the prompt note's done part both say these, so
    neither words a push, a PR or a merge the other doesn't."""
    import blocks, gitwho, repotop

    if lv == "hand":
        return "Change the code only: don't commit, merge or switch branches. The person does git."
    if lv is None:
        return gitwho.say_default_git_rules(blocks.no_merge(repotop.choices(w.folder or "")))
    carry = gitwho.carried_finish(lv, w.project)
    return (
        "Commit each piece on the task's branch as you finish it; once every step is ticked, " + carry
        if carry
        else PERSON_MOVES
    )


def team_at(folder: str | None, project: Project | None = None) -> bool | None:
    """Whether the repo a git step in folder runs in is a team's; None where no repo is known there.

    choices.kind_of its project: the one given, where the caller has its place, else chat_place.repo_at's. With None
    its kind isn't known, so the menu's stricter value holds."""
    import choices

    if project:
        return choices.kind_of(project)
    w = chat_place.repo_at(folder, flags.find_data_home())
    return choices.kind_of(w.project if w else None)


# a checkout with no branch, in a repo (chat_place.in_git): its work goes on a branch before anything moves it on
DETACHED = "This checkout has no branch: put its commits on one first (`git switch -c <name>`)."
# where the person does git themselves, whogate refuses Claude's new branch: the person puts the work on one
DETACHED_HAND = "This checkout has no branch: the person puts its work on one (`git switch -c <name>`)."


def detached(lv: str | None) -> str:
    """The line for a detached checkout at git level lv: Claude makes the branch, else the person at hand."""
    return DETACHED_HAND if lv == "hand" else DETACHED


def last_step(w: ChatPlace | None, lv: str | None, tid: str | None = None) -> str | None:
    """Return a to-do list's last step, from the person's own setup.

    As finish.finish_mode words it.
    Committed on the default branch of a repo whose work lands there, never "open PR" where Claude finishes by
    committing; merged into it in a repo with no GitHub; else as far toward a PR as their "Who does git" choice and
    Claude's permissions let Claude go (lv; gitwho.who_level). None outside a folder Shabash knows."""
    if not w:
        return None

    p, root, branch, _ = w
    if not chat_place.in_git(w):
        return ""  # a folder with no git: there's no git step to end on
    lv = lv or who_level(root)
    step = end_step(p, root, lv, tid)
    # a detached checkout is in git: its last step and the repo's ship steps hold, once its work is on a branch
    return f"{detached(lv)} {step}" if branch is None else step


def end_step(p: Project, root: str, lv: str, tid: str | None = None) -> str:
    """Return the words of a list's last step in a repo at a git level, for a checkout in git.

    As last_step says them: merged into the default branch, or left for the person to merge, in a repo with no GitHub
    (gitwho.no_remote_end), else as far toward a PR as lv goes."""
    import gitwho

    g = p.get("git") or {}
    if not gitwho.on_github(p):  # decided from the same inputs as Work's row (finish.finish_mode)
        end = gitwho.no_remote_end(lv, merges_kind(p, tid))
        return gitwho.LAST_STEP[end].replace("{default}", g.get("default") or "the default branch")
    if lv == "pr" and merges_own(p, root, tid):
        return gitwho.LAST_STEP["automerge"]
    return gitwho.DONE[lv]


def ignored_only(home: str, c: ListFile | None, tid: str | None) -> bool:
    """Whether the thread's work only changes files git ignores.

    Its list's `Files: ignored by git` line, and no commit or PR of its made after all (threadstore.has_work, whose
    made branches don't count here: Shabash linked none to it). No branch, commit, push or PR; Done once its list is
    ticked with its Proof line."""
    import threadstore

    return bool(c and c.get("ignored")) and not (tid and threadstore.has_work(home, tid))


def stage_clause(c: ListFile, lv: str | None, ignored: bool = False, p: Mapping[str, object] | None = None) -> str:
    """Say where the thread is in the flow every thread goes through, and the one move allowed from there.

    As listprogress.describe_stage says it, when its work ends in a PR: Claude is told it each turn, so no stage is
    skipped and nothing merges with a check open. "" for work that ends in a commit or is the person's to take further.
    ignored: the thread's work is only in files git ignores (ignored_only)."""
    if lv != "pr" or not c["items"]:
        return ""
    import gitwho, listprogress

    if ignored:  # only files git ignores: no branch, commit, push or PR
        if not listprogress.is_work_finished(c):
            return "; stage: building, and the one move from here: do its next step where you are (it has no branch)"
        return (
            "; stage: finished, and the one move from here: none, its work is in files git ignores, so there's "
            "nothing to commit, push or open. Anything new asked here is a new task"
        )
    # what Claude does once it's finished, by the person's git Settings (gitwho.finish_words), only where
    # it takes the thread on itself (gitwho.is_finished_by_agent); else the move as it was
    st, move = listprogress.describe_stage(c, gitwho.carried_finish(lv, p))
    return f"; stage: {st}, and the one move from here: {move}"


def merges_own(p: Project, root: str | None, tid: str | None = None) -> bool:
    """Whether Claude merges the task's own PR.

    As finish.merges_its_pr says, capped as finish.git_who caps it: merges_kind, and Claude Code's settings don't
    refuse `gh pr merge`."""
    import gitwho

    return merges_kind(p, tid) and gitwho.may_merge(root)


def merges_kind(p: Project, tid: str | None) -> bool:
    """Whether the person lets Claude merge the thread's work.

    As finish.merges_its_pr says: into its chat's branch, or into the default branch where it has none, each as they
    chose for the repo (choices.read_merge_choices)."""
    import chatbranches, choices, gitwho

    into_chat = bool(chatbranches.chat_branch(p.get("key") or "", tid))
    return gitwho.merges_kind(choices.read_merge_choices(project=p)[0], into_chat)


def over_budget(
    due: Due,
    cwd: str | None,
    root: str,
    who: str,
    on_main: bool,
    into: str | None = None,
    held: bool = True,
    default: str | None = None,
) -> tuple[str, int | None]:
    """Return the team's size budget for a branch, and where this branch stands against it right now.

    limit: None without the block that turns it on. over: the sentence telling Claude to split it when it's over,
    else "". into: the branch its PR goes into when that isn't the
    default (a thread's, into its chat's branch), counted the way the size hold counts it (sizegate.py); held: False
    for a chat's own branch, which the hold lets into the default branch, so no note says to split it; default: the
    default branch, to tell when the count holds its commits that into lacks (gates.count_inflating_commits)."""
    over, limit = "", None
    size, current = due.rule("R-pr-size"), due.rule("R-pr-base-current")
    if size and current:
        with agentio.traced("session_event size budget"):  # the note goes without the size budget
            import gates

            rules = gates.repo_rules(root)
            limit, (named, unread) = gates.read_pr_budget(rules), gates.budget_said(rules)
            # the working tree, not only the commits: the note warns before the commit that would bring the hold
            if cwd is None or on_main or not held or who not in ("pr", "push"):
                return over, limit
            n = gates.lines_into(cwd, into) if into else gates.diff_lines(cwd)
            # main's own commits in the count, read only once it's over: as GitHub has the chat's branch, so the
            # prompt hook stays within its 3 git processes (lines_into's 2 at most, 1 here when that branch isn't there)
            extra = (
                gates.count_inflating_commits(cwd, into, None, default, local=False)
                if n and n > limit and cwd and into and default
                else 0
            )
            against = f" against `{into}`" if into else ""
            if n and extra and into and default:
                said = "This branch's size isn't its own yet: " + gates.inflated_words(into, default, extra, n)
                over = " " + current.tell(said)
            elif n and limit * levers.SIZE_NEAR_BUDGET_MIN <= n <= limit:  # near it: the split planned before it's over
                said = f"This branch is at {n:,} changed lines{against} of {named}: plan where it splits.{unread}"
                over = " " + size.tell(said)
            elif n and n > limit:
                said = (
                    f"This branch is at {n:,} changed lines{against}, over {named}: split it, so what's "
                    f"ready becomes a task of its own (its own list, checked working, its own PR); for the rest, "
                    f"{note_text.FILE_REST}.{unread}"
                )
                over = " " + size.tell(said)
    return over, limit


# what makes a new task, said the same way in every note: a task is one PR's worth of work, so a long list on one subject
# stays one task and a new task starts only where the work would be reviewed and merged on its own: a thread is
# one PR. "Ship on its own", not "PR": someone who does git themselves, or has the git standard off, is told
# nothing about PRs. The sorter's template says the same (supabase/functions/ai/templates.json, digest)
NEW_WORK = "work that would ship on its own, not a change or next step for this one"


def branch_rules(
    lv: str | None,
    cwd: str | None,
    sid: str | None,
    default: str | None,
    shared: bool = False,
    pull: bool | None = True,
    chat: str | None = None,
    pr_lines: int | None = None,
    tool: bool = False,
    into: str | None = None,
    new_work: bool = True,
) -> str:
    """Return the git standard for work on a branch, only as far as Claude may take it.

    New work on its own branch, in a worktree of its own when someone else is in this checkout, or not in git at all
    when the person does git. Nothing when the standard is switched off. shared: other people commit to the repo
    (merge_words). pull: whether Claude may fetch and merge here (may_pull); None in a repo with no GitHub, where a
    branch ends by merging into main on this Mac and there's nothing to fetch. Where Claude may not pull, or the person
    does git (hand), Claude is told to tell the person when the default branch moves on (gitwho.keep_current): no hook
    says that to them. chat: the chat's own branch, when it has one (chatbranches.chat_branch): new work in this chat
    starts from it, as each of the chat's threads does. pr_lines, tool: see size_words; tool also says keeping up with
    main. into: the chat's branch this branch's PR goes into (chatbranches.pr_base), which it keeps up with in place of
    the default branch. new_work: False for a recorded chat, whose save_task answer gives each new thread's branch
    (thread_calls), so the note says nothing of where new work goes."""
    if lv is None:
        return ""
    import gitwho, listprogress

    new = f" If this message starts {NEW_WORK}, "
    if lv == "hand":
        return (
            f" Keep it to {note_text.STEPS} items."
            + new
            + gitwho.new_work("hand", None)
            + " Stay on the branch that's checked out: don't commit, create or switch branches. The person does git."
            + (gitwho.keep_current("hand", default, into=into) if pull is not None else "")
        )
    # the PR's size and keeping the branch up to date are said by the hooks that check them, at their moments, never on
    # every message (the notes say each thing once): the note's line once the branch is past its size (over_budget),
    # and merging the default branch in after a commit or a tick (keep_up), where Claude may pull. Where it may not, no
    # hook says it, so the note still tells Claude to tell the person (gitwho.keep_current)
    # a chat's branch: the new thread's own note says to bring it up to GitHub's first (thread_branch)
    nxt = gitwho.new_work(
        lv,
        gitwho.read_checkout_state(cwd, sid, finished=listprogress.thread_finished),
        chat or default,
        fetch=pull is True and not chat,
    )
    stop = merge_words(lv, cwd, shared, pull, chat)
    size = size_words(lv, pr_lines, tool)
    return (
        size
        + (new + "don't add it here: " + nxt[:-1] + ", keeping this conversation's context." if new_work else "")
        + stop
        + (gitwho.keep_current(lv, default, pull, into) if pull is False or (tool and pull) else "")
    )


def merge_words(lv: str, cwd: str | None, shared: bool, pull: bool | None, chat: str | None) -> str:
    """Say where Claude's git steps stop on a branch, and who merges a shared repo's PR.

    A repo with no GitHub (pull None) has no push or PR for anyone: its branch is merged here (gitwho.on_github). In a
    repo other people commit to (shared), a Claude that opens the PR is told a teammate merges it, unless the person's
    Settings let Claude (blocks.merges_main); who merges a thread's PR into its chat's branch (chat) is said with the
    finish (gitwho)."""
    import blocks, gitwho, repotop

    stop = " " + gitwho.STOP[lv] if lv in gitwho.STOP and pull is not None else ""
    if lv == "pr" and shared and not chat and cwd and not blocks.merges_main([repotop.choices(cwd)]):
        stop = " Don't merge the PR yourself: a teammate reviews and merges it."
    return stop


def size_words(lv: str, pr_lines: int | None, tool: bool) -> str:
    """Say how much goes on one list, for agents and levels no later hook tells.

    A PR's size only where the person holds PRs to one (job_checklist.say_task_size says the same in a job). pr_lines: the team's size
    (over_budget's limit; None: no size is said). tool: Codex or Cursor, whose hooks say neither keeping up with main
    after a commit or a tick (keep_up_moment is Claude Code's) nor the size later on (Cursor's note comes only at a
    chat's start), so they're told here; so is a branch at the local level, whose size no hook measures (over_budget
    measures a PR's)."""
    is_pr, much = lv in ("pr", "push"), f"{note_text.STEPS} items"
    if pr_lines:
        one = "the work of one small PR" if is_pr else "one small change"
        much = f"{one} ({much}, about {pr_lines} changed lines)"
    return (
        f" Keep it to {much}: more than that goes under `## Follow-up`, one line per piece of work for the person to "
        f"decide on (no notes on what was done), not into this {'list' if is_pr else 'change'}."
        if tool or lv == "local"
        else ""
    )


def may_pull(p: Project, root: str | None, lv: str | None) -> bool | None:
    """Whether Claude Code's settings let Claude fetch and merge in this repo.

    Read by gitwho.read_git_permissions; the pull step in Setup writes its deny rules there. True when unknown: the note
    then says to merge, and Claude Code still asks. None in a repo with no GitHub, or with the git standard off: nothing
    to fetch, or nothing said about git."""
    import gitwho

    if not lv or not gitwho.on_github(p):
        return None
    with agentio.traced("session_event may pull"):
        return bool(gitwho.read_git_permissions(root).get("pull", True))
    return True


def keep_up(w: ChatPlace | None) -> Said | None:
    """Say the keep-current rule at one of its own moments in the chat's place, or None.

    keep_current's rule, said by gitwho.keep_current_now in w (chat_place.where): on a branch, where the git standard is
    on, Claude does git (not "hand") and Claude Code lets it fetch and merge (may_pull is True; None, a repo with no
    GitHub, has nothing to fetch). Else None: the note on the chat's first message said what's true there."""
    if not w or w.on_default or not w.branch:
        return None
    import chatbranches, gitwho, repotop

    yes, who = repotop.due().rule("R-branch-current"), who_level(w.folder)
    if not yes or who == "hand" or may_pull(w.project, w.folder, who) is not True:
        return None

    now = gitwho.keep_current_now(
        default_branch.default_of(w.project), chatbranches.pr_base(w.project["key"], w.branch)
    )
    return yes.tell(now)
