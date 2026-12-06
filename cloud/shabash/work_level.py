"""How far Claude takes work in git in a repo (the person's choice and Claude Code's permissions), and the git
standard said to that level: how a list ends, where the thread is in the flow, the branch rules, keeping up with
main. Part of the prompt hook (session_event.py)."""

from __future__ import annotations

import agentio, flags, levers  # the hooks' shared modules, most of them copies of the engine's
import chat_place, note_text  # the prompt hook's other parts (session_event.py)

TYPE_CHECKING = False  # never true when it runs: the hook starts on every prompt, so typing isn't loaded
if TYPE_CHECKING:
    from records import ListFile, Project
    from rulebook import Said  # a note's words and their rule
    from typing import Mapping
    from session_types import Place


def list_end(
    w: Place, lv: str | None, cwd: str | None, tid: str | None = None
) -> tuple[list[str], list[str], list[str]]:
    """What the repo's answers on how it ships add to a list here (repo_rules.ship_tail): (its review steps, what
    Claude is told: the checks, the deploy, the migration applied with the commit; the lines it never crosses,
    repo_rules.never_told, said as P0). The steps and what's told go only where the person's setup ends lists with a
    step (last_step isn't ""); the lines never crossed go wherever repo rules are on, a safety line never hanging on
    how a list ends (the review of #995). tid: the thread the list is for (merges_own)."""
    import repo_rules

    if not flags.chosen("repo_rules", flags.settings()):  # opt-in since 26 Oct (flags.OPT_IN)
        return [], [], []
    try:
        root = w[1]
        tail = repo_rules.ship_tail(repo_rules.merged(root, cwd)["answers"], repo_rules.owned_parts(root))
    except Exception:  # the list goes without them, said in hook-errors.log
        agentio.trace("session_event list_end")
        return [], [], []
    if last_step(w, lv, tid) == "":
        return [], [], tail["never"]
    return tail["before"], tail["told"], tail["never"]


def git_level(root: str | None, project: Project | None = None) -> str | None:
    """How far Claude takes work in this repo (choices.git_level: its who-does-git value and what Claude Code's
    permissions allow), or None when the git standard is switched off and the notes say nothing about git.
    project: the repo's project where the caller has its place, else it's looked up (team_at)."""
    try:
        import choices

        import repotop

        return choices.git_level(root, team=team_at(root, project), c=repotop.choices(root or ""))[0]
    except Exception:  # the notes then say nothing about git
        agentio.trace("session_event git level")
        return None


def who_level(root: str | None) -> str:
    """How far the person lets Claude take git in this repo (gitwho.who_level: its who-does-git value, read for
    whichever checkout of it root is (repotop.choices), capped by Claude Code's permissions), whether the git standard
    is on or not: what a who-does-git block holds to (whogate.py)."""
    import gitwho, repotop

    return gitwho.who_level(root, repotop.choices(root or ""))[0]


def team_at(folder: str | None, project: Project | None = None) -> bool | None:
    """Whether the repo a git step in folder runs in is a team's (choices.kind_of its project: the one given, where
    the caller has its place, else chat_place.repo_at's), or None where Shabash knows no repo there: its kind isn't
    known, so the menu's stricter value holds."""
    import choices

    if project:
        return choices.kind_of(project)
    w = chat_place.repo_at(folder, flags.home())
    return choices.kind_of(w[0] if w else None)


# a checkout with no branch, in a repo (chat_place.in_git): its work goes on a branch before anything moves it on
DETACHED = "This checkout has no branch: put its commits on one first (`git switch -c <name>`)."
# where the person does git themselves, whogate refuses Claude's new branch: the person puts the work on one
DETACHED_HAND = "This checkout has no branch: the person puts its work on one (`git switch -c <name>`)."


def detached(lv: str | None) -> str:
    """The line for a detached checkout at git level lv: Claude makes the branch, else the person at hand."""
    return DETACHED_HAND if lv == "hand" else DETACHED


