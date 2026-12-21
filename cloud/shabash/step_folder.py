"""Keep the folder a shell step starts in, so what it did to git is read from there.

Claude Code gives its hooks the folder the shell is in as each event is sent (code.claude.com/docs/en/hooks, `cwd`), and
a `cd` in a step stays for the next one: after `cd ../b && gh pr create; cd ../c` the event says c. A relative folder in
the command's words is then read from the wrong place, and one with no folder in its words goes to the wrong repo. So
the hook before the step keeps the folder it starts in, under the agent's own ID for the step (keep), and the hook after
it reads the step from there (give_back). Only the folder the event already carries is kept: nothing is read for it.

A step with no ID (Codex's hooks give none) keeps the folder its last event says."""

from __future__ import annotations

import os

import agentio, flags, own  # check_runs loads for a shell step only: most steps aren't one

TYPE_CHECKING = False  # never true when it runs: the hook starts on every step, so typing isn't loaded
if TYPE_CHECKING:
    from session_types import Event


def _path(home: str, sid: str, e: Event) -> str | None:
    """Return where a shell step's start folder is kept, or None for any other step and one with no ID."""
    if e.get("tool_name") != "Bash" or not e.get("tool_use_id"):
        return None
    import check_runs

    p = check_runs.start_path(home, sid, e.get("tool_use_id"))
    return p and p + "-folder"


def keep(e: Event) -> None:
    """Keep the folder a shell step is about to start in, until its end reads it. Raises OSError."""
    p, folder = _path(flags.find_data_home(), agentio.session_id(e), e), e.get("cwd")
    if p and folder:
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with own.open_text_to_write(p, "w") as fh:
            fh.write(folder)


def give_back(e: Event, home: str, sid: str) -> None:
    """Set a finished step's folder to the one it started in, read once and taken out.

    The event is left as it is when none was kept."""
    p = _path(home, sid, e)
    if not p or not own.is_path_there(p):
        return
    with agentio.traced("session_event step folder"):  # read from where it ended, as a step with none kept
        with own.open_text(p) as fh:
            e["cwd"] = fh.read()
        os.remove(p)
