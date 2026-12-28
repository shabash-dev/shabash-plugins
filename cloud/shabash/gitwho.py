"""Decide how far the agent takes git in each repo, and word what it's told about it.

It's who does git, and so how far Claude takes a thread: the git standard in checklist notes and job briefs.

Shabash's standard for code is a branch of its own from the default branch, one small PR (about 400 changed
lines), and done is "PR open with CI green". Claude only hears the parts it can do. Two things decide that,
and the stricter wins:

  the person's choice   the who-does-git block's value for the repo, once they add it in Workflow
                        (repochoices.set_git_who, blocks.who_of; who_level): commit; commit and push; or commit,
                        push and open PRs (`all`, the older saved value, also leaves it the merge into main
                        until the person picks who merges: blocks.agent_merges)
  their permissions     what Claude Code would let Claude run in this repo (gitallowed.read_git_permissions)

Shabash never writes a permission rule for any of this: the standard is only ever instructions. When the
person does git themselves, Claude never creates or switches branches. When Claude may, taskbranch.py says where the
branch is made and how it keeps up. gitallowed.py reads the permissions, and repokind.py tells a team's repo from the
person's own.

The hooks carry a copy of each module it imports, beside plugin/hooks/gitwho.py.
"""

from __future__ import annotations

TYPE_CHECKING = False  # typing.TYPE_CHECKING without importing typing (a hook's start-up time); mypy reads it as True
import agents, gitallowed, kinds

if TYPE_CHECKING:
    from typing import Mapping

    from typing import Literal

    from kinds import FinishMode, GitLevel
    from records_settings import RepoChoicesRepo
    from rulebook import Due

    WhoSource = Literal["repo", "default", "permissions"]  # where who_level's answer came from (choices.Source's)


LEVELS = kinds.GIT_LEVELS  # how far Claude takes the work, least first
# a row's last to-do for each way work ends (finish.finish_mode): Work's rows, the checklist note, the job text and
# the prompt hook all say it in these words, read from here
LAST_STEP: dict[str, str] = {
    "pr": "PR open with CI green",
    "commit": "Committed, with the tests passing",
    "merge": "Merged into {default}",
    "yours": "Committed on its branch, ready for you to merge",  # no GitHub remote, and that merge is the person's
    # as far as Who does git and Claude Code's permissions let Claude take it, the rest is yours
    "automerge": "PR merged, with CI green (or no CI)",  # a repo with no CI workflows merges once open (MERGE_OWN)
    "push": "Branch pushed, ready for your PR",
    "local": "Committed on its branch, ready for you to push",
    "hand": "Ready for you to commit",
}
# the last to-do at each level Claude may take work to (LEVELS)
DONE = {lv: LAST_STEP[lv] for lv in reversed(LEVELS)}  # most first: pr, push, local, hand
# A task's list is the work alone, so work can always finish (D60). Claude commits each piece on the task's branch; the person opens its PR (Shabash's
# Open PR hands it to their agent); it's tested and merged in review. Every place Claude hears about a task's list
# says it in these words: the prompt and Stop notes, the jobs, Codex's note, the task tool


# the commit a merge names, so GitHub merges the commit its checks passed on or nothing: `gh pr merge
# --match-head-commit` (cli.github.com/manual/gh_pr_merge; the REST merge's `sha`, docs.github.com/en/rest/pulls/pulls
# #merge-a-pull-request) fails if the branch moved, so a push after the checks were read can't merge unchecked.
# Every merge command Shabash hands an agent names it; where the merge isn't known yet, in these words, and mergegate
# says the commit itself when it holds a merge that doesn't name it (checks-before-merge)
CHECKED_HEAD = "<the commit its checks passed on>"


def head_pin(head: str | None = None) -> str:
    """Give the flag that pins a merge to the commit its checks passed on.

    That commit is head when Shabash has it from GitHub, and CHECKED_HEAD's words when it doesn't."""
    return f"--match-head-commit {head or CHECKED_HEAD}"


