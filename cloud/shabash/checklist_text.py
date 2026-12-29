"""Read a list's text without its file.

The patterns for each kind of line, a step's line written and read back, the steps parsed out of a list's text, its header lines (repos, short name) and the day a step waits for. It reads no file
and keeps no state, so it holds nothing a test sets. Standalone (kinds.py alone), so the hooks can use it as is."""

from __future__ import annotations

import bisect, datetime, re
import kinds, levers

TYPE_CHECKING = False  # typing.TYPE_CHECKING without importing typing (a hook's start-up time); mypy reads it as True

if TYPE_CHECKING:
    from typing import Iterable, Iterator

    from kinds import StepKind, StepResult
    from records_carried import ListStep


class Line:
    """Match a one-line pattern against a line with its trailing spaces off.

    Written as `(.+)$`, it reads
    the rest of the line in one pass, where `(.+?)\\s*$` retried at every run of spaces and grew with the square of
    the line's length. Its groups are what the lazy form gave."""

    def __init__(self, pattern: str, blank: str = "") -> None:
        self.pattern, self.blank = re.compile(pattern), re.compile(blank) if blank else None

    def match(self, line: str) -> re.Match[str] | None:
        # blank: the line read whole when it's only spaces after its start, which the lazy form gave its last space
        return self.pattern.match(line.rstrip()) or (self.blank.match(line) if self.blank else None)


