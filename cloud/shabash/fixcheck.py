"""Ask Claude for a fix that removes a problem's cause, not one that hides its symptom.

Behind the design_checks switch. Four moments, all instructions Claude reads, never a rule:

  a prompt that reports something broken   the note asks for two steps first on the to-do list: the cause as seen,
                                           and what the fix changes and how it holds for people at ten times the scale
  the fix step ticked                      the diff is read for what can hide a symptom (a time limit or retry, an
                                           error caught and dropped, a new on/off flag, a test's expectation changed)
                                           and Claude is asked about each, once per list; a fix about speed or size is
                                           asked for its numbers, and a fix to code with no test for one that fails
                                           on the cause, only when the list's steps or the diff show it applies
  a wait started in the background         Claude is asked to run its check once now and give it a limit, once per
                                           command (a check that can never pass waits forever without a word)
  a list written, and each Stop             a "You:" step that only waits for the person to see, report or try
                                           something (a bug "next time it happens", "check it in the app") is sent
                                           back once, with what to do instead: look or test yourself, or make the
                                           program record that path

A time limit on a read that never answers hides the cause, which may be slow work sharing one read and one flag with
fast work. Asking a model to do better barely changes it (METR, June 2025); a check at a set moment does, so this asks
at set moments and stays quiet otherwise.

Hook-only: imports nothing outside the standard library but the modules the hooks carry (flags, levers, checklist)."""

from __future__ import annotations

import os, re

import base, levers, own  # one line at a log's end; the product's counts; what this looks at, reads and runs, and why (copies of the engine's)

TYPE_CHECKING = False  # typing.TYPE_CHECKING without importing typing (a hook's start-up time); mypy reads it as True

if TYPE_CHECKING:
    from collections.abc import Callable

    from session_types import Event
    from rulebook import Said, Yes  # a note's words and their rule, and that the rule is on

    from records_carried import ListFile

# the two steps' openings, as the note asks Claude to write them and as the tick check finds them
CAUSE_STEP = "Cause, seen in:"
FIX_STEP = "The fix removes the cause:"
CAUSE_LINE = "Cause:"  # the line under the ticked cause step that says what it was (checklist_text.step_line)
# the uses a fix is tested against, for any project and never one person's data: the conditions that turn a rare
# failure into a certain one, said the way they apply to any code
SCALE_CASES = "ten times the data, users or files, a slow or failing network, a run of hours, and several processes or agents at once"

# a message that reports something broken: what people write when a thing misbehaves, not when they ask for new work
BROKEN = re.compile(
    r"\b(froze|freez\w*|frozen|crash\w*|broken|breaks|bug|bugs|buggy|regress\w*|hangs?|hanging|stuck|"
    r"(doesn't|does not|didn't|did not|isn't|is not|won't|wasn't|aren't|can't|cannot) (work|load|show|open|close|"
    r"update|save|sort|start|finish|appear|answer|run|refresh)\w*|"
    r"not (working|loading|showing|updating|closing|saving)|never (shows?|loads?|appears?|answers?|closes?|updates?|"
    r"finish\w*|ends?)|stopped (working|showing|loading)|error|errors|fails?|failing|failed|"
    r"why (did|does|is|isn't|doesn't) (it|this|that)|still (shows?|says?|sees?|see|gets?|can)|"
    # how people report a fault without those words, which the list above misses: too slow, wrong, missing, twice,
    # stale, a complaint
    r"slow\w*|takes? (forever|ages|too long)|times? out|timed out|timeouts|wrong|incorrect|missing|"
    r"duplicat\w*|twice|(two|three) times|stale|spamm\w*|complain\w*|strange|weird|can't be right|"
    r"keeps? (getting|showing|failing|saying)|never (arrived|received|got|came|sent)|went quiet|unhappy)\b",
    re.I,
)