MERGE = f"gh pr merge --merge {head_pin()}"  # a merge of the folder's branch's PR, as the notes say it


def is_finished_by_agent(lv: str | None) -> bool:
    """Whether the agent pushes a finished task itself, rather than leaving that to the person.

    It does at the pr or push level (finish_words). Every place that words a finished thread asks this first; at
    the other levels each says the person moves it on (D60).
    """
    return lv in ("pr", "push")


# how a spent work copy is removed, covering a removal the sandbox stopped halfway, the node tools link git counts as
# untracked, and a copy whose repo moved: said by Clean them up (workcopies.remove_job) and after
# every merge Claude makes (AFTER_MERGE), one text
REMOVE_STEPS = (
    "Run each removal with the sandbox off: git deletes a copy's files before its own record, so a removal the sandbox "
    "stops halfway leaves the copy half deleted. A node tools link Shabash's install puts in a copy (a `node_modules` "
    "link git lists as untracked) makes git refuse: remove it first with `rm <link>` (no slash at the end, no -r), "
    'which removes the link, not the folder it points to. If git says a copy\'s `.git` "is not a .git file", the '
    "repo moved after the copy was made: run `git -C <repo> worktree repair <path>`, then remove it again. Don't use "
    "--force: if git still refuses because a copy has changes or is in use, leave that one and say which and why."
)
# what Claude does right after each merge it makes (said in the note right after its `gh pr merge`,
# after_tool.merged_moment, and in thread_cmd's /merge): the merged branch's work copies, now spent, removed by the
# chat that made them, so no window stays open on a clean copy whose work is all in main
# the merged branch itself, once its copies are gone (Claude deletes it, never Shabash): -d, never
# -D, so git keeps a branch with commits the merge didn't take; one still checked out, or an open chat's own, stays
DELETE_MERGED = (
    "Then delete the merged branch with `git -C <repo> branch -d <branch>`, never `-D`, and never the branch the PR "
    "went into. Where it's still checked out (the folder this chat started in, or the repo's own folder), switch that "
    "folder to the branch the PR went into first when `git status` there shows nothing uncommitted; with changes "
    "there, leave the folder and the branch and tell the person the folder, the branch and the files. Keep a branch "
    "git says isn't fully merged, and say why."
)
AFTER_MERGE = (
    "Right after a merge you make, remove the work copies of the branch it merged: each folder `git worktree list` "
    "shows on that branch, except the repo's own folder and the folder this chat started in, with `git -C <repo> "
    "worktree remove <path>`; if your shell is in one, `cd` to the repo's own folder first. "
    + REMOVE_STEPS
    + " "
    + DELETE_MERGED
)


def repo_due(project: Mapping[str, object] | None = None, c: RepoChoicesRepo | None = None) -> Due:
    """Return which of Shabash's rules are on for a repo.

    It's a rulebook.Due, by the repo's choices where the caller has them (c), else its project's folders'. With
    neither, no block is on.
    """
    import repochoices, rulebook  # lazy: start-up

    if c is not None:
        return rulebook.Due(c)
    paths = project.get("paths") if project is not None else None
    return rulebook.Due(*(repochoices.get_each([str(x) for x in paths]) if isinstance(paths, list) else []))


