"""Start of day's chat (taskbox.day_chat): its prompts and turns logged apart from the work, and what its Claude is
told. Part of the prompt hook (session_event.py)."""

from __future__ import annotations

import os, json  # datetime and subprocess load where they're used: after most tool calls neither is needed
import agentio, base, flags, own, shabash_line  # the hooks' shared modules, most of them copies of the engine's
import chat_marks, event_log, mark_box, prompt_note  # the prompt hook's other parts (session_event.py)

TYPE_CHECKING = False  # never true when it runs: the hook starts on every prompt, so typing isn't loaded
if TYPE_CHECKING:
    from rulebook import Said  # a note's words and their rule
    from session_types import Event


def day_chat_logged(e: Event, kind: str, ours: bool) -> bool:
    """Start of day's chat (day_chat): its prompts and turns are logged, marked "day" so the app never lists it
    (live.events), and nothing else happens but one note on each prompt (moving_on_note): no task note, list or send
    on. False for any other chat, and from the moment Claude names other work here in the mailbox: the chat carries on
    as an ordinary one, so that work gets its row (Robin, 13 Oct: a Start chat that went on to a redesign had none).
    ours: Shabash sent this prompt, so the line about macOS's popup may show (prompt_note.say_popup)."""
    home, sid = flags.home(), agentio.session_id(e)
    if not sid or not day_chat(e, kind, home, sid):
        return False
    if mark_box.box_waiting(home, sid):
        try:
            os.remove(os.path.join(home, "day", sid))
        except FileNotFoundError:
            pass  # gone already: the chat is an ordinary one either way
        except OSError:
            base.log_failure("day_start.forget_day")  # anything else is a failure, said; the same fallback follows
        return False
    if kind != "PostToolUse":
        rec = event_log.record(e, kind)
        event_log.log(home, {**rec, "day": True})
        prompt_note.say_popup(e, home, ours, rec.get("where"))
    # the note says to write the mailbox: for an agent that writes Shabash's files itself (no helper_file)
    if (
        kind == "UserPromptSubmit"
        and not agentio.profile(e).helper_file
        and not prompt_note.asks_for_row(e.get("prompt"), agentio.profile(e).id)
    ):
        # the line is about the popup, not the note's rule: no level
        print(json.dumps(shabash_line.add(e, agentio.context(e, moving_on_note(mark_box.box_path(home, sid))))))
    return True


def moving_on_note(box: str) -> Said:
    """What a Start chat's Claude is told on each prompt: how work asked for here, beyond Shabash's setup questions,
    gets its own row."""
    import rulebook

    return rulebook.always("R-day-chat").tell(
        (
            "Shabash: this chat answers Shabash's setup questions, and isn't tracked as work. If this message asks for "
            f"other work, first write that work's name, in a few words on what it gets done, as the first line of `{box}`, "
            "then a `- [ ] step` line for each step: Shabash gives it its own row. Don't mention this note unless asked."
        ),
    )


def day_chat(e: Event, kind: str, home: str, sid: str) -> bool:
    """Start of day's chat (taskbox.day_chat, from its first prompt, kept in day/<sid> for the events that carry no
    prompt): it gets no task note, no to-do list and no send on, so it never becomes a thread."""
    path = os.path.join(home, "day", sid)
    if own.exists(path):
        return True
    if kind != "UserPromptSubmit":
        return False
    import taskbox, time

    if not taskbox.day_chat(e.get("prompt")) or chat_marks.session_tasks(home, sid):
        return False
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        for old in own.scandir(os.path.dirname(path)):  # a week on, a Start chat is long closed
            if own.stat(old.path).st_mtime < time.time() - 7 * 86400:
                os.remove(old.path)
        open(path, "a").close()
    except OSError:  # not kept: this prompt still gets no notes, the next is judged again
        pass
    return True