# text Claude Code hands on as a prompt that the person didn't type: another session's report (as the hook gets it,
# `<agent-message from=…>`, and as the chat shows it), a background job's notice, a skill's body: otherwise an agent's
# hand-back reads as a bug report, and a job's "completed (exit code 0)" as the person saying it's done
NOT_TYPED = (
    "Another Claude session sent a message",
    "<agent-message",
    "<cross-session-message",
    "<task-notification>",
    "Base directory for this skill",
    "<hook_prompt",  # Codex: a Stop hook's send-on, put back into the chat as a message (its session files)
    "<skill",  # Codex: a skill's body, the same way
)


def typed(prompt: object) -> bool:
    """Whether the person typed this prompt, rather than Claude Code or Codex putting it in the session.

    Those texts handed on as a prompt are NOT_TYPED's.
    """
    return not str(prompt or "").lstrip().startswith(NOT_TYPED)


def asks_for_fix(prompt: object) -> bool:
    """Whether a prompt reports something broken."""
    p = str(prompt or "").lstrip()
    return typed(p) and bool(BROKEN.search(p[: levers.FIX_PROMPT_READ_CHARS]))


def two_steps(on_a_list: bool) -> str:
    """Say where a note's two steps go on the session's checklist.

    They go first among the open ones of the session's task's list, or opening its list.
    """
    return (
        "put two steps first among its to-do list's open steps" if on_a_list else "open its to-do list with two steps"
    )


def fix_note(yes: Yes, on_a_list: bool) -> Said:
    """Tell the agent to put the cause and the fix on its checklist when a prompt reports something broken.

    on_a_list: the session's task has a list.
    """
    return yes.tell(
        (
            f"Shabash: if this message reports something broken, {two_steps(on_a_list)}: `{CAUSE_STEP} <the log line, command output or "
            "screen that shows it>`, ticked once you've looked at the running thing, not reasoned your way to a likely "
            f"cause, with a line under it `{CAUSE_LINE} <what the cause was>`; and `{FIX_STEP} <what it changes, and how it holds with {SCALE_CASES}>`. A time limit, a retry or a "
            "caught error that only hides the symptom can stay as a backstop beside the fix, not in its place. If the "
            "cause can't be seen running now (it happened earlier and left no trace), the next step is making it seen: "
            "reproduce it yourself, or make the program record what happens on that path, not a step that waits for the "
            "person to see it again and tell you. Don't mention this note unless asked."
        ),
    )


def noted_path(home: str, sid: str) -> str:
    """Return the path of the file naming the task this session was last given the fix note for.

    The file holds "" when the note came before the session named a task.
    """
    return os.path.join(home, "fixnote", sid)


def note_due(home: str, sid: str, task: str) -> bool:
    """Whether the fix note goes with this prompt, marking it as given when it does.

    It goes once per task in a session, so it's read, not tuned out.
    """
    p = noted_path(home, sid)
    try:
        with own.open_text(p) as fh:
            if fh.read() == task:
                return False
    except FileNotFoundError:  # never noted in this session: the usual case
        pass
    except OSError:
        base.log_failure("fixcheck.note_due")  # anything else is a failure, said; the same fallback follows
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w") as fh:
        fh.write(task)
    return True


# ---------- what in a diff can hide a symptom (shortcut_lines.py, tools/shortcuts.py) ----------

# each kind of line, what the note calls it, and the pattern over an added line (or, for tests, a changed one)
TIME_LIMIT = re.compile(
    # not a shortcut: the pattern that finds one
    r"\b(setTimeout|AbortController|AbortSignal\.timeout|wait_for|Promise\.race)\b|\.abort\(|"
    r"\b(time|asyncio)\.sleep\(|\bsleep\s+\d|\b\w*(retry|retries|backoff)\w*\s*(\(|=[^=]|:)",
    re.I,
)
# where code is: prose, pages and data name these words without doing them
CODE_FILE = re.compile(r"\.(py|js|mjs|cjs|jsx|ts|tsx|go|rb|java|kt|swift|rs|sh|cs|php|c|cc|cpp|h|m|scala|ex|exs)$")
COMMENT = re.compile(r"^\s*(#|//|/?\*)")
# a literal: a string, a number, true/false/none. Two assertions alike but for their literals are one assertion whose
# expected value changed; anything else (a renamed call, a new argument) is the test following the code
LITERAL = re.compile(
    r"\"(?:[^\"\\]|\\.)*\"|'(?:[^'\\]|\\.)*'|`[^`]*`|\b\d+(?:\.\d+)?\b|\b(?:True|False|None|true|false|null|undefined)\b"
)