def finish_words(
    lv: str | None,
    chosen: dict[str, bool] | None = None,
    project: Mapping[str, object] | None = None,
    due: Due | None = None,
) -> str:
    """Say what happens to a task once every step of its checklist is ticked.

    It goes by how far Claude takes git here (the level) and who merges a PR into the default branch
    (merges_chosen), as the person set in Settings: Claude carries it on where Settings let it do all git and
    merge.

    At the PR level Claude pushes, opens its PR into its chat's branch, has it reviewed and merges it once its checks
    pass, where the person lets it merge that kind of PR in the repo (one choice for a thread's PR into its chat's
    branch, one for the default branch) (chosen, else read now); at the push level Claude pushes and the person opens
    the PR. At every other level the person pushes it and opens its PR: Shabash runs no command that changes git or
    GitHub. project: the repo's project, for whether its blocks let Claude merge into the default branch
    (merges_chosen) when chosen isn't given, and which rules are on there (repo_due) when due isn't: the PR's review
    is asked for only with its block.
    """
    if lv == "pr":
        chosen = merges_chosen(project=project) if chosen is None else chosen
        # a PR into the default branch by the repo's blocks, said apart from a thread's only when they differ; with no repo known here (a job's text), the hooks, which know the repo, say it then
        main = (
            "leave one into the default branch for the person's review"
            if chosen.get("review")
            else "for one into the default branch, Shabash says whether you merge it once its PR is open"
        )
        merge = (
            f"and merge it (`{MERGE}`) once its checks pass"
            if chosen["thread"] and chosen["main"]
            else f"and merge it (`{MERGE}`) once its checks pass if it went into its chat's branch; {main}"
            if chosen["thread"]
            else f"and merge it (`{MERGE}`) once its checks pass if it went into the default branch; leave one "
            "into its chat's branch for the person to merge"
            if chosen["main"]
            else "and stop there: the person merges it"
            if chosen.get("review")
            else f"leave one into its chat's branch for the person to merge; {main}"
        )
        # a team's repo has the thread's draft open since its first commit (DRAFT_FIRST), and Done can leave one in
        # any repo: one wording for both, so no note opens a second PR for a branch that has one
        reviewed = (repo_due(project) if due is None else due).rule("R-pr-review")
        return (
            "push its branch; open its PR into its chat's branch (the default branch when the chat has none), or "
            f"where its draft is open already {'put its review in and ' if reviewed else ''}mark it ready "
            "(`gh pr ready`); "
            + (
                "put its review in the description's `## Review` part (in Claude Code, the shabash-pr-reviewer agent "
                "writes it); "
                if reviewed
                else ""
            )
            + f"{merge}."
        )
    if lv == "push":
        return "push its branch and stop there: the person opens its PR."
    return "stop there: the person pushes it and opens its PR, where it's tested and merged."


# In a team's repo a thread's PR opens as a draft at its first commit, so teammates see work in progress on GitHub
# said in the note that names the thread's branch (chat_branch.thread_branch) where the
# agent opens PRs (the pr level). An instruction, never a hold (rule 4). A person's own repos keep the PR for the end
DRAFT_FIRST = (
    "This is a team's repo: after this thread's first commit, push its branch and open its PR as a draft into "
    '{into} (`gh pr create --draft --base {base} --title "<the thread\'s name>" --body ""`), so your teammates see '
    "it in progress on GitHub, and push each later commit as you make it. This draft is the one PR step that comes "
    "before the list is finished: mark it ready only once every step is ticked. "
)


def draft_first(
    lv: str | None, team: bool | None, base: str | None, project: Mapping[str, object] | None = None
) -> str:
    """Return the note asking the agent to open a draft pull request early, or nothing where it isn't said.

    It's DRAFT_FIRST for a thread whose PR goes into base (None: the default branch, which `gh` picks itself).
    "" in a repo that isn't known to be a team's, at a level where the person opens the PR, or in a repo with no
    GitHub to push to (on_github; project: the repo's).

    after_tool asks it too, so the draft it asked for isn't answered as a PR opened too early.
    """
    if lv != "pr" or team is not True or not on_github(project):
        return ""
    if base is None:
        return DRAFT_FIRST.replace(" --base {base}", "").format(into="the default branch")
    return DRAFT_FIRST.format(into=f"`{base}`", base=base)