ITEM = Line(r"^\s*[-*]\s+\[( |x|X|>)\]\s+(.+)$", r"^\s*[-*]\s+\[( |x|X|>)\]\s+(\s)$")  # "- [ ]  ": a step, " "
FOLLOW = re.compile(r"(?im)^##\s*follow[- ]?ups?\b.*$")
# A list is the work alone, so it can finish (D60): what's tried goes in `Test:` lines, under each step, or under
# Testing on an older list (and in a typed thread's spec), and what has to happen in review (a migration applied, a deploy, a sign-off) under
# In review. Neither counts toward the list being finished
TESTING = "## Testing"
REVIEW = re.compile(r"(?im)^##\s*in review\b.*$")
REVIEW_HEAD = "## In review"
# the repos a task's work goes in, by name, under its title (docs/WHERE-WORK-LIVES.md): only for work from a folder of repos
REPOS = re.compile(r"(?im)^Repos:[ \t]*(.*)$")
# the thread this one follows up on (open or merged), by its id: links run in a line through time, never parent and
# child, kept in the list so the link outlives the chat's marks
CARRIES_ON = re.compile(r"(?im)^Carries on:[ \t]*([A-Za-z0-9/._:-]+)[ \t]*$")
FOLLOWS_ID = re.compile(r"[A-Za-z0-9/._:-]+")  # the thread a recorded one carries on, as that line names one
# the PR a list shipped in, as archive writes it when the PR merged: its thread is merged, Done by itself (settle)
MERGED_LINE = "Merged in #{number} on {day}."
MERGED_IN = re.compile(r"(?m)^Merged in #(\d+) on \d{4}-\d\d-\d\d\.[ \t]*$")
# whose work it is when it's someone else's: a part handed to another engineer (docs/HOW-EACH-REPO-SHIPS.md)
# what shows a finished task's goal is met, in Claude's words: the commit, the test that passed, the page
# (docs/HOW-EACH-REPO-SHIPS.md piece 6). Shown on the row; done never waits for it
PROOF = re.compile(
    r"(?im)^Proof:[ \t]*(\S[^\n]*)$"
)  # the rest of the line: read_matched_words(), cut to levers.PROOF_SHOWN_MAX
# a header line's name is levers.HEADER_CHARS at most, here and in COMPANY and SHORT (callrefusals.list_missing refuses
# a longer one by that number; tests/test_threadrecord_missing.py holds the two together)
OWNER = re.compile(r"(?im)^Owner:[ \t]*(\S[^\n]{0,59}?)[ \t]*$")
# the work only changes files git ignores: no branch, no PR, Done once ticked with its Proof line
IGNORED = re.compile(r"(?im)^Files:[ \t]*ignored by git[ \t]*$")
IGNORED_LINE = "Files: ignored by git"
# where a thread stands and what's next, written by the chat that moved on to other work with steps still open, so whoever
# picks it up knows: a chat that moves to a new thread finishes or hands off the last one
HANDOFF = re.compile(
    r"(?im)^Hand-off:[ \t]*(\S[^\n]*)$"
)  # the rest of the line: read_matched_words(), cut to levers.HANDOFF_SHOWN_MAX
# which of the person's own companies the work is in, as Claude picked it (companies.py; D55): only where
# the person has named companies
COMPANY = re.compile(r"(?im)^Company:[ \t]*(\S[^\n]{0,59}?)[ \t]*$")
# the thread's name in a few words, as Claude wrote it (a `short:` line in the mailbox): rows, the Map's
# pills and the status line show it, the drawer the full name. Without one they show the full name
SHORT = re.compile(r"(?im)^Short:[ \t]*(\S[^\n]{0,59}?)[ \t]*$")
ROUTE = re.compile(r"(?im)^Route:[ \t]*(main|feature|none)[ \t]*$")
SCOPE = re.compile(r"(?im)^Scope:[ \t]*(\S[^\n]{0,239}?)[ \t]*$")
# a thread's check, written on its list and tried in review (none holds the work): "Test: …" Claude
# can do later on this Mac, "Test (you): …" only the person can (their accounts, their eye), "Test (team): …" a
# teammate does, "Test (over time, until <day>): …" takes a while of use (D45). Tried, it says how it
# went: "Test passed: …", "Test (you) failed: …" (mark_test). A bullet before it reads the same: "- Test (you): …",
# as a doc's `## Testing` part lists its checks. Its words are the rest of the line, however long (a check marked
# failed carries its problem, and one cut short would leave the drawer, the PR and what holds the merge); taken greedily to the line's end, so
# reading one costs the same however long it is and wherever its spaces are, and cut only where it's shown or sent
TEST_LINE = re.compile(
    r"(?im)^(?:[-*][ \t]+)?Test(?:[ \t]*\(([^)\n]{1,60})\))?(?:[ \t]+(passed|failed))?:[ \t]*(\S[^\n]*)$"
)
TEST_RESULTS = kinds.TEST_RESULTS
# a plan box whose words are a tried check: "- [x] Test passed: … · by Claude", the box an agent ticked as it ran the check and wrote how it went. The box before it is the plan's;
# the check is read as any other tried one. A box with no result word ("- [x] Test: …") says a plan line was done, not
# how its check went, so it stays unread, as before
TEST_BOX = re.compile(r"(?i)^[-*][ \t]+\[[ xX]\][ \t]+(?=Test(?:[ \t]*\([^)\n]{1,60}\))?[ \t]+(?:passed|failed):)")


def read_matched_words(m: re.Match[str] | None, group: int = 1) -> str:
    """Return a matched line's words, its trailing spaces and tabs off.

    The patterns above take the rest of the line."""
    return (m.group(group) or "").rstrip(" \t") if m else ""


def shorten_text(text: str, n: int) -> str:
    """Cut text as a row shows it: at most n characters, the last an ellipsis when it was longer.

    Empty when n is under 1."""
    return text if len(text) <= n else text[: n - 1].rstrip() + "…" if n >= 1 else ""


SEEDED = "<!-- seeded by Shabash: a draft until Claude checks it against the code -->"


def item_line(text: str, done: object = False) -> str:
    """Write one step as a list's line, the form a step's pattern reads back.

    "- [x] text" when done, "- [ ] text" when not."""
    return f"- [{'x' if done else ' '}] {text}"


def make_slug(x: object, n: int = 80) -> str:
    return re.sub(r"[^A-Za-z0-9._-]+", "-", str(x)).strip("-")[:n] or "work"


