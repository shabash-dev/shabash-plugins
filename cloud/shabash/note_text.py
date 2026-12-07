"""Words every note to the agent shares: text from another chat or a file quoted so it can't close the fence it's
quoted in, and a to-do list's size as the notes say it. Part of the prompt hook (session_event.py)."""

from __future__ import annotations

import levers  # the hooks' shared modules, most of them copies of the engine's; datetime and subprocess load where used


STEPS = f"{levers.STEPS_MIN} to {levers.STEPS_MAX}"  # how many steps a to-do list has, as the notes say it: "3 to 7"
# what each step is, as the notes say it (Robin, 19 Nov): what the person asked, so they can check nothing was missed
ASKED = "one per thing the user asked"
# a prompt Claude writes for another chat isn't work of this one, said in the standing note of a chat with a task, where it was missed (Robin, 20 Nov: yes; "slow loops audit" was named as
# this chat's thread from the prompt's words, then done in another chat, and sat under Not started)
# a design named as a task of its own ends with no commit, and one thread is one PR (Robin, 6 Dec): said with a chat's
# first task too, since a chat often opens with the design
DESIGN_FIRST = "A design or decision for work you'll build is its first steps, not a task."
NOT_A_TASK = f"A prompt you write for another chat is no task of this one: name none for it. {DESIGN_FIRST}"

# where the rest of split work goes, said the same way by every note that asks for a split (the size note, the size
# hold, the long-list note): under Follow-up, one line each, and each part the person asked for also filed as its own task when the split is made, so keep
# going starts the next once this one is done (stop_sends.keep_going's filed work). Robin, 14 Nov: a chat stopped after
# #931 merged with "Left, one PR each: fix 3 and 4 next…", those parts written nowhere keep going reads. A part the
# person didn't ask for is only a Follow-up line, for them to decide on.
FILE_REST = (
    "move each other part under `## Follow-up`, one line each, and name each part the person asked for as its own "
    "task now, in order, as up next (as Shabash's notes say), so Shabash starts the next once this one is done; a "
    "part they didn't ask for stays a Follow-up line, for them to decide on"
)


def fence(s: str) -> str:
    """Words from another chat or a file, made unable to close or open the fence they're quoted in (checklist.fence)."""
    import checklist

    return checklist.fence(s)
