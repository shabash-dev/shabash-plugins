"""The design checks (the person's design_checks switch in Settings): after a tool call (a wait started, the list's
last step ticked) and at a Stop (the chat's asks). A recorded thread's list, spec and plan are Shabash's, written from
what the agent saves through the helper, so no note about them is the agent's here. Part of the prompt hook
(session_event.py)."""

from __future__ import annotations

import hashlib
import os  # datetime and subprocess load where they're used: after most tool calls neither is needed
import agentio, levers, shabash_line  # the hooks' shared modules, most of them copies of the engine's

# the prompt hook's other parts (session_event.py)
import chat_marks, chat_place, cleanup_ask, person_switch, tool_call, turns

TYPE_CHECKING = False  # never true when it runs: the hook starts on every prompt, so typing isn't loaded
if TYPE_CHECKING:
    from records import ChatAsks  # a chat's ask file, read
    from rulebook import Said  # a note's words and their rule
    from session_types import Event


def _wait_started(e: Event, home: str, sid: str) -> str | None:
    """After a tool call, with design checks on in the person's Settings: when it started a wait in the background, the ask to check
    its end condition now (fixcheck.on_wait), else None."""
    if not (sid and e.get("tool_name") in ("Bash", "Monitor") and person_switch.person_on(home, "design_checks")):
        return None
    try:
        import fixcheck

        return fixcheck.on_wait(e, home, sid)
    except Exception:
        agentio.trace("session_event wait check")
        return None


def _judged(e: Event, home: str, sid: str) -> str | None:
    """After an edit, with design checks on in the person's Settings: when it left the list's last step ticked, the
    ask to stop what Claude started (cleanup_ask.end_ticked), else None. The two-ways step a new list was asked for
    went on 15 Oct: the thread's plan weighs it (standards/design.md, E4)."""
    if not (sid and e.get("tool_name") in tool_call.EDIT_TOOLS and person_switch.person_on(home, "design_checks")):
        return None
    try:
        return cleanup_ask.end_ticked(e, home, sid)
    except Exception:
        agentio.trace("session_event judgment")
        return None


# what an ask file's line may say in place of a thread's ID (asks_at_stop)
ASK_WORDS = ("answered", "not doing", "covered elsewhere")


def _open_list(company: str, tid: str) -> bool:
    """Whether the thread has a list that's still open: not put away, and some step not ticked (or none written)."""
    import checklist

    c = checklist.find(company, thread=tid)
    return c is not None and not c.get("archived") and not (c["total"] and c["done"] >= c["total"])


def _ask_left(to: str) -> str | None:
    """Why an ask file's line doesn't say the ask was done (`→ <what did it>`), or None when it does: one of ASK_WORDS,
    or the ID of a thread Shabash has whose list is all ticked or put away (chat_marks.finished_here), by its ID."""
    import checklist

    said = to.strip("`'\" .")
    if said.lower().startswith(ASK_WORDS):  # "answered: Postgres" too
        return None
    tid = chat_marks.thread_of(said)
    if not tid or checklist.by_id(tid) is None:
        return "no thread has that ID"
    return None if chat_marks.finished_here(tid) else "its thread isn't finished"


def _claude_typed(e: Event, _home: str, _sid: str) -> list[tuple[str, str]] | None:
    """What the person typed in a Claude Code chat: its whole transcript (asks.typed_at: typed and queued messages)."""
    import asks

    t = turns.own_transcript(e)
    return asks.typed_at(t, levers.ASKS_READ_SECONDS, levers.ASK_CHARS) if t else []


def _codex_typed(e: Event, _home: str, sid: str) -> list[tuple[str, str]] | None:
    """What the person typed in a Codex chat: its session file (asks.codex_typed_at), the one the event names when
    Codex's history is ticked (turns.codex_session) and its name ends in this chat's ID, as Codex names them."""
    import asks

    t = turns.codex_session(e)
    if not (t and os.path.basename(t).endswith(f"-{sid}.jsonl")):
        return []
    return asks.codex_typed_at(t, levers.ASKS_READ_SECONDS, levers.ASK_CHARS)


