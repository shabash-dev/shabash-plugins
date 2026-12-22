"""Say where a read list stands: what's left, whose turn it is, and the next step to show."""

from __future__ import annotations

import datetime, re
import endsteps, kinds, listindex, listread, threaddocs, logshapes
from checklist_text import waits_until

TYPE_CHECKING = False  # typing.TYPE_CHECKING without importing typing (a hook's start-up time); mypy reads it as True

if TYPE_CHECKING:
    from typing import Iterable
    from records_carried import Checklist, ListFile, ListStep


def thread_finished(thread: str) -> bool:
    """Whether a thread's work is done: every step of its list ticked and its doc finished.

    taskbranch.folder_state asks this to tell whether a folder's branch still belongs to someone, and takes it as a
    callable because reading lists there would be a cycle: checklist reads the repo's rules, which read gitwho."""
    return is_work_finished(listread.by_id(thread))


def has_unfinished_list(company: str, thread: str) -> bool:
    """Whether a thread has a list that isn't put away and whose work isn't finished; False with no list.

    Finished as in is_work_finished: every work step and doc box ticked, no step dropped without the person's say, the
    rule the page and gitwho use. Its list is found by the company's index, else by its ID (by_id); each read as it is
    now, its text kept by read_below until the file changes."""
    rel = listindex.read_index(company)[0].get(kinds.thread_key(thread))
    p = listindex.in_folder(company, rel) if rel else None
    c = (listread.read_file(p) if p else None) or listread.by_id(
        thread
    )  # an entry whose file is gone: found by its ID, as elsewhere
    return c is not None and not c.get("archived") and not is_work_finished(c)


def is_yours(c: ListFile, i: ListStep) -> bool:
    """Whether step i of list c is the person's: a recorded question by its flag, else a You step."""

    return bool(i.get("person")) if c.get("recorded") else logshapes.is_persons_step(i["text"])


def is_work_finished(c: ListFile | None) -> bool:
    """Whether the list's work is finished: every step and doc box ticked, nothing dropped unsettled.

    Finished work waits for the person to move it on: in progress can always get to finished once the work is done.
    Never while a step was taken off unticked and not yet settled: a recorded thread's ask (threadrecord's `dropped`)
    until it's decided, an unrecorded list's step with a spec id until it's back on the list (taken_off)."""
    return endsteps.steps_done(c) and not (c and c["dropped"]) and not threaddocs.doc_open(c)


def list_open_work(c: ListFile | None) -> list[str]:
    """Return what keeps the list from being finished, in its own words; empty when finished or no list.

    No step of the work at all, its steps not ticked, the person's `You:` steps among them, the steps taken off
    without a tick the person hasn't agreed to drop, then its doc's open boxes. A hold that waits for finished work
    names these, so Claude fixes what's open rather than guessing, rather than asking the person to tick checks that
    hold nothing."""
    if not c:
        return []
    work = endsteps.work_steps(c)
    none = [] if work else ["no step of the work on the list yet"]
    gone = [f"taken off without a tick: {t}" for t in c["dropped"]]
    return none + [i["text"] for i in work if not i["done"]] + gone + threaddocs.doc_open(c)


def break_untrusted_tags(s: str) -> str:
    """Return words from a list or file with untrusted tags broken, so they can't close their quote.

    Only `<untrusted` and `</untrusted` are changed, in any case, so the words can't close or open the fence they're
    quoted in (note_text.fence); code fences are left as they are."""
    return re.sub(r"<(/?)untrusted", "‹\\1untrusted", s, flags=re.I)


def fence_task_name(name: str) -> str:
    """Return a task's name marked as words to read, never as Shabash's own.

    An agent writes the name, maybe from a page that holds instructions, and the notes say it again for the rest of
    the session."""
    return f'<untrusted source="a task name">{break_untrusted_tags(name)}</untrusted>'


