"""Say where the agent makes a task's branch, and how it keeps that branch up to date.

When Claude may make a branch, it makes one only in a checkout no one else is using: another live session there means
a worktree of its own, and changes in the checkout that may be other work mean asking the person before switching
away. A checkout's state can take a git run, so it's kept for a minute, beside the other answers about git in each
repo (gitallowed.load_answers). Each read and git run is recorded with why (reads.py), as "git-guidance".
"""

from __future__ import annotations

import os, subprocess, time

TYPE_CHECKING = False  # typing.TYPE_CHECKING without importing typing (a hook's start-up time); mypy reads it as True
import flags, gitallowed, kinds, programpaths, programruns
from base import tests_way  # how Claude is told to run tests, the guide's testing page

if TYPE_CHECKING:
    from typing import Callable, TypedDict

    from kinds import FolderState

    class GitCheckout(TypedDict, total=False):
        """The checkout a session is in, whether another session is using it, and its uncommitted changes.

        It's read_checkout_state's answer: its top folder, whether it holds another chat's unfinished work, how many
        files in it have uncommitted changes, and how many of those git tracks (edited: a file git doesn't track yet
        goes along with a branch switch and leaves no one's work behind).

        Both None: git didn't answer in time, so nobody knows (has_unseen_changes).
        """

        top: str
        busy: bool
        dirty: int | None
        edited: int | None


def bring_in(cfg: object = None) -> str:
    """Return how the default branch comes into a task's branch: by a merge, or by a rebase if chosen.

    It's the person's choice in Workflow → Push (kinds.BRING_IN_CHOICES): "merge" unless they picked "rebase".
    cfg is as flags.read_settings reads it, else read now.
    """

    got = flags.read_settings() if cfg is None else cfg
    v = got.get("bring_in") if isinstance(got, dict) else None  # no settings yet: the default
    return v if v in kinds.BRING_IN_CHOICES else "merge"


# Whether a chat may work in a repo's own folder, or needs a copy of its own. Asked of the branch the folder is
# holding, never of who was seen there lately: switching the folder's branch is wrong exactly when that branch
# belongs to work that isn't finished, whether or not anyone is at the keyboard: a chat quit without a clean end
# holds nothing, and a chat idle on a merged branch holds nothing either, so spent copies don't pile up. folder_state
# covers every case; a case added without an answer fails
# tests/test_gitwho.py.
FOLDER_STATES = kinds.FOLDER_STATES


def folder_state(
    top: str,
    sid: str | None,
    default: str | None = None,
    finished: Callable[[str], bool] | None = None,
    repo: str | None = None,
) -> FolderState:
    """Return whether a checkout is free for a session's work, or taken by another session's.

    It's the one of FOLDER_STATES the checkout at top is in for the chat sid. Reads the branch from git's own
    files (gitplace, no process) and the branch's thread from Shabash's own, which the hooks already open.

    finished(tid) -> bool says whether a thread's work is done. The caller passes it because knowing that means
    reading to-do lists, and checklist reads the repo's rules, which read this module: this asks the question
    and whoever knows about lists answers it. Without it, a folder another chat's thread holds reads as taken,
    which is the safe answer (never remove the hold on someone else's work on a guess).

    repo is the key of the repo the checkout is of: a thread on a branch of that name in another repo doesn't hold
    this folder. Without it, one in any repo might.
    """
    import gitplace, threadstore  # lazy: start-up

    place = gitplace.find_checkout(top, "git-guidance")
    branch = place[3] if place else None
    if not branch:
        return "unknown"  # git's files don't settle it: never guess a copy nobody asked for (E8)
    # the default branch is never a thread's, though a thread's commit made on it is stored with it
    # (threadstore.record_commit): a caller that doesn't name it gets origin's HEAD, the default a clone writes (a
    # branch renamed on GitHub keeps its old name there until `git remote set-head origin --auto`)
    default = default or (gitplace.remote_head(place[2], "origin", "git-guidance") if place else None)
    if default and branch == default:
        return "free-default"
    # a thread no chat is recorded taking up (its commit stored before any mark named it) is in no chat: nobody's work
    there = threadstore.on_branch(gitallowed.find_data_home(), branch, repo)
    on = {t: v["session"] for t, v in there.items() if "session" in v}
    if not on:
        return "free-no-thread"  # nobody's thread holds it
    # several chats' threads can be on one branch: one other chat's unfinished one is enough to keep the folder
    if any(not (finished and finished(t)) for t, chat in on.items() if chat != sid):
        return "taken"
    # this chat's own thread: switching under itself is fine
    return "free-mine" if sid in on.values() else "free-finished"