# the lines an agent writes indented under a step (the drawer shows what kind of thing each step was and what
# happened, easy to skim): its kind, and its result once ticked, `UX issue · Fixed`, from the fixed sets in
# kinds.py; and `Now:`, `Why:` or, under Shabash's own cause step, `Cause:`. On lines of their own, so a step's words
# (how the ledger, the tick marks and the cloud's ticks know it) never change when its result is added
_KIND_LOOKUP: dict[str, StepKind] = {k.lower(): k for k in kinds.STEP_KINDS}
_RESULT_LOOKUP: dict[str, StepResult] = {r.lower(): r for r in kinds.STEP_RESULTS}
STEP_LINE = re.compile(r"(Now|Why|Cause):\s*(\S.*)", re.I)  # matched on a stripped line


def is_under_step(line: str) -> bool:
    """Whether a line is indented under the step above it, and isn't a step itself.

    Its kind and lines go there."""
    return line[:1] in (" ", "\t") and bool(line.strip()) and not ITEM.match(line)


def step_line(item: ListStep, line: str) -> None:
    """Read a line indented under a step onto it.

    Its kind and result, or its Now, Why or Cause; any other line (a step's words carried on, a note) is left as it
    was, read by nothing."""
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


def list_parts(text: str) -> tuple[int, int]:
    """Return where a list's own steps end and where its follow-ups begin.

    Each is the text's end when it has none. The steps end at In review or Follow-up, whichever comes first. For every
    reader and writer of a list, so a step is counted the same by both: a heading starts after a newline, never after
    another line break inside a line."""
    m = FOLLOW.search(text)
    end, follow = m.span() if m else (len(text), len(text))
    r = REVIEW.search(text[:end])  # In review's steps aren't the work (review_in)
    return (r.start() if r else end), follow


def parse_checklist(text: str) -> tuple[list[ListStep], list[str]]:
    """Parse a list's text into its steps and its follow-ups not yet started.

    The steps are those above Follow-up, each with the lines indented under it (step_line)."""
    end, below = list_parts(text)
    head, tail = text[:end], text[below:]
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


def each_line(text: str, start: int = 0, stop: int | None = None) -> Iterator[tuple[int, int, str]]:
    """Give each line between two places in a list, split as the reader splits it, with where it is.

    That's where it starts, where the next one does, and its words without its line ending."""
    for line in text[start:stop].splitlines(keepends=True):
        yield start, start + len(line), line.splitlines()[0]
        start += len(line)


def as_shown(text: str) -> str:
    """Return text read to be written back as it's read to be shown: a byte that isn't text is U+FFFD."""
    return text.encode("utf-8", "surrogateescape").decode("utf-8", "replace")


def line_in_place(text: str, at: tuple[int, int], line: str) -> tuple[int, int, str]:
    """Return the edit that puts a new line in place of the one between two places.

    The old one's line ending isn't counted. What follows a line break other than a newline starts a line of its own,
    so it's never read as part of the new one."""
    start, end = at
    return (start, end, line) if text[end : end + 1] in ("", "\n") else (start, end + 1, line + "\n")


def put_edits(raw: str, edits: Iterable[tuple[int, int, str]]) -> str:
    """Return a file's text with each edit's words put in place of what was from its start to its end.

    An edit is (start, end, words), as an editor's is in the Language Server Protocol, and none overlaps another. raw
    has the file's own line endings; the edits' places and words are as if each were one newline, as the text is read
    everywhere else. A newline in the words becomes the file's first line ending. All else stays as it is."""
    first = re.search(r"\r\n?|\n", raw)
    ending = first.group() if first else "\n"
    # where each two-character ending is in the text as read, where it's one character
    pairs = [m.start() - k for k, m in enumerate(re.finditer("\r\n", raw))]
    out, at = [], 0
    for start, end, words in sorted(edits):
        out += [raw[at : start + bisect.bisect_left(pairs, start)], words.replace("\n", ending)]
        at = end + bisect.bisect_left(pairs, end)
    return "".join(out) + raw[at:]


def with_newlines(raw: str) -> str:
    """Return text read as written with each line ending one newline, as a list is read everywhere else."""
    return raw.replace("\r\n", "\n").replace("\r", "\n")


def put_at_end(raw: str, words: str) -> str:
    """Add words after the last line of a file's text.

    They go in place of any blank lines there, with the file's own line ending (put_edits)."""
    text = with_newlines(raw)
    return put_edits(raw, [(len(text.rstrip("\n")), len(text), words)])