# each optional part carries the spaces after it, so no two runs of spaces sit side by side to split a long run between
# a handler that drops the error with no comment saying why (ENGINEERING.md §7): Python's `except …: pass`,
# JavaScript's empty catch, a promise's catch that returns nothing
DROPPED_PY = re.compile(r"^\s*except\b[^:#]*:\s*(?:(pass)\s*)?$")
PASS_PY = re.compile(r"^\s*pass\s*$")
DROPPED_JS = re.compile(
    r"\bcatch\s*(?:(\([^)]*\))\s*)?\{\s*\}|\.catch\(\s*\(\s*(?:\w+\s*)?\)\s*=>\s*(\{\s*\}|null|undefined|0|false)\s*\)"
)
# a new on/off flag: a name for something in progress or to be skipped, given true or false (the lookahead finds the
# word once, so a long name isn't tried again from each place the word could start)
FLAG = re.compile(
    r"^\s*(?:(?:let|var|const)\s*)?(?:this\.|self\.)?_?((?=[A-Za-z_]*?(?:busy|pending|loading|inflight|in_flight|fetching|"
    r"reading|running|waiting|locked|skip|ignore|suppress))[A-Za-z_]*)\s*=\s*(true|false|True|False)\s*(?:;\s*)?(#.*|//.*)?$",
    re.I,
)
TEST_FILE = re.compile(r"(^|/)(tests?|__tests__|spec)/|(^|/)test_[^/]*$|_test\.\w+$|\.(test|spec)\.\w+$")
HUNK = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,\d+)? @@")

KINDS = {
    "time": "a time limit, retry or sleep",
    "dropped": "an error caught and dropped",
    "flag": "a new on/off flag",
    "test": "a test's expected value changed",
}


def new_path(header: str) -> str:
    """Return the file a diff's header line names, or nothing when the change deletes it.

    The line is `+++ b/path`, and a deleted file gives "".
    """
    p = header[4:].strip()
    return "" if p == "/dev/null" else (p[2:] if p.startswith("b/") else p)


def hides(text: str, prev: str) -> list[tuple[str, int]]:
    """List what a line of code could hide a symptom with: a time limit, a dropped error or a new flag.

    Each is (kind, lines back), for a line that's not a test and not a comment; a retry counts with the time
    limits, and a flag is an on/off one. The line before it, prev, is for Python's `except …:` then `pass`,
    which is named at the `except` (1 line back).

    Also read by tools/shortcuts.py over the whole repo.
    """
    out: list[tuple[str, int]] = []
    if TIME_LIMIT.search(text):
        out.append(("time", 0))
    js = DROPPED_JS.search(text)
    if (js and "//" not in text[js.end() :]) or (DROPPED_PY.match(text) and text.rstrip().endswith("pass")):
        out.append(("dropped", 0))
    elif PASS_PY.match(text) and DROPPED_PY.match(prev):
        out.append(("dropped", 1))
    if FLAG.match(text):
        out.append(("flag", 0))
    return out


def _read(path: str) -> list[str]:
    with own.open_text(path) as fh:
        lines: list[str] = fh.read().split("\n")
    return lines


# a chat's marks of one kind: <kind>/<session>.jsonl, a line with all of them for each change (change); the file
# <kind>/<session> holds the marks an older Shabash wrote whole, read until the log's first change
LOG = ".jsonl"


