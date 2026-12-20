"""Hold a git step that goes past how far the person lets their agent take git in a repo.

It's held at the step, so the agent can't ignore it.

How far Claude takes work in a repo is gitwho.who_level: the who-does-git block's value for the repo (commit, push or
pr, picked in Workflow: blocks.who_of), capped by what Claude Code's permissions allow. The notes said it; now a step
past it is refused, naming who takes it:

  step                                                      the least level that allows it
  git commit, merge, pull, rebase, cherry-pick, revert,     local (Claude commits)
    am, tag <name>, branch <name>, switch -c,
    checkout -b, worktree add
  git push                                                  push (Claude pushes)
  gh pr create, gh pr ready, gh pr merge                    pr (Claude opens and merges PRs)

Each step is judged by the repo it runs in: its own -C, else the last `cd` before it, else the chat's folder; what
`bash -c` runs is read too. Backing out a stopped step (`--abort`, `--quit`) goes on. A step the level allows goes on,
and with the value pr (the default) nothing is refused here (who merges each PR is mergestage's). Nothing is held in a
folder Shabash doesn't know or where the person hasn't added the who-does-git block for the repo (blocks.py; none
until added). One step passes where the person does git themselves, the one its chat's mark names: a `git commit` in a
chat Shabash opened from their Save, Restore or Start saving versions press, or a `git push` that neither forces
(forces) nor deletes (deletes) in one from their Back up press (its subagents too), only in the one turn their first
message after the agent's ask starts (openedchats.may_save: no git step unless the agent asks and the person says
yes), and only when Claude Code's record says the person sent it (turns.persons_turn). The hook knows that a message
came, not what it says: the job's words tell the agent to save only on a yes. A refusal, never a permission rule: no
setting changes (AGENTS.md rules 3 and 4). Shabash's own notes ask for no step the level refuses (agentwork tells no
agent to commit where the person does git). before_tool.held runs this for a command that names git or gh; mergeroutes
refuses a merge through the API that can't be read as `gh pr merge` where a merge is the person's, as both are under a
value short of pr (before_tool._routes_held).
"""

from __future__ import annotations

TYPE_CHECKING = False
if TYPE_CHECKING:
    from chat_place import OnGitHub
    from session_types import Event
    from typing import Iterator
    from rulebook import Said

import kinds
from gitcmd import git_args as git_args  # git's step and its folder: one reading for every hook, said here too

FORCE = ("--force", "-f", "--force-with-lease", "--force-if-includes")

ORDER = kinds.GIT_LEVELS  # how far Claude takes work, least first
GIT_STEPS = {"commit", "merge", "pull", "rebase", "cherry-pick", "revert", "am", "push"}
NAMED = {"branch", "tag"}  # a step only when it makes one: `git branch x`, `git tag v1`, never a listing
NEW_BRANCH = (("switch", ("-c", "-C", "--create")), ("checkout", ("-b", "-B")))
BACK_OUT = {"--abort", "--quit"}  # undoing a stopped merge, rebase or cherry-pick: not a step taken
WHO = {
    "hand": "the person does git in this repo themselves",
    "local": "Claude commits in this repo, and the person pushes and opens its PRs",
    "push": "Claude pushes in this repo, and the person opens its PRs",
}
# the refusal, with the step and who takes it (WHO); the cloud hook says the same (cloud_hook.mjs PAST)
PAST = (
    "Don't run `{step}`: {who}, by what they let their agent do in Shabash and what Claude Code allows. Say what's "
    "ready and what they need to run."
)


def held(e: Event, home: str, github: OnGitHub | None = None) -> Said | None:
    """Say why a command's git step is past what the person lets their agent do in that repo, or None.

    It's judged by the person's choice for the repo it runs in.
    github: whose merge a `gh pr merge` that names a repo is (mergegate._steps).
    """
    import tool_call

    cmd, cwd = tool_call.command(e), e.get("cwd")
    return _in(cmd, str(cwd), home, e, github) if cmd and cwd else None


def _in(cmd: str, cwd: str, home: str, e: Event, github: OnGitHub | None) -> Said | None:
    """Say why a git step anywhere in a command line is refused, or None.

    Each is judged where it runs (cd, -C), into what `bash -c` runs.
    """
    for words, here in commands_in(cmd, cwd):
        step, where = _step(words, here)
        why = _past(step, where, home, e, forces_or_deletes(words, here)) if step else None
        if why:
            return why
    if "merge" not in cmd and "ready" not in cmd:
        return None
    import mergegate

    for verb, folder in mergegate.placed(cmd, cwd, github):  # however they're written
        why = _past(f"gh pr {verb}", str(folder or cwd), home, e, forced=False)
        if why:
            return why
    return None


