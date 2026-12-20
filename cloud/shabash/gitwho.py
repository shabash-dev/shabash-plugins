"""Decide how far the agent takes git in each repo, and word what it's told about it.

It's who does git, and so how far Claude takes a thread: the git standard in checklist notes and job briefs.

Shabash's standard for code is a branch of its own from the default branch, one small PR (about 400 changed
lines), and done is "PR open with CI green". Claude only hears the parts it can do. Two things decide that,
and the stricter wins:

  the person's choice   the who-does-git block's value for the repo, once they add it in Workflow
                        (repochoices.set_git_who, blocks.who_of; who_level): commit; commit and push; or commit,
                        push and open PRs (`all`, the older saved value, also leaves it the merge into main
                        until the person picks who merges: blocks.agent_merges)
  their permissions     what Claude Code would let Claude run in this repo, read from the settings files Claude
                        Code reads (managed, the repo's .claude/settings.local.json and settings.json,
                        ~/.claude/settings.json): a step its deny rules match, or one dontAsk mode wouldn't
                        allow, is impossible

Shabash never writes a permission rule for any of this: the standard is only ever instructions. When the
person does git themselves, Claude never creates or switches branches. When Claude may, it makes a branch
only in a checkout no one else is using: another live session there means a worktree of its own, and changes
in the checkout that may be other work mean asking the person before switching away.

Hooks read this on every prompt, so answers are kept per repo in ~/.shabash/git-allowed.json: the
permissions until a settings file changes (_sig), the sandbox's until one does or for
levers.PUSH_SANDBOX_KEPT_DAYS at most, and a checkout's state, which can run git, for a minute. The hooks
carry a copy of each module it imports, beside plugin/hooks/gitwho.py. Each settings file, folder and git
run is recorded with why (reads.py), as "git-guidance".
"""

from __future__ import annotations

import fnmatch, json, os, re, subprocess, time

TYPE_CHECKING = False  # typing.TYPE_CHECKING without importing typing (a hook's start-up time); mypy reads it as True
import agents, base, flags, kinds, levers, own, programpaths, programruns, reads

# tests_way: how Claude is told to run tests, the guide's testing page
from base import find_value_at, ensure_list, tests_way
from base import log_failure  # a failure a step carries on past, in errors.log

if TYPE_CHECKING:
    from typing import Callable, Iterable, Mapping, TypedDict

    from typing import Literal

    from kinds import FinishMode, FolderState, GitLevel, RepoWhy
    from records_thread import Project
    from records_settings import RepoChoicesRepo
    from rulebook import Due

    WhoSource = Literal["repo", "default", "permissions"]  # where who_level's answer came from (choices.Source's)

    class KnownKinds(TypedDict):
        """Everything Shabash knows that tells a team's repo from the person's own.

        It's known_kinds' answer: the team list's keys, repo-choices.json, gh-forks.json's {folder: [address, repo,
        parent]} and gh-access.json's {folder: [address, repo, the people with write access]} and you on GitHub
        (gh-user.json's login, "" when not known).
        """

        listed: set[str]
        pressed: dict[str, object]
        forks: dict[str, object]
        access: dict[str, object]
        me: str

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

    class SandboxPush(TypedDict):
        """Which git commands that reach GitHub the agent's sandbox stops, and whether there's a way past it.

        It's sandbox_push's answer: which of REMOTE_CMDS the sandbox stops, in their order, and whether a command
        may be run outside it (allowUnsandboxedCommands isn't false).
        """

        stopped: list[str]
        way_out: bool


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
            "and merge it (`gh pr merge --merge`) once its checks pass"
            if chosen["thread"] and chosen["main"]
            else f"and merge it (`gh pr merge --merge`) once its checks pass if it went into its chat's branch; {main}"
            if chosen["thread"]
            else "and merge it (`gh pr merge --merge`) once its checks pass if it went into the default branch; leave one "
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
        "A task's to-do list is the work itself, so testing it, committing, pushing, opening or merging a PR, "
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
        f"Work on this task's own branch (if you aren't on it yet, make it from {start}; or a work copy), and commit "
        f"each piece as you finish it,{tests} its message saying what that piece does. "
    )