def on_github(project: Mapping[str, object] | None) -> bool:
    """Whether a repo has GitHub to push to, fetch from and open pull requests in.

    It goes by its project's GitHub repo, as the engine reads it from git's remotes (ghrepo_read.github_repo) or
    the person gave it (macfix).

    True where no project is known (a tool's description, a job's text), where nothing says there's none. The one fact
    every note that names a push, a fetch or a PR asks (work_level.may_pull, carried_finish, draft_first, one_commit,
    chat_branch's notes, thread_cmd's steps), as Work's rows do (finish.finish_mode, work_level.end_step): a repo with
    no GitHub remote, a remote off GitHub included, ends merged into its default branch on this Mac (no_remote_end),
    with nothing pushed and no PR: a repo with no remote is never told to push its chat's branch.
    """
    if project is None:
        return True
    g = project.get("git")
    return isinstance(g, dict) and bool(g.get("github"))


# said with every finish in a repo with no GitHub (no_remote_finish), so no other note's push or PR reads as still due
NO_GITHUB = "this repo has no GitHub remote, so nothing is pushed and no PR is opened"


def no_remote_finish(lv: str | None, chosen: dict[str, bool]) -> str:
    """Say what happens to a finished task in a repo that isn't on GitHub.

    It's finish_words for a repo with no GitHub (on_github): its branch ends merged into the branch it came from
    on this Mac, as its list's last step says (no_remote_end): by Claude where it takes a finished thread on
    itself (is_finished_by_agent) and the person lets it merge that kind there (merges_chosen), else by the
    person.
    """
    thread = is_finished_by_agent(lv) and chosen["thread"]
    main = is_finished_by_agent(lv) and chosen["main"] is True
    if thread and main:
        how = "merge its branch into its chat's branch (`git merge`), or into the default branch when the chat has none"
    elif thread:
        how = (
            "merge its branch into its chat's branch (`git merge`); where the chat has none, its merge into the default "
            "branch is the person's"
        )
    elif main:
        how = (
            "where the chat has no branch, merge its branch into the default branch (`git merge`); its merge into its "
            "chat's branch is the person's"
        )
    else:
        how = "leave its merge into its chat's branch, or the default branch when the chat has none, to the person"
    return f"{how}: {NO_GITHUB}."


def carried_finish(lv: str | None, project: Mapping[str, object] | None = None) -> str | None:
    """Say what the agent does with a finished task, or None where the person moves it on.

    Claude carries it on itself (finish_words) by this level and the person's merge choices.

    Every note that words a finished thread asks this, so none says the person moves it on while another says Claude
    does. project: the repo's, so a PR into the default branch is said as it ends there (finish_words). In a repo with
    no GitHub (on_github), at every level, how its branch is merged here (no_remote_finish), never a PR.
    """
    if lv is not None and not on_github(project):
        return no_remote_finish(lv, merges_chosen(project=project))
    return finish_words(lv, project=project) if is_finished_by_agent(lv) else None


def work_only(
    lv: str | None = None, chosen: dict[str, bool] | None = None, finish: str | None = None, due: Due | None = None
) -> str:
    """Return the rule that a task's checklist holds the work alone, never the testing or git steps.

    It's in the words of this level, these merge choices and the rules on in the repo (finish_words), or of
    finish where the caller has them (no_remote_finish).
    """
    return (
        "A thread's to-do list is the work itself, so testing it, committing, pushing, opening or merging a PR, "
        "deploying it and installing a build stay off it. Once every step is ticked, the person's `You:` steps included, the work is finished: "
        + (finish if finish is not None else finish_words(lv, chosen, due=due))
    )


# who opens the PR, by level: Claude at the PR level (finish_words), the person at the push level, and at the others
# with nothing pushed (OPENS_DEFAULT; Shabash runs no command that changes git or GitHub)
OPENS = {
    "pr": "",
    "push": "Don't open a PR: the person opens it. ",
}
OPENS_DEFAULT = "Don't push or open a PR: the person does. "


