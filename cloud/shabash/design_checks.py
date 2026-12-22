"""The design checks the person turns on, run after a tool call and at a Stop.

They are the design_checks switch, Plan before coding on Workflow: after a tool call (a wait started, the list's last
step ticked) and at a Stop (the chat's asks). A recorded thread's list, spec and plan are Shabash's, written from
what the agent saves through the helper, so no note about them is the agent's here. Part of the session-event hook
(session_event.py)."""

from __future__ import annotations

import os  # datetime and subprocess load where they're used: after most tool calls neither is needed
import agentio, chat_lines, levers, shabash_line  # the hooks' shared modules, most of them copies of the engine's

# the prompt hook's other parts (session_event.py)
import chat_marks, chat_place, cleanup_ask, person_switch, tool_call, turns

TYPE_CHECKING = False  # never true when it runs: the hook starts on every prompt, so typing isn't loaded
if TYPE_CHECKING:
    from records_files import ChatAsks  # a chat's ask file, read; a chat's record
    from records_row import ChatBranch
    from rulebook import Said, Yes  # a note's words and their rule; a rule that's on
    from session_types import Event


def wait_started(e: Event, home: str, sid: str) -> str | None:
    """Ask Claude to check a background wait's end condition now, after the tool call that started it.

    Only with the person's design checks on (fixcheck.on_wait); None otherwise."""
    if not (sid and e.get("tool_name") in ("Bash", "Monitor")):
        return None
    import repotop

    yes = repotop.due().rule("R-waits-end")
    if not yes:
        return None
    with agentio.traced("session_event wait check"):
        import fixcheck

        return fixcheck.on_wait(yes, e, home, sid)
    return None


def judged(e: Event, home: str, sid: str) -> str | None:
    """Ask Claude to stop what it started, after an edit that left the list's last step ticked.

    Only with the person's design checks on (cleanup_ask.end_ticked); None otherwise. A new list asks for no two-ways
    step: the thread's plan weighs it (standards/design.md, E4)."""
    if not (sid and e.get("tool_name") in tool_call.EDIT_TOOLS and person_switch.person_on(home, "design_checks")):
        return None
    with agentio.traced("design_checks judged"):
        return cleanup_ask.end_ticked(e, home, sid)
    return None


# what an ask file's line may say in place of a thread's ID (asks_at_stop)
ASK_WORDS = ("answered", "not doing", "covered elsewhere")


def _open_list(company: str, tid: str) -> bool:
    """Tell whether the thread has a list that's still open.

    Open means not put away and its work not finished (listprogress.is_work_finished, the rule its row and
    chat_marks.finished_here use)."""
    import listprogress, listread

    c = listread.find_list(company, thread=tid)
    return c is not None and not c.get("archived") and not listprogress.is_work_finished(c)


def _ask_left(to: str) -> str | None:
    """Say why an ask file's line doesn't say the ask was done, or None when it does.

    The line ends `→ <what did it>`: one of ASK_WORDS, or the ID of a thread Shabash has whose work is finished or
    put away (chat_marks.finished_here), by its ID."""
    import listread

    said = to.strip("`'\" .")
    if said.lower().startswith(ASK_WORDS):  # "answered: Postgres" too
        return None
    tid = chat_marks.thread_of(said)
    if not tid or listread.by_id(tid) is None:
        return "no thread has that ID"
    return None if chat_marks.finished_here(tid) else "its thread isn't finished"


def _claude_typed(e: Event, _home: str, _sid: str) -> list[tuple[str, str]] | None:
    """Read what the person typed in a Claude Code chat from its whole transcript.

    asks.typed_at reads typed and queued messages."""
    import asks

    t = turns.own_transcript(e)
    return asks.typed_at(t, levers.ASKS_READ_SECONDS, levers.ASK_CHARS) if t else []


def _codex_typed(e: Event, _home: str, sid: str) -> list[tuple[str, str]] | None:
    """Read what the person typed in a Codex chat from its session file.

    The file is the one the event names when Codex's history is ticked (turns.codex_session) and its name ends in this
    chat's ID, as Codex names them; asks.codex_typed_at reads it."""
    import asks

    t = turns.codex_session(e)
    if not (t and os.path.basename(t).endswith(f"-{sid}.jsonl")):
        return []
    return asks.codex_typed_at(t, levers.ASKS_READ_SECONDS, levers.ASK_CHARS)


def _cursor_typed(_e: Event, home: str, sid: str) -> list[tuple[str, str]] | None:
    """Read what the person typed in a Cursor chat, as its prompt hook kept it.

    turns.typed keeps it. Its transcript is named by the chat's ID, but Cursor writes it a while after the chat (cursor.py) and times its messages to the minute, so at a
    Stop nothing there says it holds the person's last message."""
    return turns.typed(home, sid)


