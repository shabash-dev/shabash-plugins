"""A list's text as checklist.py reads it (its part for the words alone): the patterns for each kind of line, a step's
line written and read back, and the steps parsed out of a list's text. It reads no file and keeps no state, so it holds
nothing a test sets; checklist.py re-exports every public name. Standalone like checklist.py (kinds.py alone), so the
hooks can use it as is."""

from __future__ import annotations

import re
import kinds

TYPE_CHECKING = False  # typing.TYPE_CHECKING without importing typing (a hook's start-up time); mypy reads it as True

if TYPE_CHECKING:
    from kinds import StepKind, StepResult
    from records import ListStep


class Line:
    """A one-line pattern matched against a line with its trailing spaces off (25 Oct): written as `(.+)$`, it reads
    the rest of the line in one pass, where `(.+?)\\s*$` retried at every run of spaces and grew with the square of
    the line's length (7.6 s on a step with 40,000 spaces). Its groups are what the lazy form gave."""

    def __init__(self, pattern: str, blank: str = "") -> None:
        self.pattern, self.blank = re.compile(pattern), re.compile(blank) if blank else None

    def match(self, line: str) -> re.Match[str] | None:
        # blank: the line read whole when it's only spaces after its start, which the lazy form gave its last space
        return self.pattern.match(line.rstrip()) or (self.blank.match(line) if self.blank else None)


ITEM = Line(r"^\s*[-*]\s+\[( |x|X|>)\]\s+(.+)$", r"^\s*[-*]\s+\[( |x|X|>)\]\s+(\s)$")  # "- [ ]  ": a step, " "
FOLLOW = re.compile(r"(?im)^##\s*follow[- ]?ups?\b.*$")
# A list is the work alone (D60, Robin, 13 Oct: "i want the tasks to be pure to the work, so that they can actually
# finish"): what's tried goes in `Test:` lines, under each step since 3 Dec and under Testing on a list from before
# (and in a typed thread's spec), and what has to happen in review (a migration applied, a deploy, a sign-off) under
# In review. Neither counts toward the list being finished
TESTING = "## Testing"
REVIEW = re.compile(r"(?im)^##\s*in review\b.*$")
REVIEW_HEAD = "## In review"
# the repos a task's work goes in, by name, under its title (docs/WHERE-WORK-LIVES.md): only for work from a folder of repos
REPOS = re.compile(r"(?im)^Repos:[ \t]*(.*)$")
# the thread this one follows up on (open or merged), by its id: links run in a line through time, never parent and child (Robin,
# 9 Oct: "it's linear, not a hierarchy"), kept in the list so the link outlives the chat's marks
CARRIES_ON = re.compile(r"(?im)^Carries on:[ \t]*([A-Za-z0-9/._:-]+)[ \t]*$")
FOLLOWS_ID = re.compile(r"[A-Za-z0-9/._:-]+")  # the thread a recorded one carries on, as that line names one
# the PR a list shipped in, as archive writes it when the PR merged: its thread is merged, Done by itself (settle)
MERGED_LINE = "Merged in #{number} on {day}."
MERGED_IN = re.compile(r"(?m)^Merged in #(\d+) on \d{4}-\d\d-\d\d\.[ \t]*$")
# whose work it is when it's someone else's: a part handed to another engineer (docs/HOW-EACH-REPO-SHIPS.md)
# what shows a finished task's goal is met, in Claude's words: the commit, the test that passed, the page (Robin, 9 Oct;
# docs/HOW-EACH-REPO-SHIPS.md piece 6). Shown on the row; done never waits for it
PROOF = re.compile(r"(?im)^Proof:[ \t]*(\S[^\n]*)$")  # the rest of the line: words(), cut to levers.PROOF_SHOWN_MAX
# a header line's name is levers.HEADER_CHARS at most, here and in COMPANY and SHORT (threadrecord.missing refuses
# a longer one by that number; tests/test_threadrecord_missing.py holds the two together)
OWNER = re.compile(r"(?im)^Owner:[ \t]*(\S[^\n]{0,59}?)[ \t]*$")
# the work only changes files git ignores (Robin, 13 Nov): no branch, no PR, Done once ticked with its Proof line
IGNORED = re.compile(r"(?im)^Files:[ \t]*ignored by git[ \t]*$")
IGNORED_LINE = "Files: ignored by git"
# where a thread stands and what's next, written by the chat that moved on to other work with steps still open, so whoever
# picks it up knows (Robin, 16 Oct: a chat that moves to a new thread finishes or hands off the last one)
HANDOFF = re.compile(
    r"(?im)^Hand-off:[ \t]*(\S[^\n]*)$"
)  # the rest of the line: words(), cut to levers.HANDOFF_SHOWN_MAX
# which of the person's own companies the work is in, as Claude picked it (companies.py; D55, Robin, 12 Oct): only where
# the person has named companies
COMPANY = re.compile(r"(?im)^Company:[ \t]*(\S[^\n]{0,59}?)[ \t]*$")
# the thread's name in a few words, as Claude wrote it (a `short:` line in the mailbox; Robin, 16 Oct): rows, the Map's
# pills and the status line show it, the drawer the full name. Without one they show the full name
SHORT = re.compile(r"(?im)^Short:[ \t]*(\S[^\n]{0,59}?)[ \t]*$")
ROUTE = re.compile(r"(?im)^Route:[ \t]*(main|feature|none)[ \t]*$")
SCOPE = re.compile(r"(?im)^Scope:[ \t]*(\S[^\n]{0,239}?)[ \t]*$")
# a thread's check, written on its list and tried in review (13 Oct, none holds the work): "Test: …" Claude
# can do later on this Mac, "Test (you): …" only the person can (their accounts, their eye), "Test (team): …" a
# teammate does, "Test (over time, until 8 Nov): …" takes a while of use (D45, Robin, 11 Oct). Tried, it says how it
# went: "Test passed: …", "Test (you) failed: …" (mark_test). A bullet before it reads the same: "- Test (you): …"
# (20 Oct: a doc's `## Testing` part lists its checks as bullets, and they weren't read). Its words are the rest of the
# line, however long (25 Oct: a check over 300 characters, the usual way being one marked failed with its problem,
# wasn't read at all, and left the drawer, the PR and what holds the merge); taken greedily to the line's end, so
# reading one costs the same however long it is and wherever its spaces are, and cut only where it's shown or sent
TEST_LINE = re.compile(
    r"(?im)^(?:[-*][ \t]+)?Test(?:[ \t]*\(([^)\n]{1,60})\))?(?:[ \t]+(passed|failed))?:[ \t]*(\S[^\n]*)$"
)
TEST_RESULTS = kinds.TEST_RESULTS
# a plan box whose words are a tried check: "- [x] Test passed: … · by Claude" (77 such lines in 112 lists on Robin's
# Mac, 27 Nov), the box an agent ticked as it ran the check and wrote how it went. The box before it is the plan's;
# the check is read as any other tried one. A box with no result word ("- [x] Test: …") says a plan line was done, not
# how its check went, so it stays unread, as before
TEST_BOX = re.compile(r"(?i)^[-*][ \t]+\[[ xX]\][ \t]+(?=Test(?:[ \t]*\([^)\n]{1,60}\))?[ \t]+(?:passed|failed):)")