def kinds_done(items: list[ListStep]) -> dict[str, int]:
    """Count the steps done of each kind.

    By the kind, or by the result for one looked into and found fine or not done, in kinds.py's order; the row's
    peek and /thread say it."""
    n: dict[str, int] = {}
    for i in items:
        if i["done"] and i.get("kind"):
            k = i["result"] if i.get("result") in ("Not a bug", "Not doing") else i["kind"]
            n[k] = n.get(k, 0) + 1
    order = [*kinds.STEP_KINDS, *kinds.STEP_RESULTS]
    return {k: n[k] for k in order if k in n}


def review_in(text: str) -> list[ListStep]:
    """Return the steps under a list's In review heading, up to Follow-up.

    What has to happen once the work is in its PR."""
    r = REVIEW.search(text or "")
    if not r:
        return []
    body = text[r.end() :]
    f = FOLLOW.search(body)
    body = body[: f.start()] if f else body
    return [{"text": x.group(2), "done": x.group(1) in "xX"} for x in map(ITEM.match, body.splitlines()) if x]


def title_of(text: str) -> str | None:
    """Return a list's name.

    Its `# ` line, else its first line when that's plain words, so a list whose name was written without the `#`
    still names its thread."""
    lines = [l.strip() for l in text.splitlines() if l.strip()]
    named = next((l[2:].strip() for l in lines if l.startswith("# ")), None)
    if named is not None or not lines:
        return named
    first = lines[0]
    marked = first.startswith(("#", "-", "*", ">", "<", "|", "`")) or first.lower().startswith(("id:", "follows:"))
    return None if marked else first


def follow_text(line: str) -> str | None:
    """Return a follow-up line's words as parse lists them.

    A box not started or done, or a plain bullet, as Shabash writes them; None for any other line."""
    m = ITEM.match(line)
    if m:
        return m.group(2) if m.group(1) not in ">xX" else None
    return line.strip()[1:].strip() if line.strip().startswith(("-", "*")) else None


FENCE = re.compile(r"^\s*(```|~~~)")


STEP_ID = re.compile(r"\((S\d{1,2})\)$")  # a list step's spec id at its end, `(S3)` (read_doc)


def repo_name(x: object) -> str:
    """Return a repo's name as the mailbox, a list's Repos line and Shabash's notes all write it.

    Its folder's name with only letters, digits, dots, dashes, underscores and slashes ("My App" is "MyApp"), at most
    60 characters."""
    return re.sub(r"[^A-Za-z0-9._/-]", "", str(x or ""))[:60]


def repo_list(names: object) -> list[str]:
    """Return repo names as one list keeps them: cleaned, each once, in order, up to the maximum.

    At most levers.REPOS_NAMED_MAX. Empty names are left out; anything but a list or tuple gives []."""

    given = names if isinstance(names, (list, tuple)) else []  # a list of names (one string is no list)
    out = [n for n in dict.fromkeys(repo_name(x) for x in given if isinstance(x, str)) if n]
    return out[: levers.REPOS_NAMED_MAX]


def repo_names(text: str) -> list[str]:
    """Return the repos a list's Repos line names, in its order; empty without one."""
    m = REPOS.search(text or "")
    return repo_list(m.group(1).split(",")) if m else []


def short_of(text: str) -> str:
    """Return a list's short name from its Short line, as Claude wrote it; "" for none.

    With none, its rows show the full name."""
    m = SHORT.search(text or "")
    return m.group(1) if m else ""


def _goes_on(line: str, next_line: bool) -> bool:
    """Whether a line that isn't blank is written under the step above it.

    That's when it's indented, or the rest of its paragraph: on the next_line, and no step, heading or fence of its
    own."""
    return line[:1].isspace() or (next_line and not (line.startswith("#") or ITEM.match(line) or FENCE.match(line)))


def has_under(lines: list[str], at: int) -> bool:
    """Whether anything is written under the step at the given line."""
    k = next((k for k in range(at + 1, len(lines)) if lines[k].strip()), None)
    return k is not None and _goes_on(lines[k], k == at + 1)