# each agent's reader of what the person typed in a chat, by its profile's id
TYPED = {"claude": _claude_typed, "codex": _codex_typed, "cursor": _cursor_typed}


def _typed(e: Event, home: str, sid: str) -> tuple[str, list[tuple[str, str]]]:
    """Read when the person last typed in this chat and what they typed.

    Answers (when, what), from its agent's own history, or Cursor's prompt hook's record (TYPED). Claude Code's time is its transcript's, its last message of theirs (the file is
    written in the order they're sent), else the time the turn's record keeps; Codex's and Cursor's is the one their
    prompt hook kept (turns.turn_of), the sure sign of theirs: Shabash's send-ons are prompts too. "" when nothing
    knows."""
    got = TYPED[agentio.profile(e).id](e, home, sid) or []
    kept = str(turns.turn_of(e, home, sid).get("said_at") or "")
    if agentio.profile(e).turn_from_hooks:
        return kept, got
    return next((at for _, at in reversed(got) if at), kept), got


def _asked(said: str, got: ChatAsks | None, lines: str, threads: str) -> str:
    """Give the state the ask check is sent once for.

    It joins the person's last message, the ask file, its lines left and the threads."""
    return f"{said}|{got['at'] if got else ''}|{lines}|{threads}"


def _keep_typed(company: str, sid: str, got: list[tuple[str, str]]) -> str:
    """Write what the person typed in this chat beside its ask file, and give the file's path.

    Claude checks the asks against it."""
    import asks, belowfiles, chatbranches, listindex

    p = chatbranches.chat_said_path(company, sid)
    body = "\n".join(asks.format_list_item(text) for text, _ in got)
    belowfiles.replace_below(listindex.ROOT, p, f"{asks.SAID_HEADING}{body}\n", mode=0o600)
    return p


TICK_MARK = "tick|"  # an asked state recorded at the tick that ticked the chat through (asks_at_tick)


def asks_at_tick(e: Event, home: str, sid: str) -> Said | None:
    """Send the ask check as soon as a tool call ticks every thread of the chat through.

    After a tool call that wrote a to-do list: asks_at_stop's ask, said at once when every thread of the chat is
    ticked through, once per state as at a Stop (a later edit of a list, a Proof line, says nothing more), so Claude
    checks the person's asks in the turn it's already taking rather than in one of its own that a Stop starts, which
    re-reads the whole chat. The Stop still sends it when the ask file isn't written by then (TICK_MARK). Never for a
    tool that wrote no list."""
    import fixcheck, listindex

    if not any(listindex.find_listed_path(fixcheck.tool_input(v).get("file_path")) for v in tool_call.edit_views(e)):
        return None
    try:
        said = asks_at_stop(e, home, sid, at_tick=True)
    except Exception:
        agentio.trace("session_event asks at tick")
        return None
    if said:
        import event_log

        event_log.note_going(home, sid, told="asks")  # counted apart from a Stop's send (sent): it starts no turn
        shabash_line.say(agentio.for_caller(chat_lines.SENT_ASKS))
    return said