def marks(home: str, kind: str, sid: str) -> list[str]:
    """List the keys a note of this kind already went out for in this session.

    They're the marks once() makes. Read again only when the log or the older file changed, or another session's were
    read since: a prompt's note asks for the same session's marks about ten times.
    """
    global _MARKS_OF
    p = os.path.join(home, kind, sid)
    key = (own.file_state(p + LOG), own.file_state(p))
    if _MARKS_OF != sid:  # another session's: keep one session's kinds only, as the helper asks about many
        _MARKS.clear()
        _MARKS_OF = sid
    hit = _MARKS.get(p)
    if not hit or hit[0] != key:
        try:
            hit = _MARKS[p] = (key, _replayed(p, _log(p))[0])
        except OSError:  # nothing of this kind said in this session yet: the usual case
            return []
    return list(hit[1])


# the last session's marks of each kind by their path, with the stats of the log and the older file they were read
# from: a change appends to the log (or a cut replaces it), so its size or file changes and the marks are read again.
# One session's only (_MARKS_OF), so the helper, which lives for days, keeps no more than its kinds
_MARKS: dict[str, tuple[tuple[tuple[int, int, int] | None, ...], list[str]]] = {}
_MARKS_OF: str | None = None  # the session _MARKS holds


def once(home: str, kind: str, sid: str, key: str) -> bool:
    """Whether a note of this kind goes out for a key in this session, marking it when it does.

    The key is a list or a task, and each gets the note once, so it's read, not tuned out. The mark is in
    ~/.shabash/<kind>/<session>.jsonl.
    """
    return change(home, kind, sid, lambda was: was if key in was else [*was, key])


def change(home: str, kind: str, sid: str, made: Callable[[list[str]], list[str]]) -> bool:
    """Change this session's marks of one kind, and say whether that changed any.

    The marks are made into what made gives for them.

    The change is one line at the end of the session's log (base.append_log_bytes: no hook waits for another, so one
    that hangs holds up none) with all the marks after it and the hash of the log it was made from, as git updates a
    ref only from the value it names (git update-ref <new> <old>). A line that lands after one it didn't read counts
    for nothing (_replayed), and its change is made again from the marks as they are then: made always gives for the
    marks as they are, and of two hooks marking the same key at once, one hears it changed. A file that's there and
    can't be read raises: it's never written over as if it were empty.
    """
    import json

    p = os.path.join(home, kind, sid)
    while True:
        was, _, after = _replayed(p, _log(p))
        now = list(dict.fromkeys(made(was)))
        if now == was:
            return False  # the usual case: nothing to write
        seen = base.append_log_bytes(p + LOG, json.dumps({"after": after, "set": now}).encode() + b"\n", seen=True)
        if _replayed(p, seen)[1]:
            break
    if len(seen) > levers.MARKS_LOG_BYTES_MAX:  # one line for the log, made from the log it replaces
        base.trim_log(p + LOG, lambda raw: json.dumps({"set": _replayed(p, raw)[0]}).encode() + b"\n")
    return True


def _log(p: str) -> bytes:
    try:
        with own.open_bytes(p + LOG) as fh:
            return fh.read()
    except FileNotFoundError:
        return b""  # nothing changed in this session since marks became a log


def _replayed(p: str, log: bytes) -> tuple[list[str], bool, str]:
    """Read a session's marks from their log, whether its last line counted, and the log's hash.

    Only log's whole lines are read, and its next line is made after that hash.

    A change counts when it was made from the log as it is before it (after), or by a cut, which reads the whole log
    (base.trim_log): one made from marks another changed meanwhile counts for nothing, in this file or one a cut made.
    A cut's mark is no part of the log (base.log_lines): the cut reads past it and takes it out. Until a change
    counts, the marks are the ones an older Shabash wrote (p).
    """
    import hashlib

    out: list[str] | None = None
    counted, h = False, hashlib.sha256()
    for line in base.log_lines(log):
        op = base.json_object(line)
        counted = op is not None and op.get("after", h.hexdigest()) == h.hexdigest()
        if op is not None and counted:
            out = base.filter_texts(op.get("set"))
        h.update(line)
    if out is None:
        try:
            out = [k for k in dict.fromkeys(_read(p)) if k]
        except FileNotFoundError:
            out = []  # a session started since marks became a log, or with nothing of this kind said yet
    return out, counted, h.hexdigest()


