"""Record each PR merge the agent ran, so an older answer from GitHub is never used for that PR.

The app reads GitHub when something happens, so its last answer can call a PR open that the agent has merged since.
A Merged line in the events log says a merge ran (log), and the reminder to merge asks it (ran_since). Part of the
session-event hook (session_event.py).
"""

from __future__ import annotations

import agents, base, chat_place, event_log, tool_call  # datetime and mergegate load where they're used: rarely

TYPE_CHECKING = False  # never true when it runs: the hook starts on every prompt, so typing isn't loaded
if TYPE_CHECKING:
    from records_carried import GhPR
    from session_types import Event


def log(e: Event, home: str) -> None:
    """Log each PR merge the agent's command ran.

    The line says the merge ran, not that it worked: either way what GitHub said before it is out of date, and its
    next answer says which. Each PR is its number, or None where the command doesn't give it (its branch's PR), with
    the repo the command names, or None, and the folder of the repo it ran in.
    """
    command = tool_call.shell(tool_call.command(e))
    if "merge" not in command:
        return
    import mergegate

    cwd = e.get("cwd")
    prs = [_named(args, d, cwd, home) for verb, args, d, _ in mergegate.merges(command, cwd) if verb == "merge"]
    if not prs:
        return
    import datetime

    at = datetime.datetime.now().isoformat()  # to the microsecond: compared with when GitHub was read
    who = agents.make_agent_field(e["agent"])
    event_log.log(home, {"sid": e.get("session_id"), "event": "Merged", "at": at, "cwd": cwd, **who, "prs": prs})


def _named(args: list[str], d: str | None, cwd: str | None, home: str) -> dict[str, object]:
    """Return which PR a merge's arguments name, for its line in the events log."""
    import mergegate, prmarks

    folder = cwd if d is None or mergegate.not_given([], d) else d
    # the repo's own folder, read now: a worktree is often removed right after its merge
    place = chat_place.repo_at(folder, home) if folder else None
    pick = args[0] if args else ""
    link = prmarks.ADDRESS.match(pick)
    number = link.group(2) if link else pick.removeprefix("#")
    return {
        "number": int(number) if number.isdecimal() else None,
        "repo": mergegate.repo_named(args),
        "folder": place.folder if place else folder,
    }


def ran_since(home: str, root: str, pr: GhPR, at: float) -> bool:
    """Whether the agent ran a merge of this PR after GitHub's answer was read.

    The answer was read at `at`, so it can't say whether the PR is still open. A merge that names its repo is matched
    by the PR's address, any other by the folder it ran in, and one whose PR's number isn't known counts for every PR
    of its repo.
    """
    import prmarks

    here = prmarks.ADDRESS.match(base.maybe_text(pr.get("url")) or "")
    for when, e in event_log.newest_first(home, "Merged"):
        if when < at:
            return False
        for m in base.ensure_list(e.get("prs")):
            if not isinstance(m, dict) or m.get("number") not in (None, pr.get("number")):
                continue
            repo = m.get("repo")
            if here and isinstance(repo, str):
                if repo.lower() == here.group(1).lower():
                    return True
            elif event_log.is_any_in([m.get("folder")], root):
                return True
    return False
