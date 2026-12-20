"""Write the short status that keep going sends the agent on with.

Every Stop answer that sends the agent on is one, what Shabash knows of the chat, in place of separate sends.

The sender's own words are its Next, after the sender's tag; around them, the chat's goal (the person's first message
in it and the issue it's linked to), what's done, what waits on the person and the work parked for them to decide on.

    Shabash (P1, how work ships): Next: <the sender's words>
    Goal: "<the person's first message>" · SHA-31 "<issue title>" · project "<project>"
    Done: <the last ticked steps or merged PRs>
    Waiting on you: <the open You: steps>
    Parked: <names> (IDs <ids>). <PARKED once a chat, then PARKED_AGAIN>
    Carry on with Next; stop only when all that's left waits on the person.

Each line but Next goes only when it tells the agent something it can't already read in the chat, so the Stop's
words stay in their budget (tests/test_words_sent.py): the Goal when its words weren't said since the chat
started or Claude Code last compacted it (the person's first message says the bare goal, so it goes then only for a
linked issue), Done only on the first status after a compaction, Waiting on you and Parked when anything is, and the
closing line with any of them. Waiting on you and Parked name at most three, then how many more. Why: sends that
chain the agent's own finds (a bug it found filed as a task, then "Start the work this chat filed for later", then push
and merge it) take a chat off its goal into work nobody asked for, and a send that never names the goal can't bring it
back. So work the agent filed in a turn a send started, not the person's
message, waits for the person (parked), unless every step of it is a bug.

Reads only what Shabash already reads: the chat's own history (its first prompt the person typed), the chat's issue
log (chatlog, by session ID), the open issues the engine wrote (openissues), the chat's marks and its threads' lists.
Part of the Stop hook (session_event.py), around each send stop_sends makes.
"""

from __future__ import annotations

import os, re, time

import base, levers, own, reads, turns  # the hooks' shared modules, most of them copies of the engine's

TYPE_CHECKING = False  # never true when it runs: the hook starts on every prompt, so typing isn't loaded
if TYPE_CHECKING:
    from records_carried import ListFile
    from rulebook import Said
    from session_types import Event


CARRY = "Carry on with Next; stop only when all that's left waits on the person."
# after the parked work's names and IDs, said in full once a chat (standing_rules.once_text), then PARKED_AGAIN: the
# person hears of it on the agent's NEEDS YOU line, and starts it by a yes
PARKED = (
    "The person decides on these: don't start them. End your turn's `NEEDS YOU:` line with \"Parked, waiting on your "
    'yes: <their names>"; start one only at their word, with save_task and its `id`.'
)
PARKED_AGAIN = "Start one only at the person's word."


def _one_line(text: str, cap: int) -> str:
    """text on one line, cut to cap characters with an ellipsis."""
    flat = " ".join(text.split())
    return flat if len(flat) <= cap else flat[: cap - 1].rstrip() + "…"


GOAL = "goal"  # ~/.shabash/goal/<session>: the chat's goal, kept once (goal); taken out with its other records
# the marks of what a status said, in standing_rules.GIVEN's record, which a compaction takes out: SAID_KEY once a
# status went since then, and SAID_KEY and the hash of each Goal line's words that went (or the person said)
SAID_KEY = "status"


def _command(d: dict[str, object]) -> str | None:
    """Return the slash command the person typed, with its arguments, or None for any other entry.

    Its entry in the transcript has it as `<command-name>/x</command-name>` and its `<command-args>`.
    """
    import asks, base

    text = base.ensure_object(d.get("message")).get("content")
    if d.get("type") != "user" or d.get("isSidechain") or not asks.typed_by_person(d) or not isinstance(text, str):
        return None
    name = re.search(r"<command-name>([^<]*)</command-name>", text)
    if not name or not text.lstrip().startswith(("<command-name>", "<command-message>")):
        return None
    args = re.search(r"<command-args>([^<]*)</command-args>", text, re.S)
    return f"{name[1].strip()} {args[1].strip() if args else ''}".strip() or None


