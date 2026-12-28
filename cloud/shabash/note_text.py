"""Hold the words that the notes to the agent share.

They're text from another chat or a file quoted so it can't close the fence it's quoted in, a to-do list's
size as the notes say it, what its steps are, what isn't a task, and where the rest of split work goes.

Part of the session-event hook (session_event.py).
"""

from __future__ import annotations

import levers  # the hooks' shared modules, most of them copies of the engine's; datetime and subprocess load where used

# what makes a new task, said the same way in every note: a task is one PR's worth of work, so a long list on one subject
# stays one task and a new task starts only where the work would be reviewed and merged on its own: a thread is
# one PR. "Ship on its own", not "PR": someone who does git themselves, or has the git standard off, is told
# nothing about PRs. The sorter's template says the same (supabase/functions/ai/templates.json, digest)
NEW_WORK = "work that would ship on its own, not a change or next step for this one"


STEPS = f"{levers.STEPS_MIN} to {levers.STEPS_MAX}"  # how many steps a to-do list has, as the notes say it: "3 to 7"
# what each step is, as the notes say it: what the person asked, so they can check nothing was missed
ASKED = "one per thing the user asked"
# a prompt Claude writes for another chat isn't work of this one, said in the standing note of a chat with a task:
# named as this chat's thread from the prompt's words, it is done in another chat and sits under Not started
# a design named as a task of its own ends with no commit, and one thread is one PR: said with a chat's
# first task too, since a chat often opens with the design
DESIGN_FIRST = "A design or decision for work you'll build is its first steps, not a thread."
NOT_A_TASK = f"A prompt you write for another chat names no thread. {DESIGN_FIRST}"

# where the rest of split work goes, said the same way by every note that asks for a split (the size note, the size
# hold, the long-list note): under Follow-up, one line each, and each part the person asked for also filed as its own task when the split is made, so keep
# going starts the next once this one is done (stop_sends.keep_going's filed work); parts only named in a
# chat's reply ("Left, one PR each: fix 3 and 4 next…") are written nowhere keep going reads. A part the
# person didn't ask for is only a Follow-up line, for them to decide on.
FILE_REST = (
    "move each other part under `## Follow-up`, one line each, and name each part the person asked for as its own "
    "thread now, in order, as up next (as Shabash's notes say), so Shabash starts the next once this one is done; a "
    "part they didn't ask for stays a Follow-up line, for them to decide on"
)


def fence(s: str) -> str:
    """Return words from another chat or a file, unable to close or open the fence they're quoted in.

    listprogress.break_untrusted_tags is the rule, imported here only when a note quotes something."""
    import listprogress

    return listprogress.break_untrusted_tags(s)


def fence_task_name(name: str) -> str:
    """Return a task's name marked as words to read, never as Shabash's own."""
    import listprogress

    return listprogress.fence_task_name(name)
