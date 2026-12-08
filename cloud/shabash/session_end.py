#!/usr/bin/env python3
"""SessionEnd hook: note that the session ended, then copy its transcript in the background.

Claude Code gives all SessionEnd hooks 1.5 seconds together, and a long transcript takes longer
than that to compress, so the copy runs in a detached process and this script returns at once.
Writes only under ~/.shabash (or $SHABASH_HOME). Never blocks or fails the session.
"""

from __future__ import annotations

import json, os, sys, datetime

os.umask(0o077)  # what this hook writes in ~/.shabash (transcript copies, prompt heads) is yours alone
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
# agentio: Codex and Cursor end sessions through this hook too; agents: whose transcript it copies, and the agent field
# it writes; flags: the data folder
import agentio, agents, flags
import own  # Shabash's own programs
import reads  # what this looks at and runs, and why (a copy of the engine's)


def main() -> None:
    event = agentio.event()
    if event is None or agentio.twin(event, "session_end") or not agentio.answered(event):
        return  # Shabash deleted or in the Trash, input that isn't JSON, Cursor's second copy, or an agent not ticked
    home = flags.home()
    os.makedirs(home, exist_ok=True)
    record = {
        "session_id": event.get("session_id"),
        "reason": event.get("reason"),
        "cwd": event.get("cwd"),
        "transcript_path": event.get("transcript_path"),
        "ended_at": datetime.datetime.now().isoformat(timespec="seconds"),
    }
    record.update(agents.stored(event["agent"]))
    with open(os.path.join(home, "ended.jsonl"), "a") as f:
        f.write(json.dumps(record) + "\n")
    try:  # it isn't asking anything any more
        os.remove(
            os.path.join(
                home, "asking", "".join(c for c in str(record["session_id"] or "") if c.isalnum() or c == "-")[:80]
            )
        )
    except OSError:
        pass  # no marker: the session wasn't asking
    try:  # nor waiting on a marked check's step: what its starts still keep goes (check_runs.started)
        import check_runs

        check_runs.ended(home, agentio.session_id(event))
    except OSError:
        agentio.trace("session_end check starts")
    try:  # a Tidy up chat: a step it was in the middle of isn't running any more (tidystate.turn)
        import openedchats

        tidy = openedchats.tidy_of(agentio.session_id(event))
        if tidy:
            import tidystate

            tidystate.turn(tidy)
    except Exception:
        agentio.trace("tidystate.turn")
    path = event.get("transcript_path")
    if (
        path and reads.exists(path, "claude-history") and agentio.profile(event).archived_at_end
    ):  # Codex and Cursor chats are kept by archive.py
        bg = agentio.background()
        here = os.path.dirname(os.path.abspath(__file__))
        # the app's hooks are one compiled program, run by each one's name; from a checkout, the script with python3
        run = (
            [os.path.join(here, "archive_one")]
            if "__compiled__" in globals()
            else [sys.executable, os.path.join(here, "archive_one.py")]
        )
        # archive_one's run, recorded by its own name; started as Shabash's own program, which copies the chat into the
        # data folder and records what it reads itself
        reads.run(run, "claude-history")
        own.detached(bg + run + [path], env={**os.environ, "SHABASH_HOME": home})


if __name__ == "__main__":
    try:
        main()
    except Exception:
        agentio.trace("session_end")  # a hook must never get in the way of ending a session
