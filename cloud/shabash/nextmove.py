"""What moves a thread on next: the one rule for its drawer and the terminal's status line.

  of_row(it, today)    the command that moves a row on: "pr", "test", "merge" or "" (work.build_work puts it on each row as
                       "next_cmd", which settle's review step reads)
  facts(it)            what the status line needs of a row beyond its list, saved by work.build_work in
                       ~/.shabash/next-moves.json by thread ID: its stage, whether it has a PR and its address, whether
                       it's yours
  for_thread(f, c, t)  the status line's move from those facts and the list as it is now: the same command, or the
                       next step not ticked while the work is in progress

A row's stage is the one the server gave it (settle.mark_stage: D85, the design review's R1), which the page draws
too; Not started counts as In progress for the next move. The PR comes from the row (by its branch, from GitHub),
never from a stamp only Shabash's own `gh pr create` leaves. The hooks carry a copy (mac/build.sh), so this imports
only the standard library."""

from __future__ import annotations

TYPE_CHECKING = False  # typing.TYPE_CHECKING without importing typing (the status line's start-up time)
if TYPE_CHECKING:
    from typing import Literal, TypedDict

    from typing_extensions import TypeGuard

    from kinds import Stage

    from records_carried import Checklist, ListFile, TestLine
    from records_row import Row, RowPart

    class Facts(TypedDict, total=False):
        """What work.build_work saves of a row for the status line, /thread and keep going (facts)."""

        stage: Stage  # the row's stage (settle.mark_stage)
        pr: bool  # it has a PR
        mine: bool  # it's the person's own work (mine)
        done: bool  # it's done
        url: str  # its PR's address, when it has one
        branches: list[str]  # the branches its work is open on, when that's more than one
        number: int  # its PR's number
        ci: str  # its PR's checks (cistate.ci_state: passing, failing, running...)
        review: str  # GitHub's review decision (APPROVED, CHANGES_REQUESTED, REVIEW_REQUIRED)
        held: str  # "after": its merge waits for the thread it carries on (settle.mark_reviews' merge-after)


# REVIEW_KINDS: a teammate's work you're asked about (work.js OTHERS); UNDER_WAY: Not started and In progress. Beside
# this file in the hooks
import kinds

FILE = "next-moves.json"  # in the data folder: {thread id: facts(row)}, written by work.build_work


def mine(it: Row) -> bool:
    """Your own work: not a teammate's PR you're asked to review (work.js mineItem)."""
    return (
        it.get("kind") not in kinds.REVIEW_KINDS
        and (it.get("pr") or {}).get("mine") is not False
        and it.get("state") != "team"
    )


def open_tests(c: ListFile | Checklist | None, today: str) -> list[TestLine]:
    """The list's checks still to try: failed, or not tried and not one that takes a while of use before its day."""
    tests: list[TestLine] = (c.get("tests") if c else None) or []  # listchecks.tests_in's, as the engine reads a list
    return [
        t
        for t in tests
        if t.get("result") == "failed"
        or (not t.get("result") and (t.get("kind") != "time" or not t.get("until") or str(t["until"]) <= today))
    ]


def command(st: Stage | None, pr: bool, c: ListFile | Checklist | None, today: str) -> str:
    """In review: /test while a check is still to try, else /merge. In progress with every step ticked and no PR: /pr.
    Else ""."""
    if st == "pr":
        return "test" if open_tests(c, today) else "merge"
    if st in kinds.UNDER_WAY and c and c.get("total") and c.get("done", 0) >= c["total"] and not pr:
        return "pr"
    return ""


def of_row(it: Row, today: str) -> str:
    """The command that moves a row on, or "" for someone else's work or a finished row."""
    if not mine(it) or it.get("state") == "done":
        return ""
    return command(it["stage"], bool(it.get("pr")), it.get("checklist"), today)


def open_branches(it: Row) -> list[str]:
    """The branches a row's work is open on: its own and its parts' (grouping), not the default branch, not merged or
    done. More than one is one thread's work split across branches (D70)."""
    out: list[str] = []
    xs: list[Row | RowPart] = [it, *(it.get("parts") or [])]
    for x in xs:
        if x.get("state") == "done" or (x.get("pr") or {}).get("merged") or x.get("on_default"):
            continue
        if x.get("branch") and x["branch"] not in out:
            out.append(str(x["branch"]))
    return out