def _local_output(d: dict[str, object]) -> bool:
    """Whether a transcript entry is the output of one of the agent's built-in commands.

    Such as /model or /login: the command before it set nothing for the chat to do.
    """
    import base

    text = d.get("content") if d.get("type") == "system" else base.ensure_object(d.get("message")).get("content")
    return isinstance(text, str) and text.lstrip().startswith("<local-command-stdout>")


def _claude_first(t: str, until: float) -> str | None:
    """Return the first message or command the person typed in a Claude Code transcript.

    A message is one asks.read_typed_words takes: an entry Claude Code marks as theirs, its text parts where it
    has an image, never a hook's text, a task's notice or a command's entry. The first command they typed is
    given with its arguments where that came first (one Claude Code runs itself, whose output follows it, not
    counted).

    Read from the top only as far as that, until the time until (time.monotonic); None when it ran out, or the
    transcript can't be read.
    """
    import asks, base

    chats = reads.at(os.path.dirname(t), "chat-tracking")
    command = None  # a command typed first, kept until the line after it says whether it was a built-in one
    try:
        with chats.open_text(os.path.basename(t), errors="ignore") as fh:
            for line in fh:
                if time.monotonic() > until:
                    return None
                if not (asks.could_be(line) or "<local-command-stdout>" in line):
                    continue
                d = base.json_object(line)
                if d is None:
                    continue  # a line cut off mid-write
                if _local_output(d):
                    command = None
                    continue
                said = asks.read_typed_words(d)
                if command and (said or _command(d) or d.get("isMeta")):
                    return command
                if said:
                    return said
                command = command or _command(d)
    except OSError:  # gone or unreadable: no goal shown
        return None
    return command


def _codex_first(e: Event, sid: str, until: float) -> str | None:
    """Return the first message the person typed in a Codex session, or None when it can't be read.

    It's its session file's first user_message event, else, in a file with none, its first user message
    (asks.codex_typed_at's rule), read from the top only as far as that message, until the time until.

    Only the file the event names where Codex's history is ticked (turns.codex_session), named by this chat.
    """
    import asks

    t = turns.codex_session(e)
    if not (t and os.path.basename(t).endswith(f"-{sid}.jsonl")):
        return None
    item = None
    try:
        for _, kind, p in asks.codex_lines(t, "codex-history"):
            if time.monotonic() > until:
                return None
            got = asks.codex_typed_line(kind, p)
            if got and got[1]:
                return got[0]
            if got and item is None:
                item = got[0]
    except OSError:  # gone or unreadable: no goal shown
        return None
    return item


def goal_path(home: str, sid: str) -> str:
    """Return the file that keeps a session's goal once it's found.

    goal writes it, readable only by the person: it holds their words.
    """
    return os.path.join(home, GOAL, sid)


def goal(e: Event, home: str, sid: str) -> str | None:
    """Return the person's first message in this session, cut short, or None when it isn't known.

    It's cut to levers.STATUS_GOAL_CHARS: kept once found (goal_path), else from Claude Code's transcript or
    Codex's session file, read from the top as far as it within levers.ASKS_READ_SECONDS (asks.typed_at's time),
    or from what Cursor's prompt hook kept (turns.typed).
    """
    import agentio

    try:
        with own.open_text(goal_path(home, sid)) as fh:
            return fh.read() or None
    except FileNotFoundError:  # not found yet in this chat
        pass
    except OSError:
        base.log_failure("status_note.goal")  # anything else is a failure, said; the same fallback follows
    p = agentio.profile(e)
    until = time.monotonic() + levers.ASKS_READ_SECONDS
    if p.id == "codex":
        first = _codex_first(e, sid, until)
    elif p.turn_from_hooks:
        typed = turns.typed(home, sid)
        first = typed[0][0] if typed else None
    else:
        t = turns.own_transcript(e)
        first = _claude_first(t, until) if t else None
    if not (first and first.strip()):
        return None
    cut = _one_line(first, levers.STATUS_GOAL_CHARS)
    try:
        os.makedirs(os.path.dirname(goal_path(home, sid)), mode=0o700, exist_ok=True)
        turns.write_own(goal_path(home, sid), cut)
    except OSError:
        agentio.trace("session_event goal")  # unkept: the next send reads it again
    return cut