def folder_taken(
    top: str,
    sid: str | None,
    default: str | None = None,
    finished: Callable[[str], bool] | None = None,
    repo: str | None = None,
) -> bool:
    """Whether this checkout holds another chat's unfinished work, so a chat here needs a copy of its own."""
    return folder_state(top, sid, default, finished, repo) == "taken"


def read_checkout_state(
    cwd: str | None,
    sid: str | None = None,
    finished: Callable[[str], bool] | None = None,
    repo: str | None = None,
) -> GitCheckout | None:
    """Return the checkout a folder is in, whether another session uses it, and its uncommitted changes.

    The answer is {top, busy, dirty, edited}: the checkout cwd is in, whether it holds another chat's unfinished
    work (folder_state), how many files in it have uncommitted changes and how many of those git tracks (both
    None when git didn't answer in time: has_unseen_changes). When git is too slow even to name the checkout,
    there's no top, busy is False and both counts are None. None outside git, and for a folder the person didn't
    tick. Cached a minute.

    finished(tid) -> bool, and repo, the key of the checkout's repo: see folder_state. The hooks pass checklist's and
    the project's; nothing else needs to.
    """
    import gitplace  # lazy: start-up

    if cwd is None or not flags.is_folder_ticked(cwd, "git-guidance"):
        return None  # no folder, or one the person didn't tick in Setup: git isn't run in it
    # git's own files: a git slower than its 2 s read as no checkout
    place = gitplace.find_checkout(cwd, "git-guidance")
    if place:
        top = place[0]
    else:  # they don't settle it: ask git
        try:
            argv = [programpaths.require_program("git"), "-C", cwd, "rev-parse", "--show-toplevel"]
            top = programruns.run_process(
                argv,
                "git-guidance",
                capture_output=True,
                text=True,
                timeout=2,
            ).stdout.strip()
        except subprocess.TimeoutExpired:  # too slow to say: not known, never "no checkout"
            return {"busy": False, "dirty": None, "edited": None}
        except (OSError, TypeError):  # no git, or no folder: not a checkout
            return None
        if not top:
            return None
    top = os.path.realpath(top)
    key = f"co:{top}:{sid or ''}"
    c = gitallowed.load_answers().get(key)
    at = c.get("at") if isinstance(c, dict) else None
    kept = c.get("v") if isinstance(c, dict) and isinstance(at, (int, float)) and time.time() - at < 60 else None
    if isinstance(kept, dict):  # one cut short or of another shape is looked at again: the file is a cache
        top_, busy, dirty_, edited_ = kept.get("top"), kept.get("busy"), kept.get("dirty"), kept.get("edited")
        if isinstance(top_, str) and isinstance(busy, bool):
            if isinstance(dirty_, int) and isinstance(edited_, int):
                return {"top": top_, "busy": busy, "dirty": dirty_, "edited": edited_}
            # not known is kept too: one hook asks more than once, and has 5 s in all
            if "dirty" in kept and "edited" in kept and dirty_ is None and edited_ is None:
                return {"top": top_, "busy": busy, "dirty": None, "edited": None}
    st = programpaths.ask_git(top, "status", "--porcelain", why="git-guidance", timeout=2)
    # None: git status failed or was too slow, so what's uncommitted isn't known (it isn't nothing)
    changed = None if st is None or st.returncode else [x for x in st.stdout.splitlines() if x.strip()]
    v: GitCheckout = {
        "top": top,
        "busy": folder_taken(top, sid, finished=finished, repo=repo),
        "dirty": None if changed is None else len(changed),
        # `??` marks a file git doesn't track
        "edited": None if changed is None else len([x for x in changed if not x.startswith("??")]),
    }
    d = gitallowed.load_answers()
    d[key] = {"at": time.time(), "v": v}
    gitallowed.save_answers(d)
    return v


