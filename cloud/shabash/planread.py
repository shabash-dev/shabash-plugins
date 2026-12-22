"""Record in a task's log what Shabash's plan reader made of its plan.

This is docs/THREAD-RECORD.md step 5, P3, for a typed thread. The reader is Shabash's agent
`shabash-plan-reader`, which reads a thread's list and plan with nothing else to go on and says back what
each step means.

- SubagentStart (started): with Plan before coding on, a reader that starts in a chat on a typed thread with a saved plan is
  told the two files to read, and a `reading` line keeps which plan (its `plan` line's n) and which reader (Claude
  Code's agent_id for it). A plan already read, or no plan, is said to it instead, and nothing is written.
- SubagentStop (finished): the reader whose agent_id a `reading` line of one of its chat's threads holds ends, and a
  `read` line keeps what it made of that plan (said): `clear`, `unclear` or `none`, and by ID each ask or part it
  couldn't restate or met a word it didn't know in. Never a word of the reader's, or of the plan's.

The return is read only from what the hook is given (SubagentStop's last_assistant_message: the text of the reader's
final answer, code.claude.com/docs/en/hooks.md, "SubagentStop input"), never from a transcript or any other file of
the person's. Nothing is matched by time or by words: the start and the return are joined on agent_id, and a place
the reader names is read by its ID (S<n>, the spec's step of ask R<n>) or its heading, in the format its own file
fixes (plugin/agents/shabash-plan-reader.md):

  S1: <what will be different, at most 12 words>
  S2: can't restate
  Word: "<the word>" (S2)
  Word: "<the word>" (Design)

- save_plan's answer (asked): ends with ASK, the one sentence that has the chat start the reader, while the plan just
  saved is due a read (callrefusals.read_due), Plan before coding is on and the agent runs the reader.

Claude Code's only: Codex's, Cursor's and Grok Build's profiles say they run no reader (hook_fallback["reader"],
read through rulebook's `plan_read` moment): the reader's file is in Claude Code's agents folder, and Codex and Cursor
send no SubagentStart Shabash hears, so no `reading` line is there to join.
"""

from __future__ import annotations

import re

import agentio, base, chat_marks, flags, listread, rulebook, threaddocs, logshapes, threadlog, threadrecord, callrefusals

TYPE_CHECKING = False
if TYPE_CHECKING:
    from typing import Callable, Optional

    import kinds, records_task
    from session_types import Event

NAME = "shabash-plan-reader"  # its frontmatter's name: Claude Code's agent_type for it
SWITCH = "design_checks"  # Plan before coding, in Workflow → Plan
NO_PLAN = 'Shabash: this chat\'s thread has no saved plan. Answer "No plan." and stop.'
ALREADY = 'Shabash: this plan was read already. Answer "Read already." and stop.'
# the end of save_plan's answer when the plan just saved is due a read (asked): the one place these words live
ASK = (
    f"Now start the {NAME} agent and wait for it. Where it restates an ask wrongly or names a line, reword that and "
    "call save_plan again."
)
# each heading a reader may name (its file's `Word` line), as the part of kinds.PLAN_PARTS it is, and the parts each
# kind of work's list and plan have (threadfiles: the list's spec lines, a change's Design and Review Focus, a fix's Cause)
HEADINGS: dict[str, kinds.PlanPart] = {
    "problem": "spec",
    "success": "spec",
    "non-goal": "spec",
    "design": "design",
    "review focus": "focus",
    "cause": "cause",
}
PARTS: dict[str, tuple[kinds.PlanPart, ...]] = {"change": ("spec", "design", "focus"), "fix": ("spec", "cause")}
CANT = "can't restate"
# a line of the reader's format (S1: ..., Word: ...), with the plain marks a model adds to a label: a `- ` or `* `
# bullet, and `**` bold around the label, its colon in or out
LINE = re.compile(r"(?:[-*]\s+)?(?:\*\*)?(S\d+|Word)(?:\*\*)?:(?:\*\*)?(.*)")  # its words: group 2, stripped
# a line that starts like one (S1, Word) but isn't one: the answer is out of its format
LABELLED = re.compile(r"(?:[-*]\s+)?(?:\*\*)?(?:S\d+|Word)\b")


def runs_reader(agent: str) -> bool:
    """Whether this agent runs Shabash's plan reader.

    It does when its profile doesn't say it has none (hook_fallback["reader"]).
    """
    return rulebook.event_for(agent, "plan_read") is not None