def _cursor_typed(_e: Event, home: str, sid: str) -> list[tuple[str, str]] | None:
    """What the person typed in a Cursor chat, as its prompt hook kept it (turns.typed). Its transcript is named by the
    chat's ID, but Cursor writes it a while after the chat (cursor.py) and times its messages to the minute, so at a
    Stop nothing there says it holds the person's last message."""
    return turns.typed(home, sid)


# each agent's reader of what the person typed in a chat, by its profile's id
TYPED = {"claude": _claude_typed, "codex": _codex_typed, "cursor": _cursor_typed}


def _kept_said(e: Event, home: str, sid: str) -> str:
    """When the person last typed, as the turn's record keeps it without reading the whole history (turns.turn_of):
    Codex's and Cursor's by their prompt hook, Claude Code's from its transcript's end, a message sent while Claude
    worked included. Equal to what _typed says whenever the history holds nothing newer."""
    got = turns.turn_of(e, home, sid)
    return str(got.get("queued_at") or got.get("said_at") or "")


def _typed(e: Event, home: str, sid: str) -> tuple[str, list[tuple[str, str]]]:
    """(when the person last typed in this chat, what they typed), read from its agent's own history, or Cursor's
    prompt hook's record (TYPED). Claude Code's time is its transcript's, its last message of theirs (the file is
    written in the order they're sent), else the time the turn's record keeps; Codex's and Cursor's is the one their
    prompt hook kept (turns.turn_of), the sure sign of theirs: Shabash's send-ons are prompts too. "" when nothing
    knows."""
    got = TYPED[agentio.profile(e).id](e, home, sid) or []
    kept = str(turns.turn_of(e, home, sid).get("said_at") or "")
    if agentio.profile(e).turn_from_hooks:
        return kept, got
    return next((at for _, at in reversed(got) if at), kept), got


def _asked(said: str, got: ChatAsks | None, lines: str, threads: str) -> str:
    """The state the ask check is sent once for: the person's last message, the ask file, its lines left, the threads."""
    return f"{said}|{got['at'] if got else ''}|{lines}|{threads}"


def _keep_typed(company: str, sid: str, got: list[tuple[str, str]]) -> str:
    """What the person typed in this chat, written beside its ask file for Claude to check against. The file's path."""
    import asks, checklist

    p = checklist.chat_asks_path(company, sid)[: -len(".asks.md")] + ".said.md"
    body = "\n".join(asks.item(text) for text, _ in got)
    checklist.replace_below(checklist.ROOT, p, f"# What the person typed in this chat\n\n{body}\n", mode=0o600)
    return p


ASKS_LINE = "Sent Claude to check each of your asks in this chat was done"  # the person's line, at a tick or a Stop
TICK_MARK = "tick|"  # an asked state recorded at the tick that ticked the chat through (asks_at_tick)


def asks_at_tick(e: Event, home: str, sid: str) -> Said | None:
    """After a tool call that wrote a to-do list: asks_at_stop's ask, said at once when every thread of the chat is
    ticked through, once per state as at a Stop (a later edit of a list, a Proof line, says nothing more), so Claude checks the person's asks in the turn it's already taking rather than in one of its own
    that a Stop starts, which re-reads the whole chat (Robin, 1 Dec). The Stop still sends it when the ask file isn't
    written by then (TICK_MARK). Never for a tool that wrote no list."""
    import checklist, fixcheck

    if not any(checklist.listed(fixcheck._tool_input(v).get("file_path")) for v in tool_call.edit_views(e)):
        return None
    try:
        said = asks_at_stop(e, home, sid, at_tick=True)
    except Exception:
        agentio.trace("session_event asks at tick")
        return None
    if said:
        import stop_sends

        stop_sends.note_going(home, sid, told="asks")  # counted apart from a Stop's send (sent): it starts no turn
        shabash_line.say(ASKS_LINE)
    return said