def last_step(w: Place | None, lv: str | None, tid: str | None = None) -> str | None:
    """A to-do list's last step, from the person's own setup, as work.finish_mode words it: committed on the default
    branch of a repo whose work lands there (Robin, 3 Oct: "open PR" is wrong for Shabash, where Claude finishes by
    committing); merged into it in a repo with no GitHub; else as far toward a PR as their "Who does git" choice and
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
    """The words of a list's last step in a repo at git level lv (last_step's, for a checkout in git): merged into
    the default branch in a repo with no GitHub (gitwho.no_remote_end), else as far toward a PR as lv goes."""
    import gitwho

    g = p.get("git") or {}
    if not gitwho.on_github(p):  # decided from the same inputs as Work's row (finish.finish_mode)
        return gitwho.LAST_STEP[gitwho.no_remote_end(lv)].replace("{default}", g.get("default") or "the default branch")
    if lv == "pr" and merges_own(p, root, tid):
        return gitwho.LAST_STEP["automerge"]
    return gitwho.DONE[lv]


def ignored_only(home: str, c: ListFile | None, tid: str | None) -> bool:
    """A thread whose work only changes files git ignores: its list's `Files: ignored by git` line (Robin, 13 Nov), and
    no commit or PR of its made after all (threadstore.has_work, whose made branches don't count here: Shabash
    linked none to it). No branch, commit, push or PR; Done once its list is ticked with its Proof line."""
    import threadstore

    return bool(c and c.get("ignored")) and not (tid and threadstore.has_work(home, tid))


def stage_clause(c: ListFile, lv: str | None, ignored: bool = False, p: Mapping[str, object] | None = None) -> str:
    """Where the thread is in the flow every thread goes through, and the one move allowed from there
    (checklist.stage; Robin, 12 Oct), when its work ends in a PR: Claude is told it each turn, so no stage is skipped
    and nothing merges with a check open. "" for work that ends in a commit or is the person's to take further.
    ignored: the thread's work is only in files git ignores (ignored_only)."""
    if lv != "pr" or not c["items"]:
        return ""
    import checklist, gitwho

    if ignored:  # only files git ignores (Robin, 13 Nov): no branch, commit, push or PR
        if not checklist.ready(c):
            return "; stage: building, and the one move from here: do its next step where you are (it has no branch)"
        return (
            "; stage: finished, and the one move from here: none, its work is in files git ignores, so there's "
            "nothing to commit, push or open. Anything new asked here is a new task"
        )
    # what Claude does once it's finished, by the person's git Settings (gitwho.finish_words; Robin, 29 Oct), only where
    # it takes the thread on itself (gitwho.carried); else the move as it was
    st, move = checklist.stage(c, gitwho.carried_finish(lv, p))
    return f"; stage: {st}, and the one move from here: {move}"


def merges_own(p: Project, root: str | None, tid: str | None = None) -> bool:
    """Whether Claude merges the task's own PR (finish.merges_its_pr, as finish.git_who caps it): thread tid's PR into
    its chat's branch always, one into the default branch by the repo's blocks (choices.merges);
    and Claude Code's settings don't refuse `gh pr merge`."""
    import checklist, choices, gitwho

    into_chat = bool(checklist.chat_branch(p.get("key") or "", tid))
    return gitwho.merges_kind(choices.merges(project=p)[0], into_chat) and gitwho.may_merge(root)


def _over_budget(
    cwd: str | None,
    root: str,
    lv: str | None,
    on_main: bool,
    into: str | None = None,
    held: bool = True,
    default: str | None = None,
) -> tuple[str, int]:
    """The team's size budget for a branch (limit), and where this branch stands against it right now: the sentence
    telling Claude to split it when it's over (over), else "". into: the branch its PR goes into when that isn't the
    default (a thread's, into its chat's branch), counted the way the size hold counts it (sizegate.py); held: False
    for a chat's own branch, which the hold lets into the default branch, so no note says to split it; default: the
    default branch, to tell when the count holds its commits that into lacks (gates.inflated)."""
    over, limit = "", levers.PR_LINES
    if not on_main and held and lv not in (None, "hand"):
        try:
            import gates

            limit = gates.budget(gates.repo_rules(root))
            # the working tree, not only the commits: the note warns before the commit that would bring the hold
            if cwd is None or lv not in ("pr", "push"):
                n = None
            else:
                n = gates.lines_into(cwd, into) if into else gates.diff_lines(cwd)
            # main's own commits in the count, read only once it's over: as GitHub has the chat's branch, so the
            # prompt hook stays within its 3 git processes (lines_into's 2 at most, 1 here when that branch isn't there)
            extra = (
                gates.inflated(cwd, into, None, default, local=False)
                if n and n > limit and cwd and into and default
                else 0
            )
            import rulebook

            against = f" against `{into}`" if into else ""
            if n and extra and into and default:
                said = "This branch's size isn't its own yet: " + gates.inflated_words(into, default, extra, n)
                over = " " + rulebook.told("R-pr-base-current", said)
            elif (
                n and limit * levers.SIZE_NEAR_BUDGET_MIN <= n <= limit
            ):  # near it: the split planned before it's over (14 Nov)
                said = f"This branch is at {n:,} changed lines{against} of the team's {limit}: plan where it splits."
                over = " " + rulebook.told("R-pr-size", said)
            elif n and n > limit:
                said = (
                    f"This branch is at {n:,} changed lines{against}, over the team's {limit}: split it, so what's "
                    f"ready becomes a task of its own (its own list, checked working, its own PR); for the rest, "
                    f"{note_text.FILE_REST}."
                )
                over = " " + rulebook.told("R-pr-size", said)
        except Exception:  # the note goes without the size budget
            agentio.trace("session_event size budget")
    return over, limit


