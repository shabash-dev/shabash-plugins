"""Say what the agent's summary must keep when it compacts a session.

That's at Claude Code's PreCompact: each thread the chat named, with its to-do list, spec and plan by
path, and the person's decisions and open asks.

Claude Code uses a PreCompact hook's plain output as instructions for the summary (code.claude.com/docs/en/hooks,
PreCompact output), so every chat with Shabash's hooks keeps its threads' files and decisions with no file of the
person's changed. After the summary, SessionStart says the current thread's note again (session_event.given_again). A
compaction must never lose the thread's files or what was decided.
"""

from __future__ import annotations

import levers
import note_text  # the prompt hook's other parts (session_event.py)
from base import shorten_home_path

TYPE_CHECKING = False
if TYPE_CHECKING:
    from rulebook import Yes
    from session_types import Event

ALWAYS = (
    "Shabash: keep in the summary every decision the person made in this chat with its reason, each question they "
    "answered, and what they asked that isn't done yet, in their words."
)
THREADS = (
    " Keep each thread below by its id, with its files' paths exactly as written, the branch and PR its work is on, "
    "and its steps still open:"
)
# a thread whose list was put away in done/ (listarchive.archive_list): its work is finished, so the summary keeps only
# that, and Claude isn't sent back to a list nothing is left on
FINISHED = "finished, nothing left to do on it"


def _thread(task: str, tid: str | None) -> str:
    """Write one task as the summary keeps it: its name, its ID and the paths of its files.

    Its files are its list and the doc files that exist; a finished one (its list in done/) is kept by name
    and id as finished; one whose list nothing finds by name and id alone.
    """
    import listindex, listread, threaddocs

    name = note_text.fence_task_name(task)
    c = listread.by_id(tid) if tid else None
    if not c:
        return f" {name}" + (f" ({tid})" if tid else "") + "."
    if c.get("archived"):
        return f" {name} ({tid}): {FINISHED}."
    files = [c["path"], *(p for p in threaddocs.doc_paths(c["path"]) if listindex.is_file(p))]
    return f" {name} ({tid}): " + ", ".join(f"`{shorten_home_path(p)}`" for p in files) + "."


def instructions(yes: Yes, home: str, sid: str, asked: str = "") -> str:
    """Write what the summary of this session must keep, with the person's own words for it first.

    Those words are asked, what they typed after /compact. Then ALWAYS, then the chat's threads, most recent
    last; the oldest are left out when all of them would pass levers.COMPACT_NOTE_CHARS (Claude Code cuts a
    hook's output at 10,000 characters).

    Claude Code's docs don't say whether this output is added to the person's /compact words or takes their place, so
    it carries them itself, first, and they reach the summary either way.
    """
    import chat_marks

    tasks = chat_marks.session_tasks(home, sid) if sid else []
    head = asked.strip() + "\n\n" if asked.strip() else ""
    always = head + yes.tell(ALWAYS)
    lines: list[str] = []
    room = levers.COMPACT_NOTE_CHARS - len(always) - len(THREADS)
    for task, tid in reversed(tasks):
        line = _thread(task, tid)
        if len(line) > room:
            break
        lines.insert(0, line)
        room -= len(line)
    return always + (THREADS + "".join(lines) if lines else "")


def answer(e: Event) -> None:
    """Print the summary's instructions as a session is about to be compacted.

    It answers PreCompact on stdout, for an agent whose compaction Shabash speaks to (Claude Code).

    None for a subagent's own compaction (Claude Code's agent_id on the event): they name the chat's work, not its.
    """
    import agentio, flags, rulebook

    yes = (
        rulebook.get_always_yes("R-compact-keeps")
        if agentio.profile(e).says_compacted and not e.get("agent_id")
        else None
    )
    if not yes:
        return
    asked = e.get("custom_instructions")
    print(instructions(yes, flags.find_data_home(), agentio.session_id(e), asked if isinstance(asked, str) else ""))