def say_how_to_commit(lv: str | None, due: Due) -> str:
    """Tell the agent how to save a task's work in git, up to who merges it.

    It's worded for this level, by the rules on in the repo (due), and merge_words says who merges: the level's
    own line (OPENS), else the person opens the PR.
    """
    return (
        _own_branch(
            "the latest default branch, not from another task's branch: `git fetch`, then `git switch -c <task> "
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
    "A task's to-do list is the work itself, so testing it, committing, merging, deploying it and installing a build "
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
        f"Commit each piece on the task's branch as you finish it{tests}"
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
        "the default branch, not from another task's branch: `git switch -c <task> <default branch>`", due
    ).rstrip()


# in the data folder: {"projects": [keys]}, the person's projects whose repo is on their Shabash team's repo list, kept
# each time the Team page reads that list (srv_account.get_team), so a hook needs no call to the server
TEAM_REPOS = "team-repos.json"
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


def bring_in(cfg: object = None) -> str:
    """Return how the default branch comes into a task's branch: by a merge, or by a rebase if chosen.

    It's the person's choice in Workflow → Push (kinds.BRING_IN_CHOICES): "merge" unless they picked "rebase".
    cfg is as flags.read_settings reads it, else read now.
    """

    got = flags.read_settings() if cfg is None else cfg
    v = got.get("bring_in") if isinstance(got, dict) else None  # no settings yet: the default
    return v if v in kinds.BRING_IN_CHOICES else "merge"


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


def team_project(p: Mapping[str, object], known: KnownKinds | None = None) -> bool:
    """Whether a project's repo is a team's, rather than the person's own.

    It's repo_kind's answer (known: known_kinds, read once for many projects).
    """
    return repo_kind(p, known)[0]


def mark_teams(projects: Iterable[Project]) -> None:
    """Mark each project with whether its repo is a team's, for the page to show.

    It sets each one's team_repo, worked out as it's asked and never kept in data.json, since a press in
    Settings changes it.
    """
    known = known_kinds()
    for p in projects:
        p["team_repo"] = team_project(p, known)


def repo_kind(p: Mapping[str, object], known: KnownKinds | None = None) -> tuple[bool, RepoWhy, str]:
    """Return whether a repo is a team's, what that comes from, and the repo it's a fork of.

    That's (team, why, the repo it's a fork of or ""): the kind the person pressed in Settings for the project's
    folders (repochoices.kind_set: "you"), else the kind Shabash works out (worked_kind). docs/SETTINGS.md §4.4.
    """
    import repochoices  # lazy: start-up

    k = known_kinds() if known is None else known
    pressed = repochoices.kind_set(k["pressed"], p.get("paths"))
    return (pressed == "team", "you", "") if pressed else worked_kind(p, k)


def kind_known(p: Mapping[str, object], why: RepoWhy) -> bool:
    """Whether Shabash really knows a repo is a team's or the person's own, rather than assuming it.

    why is repo_kind's. "alone" with nobody's commits read (build.py's team is None) is only what Shabash takes
    a repo for until it knows.
    """
    return why != "alone" or isinstance(p.get("team"), dict)


def worked_kind(p: Mapping[str, object], known: KnownKinds | None = None) -> tuple[bool, RepoWhy, str]:
    """Work out from a repo's own facts whether it's a team's, when the person hasn't said.

    It's repo_kind's answer, the first of these that applies: on the person's Shabash team's repo list
    (team_projects: "list"), a fork as GitHub last said (gh-forks.json, kept for a ticked folder: "fork"), who
    GitHub says has access to it (gh-access.json, ghrepo_read.access_people, you left out by your login:
    "access" when someone else does, "only_you" when no one does), and only where GitHub hasn't said, others
    commit to its default branch (build.py's team.others: "others"); else the person's own ("alone").

    Access decides over commits: a tool that commits under a name of its own (Claude, T3 Code) is never a teammate.
    """
    k = known_kinds() if known is None else known
    if p.get("key") in k["listed"]:
        return True, "list", ""
    for path in ensure_list(p.get("paths")):
        got = k["forks"].get(os.path.realpath(path)) if isinstance(path, str) else None
        parent = got[2].get("parent") if isinstance(got, list) and len(got) == 3 and isinstance(got[2], dict) else None
        if isinstance(parent, str) and parent:
            return True, "fork", parent
    said = [
        got[2]
        for path in ensure_list(p.get("paths"))
        if isinstance(path, str)
        and isinstance(got := k["access"].get(os.path.realpath(path)), list)
        and len(got) == 3
        and isinstance(got[2], list)
    ]
    if said and k["me"]:  # GitHub said who has access to one of its folders: someone else there makes it a team's
        import gates  # lazy: start-up

        others = [gates.others_with_access([x for x in people if isinstance(x, str)], k["me"]) for people in said]
        return (True, "access", "") if any(others) else (False, "only_you", "")
    team = p.get("team")
    return (True, "others", "") if isinstance(team, dict) and team.get("others") else (False, "alone", "")


def known_kinds() -> KnownKinds:
    """Read everything that tells a team's repo from the person's own, each file once.

    It's what repo_kind reads: the team list, the person's presses, and what GitHub said of each repo (whether
    it's a fork, who has access).
    """
    import ghrepo, repochoices  # lazy: start-up

    def kept(name: str) -> dict[str, object]:
        try:
            d = flags.own_json(os.path.join(flags.find_data_home(), name))
        except (OSError, ValueError):  # never asked, or a file that doesn't parse: nothing GitHub said known
            return {}
        return d if isinstance(d, dict) else {}

    return {
        "listed": team_projects(),
        "pressed": repochoices.saved_all(),
        "forks": kept(ghrepo.FORKS_FILE),
        "access": kept(ghrepo.ACCESS_FILE),
        "me": str(kept("gh-user.json").get("login") or ""),
    }


def team_projects() -> set[str]:
    """List the person's projects that are on their team's repo list, by key.

    The list is as the Team page last read it (TEAM_REPOS); none when it never has, or the file doesn't read.
    """

    try:
        d = flags.own_json(os.path.join(flags.find_data_home(), TEAM_REPOS))
    except (OSError, ValueError):  # never read, or a file that doesn't parse: no team repos known
        return set()
    keys = d.get("projects") if isinstance(d, dict) else None
    return {k for k in keys if isinstance(k, str)} if isinstance(keys, list) else set()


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
        "merge a thread's PR into its chat's branch yourself (`gh pr merge --merge`) once every step of its list is "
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
    lv = pick_stricter_level(perm_level(read_git_permissions(root)), want)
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
    return bool(read_git_permissions(root).get("merge"))


# a command for each step, checked against the rules the way Claude Code would check Claude's
PROBES = {
    "commit": ["git commit -m wip"],
    "push": ["git push -u origin HEAD"],
    "pr": ["gh pr create --fill"],
    # merging the task's own PR, on a repo no one else commits to (work_only)
    "merge": ["gh pr merge --merge"],
    # bringing the default branch's new commits into a task's branch (keep_current)
    "pull": ["git fetch origin", "git merge origin/main"],
}
MANAGED = "/Library/Application Support/ClaudeCode/managed-settings.json"


def find_data_home() -> str:
    return base.data_home("__compiled__" in globals())


def _config() -> dict[str, object]:
    """Return the person's Shabash settings, or an empty record when there are none yet.

    They're as parsed (flags.read_settings: read again only when the file changed; every row of the list asks).

    Never changed by a caller: it's the kept object.
    """

    d = flags.read_settings(find_data_home())
    return d if isinstance(d, dict) else {}


def _claude_dir(cfg: Mapping[str, object]) -> str:
    """Return Claude Code's folder: the one chosen in Setup, else the usual one in the person's home.

    The chosen one is shabash.config.json's claude_dir, where that's a folder, and the usual one ~/.claude, as
    common.claude_dir finds it.
    """
    d = cfg.get("claude_dir")
    return (
        os.path.realpath(os.path.expanduser(d))
        if isinstance(d, str) and d and reads.is_folder(os.path.expanduser(d), "git-guidance")
        else os.path.expanduser("~/.claude")
    )


def _files(root: str | None) -> list[str]:
    """List the settings files Claude Code reads for a repo, the ones that win last.

    They're most specific last (managed is IT's and wins over all). The list is empty before Setup's Add these
    (consent "hooks"), and while Claude Code isn't ticked (flags.picked_agents): its settings aren't opened
    then, and say nothing of what another agent may do.
    """

    cfg = _config()
    c = cfg.get("consent")
    if not (isinstance(c, dict) and c.get("hooks") is True and "claude" in flags.picked_agents(cfg)):
        return []
    out = [os.path.join(_claude_dir(cfg), "settings.json")]
    if root and flags.is_folder_ticked(root, "git-guidance"):
        out += [os.path.join(root, ".claude", "settings.json"), os.path.join(root, ".claude", "settings.local.json")]
    d = reads.at(MANAGED[:-5] + ".d", "git-guidance")
    try:
        names = d.listdir()
        d.listed()  # listed here; each file it holds is recorded as it's read (_read)
        out += sorted(os.path.join(d.path, f) for f in names if f.endswith(".json"))
    except OSError:
        d.looked()  # no managed-settings.d: nothing more to read
    return out + [MANAGED]


def _read(p: str) -> dict[str, object]:
    # a settings file missing or broken: no rules from it, as in Claude Code
    return reads.at(p, "git-guidance").read_dict() or {}


def _matches(rule: str, cmd: str) -> bool:
    """Whether one of Claude Code's permission rules covers a command.

    The rule is Bash, Bash(*), Bash(git push:*), Bash(git push *) or Bash(git push).

    A rule naming a command exactly counts for that command with any arguments: read the way a person who wrote "deny
    git push" meant it.
    """
    m = re.fullmatch(r"\s*Bash\s*(?:\((.*)\))?\s*", rule, re.S)
    if not m:
        return False
    pat = (m.group(1) or "*").strip()
    if pat.endswith(":*"):
        pat = pat[:-2].rstrip() + " *"
    if pat in ("*", ""):
        return True
    if "*" in pat:
        return fnmatch.fnmatchcase(cmd, pat) or fnmatch.fnmatchcase(cmd, pat.rstrip(" *"))
    return cmd == pat or cmd.startswith(pat + " ")


def _perms_now(root: str | None) -> dict[str, bool]:
    allow: list[str]
    deny: list[str]
    allow, deny, mode = [], [], None
    for p in _files(root):
        perms = _read(p).get("permissions")
        if not isinstance(perms, dict):
            continue
        for key, lst in (("allow", allow), ("deny", deny)):
            lst += [str(x) for x in ensure_list(perms.get(key))]
        said = perms.get("defaultMode")
        if isinstance(said, str):
            mode = said  # the most specific file's

    def may(step: str) -> bool:
        cmds = PROBES[step]
        if any(_matches(r, c) for r in deny for c in cmds):
            return False
        # dontAsk: whatever isn't allowed is refused without asking
        if mode == "dontAsk" and not all(any(_matches(r, c) for r in allow) for c in cmds):
            return False
        return True

    return {k: may(k) for k in PROBES}


def _sig(root: str | None) -> list[list[str | int]]:
    """Return a stamp of the settings files for a repo, which changes whenever one of them does.

    It's each settings file Claude Code reads for this repo, with its time, size and inode: what a repo's answer
    is kept by, so a file changed, added or removed is a new answer at once, and nothing is asked again because
    time passed.

    Lists, so the key reads back from git-allowed.json as it was written.
    """
    return _stamps(_files(root))


def _stamps(paths: list[str]) -> list[list[str | int]]:
    """List each file with its time, size and inode, so a later change to any of them shows.

    A file that isn't there is [p, 0, 0, 0] (_sig).
    """
    out: list[list[str | int]] = []
    for p in paths:
        try:
            s = reads.read_stat(p, "git-guidance")  # its stamp only, to know when to read it again
            out.append([p, s.st_mtime_ns, s.st_size, s.st_ino])
        except OSError:
            out.append([p, 0, 0, 0])  # a file that isn't there, so its appearing changes the key
    return out


def _cache_file() -> str:
    return os.path.join(find_data_home(), "git-allowed.json")


def _cache_load() -> dict[str, object]:
    """Return the kept answers about git in each repo, or an empty record when there are none.

    They're git-allowed.json's in the data folder, a copy the caller may change, parsed again only when the file
    changed (flags.own_json: every row of the list asks).
    """

    try:
        d = flags.own_json(_cache_file())
    except (OSError, ValueError):  # no cache yet, or a broken one: asked afresh
        return {}
    return dict(d) if isinstance(d, dict) else {}


def _kept_at(v: object) -> float:
    """Return when a kept answer was asked, or 0 for one that doesn't say.

    It's the answer's "at", for keeping the newest.
    """
    t = find_value_at(v, "at")
    return t if isinstance(t, (int, float)) else 0


def _cache_save(d: dict[str, object]) -> None:
    try:
        if len(d) > 200:
            # not a shortcut: the cache's cap, the newest answers kept; one dropped is only asked again
            d = dict(sorted(d.items(), key=lambda kv: -_kept_at(kv[1]))[:100])
        own.replace_through_temp(_cache_file(), json.dumps(d), 0o600, exact_mode=True)
    except OSError:  # the cache is a courtesy: the answer is still returned
        log_failure("gitwho.keep_cache")


def read_git_permissions(root: str | None, cache: bool = True) -> dict[str, bool]:
    """Return which git steps Claude Code's settings would let the agent do in a repo.

    The answer is {commit, push, pr, merge, pull}, each True when allowed or asked, and False when denied or
    impossible.
    """
    root = os.path.realpath(root) if root else ""
    key, sig = "perms:" + root, _sig(root or None)
    if cache:
        c = _cache_load().get(key)
        kept = find_value_at(c, "p")
        if (
            isinstance(c, dict)
            and c.get("sig") == sig
            and isinstance(kept, dict)
            and set(kept) == set(PROBES)  # an answer kept before a step was added is asked afresh
        ):
            return {str(k): bool(v) for k, v in kept.items()}  # its own copy: the kept file's is shared by every row
    p = _perms_now(root or None)
    if cache:
        d = _cache_load()
        d[key] = {"at": time.time(), "sig": sig, "p": p}
        _cache_save(d)
    return p


# the git commands that reach the remote and so read the SSH key, each a probe checked against the sandbox's
# excludedCommands the way a permission rule is (_matches)
REMOTE_CMDS = {"push": "git push -u origin HEAD", "fetch": "git fetch origin", "pull": "git pull"}


def _hides_ssh(path: object) -> bool:
    """Whether an entry in the sandbox's deny list keeps git from the person's SSH key.

    It does for ~/.ssh, a folder above it, or anything in it (a key file, ~/.ssh/**).

    A glob counts from the folder before its first *. A relative entry is placed by nothing a hook can see, so it
    counts for nothing.
    """
    if not isinstance(path, str) or not path.strip():
        return False
    head = os.path.expanduser(path.strip().split("*", 1)[0].rstrip(os.sep) or os.sep)
    if not os.path.isabs(head):
        return False
    ssh = os.path.realpath(os.path.expanduser("~/.ssh"))
    p = os.path.realpath(head)
    return ssh == p or ssh.startswith(p.rstrip(os.sep) + os.sep) or p.startswith(ssh + os.sep)


def _over_ssh(root: str, push: bool) -> bool:
    """Whether git reaches the repo's main remote over SSH, for a push or for a fetch.

    The remote is origin, by its address (git@host:owner/repo or ssh://): for a push its push URL, which a
    pushurl or pushInsteadOf can make differ, and for a fetch or pull its fetch URL.

    A git too slow to say raises TimeoutExpired: that's no answer, and the caller keeps answers for days
    (sandbox_push).
    """

    try:
        way = ["--push"] if push else []
        argv = [programpaths.require_program("git"), "-C", root, "remote", "get-url", *way, "origin"]
        url = programruns.run_process(argv, "git-guidance", capture_output=True, text=True, timeout=2).stdout.strip()
    except (OSError, TypeError):  # no git, or no folder: no remote to read
        return False
    return bool(re.match(r"(ssh://|[\w.-]+@[\w.-]+:)", url))


def _git_config(root: str) -> str | None:
    """Return the config file where git keeps a checkout's remotes, or None when there's none to find.

    It's .git/config, or for a worktree (.git a file naming its folder) the main checkout's, through that
    folder's commondir.
    """
    try:
        if reads.is_folder(os.path.join(root, ".git"), "git-guidance"):
            return os.path.join(root, ".git", "config")
        with reads.at(root, "git-guidance").open_text(".git") as fh:
            line = fh.read().strip()
        if not line.startswith("gitdir:"):
            return None
        gitdir = os.path.join(root, line[len("gitdir:") :].strip())
        with reads.at(gitdir, "git-guidance").open_text("commondir") as fh:
            return os.path.normpath(os.path.join(gitdir, fh.read().strip(), "config"))
    except OSError:  # no .git, or a worktree's folder gone
        return None


def _sandbox_push_now(root: str) -> SandboxPush | None:
    sandboxed: bool | None = None
    way_out = True  # Claude Code's default: a command may be run outside the sandbox, through the permission check
    hidden = False
    excluded: list[str] = []
    for p in _files(root):
        sb = _read(p).get("sandbox")
        if not isinstance(sb, dict):
            continue
        if isinstance(sb.get("enabled"), bool):
            sandboxed = sb["enabled"]  # the most specific file's
        if isinstance(sb.get("allowUnsandboxedCommands"), bool):
            way_out = sb["allowUnsandboxedCommands"]  # likewise
        creds = sb.get("credentials")
        for f in ensure_list(creds.get("files") if isinstance(creds, dict) else None):
            if isinstance(f, dict) and f.get("mode") == "deny" and _hides_ssh(f.get("path")):
                hidden = True
        excluded += [str(x).strip() for x in ensure_list(sb.get("excludedCommands")) if str(x).strip()]
    if not (sandboxed and hidden):
        return None
    # a command the person excluded runs outside the sandbox and reads the key; one that reaches the remote over
    # https needs no key. Only the others are stopped.
    ssh = {p: _over_ssh(root, p) for p in (True, False)}
    stopped = [
        n
        for n, cmd in REMOTE_CMDS.items()
        if ssh[n == "push"] and not any(_matches(f"Bash({pat})", cmd) for pat in excluded)
    ]
    if not stopped:
        return None
    return {"stopped": stopped, "way_out": way_out}


def sandbox_push(root: str | None) -> SandboxPush | None:
    """Return which git commands Claude Code's sandbox stops in a repo, or None when it stops none.

    The commands are git push, fetch and pull, and the answer says whether one may be run outside the sandbox.
    One is stopped with the sandbox on, the SSH key hidden from it, the command not excluded from it, and origin
    reached over SSH for it. None too when it isn't known: a folder the person didn't tick, or a git too slow to
    say.

    Read from the settings files read_git_permissions reads (_files), so nothing is read before Setup's Add these;
    kept by those files' and the git config's stamps, and at most levers.PUSH_SANDBOX_KEPT_DAYS (a pushInsteadOf in
    the person's own git config changes nothing here).
    """

    if not root:
        return None
    root = os.path.realpath(root)
    if not flags.is_folder_ticked(root, "git-guidance"):
        return None  # a folder the person didn't tick: nothing in it is read, and no git runs there
    if not _files(root):
        return (
            None  # Claude Code's settings aren't read, so its sandbox isn't known: the repo's git config isn't either
        )
    # the settings files' stamps, and the git config's: a remote changed or added is a new answer at once
    key, sig = "push-sandbox:" + root, _sig(root) + _stamps([_git_config(root) or ""])
    c = _cache_load().get(key)
    if (
        isinstance(c, dict)
        and c.get("sig") == sig
        and time.time() - _kept_at(c) < levers.PUSH_SANDBOX_KEPT_DAYS * 86_400
    ):
        v = c.get("v")
        if v is None:
            return None
        if isinstance(v, dict) and isinstance(v.get("way_out"), bool) and isinstance(v.get("stopped"), list):
            return {"stopped": [str(x) for x in v["stopped"]], "way_out": v["way_out"]}
    try:
        got = _sandbox_push_now(root)
    except subprocess.TimeoutExpired:  # git didn't say how origin is reached: asked again next time
        return None
    d = _cache_load()
    d[key] = {"at": time.time(), "sig": sig, "v": got}
    _cache_save(d)
    return got


def perm_level(p: Mapping[str, bool]) -> GitLevel:
    if not p.get("commit"):
        return "hand"
    if not p.get("push"):
        return "local"
    if not p.get("pr"):
        return "push"
    return "pr"


def pick_stricter_level(a: GitLevel, b: GitLevel) -> GitLevel:
    return a if LEVELS.index(a) <= LEVELS.index(b) else b


# --- the checkout: whether Claude may make a branch where it is, or needs its own worktree ----------------------------


# Whether a chat may work in a repo's own folder, or needs a copy of its own. Asked of the branch the folder is
# holding, never of who was seen there lately: switching the folder's branch is wrong exactly when that branch
# belongs to work that isn't finished, whether or not anyone is at the keyboard: a chat quit without a clean end
# holds nothing, and a chat idle on a merged branch holds nothing either, so spent copies don't pile up. folder_state
# covers every case; a case added without an answer fails
# tests/test_gitwho.py.
FOLDER_STATES = kinds.FOLDER_STATES


def folder_state(
    top: str, sid: str | None, default: str | None = None, finished: Callable[[str], bool] | None = None
) -> FolderState:
    """Return whether a checkout is free for a session's work, or taken by another session's.

    It's the one of FOLDER_STATES the checkout at top is in for the chat sid. Reads the branch from git's own
    files (gitplace, no process) and the branch's thread from Shabash's own, which the hooks already open.

    finished(tid) -> bool says whether a thread's work is done. The caller passes it because knowing that means
    reading to-do lists, and checklist reads the repo's rules, which read this module: gitwho asks the question
    and whoever knows about lists answers it. Without it, a folder another chat's thread holds reads as taken,
    which is the safe answer (never remove the hold on someone else's work on a guess).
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
    on = {t: v["session"] for t, v in threadstore.on_branch(find_data_home(), branch).items() if "session" in v}
    if not on:
        return "free-no-thread"  # nobody's thread holds it
    # several chats' threads can be on one branch: one other chat's unfinished one is enough to keep the folder
    if any(not (finished and finished(t)) for t, chat in on.items() if chat != sid):
        return "taken"
    # this chat's own thread: switching under itself is fine
    return "free-mine" if sid in on.values() else "free-finished"


def folder_taken(
    top: str, sid: str | None, default: str | None = None, finished: Callable[[str], bool] | None = None
) -> bool:
    """Whether this checkout holds another chat's unfinished work, so a chat here needs a copy of its own."""
    return folder_state(top, sid, default, finished) == "taken"


def read_checkout_state(
    cwd: str | None, sid: str | None = None, finished: Callable[[str], bool] | None = None
) -> GitCheckout | None:
    """Return the checkout a folder is in, whether another session uses it, and its uncommitted changes.

    The answer is {top, busy, dirty, edited}: the checkout cwd is in, whether it holds another chat's unfinished
    work (folder_state), how many files in it have uncommitted changes and how many of those git tracks (both
    None when git didn't answer in time: has_unseen_changes). When git is too slow even to name the checkout,
    there's no top, busy is False and both counts are None. None outside git, and for a folder the person didn't
    tick. Cached a minute.

    finished(tid) -> bool: see folder_state. The hooks pass checklist's; nothing else needs to.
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
    c = _cache_load().get(key)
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
        "busy": folder_taken(top, sid, finished=finished),
        "dirty": None if changed is None else len(changed),
        # `??` marks a file git doesn't track
        "edited": None if changed is None else len([x for x in changed if not x.startswith("??")]),
    }
    d = _cache_load()
    d[key] = {"at": time.time(), "v": v}
    _cache_save(d)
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
