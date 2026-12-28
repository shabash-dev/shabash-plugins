"""Parse a list's tried lines: who tried a check and which tests a step names.

Who tried it is the line's "· by <name>" ending.

Pure text, so the hook and the list reader both use it.
"""

from __future__ import annotations

import re
import base, kinds
from checklist_text import ITEM, STEP_ID, TEST_BOX, TEST_LINE, as_shown, each_line, line_in_place, read_matched_words

TYPE_CHECKING = False  # typing.TYPE_CHECKING without importing typing (a hook's start-up time); mypy reads it as True

if TYPE_CHECKING:
    from kinds import TestKind
    from records_carried import TestLine


RISK_NONE = re.compile(r"^none\b", re.I)  # a Review Focus part with none says so in one line (standards.FOCUS_LINES)


def tests_in(text: str, steps: bool = False) -> list[TestLine]:
    """Return a list's or doc's checks in order, each with its kind, any waiting day and any result.

    [{"text", "kind": "claude" | "you" | "team" | "time", "until"?, "result"?: "passed" | "failed", "problem"?,
    "by"?}]. A line under Follow-up is one too: where it's written doesn't change what it asks. A line whose words
    open with "none" ("Test (you): none; nothing on screen changes") says there's no check, by the rule a Review
    Focus line with none is read (RISK_NONE), so it's no check: not shown, counted or waited for, as most such lines
    are the person's. steps: text is a list's, whose checks are its steps' sub-items, indented under them, as the
    checklist is the spec, each tagged with its step's spec id (part) when the step ends in one; a doc's start their
    line."""
    out: list[TestLine] = []
    lines = (text or "").split("\n")
    under = _under_steps(lines) if steps else [None] * len(lines)
    text = "\n".join(TEST_BOX.sub("- ", line.lstrip() if steps else line) for line in lines)
    for m in TEST_LINE.finditer(text):
        if RISK_NONE.match(read_matched_words(m, 3)):
            continue
        part = under[text.count("\n", 0, m.start())]
        said = (m.group(2) or "").lower()
        how = (m.group(1) or "").strip().lower()
        kind: TestKind = (
            "you" if how.startswith(("you", "me", "person")) else "team" if how.startswith("team") else "claude"
        )
        if "time" in how or "until" in how:
            kind = "time"
        d = re.search(r"\b(\d{4}-\d{2}-\d{2})\b", how)
        # who tried it, last (mark_test): "Test passed: the row opens · by you"; a failed one keeps what went wrong
        # before that: "Test failed: the row opens · Problem: it didn't · by Claude"
        body, by = split_by(read_matched_words(m, 3))
        asked, _, problem = body.partition(kinds.PROBLEM)
        t: TestLine = {"text": asked.strip(), "kind": kind}  # then each key it has, in this order
        if d:
            t["until"] = d.group(1)
        if part:
            t["part"] = part
        if kinds.is_test_result(said):  # TEST_LINE's group 2 is one of them, or nothing
            t["result"] = said
            if said == "failed" and problem.strip():
                t["problem"] = problem.strip()
            if by:
                t["by"] = by
        out.append(t)
    return out


def _under_steps(lines: list[str]) -> list[str | None]:
    """Return, for each of a list's lines, the step it sits under.

    Each is the spec id of the step it's indented under (`- [ ] Export CSV (S1)`), or None: a line at its start that
    isn't a step ends one."""
    out: list[str | None] = []
    now: str | None = None
    for line in lines:
        if m := ITEM.match(line):
            sid = STEP_ID.search(m.group(2).strip())
            now = sid.group(1) if sid else None
        elif line.strip() and not line[:1].isspace():
            now = None
        out.append(now)
    return out


BY = re.compile(r"\s+·\s+by\s+([^·]{1,40}?)\s*$")  # who tried it, at the end of a tried Test line


BY_TAIL = 120  # "· by <up to 40>" ends a tried line: looked for in its last this many characters only


def split_by(text: str) -> tuple[str, str]:
    """Return a check's line without its trailing "· by …", and who tried it, or "" when it doesn't say.

    Only the line's tail is searched: BY searched over a whole long line restarts at every space, a cost that grows
    with the square of its length, which took seconds on a line of thousands of spaces."""
    head = max(0, len(text) - BY_TAIL)
    m = BY.search(text, head)
    return (text[: m.start()], m.group(1).strip()) if m else (text, "")


def mark_check(
    now: str, text: str, result: str | None, problem: str, by: str, steps: bool = False
) -> list[tuple[int, int, str]]:
    """Return the edit that marks the first check asking for this with its result.

    There's none when no line asks it. The line becomes "Test(how) <result>: <asked>", with " · Problem: …" and
    " · by <who>" when said, keeping its bullet or box and its indent. steps: the text is a list's,
    whose checks are indented under their steps (tests_in). A line ends at any break the steps' reader ends one
    at, since a step can follow it, so a check whose words go on past one isn't found. The edit is
    checklist_text.put_edits's. Raises UnicodeEncodeError when problem or by can't be written as text."""
    for start, _, whole in each_line(now):
        line = whole.lstrip() if steps else whole
        box = TEST_BOX.match(line)  # a plan box's tried check: its box stays as it is
        m = TEST_LINE.match(line[box.end() :] if box else line)
        asked = split_by(read_matched_words(m, 3))[0].partition(kinds.PROBLEM)[0].strip() if m else ""
        if m and base.make_plain_line(as_shown(asked)) == base.make_plain_line(text):
            how = f" ({m.group(1).strip()})" if m.group(1) else ""
            said = (
                kinds.PROBLEM + base.make_plain_line(problem)[:200]
                if result == "failed" and base.make_plain_line(problem)
                else ""
            )
            who = f" · by {base.make_plain_line(by)[:40]}" if result and base.make_plain_line(by) else ""
            (said + who).encode()  # words from a request, never bytes the file had
            bullet = whole[: len(whole) - len(line)] + (
                line[: box.end()] if box else line[: len(line) - len(line.lstrip("-* \t"))]
            )
            new = f"{bullet}Test{how}{' ' + result if result else ''}: {asked}{said}{who}"
            return [line_in_place(now, (start, start + len(whole)), new)]
    return []