def after_review(lines: list[str], top: int, end: int) -> int:
    """Return where a new step goes in the In review section: after its last step and what's under it.

    top is the section's heading line. With no step, after its heading."""
    stop = next((k for k in range(top + 1, end) if re.match(r"##?\s", lines[k])), end)
    at = max((k for k in range(top + 1, stop) if ITEM.match(lines[k])), default=top) + 1
    for k in range(at, stop):
        if not lines[k].strip():
            continue
        if not _goes_on(lines[k], k == at):
            break
        at = k + 1
    return at


def review_start(lines: list[str], follow: int, steps: list[str]) -> tuple[int, list[str]]:
    """Return where a list with no In review section gets one, and its lines.

    It goes above Follow-up, or at the end. Its lines are the heading and steps, with a blank line on each side where
    there isn't one."""
    said = max((k + 1 for k in range(follow) if lines[k].strip()), default=0)
    blank = follow - said
    below = [""] if follow < len(lines) and blank < 2 else []
    return min(said + 1, follow), [*([] if blank else [""]), REVIEW_HEAD, *steps, *below]


# a step that waits for a day, said first and ended by a colon: "Around <month> <day>: …", "After <yyyy-mm-dd>:
# …", "On <day> <month>: …" (D50: waits get a date). Any other wording ("a week of use") names no day, and nothing is read
# from it
MONTHS = ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec")
# a month's short or whole name, never a word that only starts like one ("Decision", "Marker")
_MON = (
    r"(jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sept?(?:ember)?"
    r"|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)\.?"
)
LEAP_DAY_WITHIN = 10  # calendar years in a row that always hold a leap day still to come
DATED = re.compile(
    r"^(?:(?:around|on|after|from|not before|not until|until|by)\s+)?"
    rf"(?:(\d{{4}})-(\d{{2}})-(\d{{2}})|{_MON}\s+(\d{{1,2}})(?:st|nd|rd|th)?|(\d{{1,2}})(?:st|nd|rd|th)?\s+{_MON})"
    r"(?:,?\s+(\d{4}))?\s*:",
    re.I,
)


# "… (after: <yyyy-mm-dd>)" ending a line, as the mailbox's backlog writes it. A start inside a run of spaces is refused,
# since it can only match where the run's own start does: a long run of spaces is read once, not again from each
AFTER = re.compile(r"(?:(?<!\s)|(?!\s))\s*\(?\bafter:?\s+(\d{4}-\d{2}-\d{2})\)?\s*$", re.I)


def _real_day(year: int, month: int, day: int) -> datetime.date | None:
    """Return the date of a year, month and day, or None when there's no such day.

    There's none for the 31st of a 30-day month."""
    try:
        return datetime.date(year, month, day)
    except ValueError:
        return None


def waits_until(text: object, today: datetime.date) -> str | None:
    """Return the day a step waits for, when it says one that hasn't come yet; else None.

    The day is YYYY-MM-DD, from a date the step starts with (DATED) or a trailing "(after: YYYY-MM-DD)" (AFTER). A
    day with no year is the first one from a month ago on: a wait just past is due, not next year's, over New Year
    too. A date that can't be is None."""
    said = str(text or "").strip()
    m = DATED.match(said)
    end = None if m else AFTER.search(said)
    if end:
        day = _real_day(*map(int, end.group(1).split("-")))
    elif m:
        iso_y, iso_m, iso_d, mon_a, day_a, day_b, mon_b, year = m.groups()
        if iso_y:
            day = _real_day(int(iso_y), int(iso_m), int(iso_d))
        else:
            mon, d = MONTHS.index((mon_a or mon_b).lower()[:3]) + 1, int(day_a or day_b)
            since = today - datetime.timedelta(days=31)
            tried = (_real_day(y, mon, d) for y in range(since.year, since.year + LEAP_DAY_WITHIN))
            day = _real_day(int(year), mon, d) if year else next((x for x in tried if x and x >= since), None)
    else:
        return None
    return day.isoformat() if day and day > today else None