def _code(s: str) -> str:
    return "`" + s.replace("`", "'")[:160] + "`"


def tool_input(e: Event) -> dict[str, object]:
    """Return the tool call's input, empty when the event has none."""
    inp = e.get("tool_input")
    return inp if isinstance(inp, dict) else {}


# ---------- what a hold waiting for the list says is open ----------


def still_open(c: ListFile | None) -> str:
    """Say what is still open on a task's checklist, to an agent held until it's finished.

    What's still open comes first (listprogress.left_said, by the steps' flags: Shabash's own steps never hold
    it), then the asks taken off without a tick, each by its ID (chat_branch.dropped_line), and that the
    person's `Test (you):` checks hold nothing. "" when nothing is.
    """
    import chat_branch, listprogress

    shown = listprogress.left_said({**c, "dropped": []} if c else None)  # the dropped ones are said apart, by their IDs
    gone = chat_branch.dropped_line(c) if c else ""
    if not shown and not gone:
        return ""
    # an unrecorded list's agent has no helper (agentio.helper_here): it settles a step on the list itself
    settle = "with add_decision" if c and c.get("recorded") else "on the list, ticked as Not doing with a Why: line"
    return (
        f"Still open: {shown}. Finish each, or settle it {settle}; a question is the person's to answer. "
        if shown
        else "Nothing else is open. "
    ) + f"{gone}The person's `Test (you):` checks don't hold it."


# ---------- a wait started in the background ----------

# a command that waits until something is true: a shell loop that sleeps between checks, or `watch`. A build or a test
# run in the background ends by itself and is left alone
WAIT_LOOP = re.compile(r"\b(while|until)\b.*?\bdo\b.*?\bsleep\b|\bwatch\s+-n\b", re.S)


def waits(e: Event) -> str | None:
    """Return the command of a wait this tool call started in the background, or None for anything else.

    A wait is a background Bash command, or a Monitor watch, that loops until something is true.
    """
    inp = tool_input(e)
    cmd = str(inp.get("command") or "")
    tool = e.get("tool_name")
    background = tool == "Monitor" or (tool == "Bash" and bool(inp.get("run_in_background")))
    return cmd if background and WAIT_LOOP.search(cmd) else None


def wait_note(yes: Yes) -> Said:
    """What Claude is told when it starts a wait.

    A check that can't pass waits forever without a word, such as a `ps | grep` that finds its own command line."""
    return yes.tell(
        (
            "Shabash: this waits in the background until something is true. Run its check once now, on its own, and say "
            "what it shows: a check that can't pass (a `ps | grep` that finds its own command line, a file nothing "
            "writes, a wrong path) waits forever without a word. Give it a limit after which it stops and says what it "
            "last saw. Don't mention this note unless asked."
        ),
    )


def on_wait(yes: Yes, e: Event, home: str, sid: str) -> str | None:
    """Return the note for a tool call that started a background wait, or None when none is due.

    It's wait_note's, for Claude, once per command in a session.
    """
    cmd = waits(e)
    if not (cmd and sid):
        return None
    import hashlib

    p = os.path.join(home, "waitnote", sid)
    key = hashlib.sha1(cmd.encode()).hexdigest()[:16]
    try:
        with own.open_text(p) as fh:
            if key in fh.read().split():
                return None
    except FileNotFoundError:  # no wait asked about in this session yet: the usual case
        pass
    except OSError:
        base.log_failure("fixcheck.on_wait")  # anything else is a failure, said; the same fallback follows
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "a") as fh:
        fh.write(key + "\n")
    return wait_note(yes)
