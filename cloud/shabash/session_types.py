"""Hold the types the session-event hook and its parts share.

ChatPlace is loaded as a hook runs (chat_place.where answers with it), after gitplace has loaded typing, and so are
stop_sends' StopDecision and WorkLeft. The rest is for the type checker alone: the record files are the engine's, and an installed hooks folder has no copy, so it's read under
TYPE_CHECKING only."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Callable, Dict, NamedTuple, Optional, Tuple

__all__ = [
    "Any",
    "Callable",
    "Dict",
    "Optional",
    "Tuple",
    "Event",
    "ChatPlace",
    "PlaceFn",
    "StopDecision",
    "WorkLeft",
    "ScriptedCommits",
]

if TYPE_CHECKING:
    from records_thread import HookEvent as Event  # the hook's input, in Claude's shape (agentio.normalize)
    from records_carried import ListFile, ListStep
    from records_thread import Project
    from kinds import GitLevel
    from typing import List, TypedDict

    # what a step whose text runs no git commit made (reflog_commits.made): the folder its reflog was read in, and
    # (full sha, subject, branch) of each commit, oldest first
    ScriptedCommits = Tuple[str, List[Tuple[str, str, str]]]


class ChatPlace(NamedTuple):
    """Where a chat works in Shabash, as the prompt hook finds it.

    chat_place.where answers with it. Still a tuple, so `p, root, branch, on_default = place` unpacks it."""

    project: Project  # data.json's project the folder is in
    folder: str  # the repo's own folder (from any of its worktrees), or the chat's folder where there's no repo
    branch: str | None  # the branch checked out, None when detached or with no git
    on_default: bool  # on the project's default branch, or on no branch at all


PlaceFn = Callable[[], Optional[ChatPlace]]  # place_of(): where(), asked once

if TYPE_CHECKING:

    class Now(TypedDict):
        """Hold this session's current task, as the status line reads it.

        row_link.current reads it: its name, its thread and company, its list and its folder's place."""

        task: str
        thread: Optional[str]
        company: Optional[str]
        list: Optional[ListFile]
        where: Optional[ChatPlace]  # chat_place.where, for the status line's git line


class StopDecision(NamedTuple):
    """Hold keep going's answer at a Stop.

    stop_sends.keep_going gives it and stop_sends._send_on reads it.

    kind "send": text is what the agent is told to carry on with; "stuck": text is what's left, since the last send
    changed nothing; "end": the turn ends as it would, and text is why, one of a fixed few words (stop_sends._ends)."""

    kind: str  # "send", "stuck" or "end"
    text: str


class SendLimits(NamedTuple):
    """Hold how often one run may send the agent on.

    stop_sends.send_limits builds it."""

    task: str  # the session's current task's ID, "" with none
    hands_off: bool  # the person asked for the task to be done without them
    tries: int  # the most sends for one target
    run: int  # the most sends in all

    def key(self, line: str, step: str = "") -> str:
        """Return what a send is counted by: its line, or on a hands-off task the task's ID and its step's.

        step: the ID of the step the send is for, "" for a send that's for none, counted there by its line. So a step
        reworded keeps its tries, and two hands-off tasks' steps each get their own. Any other send is
        counted by its line alone, so a session that starts a task every turn can't have more of them."""
        return f"{self.task} {step or line}" if self.hands_off else line


class WorkLeft(NamedTuple):
    """Hold what's left of a chat's work at a Stop, as keep going reads it.

    stop_sends.work_left builds it.

    Where any of back, fix, mine and later has something, keep going sends the agent on with one of them."""

    cur: Now | None  # the chat's current task (row_link.current)
    over: bool  # its thread is closed: none of its steps are the agent's now, but the work it filed is
    c: ListFile | None  # its list, while its thread isn't closed
    open_steps: list[str]  # the list's steps not ticked
    mine: list[str]  # the open steps the agent can do now, of those open as the run began (stop_sends.run_scope)
    later: list[str]  # the names of the work this chat filed for later that keep going may start
    later_ids: list[str]  # their thread ids, in the same order
    w: ChatPlace | None  # where the chat works (cur's)
    lv: GitLevel | None  # the git steps the person's settings make the agent's (work_level.told_level)
    fix: list[tuple[str, str]]  # what its work reports isn't working: (the row's label, what the agent is told)
    back: tuple[str, str] | None  # the thread this chat moved on from with steps open (stop_sends.left_open)
    by: float  # when GitHub's answers about its PRs are due, in time.monotonic's seconds (fix_ask.as_now)
    aside: list[ListStep]  # the steps a hands-off run has used up its tries on and left (stop_sends.set_aside)
    unfixed: list[str]  # the same of fixes, by the row's label

    @property
    def work(self) -> bool:
        """Whether anything is left for the agent: a thread to finish, its next step, work filed, or a fix."""
        return bool(self.back or self.mine or self.later or self.fix)

    @property
    def task(self) -> str:
        """The current task's name, or "" for a chat with none."""
        return self.cur["task"] if self.cur else ""
