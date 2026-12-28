"""Keep the files each step edits, and tell the agent when another session edits one of them too.

The list is sessionfiles'. Part of the session-event hook (session_event.py), after each tool call.
"""

from __future__ import annotations

import os
import agentio, chat_marks, flags, gitplace, nextmove, note_text, sessionfiles  # the hooks' shared modules, most of them copies of the engine's

TYPE_CHECKING = False  # never true when it runs: the hook starts on every prompt, so typing isn't loaded
if TYPE_CHECKING:
    from session_types import Event


def find_step_edits(e: Event) -> list[sessionfiles.Edit]:
    """Return the files this step edited in a chosen folder, each as its repo and its path in the repo.

    The files are agentio.written's; the repo is the one git's own files put the file's folder in (gitplace, no git
    run), by its shared git folder, so two worktrees of one repo name one repo. A file outside a chosen folder or a
    repo, or in a folder that's gone, isn't one."""
    out = []
    for path in agentio.written(e):
        folder = os.path.dirname(path)
        if not flags.is_folder_ticked(folder, "chat-tracking"):
            continue
        place = gitplace.find_checkout(folder, "chat-tracking")
        if place is None:
            continue
        rel = os.path.relpath(os.path.join(os.path.realpath(folder), os.path.basename(path)), place.top)
        if rel != os.pardir and not rel.startswith(os.pardir + os.sep):
            out.append(sessionfiles.Edit(place.common_dir, rel))
    return out


def tell_same_file(e: Event, home: str, sid: str) -> str | None:
    """Keep the files this step edited, and return a line saying another session edits one of them.

    Kept in the session's list (sessionfiles.record_edits); the line names each file of this session's list that
    another session's list has, once for each session and file (sessionfiles.mark_told), with that session's task,
    so the session that edited a file first hears at its next edit that another edits it too. A session whose edits
    can't conflict any more isn't named: sessionfiles.can_conflict, from its marks and its threads' rows as the app
    last saved them, as the page asks it (page_chats.mark_same_files). A reminder the agent weighs, never a hold (decision 8). None after a step that edited no file, or with nothing new to say."""
    edits = find_step_edits(e)
    if not edits:
        return None  # no file edited: the next edit says what another session edited since
    said = []
    try:
        lines = sessionfiles.record_edits(home, sid, edits)
        every = sessionfiles.read_all(home)
        overlaps = sessionfiles.find_overlaps(every, sid, every)
        untold = sessionfiles.find_untold(lines, overlaps)
        if untold:
            done = nextmove.read_saved_done(home)
            for other in list(untold):
                threads = [tid for _, tid in chat_marks.session_tasks(home, other)]
                if not sessionfiles.can_conflict(threads, done, every[other].lately):
                    del untold[other]
        sessionfiles.mark_told(home, sid, untold)
        for other, new in untold.items():
            task = chat_marks.current_task(home, other)
            whose = (
                f"another session (its thread: {note_text.fence_task_name(task.name)})" if task else "another session"
            )
            verb = "is" if len(new) == 1 else "are"
            said.append(f"{', '.join(x.path for x in new)} {verb} also being edited in {whose}")
    except (
        OSError
    ):  # a list that couldn't be written or read: said in hook-errors.log, and the step's other notes go on
        agentio.trace("after_tool same file")
    if not said:
        return None
    joined = "; ".join(said)
    return f"Heads up: {joined}. Your changes may conflict when both merge, so keep to the lines your thread needs."