def words(m: re.Match[str] | None, group: int = 1) -> str:
    """A matched line's words, its trailing spaces and tabs off: the patterns above take the rest of the line."""
    return (m.group(group) or "").rstrip(" \t") if m else ""


def cut(text: str, n: int) -> str:
    """text as a row shows it: at most n characters, the last an ellipsis when it was longer ("" when n is under 1)."""
    return text if len(text) <= n else text[: n - 1].rstrip() + "…" if n >= 1 else ""


SEEDED = "<!-- seeded by Shabash: a draft until Claude checks it against the code -->"


def item_line(text: str, done: object = False) -> str:
    """One step as a list's line, the form ITEM reads back: "- [x] text" when done, "- [ ] text" when not."""
    return f"- [{'x' if done else ' '}] {text}"


def slug(x: object, n: int = 80) -> str:
    return re.sub(r"[^A-Za-z0-9._-]+", "-", str(x)).strip("-")[:n] or "work"


# the lines an agent writes indented under a step (Robin, 19 Nov: the drawer shows what kind of thing each step was and
# what happened, easy to skim): its kind, and its result once ticked, `UX issue · Fixed`, from the fixed sets in
# kinds.py; and `Now:`, `Why:` or, under Shabash's own cause step, `Cause:`. On lines of their own, so a step's words
# (how the ledger, the tick marks and the cloud's ticks know it) never change when its result is added
_KIND_LOOKUP: dict[str, StepKind] = {k.lower(): k for k in kinds.STEP_KINDS}
_RESULT_LOOKUP: dict[str, StepResult] = {r.lower(): r for r in kinds.STEP_RESULTS}
STEP_LINE = re.compile(r"(Now|Why|Cause):\s*(\S.*)", re.I)  # matched on a stripped line


