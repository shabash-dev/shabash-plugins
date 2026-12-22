"""Write a new list for a thread, seeded with its steps, and register it in the company's index."""

from __future__ import annotations

import base, endsteps, levers, listindex, listread, threadid, logshapes, threadlog
from checklist_text import REVIEW_HEAD, SEEDED, TEST_LINE, item_line, STEP_ID, repo_list

TYPE_CHECKING = False  # typing.TYPE_CHECKING without importing typing (a hook's start-up time); mypy reads it as True

if TYPE_CHECKING:
    from typing import Mapping
    from typing_extensions import Unpack
    from records_files import ChecklistIds
    from records_carried import ListFile


def log_steps(c: ListFile | None) -> None:
    """Save a list a hook just read to its thread's own log, so steps taken off can be told later.

    The log (threadlog.keep_list) keeps it whole when it isn't the log's last: each step's words, its spec id when it
    has one, and whether it's ticked. Called by the hooks where they read a list an agent made or changed, or the
    list of the thread a prompt is for; never by the app's reads, which would each pay for the log. When the log is
    behind, the list is read from its file again under the log's lock, and that is kept: a hook holding an older read
    never writes over a newer one. Shabash's own draft, a list put away in done/, a list that is no one thread's own,
    and one whose thread has no log write nothing. An index that can't be read is said in errors.log. Never raises."""
    if not c or c.get("archived") or c.get("seeded"):
        return

    p = c["path"]
    try:
        tids = listindex.threads_of_file(p)
    except OSError:  # the index can't be read: the hook goes on, and the log is behind until the next read
        return base.log_failure("listwrite.log_steps")
    if len(tids) != 1:
        return

    def steps(of: ListFile | None) -> list[logshapes.Step] | None:
        """Return a list's steps as its log keeps them; None for no list, a draft, or a list put away.

        Each is {"text", "id"?, "done"}, with the spec id at the end of its words when it has one."""
        if not of or of.get("archived") or of.get("seeded"):
            return None
        out: list[logshapes.Step] = []
        for i in of["items"]:
            m = STEP_ID.search(i["text"].rstrip())
            out.append(
                {"text": i["text"], "id": m.group(1), "done": i["done"]}
                if m
                else {"text": i["text"], "done": i["done"]}
            )
        return out

    threadlog.keep_list(
        listindex.DATA, threadid.resolve_any_id(next(iter(tids))), steps(c) or [], lambda: steps(listread.read_file(p))
    )


def write_draft_list(
    company: str,
    key: str,
    title: str,
    b: Mapping[str, object],
    before: list[str] | None = None,
    **ids: Unpack[ChecklistIds],
) -> ListFile | None:
    """Write a first draft list for this work from what's known, and return it; never overwrites a list.

    A step to check what's left against the code, and the repo's review steps last. Marked seeded until Claude checks
    it against the code. A list this work already has is returned as it is. The draft is filed under the work's names
    in the index."""
    have = listread.find_list(company, key=key, **ids)
    if have:
        return have
    p = listindex.make_list_path(company, key)
    lines = [f"# {title}", SEEDED, ""]
    if b.get("goal"):
        lines += [f"The task: {b['goal']}", ""]
    # the work alone (D60): a step to check what's left, then the repo's review steps under In review
    lines += [item_line("Check what's left against the code")]
    lines += review_lines(before)
    return _write_seeded(company, key, p, lines, ids)


def _write_seeded(
    company: str, key: str, p: str, lines: list[str], ids: ChecklistIds, new: bool = False
) -> ListFile | None:
    """Save a list Shabash drafted at p, file it under this work in the index, and return it as read back.

    For write_draft_list, and for write_list's with new, a new file only: one already there is kept, never written over.
    None when the file can't be written. A failure to file it in the index is said in errors.log."""
    try:
        listindex.write_file(
            p, "\n".join(lines) + "\n", new
        )  # makes its folder; new: two hooks at once never write it twice
    except FileExistsError:  # new, and another hook wrote it first: register and read that one
        pass
    except OSError:  # a link (or anything but a plain file) where the list goes: no list, and the build goes on
        return None
    try:
        listindex.register_list(company, p, key=key, **ids)
    except OSError:
        # the index can't be written: the list is still found by its file name (find_list's fallback)
        base.log_failure("listindex.register")
    return listread.read_file(p)


