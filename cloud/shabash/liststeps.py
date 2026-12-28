"""Add, tick and follow up a list's steps in its file."""

from __future__ import annotations

import functools, re
import base, endsteps, listchecks, listindex, listread, standards, threaddocs
from checklist_text import (
    FOLLOW,
    ITEM,
    TEST_RESULTS,
    as_shown,
    each_line,
    follow_text,
    item_line,
    list_parts,
    parse_checklist,
)

TYPE_CHECKING = False  # typing.TYPE_CHECKING without importing typing (a hook's start-up time); mypy reads it as True

if TYPE_CHECKING:
    from records_carried import ListFile, ListStep


def mark_test(p: str, text: str, result: str | None, problem: str = "", by: str = "you") -> ListFile | None:
    """Mark the first check asking text, on the list or else its thread doc, passed, failed or not tried.

    result is passed, failed, with what went wrong when said, or None for not tried yet; by is who tried it: "you"
    from the page, "Claude" from a chat. The doc's checks are looked at only with design checks on. Nothing else in
    the file changes, and the file is written. Returns the list as read again, or None when the list can't be read,
    result isn't a check's result, or no file has such a line. Raises OSError when editing the file fails."""
    if result not in TEST_RESULTS + (None,):
        return None
    with listindex.lock_list(p):  # read inside the lock: another press's or a hook's change is kept
        if not listread.read_file(p):
            return None
        for where in (p, *(doc for doc, _ in threaddocs.doc_files(p))):
            mark = functools.partial(listchecks.mark_check, text=text, result=result, problem=problem, by=by)
            if listindex.edit_file(where, None, functools.partial(mark, steps=where == p)):
                return listread.read_file(p)
    return None


def follow_up_to_steps(p: str, text: str) -> ListFile | None:
    """Move a follow-up into the list's steps, unticked, where a new step goes, and return the list.

    It's taken from under Follow-up, its heading too once it holds nothing: the person's Add to steps. The list is
    written once, without the follow-up and with its words whole as a step; none is added when an open step already
    says it. With no list, or text that isn't one of its follow-ups, the list comes back unchanged. Raises OSError
    when editing the file fails."""
    with listindex.lock_list(p):  # read inside the lock: another press's or a hook's change is kept
        c = listread.read_file(p)
        if not c:
            return None
        words: str | None = None  # as the file has them, once it's taken: a byte that isn't text goes with them
        steps: list[ListStep] = []  # as they were with Follow-up there: without it, what was under it can be steps too

        def take(now: str) -> list[tuple[int, int, str]]:
            nonlocal words, steps
            steps = _steps(now)
            for start, end, line in each_line(now, list_parts(now)[1]):  # to the end, as parse reads them
                said = follow_text(line)
                if said is not None and as_shown(said) == text:
                    words = said
                    return [(start, end, "")]
            return []

        def put(now: str) -> list[tuple[int, int, str]]:
            there = any(_same_step(i["text"], text) for i in steps if not i["done"])
            return [] if words is None or there else _put_step(now, words, endsteps.git_step(c, steps), steps)

        listindex.edit_file(p, None, take, lambda now: _drop_empty_follow_up(now) if words is not None else [], put)
        return listread.read_file(p)


def _drop_empty_follow_up(now: str) -> list[tuple[int, int, str]]:
    """Return the edit that takes out a list's Follow-up heading, or none while something is under it.

    It goes once nothing after it is a follow-up (parse reads every line after it) and nothing else is under it before
    the next heading. The blank lines above one that ends the list go too."""
    m = FOLLOW.search(now)
    if not m:
        return []
    rest = list(each_line(now, m.end()))
    stop = next((start for start, _, line in rest if line.startswith("#")), len(now))
    if any(line.strip() if start < stop else follow_text(line) is not None for start, _, line in rest):
        return []
    return [(m.start() if stop < len(now) else _last_said(now, m.start()), stop, "")]


def _last_said(now: str, stop: int) -> int:
    """Return where the last line before stop that isn't blank ends, its newline counted; 0 with none.

    Only a newline ends it: another line break after its words, such as a form feed, is part of it."""
    said = len(now[:stop].rstrip())
    newline = now.find("\n", said, stop)
    return 0 if not said else newline + 1 if newline >= 0 else stop


def step_words(t: object) -> set[str]:
    """Return a step's words in small letters, without common little words, for telling two steps apart."""
    return set(re.findall(r"[a-z0-9']+", base.make_plain_line(t).lower())) - {
        "the",
        "a",
        "an",
        "that",
        "this",
        "there",
        "it",
        "and",
        "then",
        "you",
    }


def _same_step(a: object, b: object) -> bool:
    """Whether two steps say the same thing: the same words, or nearly.

    Otherwise two steps worded a little differently, such as "check the one line lands unsent" and "check that one
    line lands there unsent.", were both on a list. Steps with no words are never the same."""
    x, y = step_words(a), step_words(b)
    return bool(x and y) and (x == y or len(x & y) / len(x | y) >= 0.8)