def is_reader(e: Event) -> bool:
    """Whether a helper agent that started or stopped is Shabash's plan reader.

    The event is a SubagentStart or SubagentStop, in an agent that runs a reader.
    """
    return e.get("agent_type") == NAME and runs_reader(agentio.profile(e).id)


def asked(record: records_task.Record, agent: str, home: str) -> str:
    """Return the sentence that has the session start the plan reader, or nothing when no read is due.

    It's what save_plan's answer ends with (ASK, after a space), from the record as the log holds it once the
    plan is saved, so the plan just saved is its last. It's given while that plan is due a read
    (callrefusals.read_due: a plan saved in answer to an unclear read isn't), Plan before coding is on and agent
    runs the reader.
    """
    due = runs_reader(agent) and flags.person_on(SWITCH, home) and callrefusals.read_due(record)
    return f" {ASK}" if due else ""


def _place(where: str, record: records_task.Record) -> Optional[logshapes.Unclear]:
    """Return the ask or plan part a place the reader named stands for, or None when the plan hasn't it.

    It's read by its ID: an ask of the record (S2 is R2) or a part this thread's plan has. None is for an S
    number past its asks, or a heading of another kind of work.
    """
    n = logshapes.parse_number(where, "S")
    if n is not None:
        rid = f"R{n}"
        return {"ask": rid} if any(a["id"] == rid for a in record["asks"]) else None
    part = HEADINGS.get(where.lower())
    return {"part": part} if part and part in PARTS.get(record["work"] or "", ()) else None


def _word(words: str) -> Optional[str]:
    """Return where the reader says an unknown word is, or None when its line can't be read.

    The line is a `Word:` one, its words `"<the word>" (<where>)`, and the place is one _place can read: `S<n>`
    or a heading of HEADINGS. None is for words out of that form or a place in no other form (`S2, Design`,
    `Intro`).
    """
    head, _, where = words.removesuffix(")").rpartition("(")
    where = where.strip()
    if not (words.endswith(")") and head.strip() and where):
        return None
    return where if logshapes.parse_number(where, "S") is not None or where.lower() in HEADINGS else None


def _cant(words: str) -> bool:
    """Whether the reader's words for a step say it couldn't restate it.

    They're an S line's, in any case, a curly apostrophe or a stop at the end included.
    """
    return words.replace("\u2019", "'").rstrip(".").strip().lower() == CANT


def answer(text: str) -> list[str]:
    """List the lines of a reader's return that are its answer, leaving out any lead-in.

    They're as said reads them: each line, stripped, from the first that starts like one of its format (S1,
    Word) on, with no empty one.

    A lead-in before it (the model's own words, or a block Claude Code puts before an agent's summary, as
    `<tools-used-before-summary>Read</tools-used-before-summary>`) is passed over; a return with no such line is all
    answer, in another format.
    """
    lines = [s.strip() for s in text.splitlines() if s.strip()]
    first = next((i for i, line in enumerate(lines) if LABELLED.match(line)), 0)
    return lines[first:]


def said(text: str, record: records_task.Record) -> tuple[kinds.ReadResult, list[logshapes.Unclear]]:
    """Judge from a reader's answer whether the plan is clear, and list each place that isn't.

    The places go by the record's IDs. The answer is one of:

    - (unclear, each place named, in the order said, each once) when a line says it couldn't restate an ask or
      names a word it would have to guess;
    - (clear, []) when it restated every open ask and every line after the first of its format is one of its
      format's;
    - else (none, []): an answer cut short, empty, or in another format (a person's own agent of that name,
      "Read already.", "No plan."), never counted as clear.

    Lines before the first of its format (a lead-in) are passed over, and so is a line naming an ask or a part the
    plan doesn't have. A line that starts like one of its format but can't be read (a `Word:` line whose place is in
    no form it gives, `S1` with no colon) makes the whole answer none, fails closed, whatever else it says. No word of
    the answer is kept.
    """
    named: list[logshapes.Unclear] = []
    restated: set[str] = set()
    other = False
    for line in answer(text):
        m = LINE.fullmatch(line)
        if m is None:
            if LABELLED.match(line):
                return "none", []  # starts like a line of the format and isn't one
            other = True  # prose after the first line is out of the format
            continue
        label, words = m.group(1), m.group(2).strip()
        step = label != "Word"
        where = label if step else _word(words)
        if not words or where is None:
            return "none", []
        place = _place(where, record)
        if place is None:
            continue
        if step and not _cant(words):
            if "ask" in place:
                restated.add(place["ask"])
            continue
        place["why"] = "restate" if step else "word"
        if place not in named:
            named.append(place)
    if named:
        return "unclear", named
    open_asks = {a["id"] for a in record["asks"] if a["state"] not in ("done", "closed")}
    return ("clear", []) if restated and not other and open_asks <= restated else ("none", [])