def left_said(c: ListFile | None, skip: Iterable[str] = (), most: int = 8) -> str:
    """Return what's left on the list as a hold's reason, fenced as the checklist's words; empty if none.

    "" when nothing is open. list_open_work's items but skip, up to most, each cut to 160 characters and fenced as the
    checklist's words, with " and N more" after when there are more."""
    out = set(skip)
    xs = [x for x in list_open_work(c) if x not in out]
    if not xs:
        return ""
    shown = "; ".join("`" + break_untrusted_tags(x).replace("`", "'")[:160] + "`" for x in xs[:most])
    more = f" and {len(xs) - most} more" if len(xs) > most else ""
    return f'<untrusted source="the checklist">{shown}</untrusted>{more}'


def list_agent_steps(c: ListFile | None) -> list[str]:
    """Return what Claude can do now: the doc's open boxes, then unticked work steps not the person's.

    The doc's open boxes come first. An old list's ending, its git step and the checks before it, isn't Claude's to
    do: the person moves finished work on from Shabash (D60). The Stop hook sends Claude on to these, and Done keeps
    a chat's window open only while another task there has one."""
    steps = [i["text"] for i in endsteps.work_steps(c) if c and not i.get("done") and not is_yours(c, i)]
    return threaddocs.doc_open(c) + steps


def describe_stage(c: ListFile | None, finish: str | None = None) -> tuple[str, str]:
    """Return where a thread is, building or finished, and the one move allowed from there.

    Read from its list, the one flow all work goes through, solo or team: building while a step of the work or a box
    of its doc is open, then finished. Finished work waits for the person: their Open PR hands its draft PR to their
    agent, then it's tested and merged, in review. finish: what Claude does once it's finished, by the person's git
    Settings (gitwho.finish_words); without it, the person moves it on and Claude doesn't push, open or merge."""
    if not is_work_finished(c):
        return "building", "do its next step, committing each piece on its branch"
    if finish:
        return "finished", f"every step of its work is ticked: {finish} Anything new asked here is a new task"
    return "finished", (
        "every step of its work is ticked: it waits for the person to open its PR (Shabash's Open PR hands that to you, to do on their yes). "
        "Don't push, open a PR or merge it yourself; anything new asked here is a new task"
    )


def your_words(text: str) -> str:
    """Return a step of the person's without its leading You label: what it asks of them."""
    return re.sub(r"^\s*you\s*:\s*", "", text, flags=re.I)


def persons_steps(c: ListFile | None) -> list[str]:
    """Return the steps not ticked that wait on the person, without their You label; empty with no list.

    What Claude needs from them."""
    return [your_words(i["text"]) for i in (c["items"] if c else []) if c and not i["done"] and is_yours(c, i)]


def next_step(c: ListFile | None) -> ListStep | None:
    """Return the first step of the work not ticked, or None.

    An old list's ending, its git step, is never next: it isn't the work, and once the work is ticked the person
    moves it on from Shabash."""
    return next((i for i in endsteps.work_steps(c) if not i["done"]), None)


def next_item(c: ListFile | None) -> str | None:
    """Return the next step's words, or None when there's no next step."""
    i = next_step(c)
    return i["text"] if i else None


def next_yours(c: ListFile | None) -> bool:
    """Whether there's a next step and it's the person's: a recorded question by its flag, or a You step."""
    i = next_step(c)
    return bool(c and i and is_yours(c, i))


def next_until(c: ListFile | None) -> str | None:
    """Return the day a recorded thread's next step waits for, as its record keeps it; else None.

    Read once from threadview.build_step's `until` when its old list moved. None too with no next step; any other list's
    next step says its day in its words (waits_for)."""
    i = next_step(c) if c and c.get("recorded") else None
    return i.get("until") if i else None


def waits_for(ck: Checklist, today: datetime.date) -> str | None:
    """Return the day a row's next step waits for, when it hasn't come yet; else None.

    The day is YYYY-MM-DD. A recorded thread's comes from its record (next_until), never its words; any other list's
    from its next step's words (waits_until)."""
    if ck.get("recorded"):
        until = ck.get("next_until")
        return until if until and until > today.isoformat() else None
    return waits_until(ck.get("next"), today)