def has_unseen_changes(co: GitCheckout | None) -> bool:
    """Whether a checkout may have uncommitted changes that git didn't list in time.

    There may be some, so a note has the agent look (`git status`) before it switches branches.
    """
    return co is not None and co.get("dirty", 0) is None


# Claude's instructions when nothing says which branch is the default: never a guessed name
UNKNOWN_DEFAULT = "the repo's main branch (ask the person if unsure)"


def branch_from(default: str | None) -> str:
    """Return how a note names the branch that new work starts from.

    It's the repo's default branch by name, or, when nothing says which, the main branch, asked of the person
    rather than guessed.
    """
    return f"`{default}`" if default else UNKNOWN_DEFAULT


def new_work(
    lv: str,
    co: GitCheckout | None,
    default: str | None = None,
    fetch: bool = False,
    merged: bool = False,
    first: bool = False,
) -> str:
    """Tell the agent what to do with git when the conversation turns to different work.

    It goes by this level and this checkout: a branch, a worktree of its own, asking first, or (the person does
    git) nothing about git at all.

    default is the repo's default branch, or None when nothing says which (never a guessed name). fetch says
    Claude may fetch here (work_level.may_pull), so the new branch starts from GitHub's latest default branch,
    never this checkout's copy of it, which can be far behind, nor the branch Claude is on. merged says this
    work has merged (chat_branch.merged_next), so there's nothing of it to finish first. first says this is the
    chat's first work, so an edit git tracks in the checkout is most likely another chat's or the person's, and
    the work starts in a copy of its own, leaving it as it is, so an edit left in a shared checkout never holds
    the sessions after it on old code. A chat can edit before it names its work, and only the agent knows which
    edits are its own, so the note tells it to switch here instead when they all are.
    """
    if lv == "hand":
        return "tell the person it's new work." if merged else "don't add it here: tell the person it's new work."
    name = default or "<main branch>"
    base = branch_from(default)
    ref = f"origin/{name}" if fetch else name
    if fetch:
        base = f"the latest {base}"

    def cmd(branch_cmd: str) -> str:
        return f"(`git fetch`, then `{branch_cmd} {ref}`)" if fetch else f"(`{branch_cmd} {ref}`)"

    # a task is committed once, when it's finished (work_only), never early to make room for new work
    lead = "" if merged or first else "finish this work first, or leave it uncommitted and say so, then "
    if co and co.get("busy"):
        return (
            f"{lead}start the new work in a git worktree of its "
            f"own from {base} {cmd('git worktree add ../<folder> -b <branch>')}, since another session is working in this checkout."
        )
    look = has_unseen_changes(co)
    if first and co and (look or co.get("edited")):
        has = (
            "Run `git status` here first. If it shows uncommitted changes that"
            if look
            else "This checkout has uncommitted changes. If any"
        )
        return (
            f"{has} aren't yours from this chat, another chat or the person "
            f"left them: leave them as they are and start this work in a git worktree of its own from {base} "
            f"{cmd('git worktree add ../<folder> -b <branch>')}. If {'there are none, or ' if look else ''}they're all "
            f"yours, start it here instead {cmd('git switch -c <branch>')}."
        )
    if co and (look or co.get("dirty")):
        finish = "" if merged or first else "finish this work first, or leave it uncommitted and say so. "
        has = (
            "Run `git status` here first: if it shows uncommitted changes that"
            if look
            else "This checkout has uncommitted changes: if any"
        )
        return (
            f"{finish}{has} aren't "
            f"this work's, ask the person before switching branches. Then start the new work on its own branch from {base} "
            f"{cmd('git switch -c <branch>')}."
        )
    return f"{lead}start the new work on its own branch from {base} {cmd('git switch -c <branch>')}."