def write_list(
    company: str,
    key: str,
    title: object,
    items: object,
    repos: object = None,
    before: list[str] | None = None,
    **ids: Unpack[ChecklistIds],
) -> ListFile | None:
    """Write the to-do list an agent gave for a new task as this work's own list, and return it.

    The list Claude or Codex wrote with a new task's name (the task mark, marks.py): its own list, not a draft.
    items: "text" or {"text", "done"}, each cut to MARK_STEP_CHARS characters, at most LIST_STEPS_KEPT_MAX
    (levers). A check written as a step goes under
    the step above it. Steps that say how work ends in git are dropped (D60), unless every step does, when the first
    is kept; the repo's review steps go under In review. Never overwrites a list this work already has: returns the
    one it has. None with no steps of the work."""
    have = listread.find_list(company, key=key, **ids)
    if have:
        return have
    given = items if isinstance(items, (list, tuple)) else []  # a list of steps (one string is no list)
    said = [(i.get("text"), i.get("done")) if isinstance(i, dict) else (i, False) for i in given]
    steps = [(base.make_plain_line(t)[: levers.MARK_STEP_CHARS], done) for t, done in said if base.make_plain_line(t)][
        : levers.LIST_STEPS_KEPT_MAX
    ]
    # a check written as a step is a sub-item of the step above it, the first's for one above them all, so a `- [ ]
    # Test:` box never counts as work and holds the thread open; each step's checks are under it; the steps are the
    # work alone
    work = [(t, done) for t, done in steps if not TEST_LINE.match(t)]
    if not work:
        return None
    p = listindex.make_list_path(company, key)
    # the list is the work alone (D60): no git step or check. A git step the agent wrote is taken off wherever it
    # sits, even above a last step, where it would hold its own merge (moving the work on is the person's Done, or
    # Claude's once every step is ticked), and the repo's steps for review (a
    # migration applied, a deploy, a sign-off: repo_rules.ship_tail) go under In review
    keep = [not endsteps.is_ending(t) for t, _ in work]
    keep = keep if any(keep) else [k == 0 for k in range(len(work))]
    shown: list[list[str]] = []  # each kept step's line, then its checks, by its place, so two alike keep their own
    above: list[str] = []  # checks above every kept step: the first's
    n = 0
    for t, done in steps:
        if TEST_LINE.match(t):
            (shown[-1] if shown else above).append("  " + t)
            continue
        shown += [[item_line(t, done)]] if keep[n] else []
        n += 1
    shown[0][1:1] = above
    # no "Standards that apply" first step or clean-up last step: the thread's doc names the standards
    # it read (list_note.doc_line), and the tick that finishes a list asks for the clean-up (cleanup_ask.end_ticked)
    names = repo_list(repos)  # repos: the work's repos, when it names them
    lines = [f"# {base.make_plain_line(title) or 'Work'}"] + (["Repos: " + ", ".join(names)] if names else []) + [""]
    lines += [line for step in shown for line in step]
    lines += review_lines(before)
    return _write_seeded(company, key, p, lines, ids, new=True)


def make_list(company: str, key: str, text: str, **ids: Unpack[ChecklistIds]) -> ListFile | None:
    """Return this work's list, writing a typed thread's list from its record's text when it has none.

    The text is what its record gives (threadfiles.render_files), filed under its thread as write_list files one. Never
    written over; None when it can't be made."""
    return listread.find_list(company, key=key, **ids) or _write_seeded(
        company, key, listindex.make_list_path(company, key), text.splitlines(), ids, True
    )


def review_lines(before: list[str] | None) -> list[str]:
    """Return the In review section for the repo's review steps, or no lines when there are none.

    The steps are repo_rules.ship_tail's before."""
    return ["", REVIEW_HEAD] + [item_line(b) for b in before] if before else []