def commands_in(cmd: str, cwd: str) -> Iterator[tuple[list[str], str]]:
    """Give each simple command a command line runs, with the folder it runs in.

    Each is (its words without redirections, the folder it runs in), as stepwrites.commands_in walks it, but a `bash
    -c`'s shell, whose command is what it runs. Shared with historygate and after_tool: one way to read where a step
    runs.
    """
    import cmdwords, stepwrites

    walked = stepwrites.commands_in(cmd, cwd)
    return ((cmdwords.plain(words), here) for words, here in walked if cmdwords.shell_c(words) is None)


def last_folder(cmd: str, cwd: str) -> str:
    """Return the folder a command line's last command runs in.

    It's where a check the line ends with ran (commands_in).
    """
    return ([here for _, here in commands_in(cmd, cwd)] or [cwd])[-1]


def forces(arg: str) -> bool:
    """Whether one of a git push's arguments forces it.

    Those are --force and its kin (git takes an option cut short, --forc), a cluster of short flags with f in it
    (-uf), --mirror (which forces every ref), or a +refspec (+main).
    """
    name = arg.split("=", 1)[0]
    # not a shortcut: git reads an option cut short as the one it starts (--forc is --force), so the prefix is git's rule
    if name in FORCE or name == "--mirror" or name.startswith("--forc") and any(f.startswith(name) for f in FORCE):
        return True
    if arg.startswith("-") and not arg.startswith("--") and "f" in arg[1:]:
        return True
    return arg.startswith("+") and len(arg) > 1


def forces_or_deletes(words: list[str], here: str) -> bool:
    """Whether a git push does more than copy versions up.

    It does when its words force it (forces), or delete a branch on the remote (deletes).
    """
    got = git_args(words, here)
    return any(forces(a) or deletes(a) for a in got[0][1:]) if got else False


def deletes(arg: str) -> bool:
    """Whether one of a git push's arguments deletes a branch or tag on the remote.

    Those are --delete (or a cut-short --del, as git reads one), a cluster of short flags with d in it (-d, -ud), or a
    refspec naming no source (:main).
    """
    if arg.startswith("--"):
        return len(arg) >= 4 and "--delete".startswith(arg)
    return ("d" in arg[1:]) if arg.startswith("-") else arg.startswith(":")


def _past(step: str, where: str, home: str, e: Event, forced: bool) -> Said | None:
    """Return the refusal of a git step past what the person lets their agent do in that repo, or None.

    It's step, run in the folder where, against the who-does-git value for that repo.
    """
    import chat_place, repotop, work_level

    w = chat_place.repo_at(where, home)
    yes = repotop.due(w.folder).rule("R-who-does-git") if w else None
    lv = work_level.who_level(w.folder) if w and yes else None
    if not yes or lv not in WHO or ORDER.index(_needs(step)) <= ORDER.index(lv):
        return None  # not a folder Shabash knows, the block not added, Claude takes it all the way, or it's allowed
    if lv == "hand" and step == "git commit" and answered(e, "commit"):
        return None  # a Save or Restore chat, answering the person's reply to its ask
    if lv == "hand" and step == "git push" and not forced and answered(e, "push"):
        return None  # a Back up chat, answering the person's reply to its ask
    return yes.refuse(PAST.format(step=step, who=WHO[lv]))


def answered(e: Event, step: str) -> bool:
    """Whether this turn is the person's own reply to the session's ask to take a git step.

    The step is the one its chat asked to take (openedchats.may_save), and the message was theirs
    (turns.persons_turn): a wake-up the agent scheduled starts a turn too, and is no yes.
    """
    import agentio, openedchats, turns

    return openedchats.may_save(agentio.session_id(e), step) and turns.persons_turn(e)


def _step(words: list[str], here: str) -> tuple[str | None, str]:
    """Return the git or PR step a command takes, if any, and the folder it runs in.

    It gives (the git step a command's words take, "git commit", "gh pr create"..., or None; the folder it runs in).
    Not a `gh pr merge` or `gh pr ready`, which mergegate.placed finds.
    """
    if len(words) >= 3 and words[0].rsplit("/", 1)[-1] == "gh" and words[1] == "pr":
        return (f"gh pr {words[2]}" if words[2] == "create" else None), here
    got = git_args(words, here)
    if not got:
        return None, here
    rest, here = got
    if BACK_OUT & set(rest[1:]):
        return None, here
    sub, args = rest[0], rest[1:]
    if sub in GIT_STEPS:
        return f"git {sub}", here
    if sub == "worktree" and args[:1] == ["add"]:
        return "git worktree add", here
    if sub in NAMED and args and not args[0].startswith("-"):
        return f"git {sub} {args[0]}", here
    for name, flags in NEW_BRANCH:
        flag = next((a for a in args if sub == name and a.startswith(flags)), None)
        if flag:
            return f"git {sub} {flag}", here
    return None, here


def _needs(step: str) -> str:
    """The least level that lets Claude take a step."""
    if step.startswith("gh pr"):
        return "pr"
    return "push" if step == "git push" else "local"
