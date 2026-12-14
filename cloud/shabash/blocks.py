"""The blocks a person adds for a repo, each one of Shabash's refusals of a step of the work.

Each refuses a commit, push, PR or merge, but plan-approval, which refuses an edit until the person approves the plan. Every block is off for every repo until the person adds it there, in
Workflow: there are no default blocks. A team's, in the repo's own .shabash/blocks.json, are off too until the
person presses Use these there; from then on they follow that file as the team changes it on the default branch
(teamblocks.py, repochoices.py).

Whether a block's refusal or words are on in a repo is rulebook.py's to say (Due.rule), from the repo's choices.

  IDS              every block, in the order the Workflow tab lists them, by the step it holds (STEPS)
  who_of(c)        how far the person lets their agent take git in a repo, from its choices, once they added its
                   who-does-git block, else None: nothing is held for it
  agent_merges(c, into_main)  whether the agent merges a PR of that kind in a repo, from its choices
  LEVEL            the git level (kinds.GIT_LEVELS) each of that block's values lets the agent reach
  both_allow(a, b) the who-does-git value that allows only the git steps both a and b do: the stricter
  merges_main(cs)  whether the notes tell the agent to merge into the default branch, from the repo's choices
  merges_feature(cs)  the same for a PR into the feature branch (a chat's)
  no_merge(c)      the merge the agent is told not to make where nothing says how far it takes git
  person_merges(c)  whether at least one kind of merge is the person's in a repo
  stricter_git_who(a, b)  the who-does-git value two clones of one repo hold by
  merge_pick_for_clones(a, b, into_main)  the who-merges pick two clones of one repo hold by

Who merges is the person's pick for the repo, not a block: merge_feature and merge_main beside `blocks`,
each "agent" or "you". A merge that's theirs is refused (mergestage.py), and so is a push onto the default branch where
that merge is theirs, and one of a thread's branch onto its chat's where they picked You (pushgate.py). One
that's the agent's still waits for every block here that holds it. Where nothing is picked, MERGE_DEFAULT says whose:
the agent's into the feature branch, the person's into main, the same in Setup, the
Workflow tab, the hooks and the cloud.

Kept as `blocks: [id, ...]`, and the who-does-git block's value as `git_who`, beside each repo's checks in ~/.shabash/repo-choices.json (repochoices.set_blocks), which
only the person changes (before_tool refuses Claude's edit of it). Each refusal and the block it's under:

  plan-approval        an edit of a file git tracks in a recorded fix or change before the person approved its latest
                       saved plan (before_tool._plan_first; the helper's approve_plan, after a message of theirs)
  commit-checks        a commit before the repo's checks pass since the last edit (commitchecks.held, for
                       the agents in its READS)
  no-keys              a commit adding a line shaped like a key (keygate.py)
  no-shortcuts         a commit adding a known shortcut (qualitygate.py)
  own-branch           a commit outside its thread's one branch, an agent's on the default branch (threadgate.py)
  no-force-push        a force-push, or a rebase of a branch already on GitHub (historygate.py)
  merge-or-rebase      a rebase or merge against the person's Merge or Rebase (historygate._against_choice)
  who-does-git         a git step past how far the person lets their agent take git in the repo (its value, git_who:
                       commit, push or pr; whogate.py), an agent's push or PR (threadgate._agent), and a merge or
                       push into the default branch, unless its value is pr and the person picked their agent for it,
                       or it's "all", an older saved value or the team's (agent_merges, mergestage.py, pushgate.py)
  right-base           a PR whose base isn't its task's route (threadgate._pr)
  pr-size              a PR past the team's size with no reason (sizegate.py)
  review-first         gh pr ready or merge before the PR's review (mergegate._unreviewed_hold; Claude Code)
  checks-before-merge  gh pr merge before the PR's checks pass, gh pr ready with one failed, a merge with --admin,
                       and a merge, mark-ready or PR opened around gh (mergegate.py, mergeroutes.py); such a merge
                       is also refused under each other block here that holds a merge (before_tool._routes_held)
  thread-order         a thread's PR before its list is finished or before the threads before it, and a chat's branch
                       into the default branch before its threads (mergestage.py, chatmerge_gate.py)
  teammate-approves    a team's PR into the default branch before a teammate approves its latest commit
                       (mergestage._person)
  main-checks          a merge into the default branch before the repo's checks before one pass (commitchecks.merge_held,
                       for the same agents)

Standard library only: the hooks and the engine each carry a copy (mac/build.sh)."""