def asks_at_stop(e: Event, home: str, sid: str, at_tick: bool = False) -> Said | None:
    """At a Stop, once no thread of a chat with a branch of its own has a list still open: Claude is sent on to check
    that each thing the person asked in the chat was done (Robin, 26 Oct: "do all of these threads cover like all of
    the asks from the user"), writing one line per ask to the chat's ask file (checklist.chat_asks_path), and starting a
    thread for each one nothing did; one the person said they're not doing, or that's covered elsewhere, is written so
    and needs no thread (the sessions spec, Robin, 26 Oct). A chat that joined another's (chat_home) adds its asks to
    that chat's file. After the chat's branch merged too: the person keeps typing there (22 Nov: chats ended on
    "everything you asked is merged" with later asks not done), so the threads are the chat's record's and every one
    this chat took up or filed (its marks), each by its ID. Claude checks against what the person typed, read from its
    agent's own history (_typed: Claude Code's transcript, Codex's session file, what Cursor's prompt hook kept) once
    the state differs from the last send's by the time the turn's record keeps (_kept_said), and the file passes only
    when it was written since their last message and each line names a finished thread by its ID, or one of ASK_WORDS
    (_ask_left). Asked once per message of the person's, state of the file and set of the chat's threads, with keep
    going on in Settings (rule 3: the Stop hook's answer that sends Claude on), and in the turn its last thread is
    ticked even when a Stop carried that turn on. In such a turn it's sent again only once the chat has a thread it
    didn't have when last asked about the same message, so it can't loop without the person or new work."""
    if not sid or not person_switch.person_on(home, "keep_going"):
        return None
    w = chat_place.where(e.get("cwd"), home)
    if not w:
        return None
    import checklist

    company = w[0]["key"]
    chat = chat_marks.chat_home(home, company, sid)
    rec = checklist.chats(company).get(chat) if chat else None
    if not (chat and rec):
        return None
    mine = [chat_marks.thread_of(m.get("id")) for m in chat_marks.session_marks(home, sid)]
    ids = sorted({t for t in [*(rec.get("threads") or []), *mine] if t})
    if not ids or any(_open_list(company, t) for t in ids):
        return None  # a thread still has steps: keep going and the lists take it on, not this
    got = checklist.chat_asks(company, chat)
    left = [f"- {a} → {to}: {why}" for a, to in (got["asks"] if got else []) for why in [_ask_left(to)] if why]
    threads = ",".join(ids)
    lines = hashlib.sha1("\n".join(left).encode()).hexdigest()[:12] if left else ""
    kept = str((rec.get("asked") or {}).get(sid) or "")
    # at a tick, a state the tick itself asked about counts as asked, so later list edits say nothing; at a Stop it
    # doesn't, so the Stop backs the tick up once when the file still isn't written
    last = kept.removeprefix(TICK_MARK) if at_tick else kept
    if last == _asked(_kept_said(e, home, sid), got, lines, threads):
        return None  # the state last asked about, by the time the turn's record keeps: the history isn't read again
    said, typed = _typed(e, home, sid)
    if not said:
        return None  # no record of the person's last message (a Codex or Cursor chat from before it was kept)
    if got and got["asks"] and got["at"] >= checklist.epoch(said) and not left:
        return None  # checked since their last message, and each ask was done
    # asked once per message of this chat's, state of the file and the chat's threads: a gap's thread is a new thread of
    # the chat, so once it's ticked through it's asked again though the file is as it was, and a rewritten file whose
    # lines still don't say what did each ask is a new state, sent once with those lines, even in a turn a Stop carried
    # on (Claude wrote the file and stopped): the lines left are part of the state, and the cap on sends in a row
    # (levers.STOP_SENDS_IN_A_ROW_MAX) ends a file rewritten wrong each time
    asked = _asked(said, got, lines, threads)
    if last == asked:
        return None
    before = last.split("|")
    if e.get("stop_hook_active") and before[0] == said and before[-1] == threads and not lines:
        return None  # a turn a Stop carried on, with no new thread or line left since it last asked about it
    # asked at the tick (asks_at_tick) is kept apart from the Stop's own state, so that Stop sends it once more only
    # when the file still isn't written: a backstop, never a second send for a file that answers it
    checklist.note_chat(company, chat, asked={**(rec.get("asked") or {}), sid: (TICK_MARK if at_tick else "") + asked})
    path = checklist.chat_asks_path(company, chat)
    how = (
        f"write `{path}` with one line per ask"
        if chat == sid
        else f"add this chat's asks to `{path}`, which holds the first chat's, keeping its lines, one line per ask"
    )
    src = f" What the person typed here is in `{_keep_typed(company, sid, typed)}`." if typed else ""
    fix = ("\nThese lines don't yet say what did the ask:\n" + "\n".join(left)) if left else ""
    import rulebook

    return rulebook.told(
        "R-asks-done",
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