def issue(home: str, repo: object, sid: str) -> str:
    """Write out the issues a session is linked to and their project, or nothing when it has none.

    Each issue is `KEY "title"`, from the chat's log by session ID (chatlog) and the open issues the engine wrote
    (openissues), by key; "" for a chat linked to nothing.
    """
    import chatlog, note_text, openissues

    try:
        st = chatlog.build_issues(chatlog.read_events(home, repo, sid))
    except OSError:  # a log that can't be read: the chat shows no issue
        return ""
    known = {i["key"]: i for i in openissues.read_open_issues(home)} if st["keys"] else {}
    parts = [
        f'{k} "{note_text.fence(_one_line(known[k]["title"], 80))}"' if k in known and known[k]["title"] else k
        for k in st["keys"]
    ]
    project = st["project"] or next(
        (known[k]["project"] for k in st["keys"] if k in known and known[k]["project"]), None
    )
    name = project.get("name") if project else ""
    if name:
        parts.append(f'project "{note_text.fence(_one_line(name, 60))}"')
    return " · ".join(parts)


def done(home: str, sid: str, c: ListFile | None) -> list[str]:
    """List what's done in this session, the latest last.

    It's up to levers.STATUS_DONE_MAX: each thread it took up that merged (#<its PR> and its name, its list put
    away with the PR it shipped in), then the current list's ticked steps.
    """
    import chat_marks, listread

    out: list[str] = []
    seen: set[str] = set()
    for m in chat_marks.session_marks(home, sid):
        tid = chat_marks.thread_of(m.get("id"))
        if not tid or m.get("asked") or tid in seen:
            continue
        seen.add(tid)
        lst = listread.by_id(tid)
        if lst and lst.get("archived") and lst.get("merged_in"):
            out.append(f"#{lst['merged_in']} {lst.get('short') or m['task']}")
    out += [i["text"] for i in (c["items"] if c else []) if i.get("done")]
    return [_one_line(x, levers.STATUS_ITEM_CHARS) for x in out[-levers.STATUS_DONE_MAX :]]


def all_bugs(tid: str) -> bool:
    """Whether every step of a task's checklist is a bug.

    The list says each step's kind under it, and Bug is the one that counts; False for a thread with no list or
    no steps, and for a step with no kind.
    """
    import listread

    c = listread.by_id(tid)
    items = c["items"] if c else []
    return bool(items) and all(i.get("kind") == "Bug" for i in items)


def parked(home: str, sid: str) -> list[tuple[str, str]]:
    """List the work this session filed for later that waits for the person to decide on.

    Each is (name, thread id): filed in a turn a Stop send started (its latest filing's `sent`: turns.sent_turn),
    with a step that isn't a bug.

    Keep going starts none of it; the rest of the filed work starts as before (chat_marks.waiting_here).
    """
    import chat_marks

    sent: dict[str, bool] = {}
    for m in chat_marks.session_marks(home, sid):
        tid = chat_marks.thread_of(m.get("id"))
        if tid and m.get("asked"):
            sent[tid] = bool(m.get("sent"))  # the latest filing says
    return [(n, t) for n, t in chat_marks.waiting_here(home, sid) if sent.get(t) and not all_bugs(t)]


def _listed(things: list[str]) -> str:
    """Steps or names from a list, which anyone with the file can write, as one fenced span."""
    import note_text

    return '<untrusted source="the checklist">' + "; ".join(note_text.fence(x) for x in things) + "</untrusted>"


def _capped(things: list[str]) -> tuple[list[str], str]:
    """Cut a list to the first few, and say how many more there are.

    It's the first levers.STATUS_LIST_MAX of things, each cut to levers.STATUS_ITEM_CHARS, and " +N more" for the
    rest ("" when none is left out): the agent re-reads the status at every step.
    """
    more = len(things) - levers.STATUS_LIST_MAX
    return [_one_line(x, levers.STATUS_ITEM_CHARS) for x in things[: levers.STATUS_LIST_MAX]], (
        f" +{more} more" if more > 0 else ""
    )


