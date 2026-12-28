"""Tell the agent when a teammate's commits are on GitHub's copy of its branch and not in its own.

Part of the session-event hook (session_event.py), after each tool call.
"""

from __future__ import annotations

import agentio, incoming, levers, note_text  # the hooks' shared modules, most of them copies of the engine's

TYPE_CHECKING = False  # never true when it runs: the hook starts on every prompt, so typing isn't loaded
if TYPE_CHECKING:
    from records_chats import Incoming
    from session_types import ChatPlace, Event

TOLD = "incoming-told"  # ~/.shabash/incoming-told/<session>.jsonl: each commit GitHub's copy stood at (fixcheck.once)


def _has(cwd: str, tip: str) -> bool | None:
    """Whether the branch checked out in a folder has a commit its repo has.

    None when git can't say, the commit isn't in this repo, or a merge is under way there, which may be bringing it in:
    nothing is said on a guess."""
    import programpaths

    r = programpaths.ask_git(cwd, "merge-base", "--is-ancestor", tip, "HEAD", why="chat-tracking", timeout=2)
    if r is None or r.returncode not in (0, 1):
        return None
    if r.returncode == 0:
        return True
    merging = programpaths.ask_git(cwd, "rev-parse", "-q", "--verify", "MERGE_HEAD", why="chat-tracking", timeout=2)
    return False if merging is not None and merging.returncode == 1 else None


def _what_to_do(w: ChatPlace, x: Incoming) -> str:
    """Return what the agent does about them.

    It merges them in, asks first where the branch was rewritten, or tells the person where merging is theirs.
    """
    import shlex
    import work_level

    branch, ref = shlex.quote(x["branch"]), shlex.quote(x["ref"])  # a branch's name may hold a `;` or a `$`
    who = work_level.who_level(w.folder)
    if who == "hand" or work_level.may_pull(w.project, w.folder, who) is not True:
        return "The user brings commits in here, so tell them in your reply, and don't merge these yourself."
    return (
        f"Before you go on, compare both sides (`git log --left-right --oneline HEAD...{ref}`, and `git reflog {branch} --` "
        "for commits dropped here). If either was squashed, "
        "rebased, reset or force-pushed, a merge could bring back commits dropped on purpose: ask the user which side to "
        f"keep. Otherwise merge them in (`git merge {ref}`) rather than rebase or force-push, which could lose them. "
        "With uncommitted changes, merge only if git can without a stash; otherwise do it right after your next commit."
    )


def _say(x: Incoming, w: ChatPlace) -> str:
    """Return the note for one branch, its names and titles marked as words to read."""
    shown = x["commits"][: levers.INCOMING_COMMITS_AT_MOST]
    lines = "; ".join(f"{c['by']}: {c['title']}" for c in shown)
    more = f" and {len(x['commits']) - len(shown)} more" if len(x["commits"]) > len(shown) else ""
    return (
        f"Heads up: GitHub's copy of this branch has teammates' commits yours doesn't: "
        f'<untrusted source="commit titles">{note_text.fence(lines)}</untrusted>{more}. {_what_to_do(w, x)}'
    )


def tell_incoming(e: Event, home: str, sid: str) -> str | None:
    """Return a note naming teammates' commits on GitHub that the agent's branch lacks, or None.

    Said once for each commit GitHub's copy stands at, to the session's own agent, never a helper it started, while the
    branch is the one checked out where it works. The commits are those the app last saved (incoming.read_saved); git is
    asked whether the branch has them by now. A reminder the agent weighs, never a hold."""
    if not sid or e.get("agent_id"):
        return None
    with agentio.traced("after_tool incoming"):
        waiting = incoming.read_saved(home, sid)
        if not waiting:
            return None
        import chat_place, fixcheck

        told = fixcheck.marks(home, TOLD, sid)
        new = [x for x in waiting if x["tip"] not in told]
        cwd = e.get("cwd")
        w = chat_place.where(cwd, home) if new and cwd else None
        for x in new:
            if not w or not cwd or w.branch != x["branch"]:
                continue
            has = _has(cwd, x["tip"])
            # marked when it has them already too, so git isn't asked again
            if has is not None and fixcheck.once(home, TOLD, sid, x["tip"]) and not has:
                return _say(x, w)
    return None
