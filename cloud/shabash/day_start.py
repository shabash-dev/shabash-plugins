"""Keep the Start of day session apart from the work, and say what its agent is told.

It's the chat taskbox.day_chat knows: its prompts and turns are logged apart from the work.

Part of the session-event hook (session_event.py).
"""

from __future__ import annotations

import os, json  # datetime and subprocess load where they're used: after most tool calls neither is needed
import agentio, base, flags, own, shabash_line  # the hooks' shared modules, most of them copies of the engine's
import chat_marks, event_log, mark_box, prompt_note  # the prompt hook's other parts (session_event.py)
import kinds  # the hook events' names

TYPE_CHECKING = False  # never true when it runs: the hook starts on every prompt, so typing isn't loaded
if TYPE_CHECKING:
    from rulebook import Said  # a note's words and their rule
    from session_types import Event


def day_chat_logged(e: Event, kind: str, ours: bool) -> bool:
    """Log an event of the Start of day session apart from the work, and say whether it was one.

    Its prompts and turns (day_chat) are logged, marked "day" so the app never lists it (live.read_last_events),
    and nothing else happens but one note on each prompt (moving_on_note): no task note, list or send on.

    False for any other chat, and from the moment Claude names other work here in the mailbox: the chat carries on as
    an ordinary one, so that work gets its row (a Start chat that goes on to other work has one). ours: Shabash sent
    this prompt, so the line about macOS's popup may show (prompt_note.say_popup).
    """
    home, sid = flags.find_data_home(), agentio.session_id(e)
    if not sid or not day_chat(e, kind, home, sid):
        return False
    if mark_box.box_waiting(home, sid):
        # gone already: the chat is an ordinary one either way
        base.remove_if_there(os.path.join(home, "day", sid), "day_start.forget_day")
        return False
    if kind != kinds.POST_TOOL:
        rec = event_log.record(e, kind)
        event_log.log(home, {**rec, "day": True})
        prompt_note.say_popup(e, home, ours, rec.get("where"))
    # the note says to write the mailbox: for an agent that writes Shabash's files itself (no helper_file)
    if (
        kind == kinds.PROMPT
        and not agentio.profile(e).helper_file
        and not prompt_note.asks_for_row(e.get("prompt"), agentio.profile(e).id)
    ):
        # the line is about the popup, not the note's rule: no level
        print(json.dumps(shabash_line.add(e, agentio.context(e, moving_on_note(mark_box.box_path(home, sid))))))
    return True


def moving_on_note(box: str) -> Said:
    """Tell the Start of day session's agent how other work asked for there gets its own row.

    It's said on each prompt. Other work is any beyond Shabash's setup questions.
    """
    import rulebook

    return rulebook.get_always_yes("R-day-chat").tell(
        (
            "Shabash: this chat answers Shabash's setup questions, and isn't tracked as work. If this message asks for "
            f"other work, first write that work's name, in a few words on what it gets done, as the first line of `{box}`, "
            "then a `- [ ] step` line for each step: Shabash gives it its own row. Don't mention this note unless asked."
        ),
    )


def day_chat(e: Event, kind: str, home: str, sid: str) -> bool:
    """Whether this is the Start of day session, which isn't tracked as work.

    It's known from its first prompt (taskbox.day_chat), kept in day/<sid> for the events that carry no prompt.
    It gets no task note, no to-do list and no send on, so it never becomes a thread.
    """
    path = os.path.join(home, "day", sid)
    if own.is_path_there(path):
        return True
    if kind != kinds.PROMPT:
        return False
    import taskbox, time

    if not taskbox.day_chat(e.get("prompt")) or chat_marks.session_tasks(home, sid):
        return False
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        for old in own.scan_folder(os.path.dirname(path)):  # a week on, a Start chat is long closed
            if own.read_stat(old.path).st_mtime < time.time() - 7 * 86400:
                os.remove(old.path)
        open(path, "a").close()
    except OSError:  # not kept: this prompt still gets no notes, the next is judged again
        pass
    return True