# what makes a new task, said the same way in every note: a task is one PR's worth of work, so a long list on one subject
# stays one task and a new task starts only where the work would be reviewed and merged on its own (Robin, 5 Oct:
# "thread = PR"). "Ship on its own", not "PR": someone who does git themselves, or has the git standard off, is told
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
    pr_lines: int = levers.PR_LINES,
    tool: bool = False,
    into: str | None = None,
    new_work: bool = True,
) -> str:
    """The git standard for work on a branch, only as far as Claude may take it: new work on its own branch, in a
    worktree of its own when someone else is in this checkout, or not in git at all when the person does git. In a repo
    other people commit to (shared), a Claude that opens the PR is told a teammate merges it, unless the person's
    Settings let Claude. Nothing when the standard is switched off. pull: whether Claude may fetch and merge here
    (may_pull); None in a repo with no GitHub, where a branch ends by merging into main on this Mac and there's nothing
    to fetch. Where Claude may not pull, or the person does git (hand), Claude is told to tell the person when the
    default branch moves on (gitwho.keep_current): no hook says that to them. chat: the chat's own branch, when it has
    one (checklist.chat_branch): new work in this chat starts from it, as each of the chat's threads does. pr_lines:
    the team's size (gates.budget). tool: Codex or Cursor, whose hooks say neither keeping up with main after a commit
    or a tick (keep_up_moment is Claude Code's) nor the size later on (Cursor's note comes only at a chat's start), so
    they're told both here; so is a branch at the local level, whose size no hook measures (_over_budget measures a
    PR's). into: the chat's branch this branch's PR goes into (checklist.pr_base), which it keeps up with in place of
    the default branch. new_work: False for a recorded chat, whose save_task answer gives each new thread's branch
    (thread_calls), so the note says nothing of where new work goes."""
    if lv is None:
        return ""
    import blocks, checklist, gitwho, repotop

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
    # every message (Robin, 29 Oct: the notes say each thing once): the note's line once the branch is past its size
    # (_over_budget), and merging the default branch in after a commit or a tick (keep_up), where Claude may pull. Where
    # it may not, no hook says it, so the note still tells Claude to tell the person (gitwho.keep_current)
    # a chat's branch: the new thread's own note says to bring it up to GitHub's first (thread_branch)
    nxt = gitwho.new_work(
        lv,
        gitwho.checkout(cwd, sid, finished=checklist.thread_finished),
        chat or default,
        fetch=pull is True and not chat,
    )
    # a repo with no GitHub (pull None) has no push or PR for anyone: its branch is merged here (gitwho.on_github)
    stop = " " + gitwho.STOP[lv] if lv in gitwho.STOP and pull is not None else ""
    # a teammate merges a shared repo's PR into the default branch where the repo's blocks hold Claude's merge
    # (blocks.merges_main; Robin, 3 Dec: only a block holds a merge); a thread's PR into its chat's branch (chat) never
    if lv == "pr" and shared and not chat and cwd and not blocks.merges_main([repotop.choices(cwd)]):
        stop = " Don't merge the PR yourself: a teammate reviews and merges it."
    small = f"({note_text.STEPS} items, about {pr_lines} changed lines): more than that goes under `## Follow-up`, one line per piece"
    size = (
        (
            f" Keep it to the work of one small PR {small} of work for the person to decide on (no notes on what was done),"
            " not into this list."
            if lv in ("pr", "push")
            else f" Keep it to one small change {small} of work for the person to decide on (no notes on what was done),"
            " not into this change."
        )
        if tool or lv == "local"
        else ""
    )
    return (
        size
        + (new + "don't add it here: " + nxt[:-1] + ", keeping this conversation's context." if new_work else "")
        + stop
        + (gitwho.keep_current(lv, default, pull, into) if pull is False or (tool and pull) else "")
    )


def may_pull(p: Project, root: str | None, lv: str | None) -> bool | None:
    """Whether Claude Code's settings let Claude fetch and merge in this repo (gitwho.perms; the pull step in Setup
    writes its deny rules there). True when unknown: the note then says to merge, and Claude Code still asks. None
    in a repo with no GitHub, or with the git standard off: nothing to fetch, or nothing said about git."""
    import gitwho

    if not lv or not gitwho.on_github(p):
        return None
    try:
        return bool(gitwho.perms(root).get("pull", True))
    except Exception:
        agentio.trace("session_event may pull")
        return True


def keep_up(cwd: str | None, home: str) -> Said | None:
    """keep_current's rule said at one of its own moments (gitwho.keep_current_now): on a branch, where the git
    standard is on, Claude does git (not "hand") and Claude Code lets it fetch and merge (may_pull is True; None, a
    repo with no GitHub, has nothing to fetch). Else None: the note on the chat's first message said what's true there."""
    w = chat_place.where(cwd, home)
    if not w or w[3] or not w[2]:
        return None
    lv = git_level(w[1], w[0])
    if lv in (None, "hand") or may_pull(w[0], w[1], lv) is not True:
        return None
    import checklist, gitwho, rulebook

    now = gitwho.keep_current_now(chat_place.default_of(w[0]), checklist.pr_base(w[0]["key"], w[2]))
    return rulebook.told("R-branch-current", now)