def _own_branch(start: str, due: Due) -> str:
    """Tell the agent to work on the task's own branch and commit each piece as it's finished.

    The branch is made from start (where and how it's made), and each commit has its tests passing where the
    person has checks before a commit. It's say_how_to_commit's first sentence, in a repo with GitHub and in one
    without alike.
    """
    tests = " with the repo's tests passing," if due.rule("R-commit-checks") else ""
    return (
        f"Work on this thread's own branch (if you aren't on it yet, make it from {start}; or a work copy), and commit "
        f"each piece as you finish it,{tests} its message saying what that piece does. "
    )


def say_how_to_commit(lv: str | None, due: Due) -> str:
    """Tell the agent how to save a task's work in git, up to who merges it.

    It's worded for this level, by the rules on in the repo (due), and merge_words says who merges: the level's
    own line (OPENS), else the person opens the PR.
    """
    return (
        _own_branch(
            "the latest default branch, not from another thread's branch: `git fetch`, then `git switch -c <task> "
            "origin/<default branch>`, or with no remote from the default branch itself",
            due,
        )
        + OPENS.get(lv or "", OPENS_DEFAULT)
        + "Once its PR is open, push fixes to its branch; "
    )


HELD = " Shabash holds a merge that isn't yet, and says why."  # with the person's checks before a merge


# a task's list where no choice says how far the agent takes git (say_default_git_rules): the work alone, with no git
# step named on it
LIST_ONLY = (
    "A thread's to-do list is the work itself, so testing it, committing, merging, deploying it and installing a build "
    "stay off it."
)


def say_default_git_rules(no_merge: str, due: Due | None = None) -> str:
    """Tell the agent how to commit where nothing the person chose says how far it takes git.

    That's choices.told_level None: Git reminders off and no who-does-git added. It names the task's own branch,
    a commit per piece, and only the merges Setup's Who merges leaves to the person forbidden (blocks.no_merge's
    words, "" with none).

    No push or PR is named, either way: nothing the person chose says whose they are. Every path says these words (the
    Stop hook's send, the prompt note, save_task, the job's house rules, the cloud hook's), so none tells the agent to
    push or open a PR while another says not to. due: the rules on in the repo, where the caller words them
    (save_task's rule): each commit with the repo's tests passing, and a merge left to the agent held until it's
    checked, each with its block.
    """
    tests = ", with the repo's tests passing" if due is not None and due.rule("R-commit-checks") else ""
    held = HELD if due is not None and no_merge != "merge" and due.rule("R-merge-checks") else ""
    return (
        f"Commit each piece on the thread's branch as you finish it{tests}"
        + (f"; don't {no_merge}" if no_merge else "")
        + "."
        + held
    )


def commits_here(due: Due) -> str:
    """Tell the agent how to commit in a repo that isn't on GitHub.

    Its branch is made from the default branch here (on_github says there's no GitHub), and nothing more
    (no_remote_finish says how it's merged).
    """
    return _own_branch(
        "the default branch, not from another thread's branch: `git switch -c <task> <default branch>`", due
    ).rstrip()


HAND_TASK = "Don't commit, push, or create or switch branches: the person does git."
# the git steps above are the person's yes already, given in Settings, so Claude never asks again for one they allow:
# a "Merge it? I'd say yes" question only costs the person a reply
SETTINGS_YES = "The git steps these Settings let you take are the person's yes already: take them without asking."
TEST_LINES = (
    "Write each check of the work indented under the step it checks, not as a step of its own: `Test: <what to try, "
    "and where>` for one {who} can do on this Mac, `Test (you): …` for one only the person can (their accounts or "
    "keys, their eye on how it looks or reads), `Test (team): …` for a teammate's, and `Test (over time, until "
    "YYYY-MM-DD): …` for one that takes a while of use. They're tried in review, on the PR. Anything else that has to "
    "happen there (a migration applied, a deploy, a sign-off) goes under a `## In review` heading, as `- [ ]` lines."
)
STOP = {"push": "Don't open the PR: the person opens it.", "local": "Don't push: the person pushes."}


