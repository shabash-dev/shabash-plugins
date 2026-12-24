#!/usr/bin/env python3
"""SessionEnd hook: note that the session ended, then copy its transcript in the background.

Claude Code gives all SessionEnd hooks 1.5 seconds together, and a long transcript takes longer
than that to compress, so the copy runs in a detached process and this script returns at once.
Writes only under ~/.shabash (or $SHABASH_HOME). Never blocks or fails the session.
"""

from __future__ import annotations

import os, sys, datetime

os.umask(0o077)  # what this hook writes in ~/.shabash (transcript copies, prompt heads) is yours alone
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
# agentio: Codex and Cursor end sessions through this hook too; agents: whose transcript it copies, and the agent field
# it writes; flags: the data folder
import agentio, agents, base, flags
import own  # Shabash's own programs
import reads  # what this looks at and runs, and why (a copy of the engine's)


def main() -> None:
    event = agentio.event()
    if event is None or not agentio.heard(event, "session_end"):
        # Shabash deleted or in the Trash, not JSON, an agent that's off, a chat Shabash isn't in, or Cursor's second copy
        return
    home = flags.find_data_home()
    os.makedirs(home, exist_ok=True)
    record = {
        "session_id": event.get("session_id"),
        "reason": event.get("reason"),
        "cwd": event.get("cwd"),
        "transcript_path": event.get("transcript_path"),
        "ended_at": datetime.datetime.now().isoformat(timespec="seconds"),
    }
    record.update(agents.make_agent_field(event["agent"]))
    base.append_lines(os.path.join(home, "ended.jsonl"), [record])
    sid = "".join(c for c in str(record["session_id"] or "") if c.isalnum() or c == "-")[:80]
    try:  # it isn't asking anything any more (session_event marks only a session with an id)
        if sid:
            os.remove(os.path.join(home, "asking", sid))
    except FileNotFoundError:
        pass  # no marker: the session wasn't asking
    except OSError:
        base.log_failure("session_end.asking")  # anything else is a failure, said; the same fallback follows
    try:  # when the person last wrote in it is read only while it runs (said_record.forget_said)
        import said_record

        said_record.forget_said(home, agentio.session_id(event))
    except OSError:  # its lock stayed held too (TimeoutError) or a file couldn't go: the rest still runs
        base.log_failure("session_end.said")
    try:  # nor waiting on a marked check's step: what its starts still keep goes (check_runs.keep_step_start)
        import check_runs

        check_runs.clear_session_starts(home, agentio.session_id(event))
    except OSError:
        agentio.trace("session_end check starts")
    try:  # nor the shell steps and edits its hooks said, kept for its commit checks (hook_steps)
        import hook_steps

        hook_steps.forget(home, agentio.session_id(event))
    except OSError:
        agentio.trace("session_end hook steps")
    try:  # the files it edited (sessionfiles): they go with it, unless it's on a task, whose edits count until it's Done
        import chat_marks, sessionfiles

        if chat_marks.current_task(home, agentio.session_id(event)) is None:
            sessionfiles.forget_session(home, agentio.session_id(event))
    except OSError:
        agentio.trace("session_end same files")
    try:  # a Tidy up chat: a step it was in the middle of isn't running any more (tidystate.record_turn_end)
        import openedchats

        tidy = openedchats.tidy_of(agentio.session_id(event))
        if tidy:
            import tidystate

            tidystate.record_turn_end(tidy)
    except Exception:
        agentio.trace("tidystate.turn")
    path = event.get("transcript_path")
    p = agentio.profile(event)
    # Codex and Cursor chats are kept by archive.py; a copy of the history only with a yes to it, which the hooks' isn't
    if path and p.archived_at_end and flags.history_yes(p.id) and reads.is_path_there(path, "claude-history"):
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
        reads.record_run(run, "claude-history")
        own.start_detached_process(bg + run + [path], env={**os.environ, "SHABASH_HOME": home})


def program_main() -> None:
    """Run the hook for a session's end, writing down any error so the session still ends.

    It's started by name (mac/shabash_engine.py) or as a script.
    """
    with agentio.traced("session_end"):  # a hook must never get in the way of ending a session
        main()


if __name__ == "__main__":
    program_main()