def _record(home: str, tid: Optional[str]) -> Optional[records_task.Record]:
    """Return a task's record from its log, or None when it has none that can be read.

    None is for no thread tid, an old one, or a log that can't be read (said in errors.log).
    """
    try:
        log = threadlog.read_events(home, tid) if tid else []
    except OSError:
        base.log_failure(f"planread: thread {tid}'s log")
        return None
    return threadrecord.fold_events(log) if logshapes.is_typed(log) else None


def _write(home: str, tid: str, make: Callable[[records_task.Record], Optional[logshapes.Event]]) -> None:
    """Add a line to a task's log, made from its record as it is at that moment.

    The record is as the log is once this writer holds it (threadlog.append_made), so two readers starting or
    ending at once each decide from the other's line.

    One that can't be written is said in errors.log: the reader goes on, and its plan reads as unread.
    """
    try:
        threadlog.append_made(home, tid, lambda log: make(threadrecord.fold_events(threadlog.read_open_events(log))))
    except (OSError, ValueError):
        base.log_failure(f"planread: thread {tid}'s log")


def started(e: Event, home: str) -> Optional[str]:
    """Tell the plan reader which files to read as it starts, and log that it's reading the plan.

    It's run at SubagentStart, for the reader (is_reader), and gives what it is told before its first step, or
    None with Plan before coding off (no word, no line).

    On a typed thread with a saved plan the chat is on now, the two files' paths, and a `reading` line for that plan,
    the last saved, unless this reader has one for it (Claude Code starts a resumed reader again); a plan already
    read, or none, is said instead and nothing is written.
    """
    if not flags.person_on(SWITCH, home):
        return None
    sid, agent = agentio.session_id(e), str(e.get("agent_id") or "")
    now = chat_marks.current_task(home, sid)
    tid = now.thread_id if now else None
    record = _record(home, tid)
    c = listread.by_id(tid) if tid and record and record["plans"] else None
    if not (tid and record and c):
        return NO_PLAN
    if any(r["plan"] == record["plans"][-1] for r in record["reads"]):
        return ALREADY

    def reading(now: records_task.Record) -> Optional[logshapes.Event]:
        n = now["plans"][-1]
        if any(r["plan"] == n for r in now["reads"]) or any(u["agent"] == agent and u["plan"] == n for u in now["unanswered"]):  # fmt: skip
            return None
        return {"by": logshapes.SHABASH, "kind": "reading", "plan": n, "agent": agent, "sid": sid}

    _write(home, tid, reading)
    return f"Shabash: read only these two files: {c['path']} and {threaddocs.plan_path(c['path'])}."


def finished(e: Event, home: str) -> None:
    """Log what the plan reader made of the plan when it ends.

    At SubagentStop, for the reader (is_reader), it writes the `read` line for the `reading` line that holds its
    agent_id, in whichever of this chat's threads has it (the chat may have moved on since it started), from its
    final answer alone (said). It writes none for a reader no `reading` line holds (started with Plan before
    coding off, with no plan, or by an agent that sends no SubagentStart), and none again for one that already
    has its `read` line.
    """
    sid, agent = agentio.session_id(e), str(e.get("agent_id") or "")
    text = str(e.get("last_assistant_message") or "")
    for _, tid in reversed(chat_marks.session_tasks(home, sid) if sid else []):
        record = _record(home, tid)
        if tid and record and _open(record, agent):

            def read(now: records_task.Record) -> Optional[logshapes.Event]:
                start = _open(now, agent)
                if start is None:
                    return None
                found, unclear = said(text, now)
                line: logshapes.Event = {"by": logshapes.SHABASH, "kind": "read", "plan": start["plan"], "agent": agent, "found": found}  # fmt: skip
                if unclear:
                    line["unclear"] = unclear
                return line

            _write(home, tid, read)
            return


def _open(record: records_task.Record, agent: str) -> Optional[logshapes.Event]:
    """Return the line for the plan a reader is still reading, or None when it has none.

    It's the reader's latest `reading` line in this record with no `read` line yet, by its agent's ID (a reader
    resumed for a later plan answers for that one).
    """
    return next((u for u in reversed(record["unanswered"]) if u["agent"] == agent), None)