def facts(it: Row) -> Facts:
    """What the status line, /thread and keep going need of a row beyond its list: its PR's address too, for /thread
    to give, and the branches its work is open on when that's more than one."""
    pr, split = it.get("pr") or {}, open_branches(it)
    out: Facts = {"stage": it["stage"], "pr": bool(pr), "mine": mine(it), "done": it.get("state") == "done"}
    if pr.get("url"):
        out["url"] = pr["url"]
    if len(split) > 1:
        out["branches"] = split
    # what the window says of it, for Claude's note each turn (said), in fixed words only, never a row's own text: its
    # PR's number, checks, review and whether its merge waits on another thread, so Claude's note never says finished
    # while the row says Not started
    rv = it.get("review")
    if rv and rv["step"] == "merge-after":  # a merge that waits on another thread (one held by CI says so in ci)
        out["held"] = "after"
    if pr.get("number"):
        out["number"] = pr["number"]
    if pr.get("ci"):
        out["ci"] = pr["ci"]
    if pr.get("review"):
        out["review"] = str(pr["review"])
    return out


STAGE_WORDS = {
    "todo": "Todo",
    "build": "In progress",
    "pr": "In review",
    "done": "Done",
}  # All work's tabs: the page's words (web/app/row-stage.js STAGE_WORDS)


def seen(home: str, tid: str | None) -> Facts | None:
    """A thread's facts as the app last saved them (FILE), or None before the app has saved its row."""
    import os
    import own  # Shabash's own files, never recorded as a read of the person's (beside this file in the hooks)

    f = (own.read_dict(os.path.join(home, FILE)) or {}).get(tid or "")  # none if the app hasn't saved any, or mid-write
    return of_saved(f) if isinstance(f, dict) else None


def _is_stage(v: object) -> TypeGuard[Stage]:
    return v in kinds.STAGES


def of_saved(f: dict[str, object]) -> Facts:
    """A row's facts as next-moves.json holds them, each only when it's of its kind (facts writes them so): a value
    of another kind, from a hand edit, is left out, as if it weren't saved."""
    out: Facts = {}
    if _is_stage(st := f.get("stage")):
        out["stage"] = st
    yes_no: tuple[Literal["pr", "mine", "done"], ...] = ("pr", "mine", "done")
    for b in yes_no:
        if isinstance(v := f.get(b), bool):
            out[b] = v
    texts: tuple[Literal["url", "ci", "review", "held"], ...] = ("url", "ci", "review", "held")
    for t in texts:
        if isinstance(w := f.get(t), str):
            out[t] = w
    if isinstance(n := f.get("number"), int) and not isinstance(n, bool):
        out["number"] = n
    if isinstance(bs := f.get("branches"), list):
        out["branches"] = [b for b in bs if isinstance(b, str)]
    return out


def said(f: Facts | None) -> str:
    """The row as the window shows it, for Claude's note each turn, in fixed words only (a row's own text can carry
    branch names and authors) and few of them (the note's word caps, tests/test_chat_notes.py): "; Shabash: In review, PR
    #<n>, checks passing, waiting for review, merges after another thread". "" before the app has seen it."""
    stage = STAGE_WORDS.get(str((f or {}).get("stage")), "")
    if not f or not stage:
        return ""
    parts = [stage]
    if f.get("number"):
        parts += [
            f"PR #{f['number']}",
            f"checks {f['ci']}" if f.get("ci") else "",
            REVIEW_WORDS.get(str(f.get("review")), ""),
        ]
    if f.get("held") == "after":
        parts.append("merges after another thread")
    return "; Shabash: " + ", ".join(x for x in parts if x)


# GitHub's review decision, in the words Claude's note says it (said)
REVIEW_WORDS = {
    "APPROVED": "approved",
    "CHANGES_REQUESTED": "changes requested",
    "REVIEW_REQUIRED": "waiting for review",
}


def for_thread(f: Facts | None, c: ListFile | None, today: str) -> tuple[str, str]:
    """The status line's move: ("command", "pr" | "test" | "merge"), ("step", the next step not ticked) or ("", "").
    f: the thread's facts as work.build_work last saved them (None before the app has seen its row: no command, since
    whether it has a PR isn't known); c: its list as it is now, so a step ticked a moment ago counts."""
    if not c or c.get("archived") or (f and (f.get("done") or not f.get("mine"))):
        return ("", "")
    cmd = command(f.get("stage"), bool(f.get("pr")), c, today) if f else ""
    if cmd:
        return ("command", cmd)
    if f and f.get("stage") not in kinds.UNDER_WAY:
        return ("", "")
    step = next((i["text"] for i in c.get("items") or [] if not i.get("done")), None)
    return ("step", str(step)) if step else ("", "")