def merges_chosen(project: Mapping[str, object] | None = None, c: RepoChoicesRepo | None = None) -> dict[str, bool]:
    """Return which pull requests the agent merges in a repo, as the person chose.

    The answer is {thread, main, review, known}: thread whether Claude merges a thread's PR into its chat's
    branch (the feature branch) and main one into the default branch, as the person chose for the repo
    (blocks.merges_feature, merges_main), review where the one into the default branch is left to the person;
    known once the repo is (c: its choices, else its project's folders'), else the hooks, which know it, say it
    (merge_words): a thread's is Claude's until they hold it.

    Read here for the notes, Work's rows and chat_branch.into_main alike.
    """
    import blocks, repochoices  # lazy: start-up

    paths = project.get("paths") if project is not None else None
    folders = [str(x) for x in paths] if isinstance(paths, list) else []
    each = [c] if c is not None else repochoices.get_each(folders) if project is not None else None
    known = each is not None
    main = known and blocks.merges_main(each or [])
    return {
        "thread": blocks.merges_feature(each or []),
        "main": main,
        "review": known and not main,
        "known": known,
    }


def merges_kind(chosen: Mapping[str, object], into_chat: bool) -> bool:
    """Whether the agent merges one kind of pull request: a task's, or one into the default branch.

    chosen is merges_chosen's or choices.read_merge_choices' answer, and into_chat says it's a thread's PR into
    its chat's branch. Work's rows and the prompt hook ask it alike.
    """
    return chosen["thread" if into_chat else "main"] is True


def merge_words(chosen: dict[str, bool] | None, due: Due) -> str:
    """Tell the agent who merges a task's pull request: the agent or the person.

    It's in the note's words, from merges_chosen; None where Claude doesn't open the PR (every level but pr).

    That a merge is held is said only where one is, with the person's checks before a merge (due).
    """
    if chosen is None:
        return "merging is the person's."
    thread = (
        f"merge a thread's PR into its chat's branch yourself (`{MERGE}`) once every step of its list is "
        "ticked and its checks have passed"
        if chosen["thread"]
        else "leave a thread's PR into its chat's branch for the person to merge once every step of its list is ticked "
        "and its checks have passed"
    )
    main = (
        "once every thread of a chat is merged into its branch, open that branch's PR into the default branch and merge "
        "it once it's up to date and its checks have passed, as you would any other PR into the default branch"
        if chosen["main"]
        else "once every thread of a chat is merged into its branch, open that branch's PR into the default branch and "
        "stop there once it's up to date and its checks have passed: the person reviews and merges it"
        if chosen.get("known", True)
        else "once every thread of a chat is merged into its branch, Shabash says whether to open that branch's PR "
        "into the default branch and whether to merge it"
    )
    held = HELD if due.rule("R-merge-checks") else ""
    return f"{thread}; {main}.{held} {SETTINGS_YES}"


def checked_words(due: Due) -> str:
    """Say what has to be true of a task's work before it's finished.

    Its steps are ticked, and each commit passes the repo's tests where the person has checks before a commit.

    Checks of the work itself are tried in review (TEST_LINES).
    """
    return "its steps are ticked" + (" and each commit passes the repo's tests" if due.rule("R-commit-checks") else "")


def test_lines(agent: str | None = None) -> str:
    """Return the rule for the checks written under each step of a checklist, as told to one agent.

    It's the Test lines' rule, the same at every level (agents.name_agent: "Claude" for Claude Code's, or none
    given).
    """
    return TEST_LINES.format(who=agents.name_agent(agent))


def who_level(root: str | None, c: RepoChoicesRepo | None = None) -> tuple[GitLevel, WhoSource]:
    """Return how far the agent takes git in a repo, and where that answer came from.

    It's the value of the who-does-git block for the repo at root (chosen_level), capped by what Claude Code's
    permissions there allow (perm_level), whether the git standard is on or not (a list's last step reads it
    either way: work_level.last_step). c is the repo's choices where the caller has them (the hooks'
    repotop.choices, for a checkout other than the main one), else read for root.
    """
    want, src = chosen_level(root, c)
    lv = pick_stricter_level(gitallowed.perm_level(gitallowed.read_git_permissions(root)), want)
    return lv, src if lv == want else "permissions"