def asks_at_stop(e: Event, home: str, sid: str, at_tick: bool = False) -> Said | None:
    """Send Claude on at a Stop to check each thing the person asked in the chat was done.

    Asked once no thread of a chat with a branch of its own has a list still open: every ask the person made is
    covered by the chat's threads. Claude writes one line per ask to the chat's ask file (chatbranches.chat_asks_path),
    starting a thread for each one nothing did; one the person said they're not doing, or that's covered elsewhere, is
    written so and needs no thread. A chat that joined another's (chat_home) adds its asks to that chat's file. After
    the chat's branch merged too, since the person keeps typing there and later asks would go undone, so the threads
    are the chat's record's and every one this chat took up or filed (its marks), each by its ID. Claude checks against
    what the person typed, read from its agent's own history (_typed: Claude Code's transcript, Codex's session file,
    what Cursor's prompt hook kept) once the state differs from the last send's by the time the turn's record keeps
    (turns.person_said), and the file passes only when it was written since their last message and each line names a
    finished thread by its ID, or one of ASK_WORDS (_ask_left). Asked once per message of the person's, state of the
    file and set of the chat's threads, with keep going on (rule 3: the Stop hook's answer that sends Claude on), and
    in the turn its last thread is ticked even when a Stop carried that turn on. In such a turn it's sent again only
    once the chat has a thread it didn't have when last asked about the same message, so it can't loop without the
    person or new work."""
    import repotop

    yes = repotop.due().rule("R-asks-done") if sid else None
    if not yes:
        return None
    found = _finished_chat(e, home, sid)
    if not found:
        return None
    import base, chatbranches
    import hashlib  # lazy: start-up, ~2 ms on every step otherwise

    company, chat, rec, ids = found
    got = chatbranches.chat_asks(company, chat)
    left = [f"- {a} → {to}: {why}" for a, to in (got["asks"] if got else []) for why in [_ask_left(to)] if why]
    threads = ",".join(ids)
    lines = hashlib.sha1("\n".join(left).encode()).hexdigest()[:12] if left else ""
    kept = str((rec.get("asked") or {}).get(sid) or "")
    # at a tick, a state the tick itself asked about counts as asked, so later list edits say nothing; at a Stop it
    # doesn't, so the Stop backs the tick up once when the file still isn't written
    last = kept.removeprefix(TICK_MARK) if at_tick else kept
    if last == _asked(turns.person_said(e, home, sid), got, lines, threads):
        return None  # the state last asked about, by the time the turn's record keeps: the history isn't read again
    said, typed = _typed(e, home, sid)
    if not said:
        return None  # no record of the person's last message (a Codex or Cursor chat from before it was kept)
    if got and got["asks"] and got["at"] >= base.parse_epoch(said) and not left:
        return None  # checked since their last message, and each ask was done
    # asked once per message of this chat's, state of the file and the chat's threads: a gap's thread is a new thread of
    # the chat, so once it's ticked through it's asked again though the file is as it was, and a rewritten file whose
    # lines still don't say what did each ask is a new state, sent once with those lines, even in a turn a Stop carried
    # on (Claude wrote the file and stopped): the lines left are part of the state, and the run's limit on sends
    # for one target (levers.SENDS_PER_TARGET_MAX, stop_sends._send_capped) ends a file rewritten wrong each time
    asked = _asked(said, got, lines, threads)
    if last == asked:
        return None
    before = last.split("|")
    if e.get("stop_hook_active") and before[0] == said and before[-1] == threads and not lines:
        return None  # a turn a Stop carried on, with no new thread or line left since it last asked about it
    # asked at the tick (asks_at_tick) is kept apart from the Stop's own state, so that Stop sends it once more only
    # when the file still isn't written: a backstop, never a second send for a file that answers it
    chatbranches.note_chat(
        company, chat, asked={**(rec.get("asked") or {}), sid: (TICK_MARK if at_tick else "") + asked}
    )
    return _check_asks(yes, company, chat, sid, typed, left)


def _finished_chat(e: Event, home: str, sid: str) -> tuple[str, str, ChatBranch, list[str]] | None:
    """Find this chat's record and threads once every thread's list is ticked through, else None.

    Answers (company, the chat whose ask file this chat writes, its record, its threads' IDs). The threads are the
    chat's record's and every one this chat took up or filed (its marks)."""
    w = chat_place.where(e.get("cwd"), home)
    if not w:
        return None
    import listindex

    company = w.project["key"]
    chat = chat_marks.chat_home(home, company, sid)
    rec = listindex.read_chat_branches(company).get(chat) if chat else None
    if not (chat and rec):
        return None
    mine = [chat_marks.thread_of(m.get("id")) for m in chat_marks.session_marks(home, sid)]
    ids = sorted({t for t in [*(rec.get("threads") or []), *mine] if t})
    if not ids or any(_open_list(company, t) for t in ids):
        return None  # a thread still has steps: keep going and the lists take it on, not this
    return company, chat, rec, ids


def _check_asks(yes: Yes, company: str, chat: str, sid: str, typed: list[tuple[str, str]], left: list[str]) -> Said:
    """Tell Claude to check the person's asks against what they typed, and write one line per ask."""
    import chatbranches

    path = chatbranches.chat_asks_path(company, chat)
    how = (
        f"write `{path}` with one line per ask"
        if chat == sid
        else f"add this chat's asks to `{path}`, which holds the first chat's, keeping its lines, one line per ask"
    )
    src = f" What the person typed here is in `{_keep_typed(company, sid, typed)}`." if typed else ""
    fix = ("\nThese lines don't yet say what did the ask:\n" + "\n".join(left)) if left else ""
    return yes.tell(
        (
            "Shabash: every thread in this chat is ticked through. Before you stop, check that each thing the person asked "
            f"in this chat was done.{src} Then {how}, `- <the ask, in a few words> → <the id of the thread that did it>`, or "
            "`→ answered` for a question you answered here, `→ not doing` or `→ covered elsewhere` for one the person "
            "said so about. For one nothing did yet, file its thread first (name it as up next, as Shabash's notes say), "
            "then write its line with the id Shabash gives that thread, not `gap`: Shabash reads it done once that "
            "thread ships, so the line needs no rewriting; change it to `not doing` or `covered elsewhere` only "
            f"when the person says so. Don't mention this note.{fix}"
        ),
    )