def is_under_step(line: str) -> bool:
    """Whether a line is indented under the step above it, and isn't a step itself: where its kind and lines go."""
    return line[:1] in (" ", "\t") and bool(line.strip()) and not ITEM.match(line)


def step_line(item: ListStep, line: str) -> None:
    """A line indented under a step, read onto it: its kind and result, or its Now, Why or Cause; any other line (a
    step's words carried on, a note) is left as it was, read by nothing."""
    t = line.strip()
    m = STEP_LINE.fullmatch(t)
    if m:
        key, said = m.group(1).lower(), m.group(2).strip()
        if key == "now":
            item["now"] = said
        elif key == "why":
            item["why"] = said
        else:
            item["cause"] = said
        return
    kind, _, result = (x.strip().lower() for x in t.partition("·"))
    if kind in _KIND_LOOKUP and (not result or result in _RESULT_LOOKUP):
        item["kind"] = _KIND_LOOKUP[kind]
        if result:
            item["result"] = _RESULT_LOOKUP[result]


def parse(text: str) -> tuple[list[ListStep], list[str]]:
    """(items above Follow-up, follow-up lines not yet started) from a checklist's text, each item with the lines
    indented under it (step_line)."""
    m = FOLLOW.search(text)
    head, tail = (text[: m.start()], text[m.end() :]) if m else (text, "")
    r = REVIEW.search(head)
    head = head[: r.start()] if r else head  # In review's steps aren't the work (review_in)
    items: list[ListStep] = []
    last: ListStep | None = None  # the step the indented lines below belong to; a `[>]` one takes none
    for line in head.splitlines():
        x = ITEM.match(line)
        if x:
            last = None if x.group(1) == ">" else {"text": x.group(2), "done": x.group(1) in "xX"}
            if last is not None:
                items.append(last)
        elif last is not None and is_under_step(line):
            step_line(last, line)
        elif line.strip():
            last = None  # a line at the left edge ends the step's lines
    lines = tail.splitlines()
    follow = [x.group(2) for x in map(ITEM.match, lines) if x and x.group(1) not in ">xX"]
    follow += [t for l in lines if not ITEM.match(l) and (t := follow_text(l)) is not None]
    return items, follow


def kinds_done(items: list[ListStep]) -> dict[str, int]:
    """How many steps done were of each kind (Robin, 19 Nov: the row's peek and /thread say
    it): by the kind, or by the result for one looked into and found fine or not done, in kinds.py's order."""
    n: dict[str, int] = {}
    for i in items:
        if i["done"] and i.get("kind"):
            k = i["result"] if i.get("result") in ("Not a bug", "Not doing") else i["kind"]
            n[k] = n.get(k, 0) + 1
    order = [*kinds.STEP_KINDS, *kinds.STEP_RESULTS]
    return {k: n[k] for k in order if k in n}


def review_in(text: str) -> list[ListStep]:
    """The steps under a list's In review heading, up to Follow-up: what has to happen once the work is in its PR."""
    r = REVIEW.search(text or "")
    if not r:
        return []
    body = text[r.end() :]
    f = FOLLOW.search(body)
    body = body[: f.start()] if f else body
    return [{"text": x.group(2), "done": x.group(1) in "xX"} for x in map(ITEM.match, body.splitlines()) if x]


def title_of(text: str) -> str | None:
    """A list's name: its `# ` line, else its first line when that's plain words (9 Oct: a list whose name was written
    without the `#` had no name, so its thread showed none)."""
    lines = [l.strip() for l in text.splitlines() if l.strip()]
    named = next((l[2:].strip() for l in lines if l.startswith("# ")), None)
    if named is not None or not lines:
        return named
    first = lines[0]
    marked = first.startswith(("#", "-", "*", ">", "<", "|", "`")) or first.lower().startswith(("id:", "follows:"))
    return None if marked else first


def follow_text(line: str) -> str | None:
    """A follow-up line's words as parse lists them: a box not started or done, or a plain bullet (as Shabash writes
    them); None for any other line."""
    m = ITEM.match(line)
    if m:
        return m.group(2) if m.group(1) not in ">xX" else None
    return line.strip()[1:].strip() if line.strip().startswith(("-", "*")) else None