def chosen_level(root: str | None, c: RepoChoicesRepo | None = None) -> tuple[GitLevel, WhoSource]:
    """Return how far the person lets the agent take git in a repo, before its permissions cap it.

    It's who_level's first part for the repo at root: the who-does-git block's value where they added it
    (blocks.who_of), else every step ("pr").
    """
    import blocks, repochoices  # lazy: start-up

    who = blocks.who_of(repochoices.get_choices(root) if c is None else c)
    return (blocks.LEVEL[who], "repo") if who else ("pr", "default")


def repo_choices(root: str | None, c: RepoChoicesRepo | None = None) -> RepoChoicesRepo | None:
    """Return the person's choices for a repo, or None when no repo is known.

    They're c where the caller has them, else those saved for root.
    """
    import repochoices  # lazy: start-up

    return c if c is not None else repochoices.get_choices(root) if root else None


def one_commit(
    root: str | None = None,
    agent: str | None = None,
    project: Mapping[str, object] | None = None,
    c: RepoChoicesRepo | None = None,
    *,
    told: GitLevel | None,
) -> str:
    """Return the rule for a task's checklist and its git, worded for this repo and agent.

    It's in the words of the person's level in this repo (root None: Claude Code's own settings only): the list
    is the work alone (work_only), Claude commits each piece on its branch unless the person does git
    (HAND_TASK), and each step's checks go under it (TEST_LINES), said to this agent (None: Claude Code).

    project is the repo's, where the caller knows it: in a repo with no GitHub (on_github) its branch is merged
    here (no_remote_finish), never pushed or opened as a PR. c is the repo's choices where the caller has them
    (who_level). What a block asks for is said only where the person added it (repo_due). told is the level
    Shabash's words say there (choices.told_level), as every other note's; where none is, the list and the
    commits alone (say_default_git_rules), and only the merges the person's Who merges keeps forbidden.
    """
    import blocks  # lazy: start-up

    c = repo_choices(root, c)
    lv = told
    due = repo_due(project, c)
    if lv is None:
        return " ".join([LIST_ONLY, say_default_git_rules(blocks.no_merge(c or {}), due), test_lines(agent=agent)])
    if not on_github(project):
        finish = no_remote_finish(lv, merges_chosen(project=project, c=c))
        git = HAND_TASK if lv == "hand" else commits_here(due)
        return " ".join([work_only(lv, finish=finish), git, test_lines(agent=agent)])
    chosen = merges_chosen(project=project, c=c) if lv == "pr" else None
    git = HAND_TASK if lv == "hand" else say_how_to_commit(lv, due) + merge_words(chosen, due)
    return " ".join([work_only(lv, chosen, due=due), git, test_lines(agent=agent)])


def no_remote_end(lv: str, merges: bool) -> FinishMode:
    """Return how a task's work ends in a repo that isn't on GitHub.

    It's a LAST_STEP key, for Work's rows (finish.finish_mode) and a to-do list's last step in the prompt hook
    alike, from the same inputs, as no_remote_finish says it: the level, and whether the person lets Claude
    merge that thread's branch (merges_kind).

    Left for the person to commit when they do git themselves; merged where Claude takes a finished thread on itself
    (is_finished_by_agent) and may merge it; else committed on its branch for the person to merge.
    """
    if lv == "hand":
        return "hand"
    return "merge" if is_finished_by_agent(lv) and merges else "yours"


def may_merge(root: str | None) -> bool:
    """Whether Claude Code's settings let the agent merge a pull request in this repo.

    It's PROBES' merge.
    """
    return bool(gitallowed.read_git_permissions(root).get("merge"))


def pick_stricter_level(a: GitLevel, b: GitLevel) -> GitLevel:
    return a if LEVELS.index(a) <= LEVELS.index(b) else b
