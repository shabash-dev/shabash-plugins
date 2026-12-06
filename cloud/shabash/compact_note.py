"""What Claude Code's summary keeps when it compacts a chat (PreCompact): each thread the chat named, with its to-do
list, spec and plan by path, and the person's decisions and open asks.

Claude Code uses a PreCompact hook's plain output as instructions for the summary (code.claude.com/docs/en/hooks,
PreCompact output), so every chat with Shabash's hooks keeps its threads' files and decisions with no file of the
person's changed. After the summary, SessionStart says the current thread's note again (session_event.given_again).
It runs under the person's checklist notes switch (rulebook R-compact-keeps), as notes_left does.
Robin, 2 Dec: chats compact at 200k, and a compaction mustn't lose the thread's files or what was decided.
"""

from __future__ import annotations

import levers
from base import tilde

TYPE_CHECKING = False
if TYPE_CHECKING:
    from session_types import Event

ALWAYS = (
    "Shabash: keep in the summary every decision the person made in this chat with its reason, each question they "
    "answered, and what they asked that isn't done yet, in their words."
)
THREADS = (
    " Keep each thread below by its id, with its files' paths exactly as written, the branch and PR its work is on, "
    "and its steps still open:"
)
# a thread whose list was put away in done/ (checklist.archive): its work is finished, so the summary keeps only that,
# and Claude isn't sent back to a list nothing is left on
FINISHED = "finished, nothing left to do on it"


def _thread(task: str, tid: str | None) -> str:
    """One thread as the summary keeps it: its name, id and the paths of its list and of the doc files that exist; a
    finished one (its list in done/) by name and id as finished; one whose list nothing finds by name and id alone."""
    import checklist

    c = checklist.by_id(tid) if tid else None
    if not c:
        return f' "{task}"' + (f" ({tid})" if tid else "") + "."
    if c.get("archived"):
        return f' "{task}" ({tid}): {FINISHED}.'
    files = [c["path"], *(p for p in checklist.doc_paths(c["path"]) if checklist.is_file(p))]
    return f' "{task}" ({tid}): ' + ", ".join(f"`{tilde(p)}`" for p in files) + "."


def instructions(home: str, sid: str, asked: str = "") -> str:
    """The summary's instructions for this chat: the person's own words for this compaction first (asked, what they
    typed after /compact), then ALWAYS, then its threads, most recent last; the oldest are left out when all of them
    would pass levers.COMPACT_NOTE_CHARS (Claude Code cuts a hook's output at 10,000 characters). Claude Code's docs
    don't say whether this output is added to the person's /compact words or takes their place, so it carries them
    itself, first, and they reach the summary either way."""
    import chat_marks, rulebook

    tasks = chat_marks.session_tasks(home, sid) if sid else []
    head = asked.strip() + "\n\n" if asked.strip() else ""
    always = head + rulebook.told("R-compact-keeps", ALWAYS)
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
    """PreCompact: the summary's instructions on stdout, for an agent whose compaction Shabash speaks to (Claude Code),
    while the person's checklist notes are on (nothing printed with them off: Claude Code's own summary, with their
    /compact words, as without Shabash)."""
    import agentio, flags

    if not agentio.profile(e).says_compacted or not flags.person_on("checklist_notes"):
        return
    asked = e.get("custom_instructions")
    print(instructions(flags.home(), agentio.session_id(e), asked if isinstance(asked, str) else ""))