def add_step(p: str, text: object) -> ListFile | None:
    """Add a step to the list, unticked, above its git step and the check before it, and return the list.

    With no git step it goes before In review or Follow-up, else last. The text is plain, cut to 160 characters on a
    word. Nothing is written when there's no list or text, or the list already has the step, unless that's a ticked
    step of the person's being asked again. Raises OSError when editing the file fails."""
    with listindex.lock_list(p):  # read inside the lock: another press's or a hook's change is kept
        c = listread.read_file(p)
        if not c:
            return None
        words = base.make_plain_line(text)
        if len(words) > 160:
            words = words[:159].rsplit(" ", 1)[0].rstrip(",;:") + "…"  # on a whole word, never mid-word

        def put(now: str) -> list[tuple[int, int, str]]:
            steps, again = _steps(now), words.lower().startswith("you:")
            if not words or any(_same_step(i["text"], words) and not (i["done"] and again) for i in steps):
                return []
            words.encode()  # words from a request that aren't text raise here, with nothing written
            return _put_step(now, words, endsteps.git_step(c, steps), steps)

        listindex.edit_file(p, None, put)
        return listread.read_file(p)


def _steps(now: str) -> list[ListStep]:
    """Return the steps in a list's text, in order, worded as the page shows them."""
    return parse_checklist(as_shown(now))[0]


def _put_step(now: str, words: str, k: int | None, items: list[ListStep]) -> list[tuple[int, int, str]]:
    """Return the edit that adds a step to a list's text, unticked, where a new step goes.

    add_step says where that is, going by items, the list's steps, and k, its git step's place among them. A step put
    at the very end of a text with no last line ending has none either."""
    # just above the git step, and above the production check and the clean-up step right before it, which stay next to
    # the commit
    while (
        k is not None
        and k > 0
        and (
            base.make_plain_line(items[k - 1]["text"]) in (endsteps.CHECKED, endsteps.CHECKED_PR, endsteps.CHECKED_SELF)
            or standards.is_end(base.make_plain_line(items[k - 1]["text"]))
        )
    ):
        k -= 1
    if k is None and items and standards.is_end(base.make_plain_line(items[-1]["text"])):
        k = len(items) - 1  # a list with no git step: above the clean-up step, which stays last
    at = k if k is not None else len(items)  # the index the new step takes
    end = list_parts(now)[0]
    steps = _steps_at(now)
    if at < len(steps):
        start = steps[at][0]
        return [(start, start, _line_start(now, start) + item_line(words) + "\n")]
    last = _last_said(now, end)  # after it, in place of the blank lines before Follow-up or In review
    after = "\n\n" if end < len(now) else "" if _line_start(now, len(now)) else "\n"
    return [(last, end, _line_start(now, last) + item_line(words) + after)]


def _line_start(now: str, at: int) -> str:
    """Return the newline a new line put at this place needs before it, if any.

    It's "" at the start and after a newline. Another line break, such as a line separator, doesn't count: a check's
    line goes on past it (tests_in)."""
    return "" if now[:at][-1:] in ("", "\n") else "\n"


def _steps_at(now: str) -> list[tuple[int, int]]:
    """Return where each of a list's steps starts and where the mark in its box is.

    They're the ones parse_checklist lists, in its order. One marked as started on its own is no step."""
    lines = ((start, ITEM.match(line)) for start, _, line in each_line(now, 0, list_parts(now)[0]))
    return [(start, start + m.start(1)) for start, m in lines if m and m.group(1) != ">"]


def tick_file(p: str, index: int, done: bool, ending: bool = False) -> ListFile | None:
    """Tick or untick a step above Follow-up, by its place, and return the list as read again.

    Steps marked as started on their own are skipped in the count. Nothing else in the file changes. With no list or
    a place past its steps, the list comes back unchanged. ending: the step meant is the list's git step; when that's
    no longer the step there, nothing is ticked and None is returned. Raises OSError when editing the file fails."""
    with listindex.lock_list(p):  # read inside the lock: a second tick at once is kept, never written over
        if not listread.read_file(p):
            return None
        moved = False

        def tick(now: str) -> list[tuple[int, int, str]]:
            nonlocal moved
            moved = ending and endsteps.git_step(None, _steps(now)) != index
            there = dict(enumerate(_steps_at(now))).get(index)
            return [] if moved or not there else [(there[1], there[1] + 1, "x" if done else " ")]

        listindex.edit_file(p, None, tick)
        return None if moved else listread.read_file(p)


def start_follow_up(c: ListFile | None, text: str, branch: str) -> None:
    """Mark a follow-up started as its own task on its parent list, so it isn't started twice.

    The follow-up's line is marked started, with its branch. With no list, or no follow-up with these words, nothing
    is written. Raises OSError when editing the file fails."""
    if not c:
        return
    with listindex.lock_list(c["path"]):  # the list as it is now, inside the lock, not as c was read before it
        was = listread.read_file(c["path"]) or c

        def start(now: str) -> list[tuple[int, int, str]]:
            for at, _, line in each_line(now, list_parts(now)[1]):
                body = follow_text(line)  # one still open, as parse lists it: never one already ticked
                if body is not None and as_shown(body).strip() == text.strip():
                    return [(at, at + len(line), f"- [>] {body.strip()} → `{branch}`")]
            return []

        listindex.edit_file(c["path"], was["text"], start)