from __future__ import annotations

from typing import TYPE_CHECKING, Dict, Iterable, Mapping

if TYPE_CHECKING:
    from kinds import GitLevel, GitWhoChoice, MergeWhoChoice
    from records_settings import RepoChoicesRepo

# by the step each holds, in the Workflow tab's order
STEPS = (
    ("plan", ("plan-approval",)),
    ("commit", ("commit-checks", "no-keys", "no-shortcuts", "own-branch")),
    ("push", ("no-force-push", "merge-or-rebase", "who-does-git")),
    ("pr", ("right-base", "pr-size", "review-first")),
    ("merge", ("checks-before-merge", "thread-order", "teammate-approves", "main-checks")),
)
IDS = tuple(b for _, ids in STEPS for b in ids)
# those that hold by the Mac's thread record (threadgate.py, mergestage's thread and chat holds), which the cloud doesn't
# have (rulebook.CLOUD): never sent to it (cloudchoices.choices_body), so one added there holds nothing and asks nothing,
# not even a read of the PR that can't be made
NOT_IN_CLOUD = ("plan-approval", "own-branch", "right-base", "thread-order")
# those a merge's stage holds by (mergestage.py), each read for the merge's repo, beside who merges (person_merges)
MERGE_STAGE = ("thread-order", "teammate-approves", "main-checks")
# the level each value of the who-does-git block lets the agent reach, its keys kinds.GIT_WHO_CHOICES in order
LEVEL: Dict[str, GitLevel] = {"commit": "local", "push": "push", "pr": "pr", "all": "pr"}
# the block's value until the person picks one: their agent opens PRs and leaves a merge into the default branch to them
GIT_WHO_DEFAULT: "GitWhoChoice" = "pr"
# who merges each kind of PR where nothing is picked: the agent into the feature branch,
# the person into main. Setup starts from it (repochoices.MERGES_START), and the page (workflow.js) and the cloud
# (cloud_hook.mjs) have copies (tests/test_merge_default.py holds them equal)
MERGE_DEFAULT: Dict[str, "MergeWhoChoice"] = {"merge_feature": "agent", "merge_main": "you"}
# the blocks on exactly where the repo has commands saved for them (Checks to run first is the commands
# alone, typed for on and emptied for off), each by the repochoices key its commands are under
BY_COMMANDS: Dict[str, str] = {"commit-checks": "checks", "main-checks": "checks_main"}


def who_of(c: Mapping[str, object]) -> str | None:
    """Return the value of a repo's who-does-git block, or None where it isn't added.

    The who-does-git block's value in a repo's choices (repochoices.get_choices), or None where the block isn't added."""
    added = c.get("blocks")
    if not isinstance(added, list) or "who-does-git" not in added:
        return None
    who = c.get("git_who")
    return who if isinstance(who, str) and who in LEVEL else GIT_WHO_DEFAULT


def both_allow(a: "GitWhoChoice", b: "GitWhoChoice") -> "GitWhoChoice":
    """Return the who-does-git value that allows only what both values allow.

    The who-does-git value that allows the git steps both a and b allow, and no other: a person's and their team's,
    or two clones' of one repo. LEVEL's order, where each allows what the ones before it do."""
    order = list(LEVEL)
    return a if order.index(a) <= order.index(b) else b


def merges_main(each: Iterable[Mapping[str, object]]) -> bool:
    """Whether the notes tell the agent to merge a PR into the default branch itself.

    Whether the notes tell the agent to merge a PR into the default branch itself once its checks pass, from the
    choices of each folder of the repo (repochoices.get_choices): yes unless in one that merge is the person's (agent_merges)
    or a teammate approves it first (teammate-approves; mergestage.py)."""
    return not any(not agent_merges(c, into_main=True) or _added(c, "teammate-approves") for c in each)


