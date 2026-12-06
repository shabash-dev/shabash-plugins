"""A chat Shabash opened for a test run: the threads it tests, from its first prompt. Part of the prompt hook (session_event.py)."""

from __future__ import annotations

import os  # datetime and subprocess load where they're used: after most tool calls neither is needed
import agentio, own, threadid  # the hooks' shared modules, most of them copies of the engine's
import chat_marks  # the prompt hook's other parts (session_event.py)

TYPE_CHECKING = False  # never true when it runs: the hook starts on every prompt, so typing isn't loaded
if TYPE_CHECKING:
    from records import TookMark


FILED_DIR = "filed"  # filed/<sid>: the threads a test run's first prompt names (threadid.run_in)
RUN_MARK = "run "  # filed/<sid> of a test run: this, then the IDs of the threads it tests (threadid.run_in)


def note_filed(home: str, sid: str | None, prompt: object) -> None:
    """Have Claude test's chat: the threads on its first prompt's last line (threadid.run_in), kept in filed/<sid>, so
    the chat starts no thread of its own (run_allows). A later prompt, or one without the line, changes nothing."""
    run = threadid.run_in(prompt)
    tid = RUN_MARK + " ".join(run) if run else None
    if not tid or not sid or chat_marks.session_tasks(home, sid):
        return
    import time

    d = os.path.join(home, FILED_DIR)
    try:
        os.makedirs(d, exist_ok=True)
        for old in own.scandir(d):  # a week on, the chat named its task long ago
            if own.stat(old.path).st_mtime < time.time() - 7 * 86400:
                os.remove(old.path)
        with open(os.path.join(d, os.path.basename(sid)), "w") as fh:
            fh.write(tid)
    except OSError:  # not kept: the `id:` line Claude was asked for is the other way to the thread
        agentio.trace("session_event filed thread")


def _filed(home: str, sid: str) -> str:
    """What note_filed kept for this chat: a test run's line, or "" for an ordinary chat."""
    try:
        with own.open_text(os.path.join(home, FILED_DIR, os.path.basename(sid))) as fh:
            return fh.read().strip()
    except OSError:  # none kept: an ordinary chat
        return ""


def run_allows(home: str, sid: str, said: TookMark) -> bool:
    """Whether a chat's task mark (with its thread's ID) stands: always, except in a test run's chat, which works on the
    threads it tests and starts none of its own (task_note says so; this holds it when Claude names one anyway)."""
    run = filed_run(home, sid)
    return not run or said.get("id") in run


def filed_run(home: str, sid: str) -> list[str]:
    """The threads a test run's chat tests, by ID (note_filed), or [] for any other chat."""
    got = _filed(home, sid)
    return [t for t in got[len(RUN_MARK) :].split() if threadid.minted(t)] if got.startswith(RUN_MARK) else []