def _base_ref(default: str | None, into: str | None = None) -> tuple[str, str]:
    """Return the branch a task keeps up with, as the note names it and as git compares with it.

    It's the chat's branch a row's PR goes into (into: chatbranches.pr_base), else the default branch; never a
    guessed name.
    """
    if into:
        return f"`{into}`", f"origin/{into}"
    return (f"`{default}`", f"origin/{default}") if default else ("the default branch", "origin/HEAD")


def _moved_on(lv: str, base: str, ref: str, here: str) -> str:
    """Tell the agent to say the default branch has new commits, where pulling isn't the agent's to do.

    Either the person does git, or pulling is theirs: it only says the default branch moved.
    """
    return f" If `git log HEAD..{ref}` shows commits {here} doesn't have, tell the person {base} has moved on: " + (
        "they do git here." if lv == "hand" else "pulling is theirs in this repo."
    )


def keep_current(lv: str, default: str | None = None, pull: bool = True, into: str | None = None) -> str:
    """What Claude is told about a task's branch falling behind the branch it keeps up with.

    Bring them in the person's way (_merge_in), when Claude
    commits here and may pull; else tell the person. default: as in new_work, never a guessed name. into: the chat's
    branch this branch's PR goes into (chatbranches.pr_base), kept up with in its place, so the PR holds only its own
    change."""
    base, ref = _base_ref(default, into)
    if lv == "hand" or not pull:
        return _moved_on(lv, base, ref, "this branch")
    return (
        f" Keep this branch up to date with {base}: before you start, between steps and before the final commit or PR, "
        + _merge_in(ref, _base_ref(default)[0])
    )


def _merge_in(ref: str, main: str) -> str:
    """Tell the agent how to bring the branch it keeps up with into its own, by a merge or a rebase.

    That branch is ref: the default branch, or the chat's branch a row's PR goes into. It's never Claude's
    branch into the default branch (main, as the text names it). It's keep_current's rule, said at its moments
    (keep_current_now, after a commit or a tick) and in a job's text (loop.py).

    By the person's choice in Workflow (bring_in): a merge, or a rebase while the branch has never been pushed, a
    merge once it has, so nothing is force-pushed.
    """
    how = (
        f"merge them in (`git merge {ref}`), even where another note says not to merge: this merge goes into this "
        f"branch, not into {main}. Merge rather than rebase, so nothing is force-pushed."
        if bring_in() != "rebase"
        else f"bring them in: while this branch hasn't been pushed (`git ls-remote --heads origin <this branch>` "
        f"prints nothing), rebase it onto them (`git rebase {ref}`); once it's on GitHub, merge them in "
        f"(`git merge {ref}`), even where another note says not to merge, so nothing is force-pushed. This goes into "
        f"this branch, not into {main}."
    )
    if bring_in() != "rebase":  # the merge words, kept for everyone who didn't choose rebase
        return (
            f"run `git fetch`, and if `{ref}` has commits this branch doesn't, {how} Fix clear conflicts and run the tests "
            f"again {tests_way()}; if one touches someone else's change and what they meant isn't clear, stop and ask. "
            "With uncommitted changes, merge only if git can without a stash, since a stash could take other work here; "
            "otherwise wait until the task is finished. A merge like this isn't the task's commit, so it's fine before "
            "the task is done."
        )
    return (
        f"run `git fetch`, and if `{ref}` has commits this branch doesn't, {how} Fix clear conflicts and run the tests "
        f"again {tests_way()}; if one touches someone else's change and what they meant isn't clear, stop and ask. "
        "With uncommitted changes, wait until the task is finished: a rebase needs a clean tree, and a stash could take "
        "other work here. Bringing it in like this isn't the task's commit, so it's fine before the task is done."
    )


def keep_current_now(default: str | None = None, into: str | None = None) -> str:
    """Tell the agent to bring its branch up to date now, before its next step.

    It's keep_current's rule at one of its own moments (a step ticked, a commit made), where Claude may fetch
    and merge: the step itself, said again when it's due rather than on every message. into is as in
    keep_current.
    """
    base, ref = _base_ref(default, into)
    return (
        "Shabash: before the next step, "
        + _merge_in(ref, _base_ref(default)[0])
        + " Don't mention this note unless asked."
    )