def merges_feature(each: Iterable[Mapping[str, object]]) -> bool:
    """Whether the notes tell the agent to merge a PR into the feature branch itself.

    merges_main for a PR into the feature branch: yes unless in one folder that merge is the person's."""
    return all(agent_merges(c, into_main=False) for c in each)


def agent_merges(c: Mapping[str, object], into_main: bool) -> bool:
    """Whether a merge in a repo with these choices is the person's agent's to make.

    Whether a merge is the person's agent's in a repo with these choices (repochoices.get_choices), not the person's: one
    into the default branch (into_main), or one into the feature branch. The one answer the holds, the notes, Work's
    rows, the cloud's copy and the Workflow tab (wfMerger) follow. The person's where who-does-git stops before PRs;
    else as they picked (merge_main, merge_feature); and where they haven't, MERGE_DEFAULT's, but for who-does-git's
    "all" (an older saved value, or a team's file, which has no who merges of its own), which gives the agent both."""
    who = who_of(c)
    if who is not None and LEVEL[who] != "pr":
        return False
    key = "merge_main" if into_main else "merge_feature"
    picked = c.get(key)
    if picked is not None:
        return picked == "agent"
    return who == "all" or MERGE_DEFAULT[key] == "agent"


def person_merges(c: Mapping[str, object]) -> bool:
    """Whether at least one kind of merge is the person's in a repo with these choices.

    Whether at least one kind of merge is the person's in a repo with these choices (agent_merges)."""
    return not (agent_merges(c, into_main=True) and agent_merges(c, into_main=False))


def stricter_git_who(a: RepoChoicesRepo, b: RepoChoicesRepo) -> GitWhoChoice:
    """Return the who-does-git value two clones of one repo hold by.

    The who-does-git value two clones of one repo hold by: the stricter where both added the block, else the value of
    the one that did, since the other's holds nothing."""
    if "who-does-git" not in b["blocks"]:
        return a["git_who"]
    return both_allow(a["git_who"], b["git_who"]) if "who-does-git" in a["blocks"] else b["git_who"]


def merge_pick_for_clones(a: RepoChoicesRepo, b: RepoChoicesRepo, into_main: bool) -> MergeWhoChoice | None:
    """Return the merge pick for one kind of PR in a repo with two clones.

    The pick for a PR of one kind in a repo with two clones, so agent_merges and pushgate.py (which holds a
    feature branch only on a picked You, and main wherever merging into it is the person's) answer in the cloud as on
    the Mac: You where it's picked in either; Your agent where both leave it to the agent; into main, else You, since
    one clone's who-does-git of every git step would otherwise stand for the other's MERGE_DEFAULT; into the
    feature branch, else nobody's pick, and the stricter who-does-git of the two (stricter_git_who) keeps the merge the
    person's (MERGE_DEFAULT leaves that one to the agent, so only a who-does-git below PRs holds it)."""
    if "you" in ((a["merge_main"], b["merge_main"]) if into_main else (a["merge_feature"], b["merge_feature"])):
        return "you"
    if all(agent_merges(c, into_main) for c in (a, b)):
        return "agent"
    return "you" if into_main else None


def no_merge(c: Mapping[str, object]) -> str:
    """Return the merge the agent is told not to make where nothing sets its git level.

    The merge the agent is told not to make in a repo with these choices where nothing says how far it takes git
    (choices.told_level is None): "merge", any one, but a kind the person saved as their agent's isn't forbidden (one into
    the default branch a teammate approves first still is, as merges_main has it); "" with both its to make. It only takes words away: nothing here tells the agent to merge.
    Each kind is the agent's or the person's as agent_merges has it, the one answer the holds and the Workflow tab
    follow."""
    feature = merges_feature([c])
    main = merges_main([c])
    if feature and main:
        return ""
    if feature:
        return "merge into the default branch"
    return "merge into the chat's feature branch" if main else "merge"


def _added(c: Mapping[str, object], block: str) -> bool:
    """Whether a block is among the blocks a repo's choices add.

    Whether block is among the blocks a repo's choices (repochoices.get_choices) add."""
    added = c.get("blocks")
    return isinstance(added, list) and block in added