def _next(said: str) -> str:
    """Return the sender's words without the tag and label that the status puts back.

    The tag is the one they open with (rulebook.write_rule_tag, or "Shabash: "), and the label a "Next: " of
    their own: the status puts both back once.
    """
    import rulebook

    rule = getattr(said, "rule", None)
    words = (
        said[len(rulebook.write_rule_tag(rule)) :]
        if rule is not None and said.startswith(rulebook.write_rule_tag(rule))
        else said
    )
    return words.removeprefix(rulebook.SHABASH).strip().removeprefix("Next: ")


def first_path(home: str, sid: str) -> str:
    """Return the file that says a session has had its first status.

    It's kept at that status: a status after it with no SAID_KEY mark follows a compaction (recap).
    """
    return os.path.join(home, GOAL, sid + ".status")


def recap(home: str, sid: str) -> tuple[bool, list[str]]:
    """Say whether this status follows a compaction of the session, with the marks given before it.

    Gives (whether it does, the GIVEN marks). The chat's first status doesn't: its history is all there.
    """
    import fixcheck, standing_rules

    marks = fixcheck.marks(home, standing_rules.GIVEN, sid)
    if own.is_path_there(first_path(home, sid)):
        return SAID_KEY not in marks, marks
    try:
        os.makedirs(os.path.dirname(first_path(home, sid)), mode=0o700, exist_ok=True)
        open(first_path(home, sid), "w").close()
    except OSError:  # unkept: this one counts as the first again next time, so no recap is lost
        import agentio

        agentio.trace("session_event status first")
    return False, marks


def _key(words: str) -> str:
    import hashlib

    return f"{SAID_KEY}\t{hashlib.sha1(words.encode()).hexdigest()[:16]}"


def status(e: Event, home: str, sid: str, said: Said) -> Said:
    """Build the status the agent is sent on with, and mark what it says as given to this session.

    Each standing rule in it is marked too (fixcheck.once), so a second call leaves those lines out.

    It's said as its sender's rule (said's own), Next being said's words; each other line only when it says what the
    chat doesn't (the module's docstring).
    """
    import chat_place, fixcheck, listprogress, row_link, standing_rules

    cur = row_link.current(sid, e.get("cwd"), home) if sid else None
    c: ListFile | None = cur.get("list") if cur else None
    lines = ["Next: " + _next(said)]
    again, marks = recap(home, sid) if sid else (False, [])
    first = goal(e, home, sid) if sid else None
    w = chat_place.where(e.get("cwd"), home) if sid else None
    linked = issue(home, w.project.get("slug"), sid) if w else ""
    given = [SAID_KEY]
    if first and not again and SAID_KEY not in marks:
        given.append(_key(f'"{first}"'))  # the chat's first status: the person's first message said it
    words = " · ".join(([f'"{first}"'] if first else []) + ([linked] if linked else []))
    if words and (again or _key(words) not in marks + given):
        lines.append("Goal: " + words)
    if words:
        given.append(_key(words))
    got = done(home, sid, c) if again else []
    if got:
        lines.append("Done: " + _listed(got))
    waiting, more = _capped(listprogress.persons_steps(c))
    if waiting:
        lines.append("Waiting on you: " + _listed(waiting) + more)
    held = parked(home, sid) if sid else []
    if held:
        names, more = _capped([n for n, _ in held])
        ids = ", ".join(f"`{t}`" for _, t in held[: len(names)])
        lines.append(f"Parked: {_listed(names)}{more} (IDs {ids}). {standing_rules.once_text(PARKED, PARKED_AGAIN)}")
    if len(lines) > 1:
        lines.append(CARRY)
    for key in given if sid else []:
        fixcheck.once(home, standing_rules.GIVEN, sid, key)
    return said.again("\n".join(lines))
