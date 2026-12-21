"""Add, tick and follow up a list's steps in its file."""

from __future__ import annotations

import re
import base, endsteps, listchecks, listindex, listread, standards, threaddocs
from checklist_text import FOLLOW, ITEM, REVIEW, TEST_RESULTS, follow_text, item_line

TYPE_CHECKING = False  # typing.TYPE_CHECKING without importing typing (a hook's start-up time); mypy reads it as True

if TYPE_CHECKING:
    from records_carried import ListFile


def mark_test(p: str, text: str, result: str | None, problem: str = "", by: str = "you") -> ListFile | None:
    """Mark the first check asking text, on the list or else its thread doc, passed, failed or not tried.

    result is passed, failed, with what went wrong when said, or None for not tried yet; by is who tried it: "you"
    from the page, "Claude" from a chat. The doc's checks are looked at only with design checks on. Nothing else in
    the file changes, and the file is written. Returns the list as read again, or None when the list can't be read,
    result isn't a check's result, or no file has such a line. Raises OSError when the write fails."""
    if result not in TEST_RESULTS + (None,):
        return None
    with listindex.lock_list(p):  # read inside the lock: another press's or a hook's change is kept
        c = listread.read_file(p)
        if not c:
            return None
        for where, now in [(p, c["text"]), *threaddocs.doc_files(p)]:
            got = listchecks.mark_check(now, text, result, problem, by, where == p)
            if got is not None:
                listindex.write_file(where, got)
                return listread.read_file(p)
    return None


def follow_up_to_steps(p: str, text: str) -> ListFile | None:
    """Move a follow-up into the list's steps, unticked, where a new step goes, and return the list.

    It's taken from under Follow-up, its heading too once it holds nothing: the person's Add to steps. The list is
    written once, without the follow-up and with its words whole as a step; none is added when an open step already
    says it. With no list, or text that isn't one of its follow-ups, the list comes back unchanged. Raises OSError
    when the write fails."""
    with listindex.lock_list(p):  # read inside the lock: another press's or a hook's change is kept
        c = listread.read_file(p)
        if not c or text not in c.get("follow_up", []):
            return c
        out: list[str] = []
        below = taken = False
        for line in c["text"].splitlines():
            below = below or bool(FOLLOW.match(line))  # every line after Follow-up, as parse reads them
            if below and not taken and follow_text(line) == text:
                taken = True
                continue
            out.append(line)
        # a Follow-up heading goes too once nothing after it is a follow-up (parse reads every line after it) and nothing
        # else is under it before the next heading
        i = next((j for j, x in enumerate(out) if FOLLOW.match(x)), None)
        if i is not None:
            rest = out[i + 1 :]
            end = next((j for j, x in enumerate(rest) if x.startswith("#")), len(rest))
            if not any(x.strip() for x in rest[:end]) and not any(follow_text(x) for x in rest):
                del out[i : i + 1 + end]
                while out and not out[-1].strip():
                    out.pop()
        if not any(_same_step(i["text"], text) for i in c["items"] if not i["done"]):
            out = _with_step(out, c, text)
        listindex.write_file(c["path"], "\n".join(out) + "\n")
        return listread.read_file(c["path"])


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
    step of the person's being asked again. Raises OSError when the write fails."""
    with listindex.lock_list(p):  # read inside the lock: another press's or a hook's change is kept
        c = listread.read_file(p)
        text = base.make_plain_line(text)
        if len(text) > 160:
            text = text[:159].rsplit(" ", 1)[0].rstrip(",;:") + "…"  # on a whole word, never mid-word ("…check the j")
        if (
            not c
            or not text
            or any(
                _same_step(i["text"], text) and not (i["done"] and text.lower().startswith("you:")) for i in c["items"]
            )
        ):
            return c
        listindex.write_file(c["path"], "\n".join(_with_step(c["text"].splitlines(), c, text)) + "\n")
        return listread.read_file(c["path"])


def _with_step(lines: list[str], c: ListFile, text: str) -> list[str]:
    """Return a list's lines with a step added, unticked, where a new step goes.

    add_step says where that is. The lines hold the steps of c, the list as read."""
    k = endsteps.git_step(c)
    # just above the git step, and above the production check and the clean-up step right before it, which stay next to
    # the commit
    while (
        k is not None
        and k > 0
        and (
            base.make_plain_line(c["items"][k - 1]["text"])
            in (endsteps.CHECKED, endsteps.CHECKED_PR, endsteps.CHECKED_SELF)
            or standards.is_end(base.make_plain_line(c["items"][k - 1]["text"]))
        )
    ):
        k -= 1
    if k is None and c["items"] and standards.is_end(base.make_plain_line(c["items"][-1]["text"])):
        k = len(c["items"]) - 1  # a list with no git step: above the clean-up step, which stays last
    at = k if k is not None else len(c["items"])  # the index the new step takes
    out: list[str] = []
    n, done, below = -1, False, False
    for line in lines:
        below = below or bool(FOLLOW.match(line)) or bool(REVIEW.match(line))  # In review's steps aren't the work
        m = ITEM.match(line)
        if m and not below and m.group(1) != ">":
            n += 1
            if n == at and not done:
                out.append(item_line(text))
                done = True
        elif below and not done:
            while out and not out[-1].strip():
                out.pop()  # after the last step, before the blank line and Follow-up
            out += [item_line(text), ""]
            done = True
        out.append(line)
    if not done:
        while out and not out[-1].strip():
            out.pop()
        out.append(item_line(text))
    return out


def tick_file(p: str, index: int, done: bool) -> ListFile | None:
    """Tick or untick a step above Follow-up, by its place, and return the list as read again.

    Steps marked as started on their own are skipped in the count. Nothing else in the file changes. With no list or
    a place past its steps, the list comes back unchanged. Raises OSError when the write fails."""
    with listindex.lock_list(p):  # read inside the lock: a second tick at once is kept, never written over
        c = listread.read_file(p)
        if not c or not 0 <= index < len(c["items"]):
            return c
        out, k, below = [], -1, False
        for line in c["text"].splitlines():
            below = below or bool(FOLLOW.match(line))
            m = ITEM.match(line)
            if m and not below and m.group(1) != ">":
                k += 1
                if k == index:
                    line = line.replace(f"[{m.group(1)}]", "[x]" if done else "[ ]", 1)
            out.append(line)
        listindex.write_file(c["path"], "\n".join(out) + "\n")
        return listread.read_file(c["path"])


def start_follow_up(c: ListFile | None, text: str, branch: str) -> None:
    """Mark a follow-up started as its own task on its parent list, so it isn't started twice.

    The follow-up's line is marked started, with its branch. With no list, or no follow-up with these words, nothing
    is written. Raises OSError when the write fails."""
    if not c:
        return
    with listindex.lock_list(c["path"]):  # the list as it is now, inside the lock, not as c was read before it
        now = listread.read_file(c["path"]) or c
        lines, below = now["text"].splitlines(), False
        for i, l in enumerate(lines):
            below = below or bool(FOLLOW.match(l))
            body = follow_text(l) if below else None  # one still open, as parse lists it: never one already ticked
            if body is not None and body.strip() == text.strip():
                lines[i] = f"- [>] {body.strip()} → `{branch}`"
                listindex.write_file(c["path"], "\n".join(lines) + "\n")
                return
