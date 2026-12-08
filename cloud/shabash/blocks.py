"""The blocks a person adds for a repo, each one of Shabash's refusals of a commit, push, PR or merge (Robin, 3 Dec:
every block is off for every repo until the person adds it there, in Repos → Workflow; there are no default blocks).
A team's, in the repo's own .shabash/blocks.json, are off too until the person presses Use these there (Robin, 7 Dec);
from then on they follow that file as the team changes it on the default branch (teamblocks.py, repochoices.py).

  on(folder, id)   whether the block is added for the repo folder is in (repotop.choices: its main checkout's
                   choices, whichever checkout of it the step runs in), read by the hook before a tool runs and each
                   gate it runs
  IDS              every block, in the order the Workflow tab lists them, by the step it holds (STEPS)
  git_who(folder)  how far the person lets their agent take git in the repo folder is in, once they added its
                   who-does-git block (who_of), else None: nothing is held for it
  LEVEL            the git level (kinds.GIT_LEVELS) each of that block's values lets the agent reach
  both_allow(a, b) the who-does-git value that allows only the git steps both a and b do: the stricter
  merges_main(cs)  whether the notes tell the agent to merge into the default branch, from the repo's choices

Kept as `blocks: [id, ...]`, and the who-does-git block's value as `git_who`, beside each repo's checks in ~/.shabash/repo-choices.json (repochoices.set_blocks), which
only the person changes (before_tool refuses Claude's edit of it). Each refusal and the block it's under:

  commit-checks        a commit before the repo's checks pass since the last edit (commitchecks.held, for
                       the agents in its READS)
  no-keys              a commit adding a line shaped like a key (keygate.py)
  no-shortcuts         a commit adding a known shortcut (qualitygate.py)
  own-branch           a commit outside its thread's one branch, an agent's on the default branch (threadgate.py)
  no-force-push        a force-push, or a rebase of a branch already on GitHub (historygate.py)
  merge-or-rebase      a rebase or merge against the person's Merge or Rebase (historygate._against_choice)
  who-does-git         a git step past how far the person lets their agent take git in the repo (its value, git_who:
                       commit, push, pr or all; whogate.py), an agent's push or PR (threadgate._agent), and a merge
                       into the default branch unless the value is all (mergestage.py)
  right-base           a PR whose base isn't its task's route (threadgate._pr)
  pr-size              a PR past the team's size with no reason (sizegate.py)
  review-first         gh pr ready or merge before the PR's review (mergegate._unreviewed_hold; Claude Code)
  checks-before-merge  gh pr merge before the PR's checks pass, gh pr ready with one failed, a merge with --admin,
                       and a merge, mark-ready or PR opened around gh (mergegate.py, mergeroutes.py); such a merge
                       is also refused under each other block here that holds a merge (before_tool._routes_held)
  thread-order         a thread's PR before its list is finished or before the threads before it, and a chat's branch
                       into the default branch before its threads (mergestage.py, sessiongate.py)
  teammate-approves    a team's PR into the default branch before a teammate approves its latest commit
                       (mergestage._person)
  main-checks          a merge into the default branch before the repo's checks before one pass (commitchecks.merge_held,
                       for the same agents)

Standard library only: the hooks and the engine each carry a copy (mac/build.sh)."""

from __future__ import annotations

from typing import TYPE_CHECKING, Dict, Iterable, Mapping

if TYPE_CHECKING:
    from kinds import GitLevel, GitWhoChoice

# by the step each holds, in the Workflow tab's order
STEPS = (
    ("commit", ("commit-checks", "no-keys", "no-shortcuts", "own-branch")),
    ("push", ("no-force-push", "merge-or-rebase", "who-does-git")),
    ("pr", ("right-base", "pr-size", "review-first")),
    ("merge", ("checks-before-merge", "thread-order", "teammate-approves", "main-checks")),
)
IDS = tuple(b for _, ids in STEPS for b in ids)
# those a merge's stage holds by (mergestage.py), each read for the merge's repo
MERGE_STAGE = ("who-does-git", "thread-order", "teammate-approves", "main-checks")
# the level each value of the who-does-git block lets the agent reach, its keys kinds.GIT_WHO_CHOICES in order; "all" also merges into
# the default branch (mergestage.py), which "pr" leaves for the person's review
LEVEL: Dict[str, GitLevel] = {"commit": "local", "push": "push", "pr": "pr", "all": "pr"}
# the block's value until the person picks one: their agent opens PRs and leaves a merge into the default branch to them
GIT_WHO_DEFAULT: "GitWhoChoice" = "pr"


def on(folder: object, block: str) -> bool:
    """Whether the person added block for the repo folder is in; False for a folder in no repo they ticked."""
    import repotop  # the hooks' own: only they ask

    return block in repotop.choices(str(folder or ""))["blocks"]


def who_of(c: Mapping[str, object]) -> str | None:
    """The who-does-git block's value in a repo's choices (repochoices.get), or None where the block isn't added."""
    added = c.get("blocks")
    if not isinstance(added, list) or "who-does-git" not in added:
        return None
    who = c.get("git_who")
    return who if isinstance(who, str) and who in LEVEL else GIT_WHO_DEFAULT


def both_allow(a: "GitWhoChoice", b: "GitWhoChoice") -> "GitWhoChoice":
    """The who-does-git value that allows the git steps both a and b allow, and no other: a person's and their team's,
    or two clones' of one repo. LEVEL's order, where each allows what the ones before it do."""
    order = list(LEVEL)
    return a if order.index(a) <= order.index(b) else b


def merges_main(each: Iterable[Mapping[str, object]]) -> bool:
    """Whether the agent merges a PR into the default branch itself once its checks pass, from the choices of each
    folder of the repo (repochoices.get): yes unless a folder added a block that holds that merge, who-does-git with a
    value short of all or teammate-approves (mergestage.py), since nothing stops a merge no block was added for."""
    return not any(who_of(c) not in (None, "all") or _added(c, "teammate-approves") for c in each)


def _added(c: Mapping[str, object], block: str) -> bool:
    """Whether block is among the blocks a repo's choices (repochoices.get) add."""
    added = c.get("blocks")
    return isinstance(added, list) and block in added


def git_who(folder: object) -> str | None:
    """who_of for the repo folder is in (repotop.choices), read by the hooks; None for a folder in no repo they ticked."""
    import repotop  # the hooks' own: only they ask

    return who_of(repotop.choices(str(folder or "")))
