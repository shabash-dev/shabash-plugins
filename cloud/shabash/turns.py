"""What a turn did, for every agent: Claude Code's from its own transcript, Codex's and Cursor's from Shabash's
record of their tool calls, and when the person last typed. Part of the prompt hook (session_event.py)."""

from __future__ import annotations

import os, json  # datetime and subprocess load where they're used: after most tool calls neither is needed
import agentio, agents, base, flags, own, reads  # the hooks' shared modules, most of them copies of the engine's
from base import at

TYPE_CHECKING = False  # never true when it runs: the hook starts on every prompt, so typing isn't loaded
if TYPE_CHECKING:
    from records import TurnFacts
    from session_types import Callable, Event
    from typing import Iterable, Iterator


def person_said(e: Event, home: str, sid: str) -> str:
    """When the person last sent a message in this chat, one sent while Claude worked included: Claude Code's record of
    it, however far back it is (turn_facts), Codex's and Cursor's prompt kept at the Stop of a turn no send-on started
    (keep_said, read by turn_of). Never by the prompt hook having run: Claude Code runs it for a background task's
    notice, another session's message and a scheduled wake-up too, and its input doesn't say who sent the prompt (8 Dec:
    each of those started the count of sends again). "" when none knows."""
    return _last_said(turn_of(e, home, sid))


def _last_said(turn: TurnFacts) -> str:
    """When the person's last message in a chat was sent, by its turn's facts, or ""."""
    return turn.get("queued_at") or turn.get("said_at") or ""


SAID = "said"  # the folder of note_said's records, one a chat


def note_said(e: Event, kind: str, home: str, sid: str) -> None:
    """When the person last wrote in this chat, kept in said/<chat> for the app, which sorts and closes chats by it
    (live._typed): {"at", "words": how the message starts, "due": a prompt came and whose it is isn't known yet}.
    Claude Code runs the prompt hook for other sessions' messages, job notices and wake-ups too, and writes the prompt
    in its transcript after the hook, so a prompt is only marked due here and read at the next tool step (before it
    runs, where the step hook sees it), and at every Stop (person_said). With no transcript to read (Codex, Cursor and
    the others, a cloud session) it's known at the prompt: any but one an agent hands on (fixcheck.typed) or a send of
    Shabash's. "at" is "" once a transcript had no message of the person's."""
    if not sid or os.path.basename(sid) != sid or e.get("agent_id"):
        return
    try:
        _keep_last(e, kind, home, sid)
    except Exception:  # unkept: the app goes by the last one kept, or by the chat's latest prompt
        agentio.trace("session_event said at")


def _keep_last(e: Event, kind: str, home: str, sid: str) -> None:
    p = os.path.join(home, SAID, sid)
    had = own.read_dict(p) or {}
    now = had
    if kind == "UserPromptSubmit":
        now = {**had, "due": True} if own_transcript(e) else {**had, **_said_at_prompt(e)}
    elif own_transcript(e) and (kind == "Stop" or had.get("due")):
        turn = turn_of(e, home, sid)
        at = _last_said(turn)
        if at:
            now = {"at": at, "words": turn.get("words") or ""}
        elif "tools" in turn:  # else it couldn't be read: still due
            # an app running Claude Code through its SDK never marks whose a message is: the latest prompt stands there
            now = {**({} if turn.get("scripted") else {"at": ""}), **had}
            now.pop("due", None)
    if now != had:
        os.makedirs(os.path.dirname(p), exist_ok=True)
        own.write_json(p, now)


def _said_at_prompt(e: Event) -> dict[str, object]:
    """The prompt this event brings, when it's the person's by its words alone, else {}."""
    import asks, datetime, fixcheck, rulebook

    said = str(e.get("prompt") or "")
    if not fixcheck.typed(said) or said.lstrip().startswith(rulebook.TAGS + asks.CODEX_INJECTED):
        return {}
    at = e.get("at") if e.get("cloud") is True else None  # when the cloud said, as its line in the log has it
    return {"at": at or datetime.datetime.now(datetime.timezone.utc).isoformat(), "words": _start(said)}


def _start(said: str) -> str:
    """How a message starts, cut as the event log cuts a prompt (event_log.record)."""
    return said.strip()[:120]


def sent_turn_path(home: str, sid: str) -> str:
    """Kept from a Stop send of Shabash's: the person's last message then and the chat's transcript, tab-separated
    (both empty where nothing knew: Codex and Cursor have no transcript of Claude Code's). sent_turn reads it."""
    return os.path.join(home, "going", sid + ".turn")


def send_started(e: Event, home: str, sid: str) -> None:
    """A Stop send went: the turn it starts, and each one after it until the person types, is Shabash's. Not kept for a
    Claude Code chat whose transcript can't be read: nothing would show the person's next message, so it would never
    end."""
    if not agentio.profile(e).turn_from_hooks and not own_transcript(e):
        return
    try:
        os.makedirs(os.path.dirname(sent_turn_path(home, sid)), exist_ok=True)
        with open(sent_turn_path(home, sid), "w") as fh:
            fh.write(f"{person_said(e, home, sid)}\t{own_transcript(e) or ''}")
    except OSError:  # unkept: work filed in that turn starts as the person's would (status_note.parked)
        agentio.trace("session_event sent turn")


def sent_turn(home: str, sid: str) -> bool:
    """Whether the chat's turn now goes back to a Stop send of Shabash's, not to the person's own message: a send's mark
    is kept, and Claude Code's record holds no message of theirs but the one the send followed. Codex's and Cursor's
    mark goes at the person's prompt (person_turn)."""
    if not sid:
        return False
    try:
        with own.open_text(sent_turn_path(home, sid)) as fh:
            said, tab, transcript = fh.read().partition("\t")
    except OSError:  # no send in this chat: the usual case
        return False
    if not tab:  # a mark from before 8 Dec, empty: it doesn't say which message the send followed
        return False
    return _last_said(turn_facts(flags.own_transcript(transcript))) in ("", said)


def person_turn(e: Event, home: str, sid: str) -> None:
    """At a Codex or Cursor prompt: the person's message starts their own turn (send_started's mark goes). Their hook may
    fire for a send-on too, whose prompt is the send itself (keep going's status, opening with its rule's tag:
    rulebook.TAGS), which leaves the mark. Claude Code's record says whose its turn is (sent_turn)."""
    import rulebook

    if str(e.get("prompt") or "").lstrip().startswith(rulebook.TAGS):
        return
    try:
        os.remove(sent_turn_path(home, sid))
    except FileNotFoundError:  # no send since the person's last message: the usual case
        pass
    except OSError:
        base.log_failure("turns.person_turn")  # anything else is a failure, said; the same fallback follows


def own_transcript(e: Event) -> str | None:
    """The session's transcript, only where Claude Code keeps it (under its projects folder), else None."""
    return flags.own_transcript(e.get("transcript_path"))


def _lines_back(chats: reads.at, t: str) -> Iterator[bytes]:
    """The transcript's lines from its last to its first, read from the end only as far as they're taken: a turn can be
    any length, so its start is looked for, never assumed within some size."""
    with chats.open_bytes(t) as fh:
        at_byte, step, cut = chats.getsize(t), 256 * 1024, b""
        while at_byte:
            step = min(step, at_byte)
            at_byte -= step
            fh.seek(at_byte)
            cut, *lines = (fh.read(step) + cut).split(b"\n")  # the first may start before this read: kept for the next
            yield from reversed(lines)
            step *= 2
        yield cut


def turn_facts(t: str | None) -> TurnFacts:
    """What Claude Code's own record says about the turn that just ended: {"scripted": a run with no one typing
    (`claude -p`, the SDK: its entries say entrypoint "sdk-..."), "tools": how many tools Claude used since the
    person's last message, "edited": the files its edit tools wrote since then, "said_at": when that message was sent,
    when its record says, "queued_at": when the person's last message sent while Claude worked since then was,
    "words": how the last of those messages starts, "context": the tokens the chat's last call sent}. {} when there's no record to read."""
    if not t:
        return {}
    chats = reads.at(os.path.dirname(t), "chat-tracking")  # the chat, named on its folder's line
    try:
        return _facts(_lines_back(chats, t))
    except OSError:  # gone or unreadable: nothing known
        return {}


def _facts(back: Iterable[bytes]) -> TurnFacts:
    """turn_facts from the transcript's lines, last first, taken only as far back as the message the turn began with."""
    import asks, bgjobs

    out: TurnFacts = {"tools": 0}
    tools, edited = 0, set[str]()
    for d in bgjobs.records(back):
        entry = d.get("entrypoint")
        if "scripted" not in out and isinstance(entry, str):
            out["scripted"] = entry.startswith("sdk")
        content = at(d, "message", "content")
        if said := asks.from_person(d):
            _said_in(out, *said, d.get("timestamp"))
            if said[0] == "typed":
                break  # the person's last message: the turn started here
        elif d.get("type") == "assistant" and isinstance(content, list):
            if "context" not in out:  # the last call's, read first going back
                used = at(d, "message", "usage")
                sent = (
                    sum(
                        int(used.get(k) or 0)
                        for k in ("input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens")
                    )
                    if isinstance(used, dict)
                    else 0
                )
                if sent:  # an entry Claude Code writes itself after a stop or an error says 0: not a call
                    out["context"] = sent
            tools += sum(1 for b in content if isinstance(b, dict) and b.get("type") == "tool_use")
            edited |= bgjobs.edit_paths(d)
    out["tools"], out["edited"] = tools, edited
    return out


def _said_in(out: TurnFacts, how: str, content: object, stamp: object) -> None:
    """A message of the person's (asks.from_person's kind and content), its time kept in out as Claude Code wrote it
    (UTC), and how it starts. Read going back, so the first queued one seen is the last one sent."""
    if not isinstance(stamp, str):
        return
    if "words" not in out:  # the last one sent, read first going back
        import asks

        out["words"] = _start(content if isinstance(content, str) else asks.words(content))
    if how == "typed":
        out["said_at"] = stamp
    else:
        out.setdefault("queued_at", stamp)


def cut_before(t: str | None, prompt_id: str) -> bool:
    """Whether the chat lost what came before this prompt (Claude Code's prompt_id, its transcript entry's promptId):
    its parent isn't the entry Claude Code wrote just before it, as after the person rewound to an earlier message or
    stopped one before Claude answered it (that message then drops out). Claude Code tells no hook of a rewind and
    writes the prompt after its prompt hook, so this is read at the turn's first tool step or its end. True too when
    the prompt isn't within levers.NOTE_CHECK_BYTES_MAX of the transcript's end, or there's no transcript to read: what
    depends on it is said again in full."""
    return read_back(t, cut_finder(prompt_id))[0] is not False


def read_back(t: str | None, *finds: Callable[[list[bytes], bool], bool | None] | None) -> list[bool | None]:
    """Each find's answer from the transcript's end, read once for all of them: a window from the end, made larger
    until every find answers (None: not within it) or it reaches levers.NOTE_CHECK_BYTES_MAX or the transcript's
    start. Each is given the window's lines and whether they're the whole transcript. A find left None, or no
    transcript to read, is None: nothing known."""
    got: list[bool | None] = [None] * len(finds)
    if not t:
        return got
    import levers

    chats = reads.at(os.path.dirname(t), "chat-tracking")  # the chat, named on its folder's line
    span = 64 * 1024
    try:
        size = chats.getsize(t)
        while True:
            start = max(0, size - min(span, levers.NOTE_CHECK_BYTES_MAX))
            with chats.open_bytes(t) as fh:
                fh.seek(start)
                lines = fh.read().splitlines()
            if start:
                lines = lines[1:]  # cut through by the window
            got = [g if g is not None or f is None else f(lines, not start) for g, f in zip(got, finds)]
            if all(g is not None or f is None for g, f in zip(got, finds)):
                return got
            if not start or span >= levers.NOTE_CHECK_BYTES_MAX:
                return got  # not within the window
            span *= 4
    except OSError:  # gone or unreadable: nothing more known
        return got


def cut_finder(prompt_id: str) -> Callable[[list[bytes], bool], bool | None]:
    """cut_before's find: whether prompt_id's parent isn't the chat's entry before it, or None when the lines don't
    hold both. In the whole transcript, a prompt with nothing before it and no parent is the chat's first: not cut."""
    mark = prompt_id.encode()

    def find(lines: list[bytes], whole: bool) -> bool | None:
        found = _parent_and_before(lines, mark, prompt_id)
        if found is None:
            return True if whole else None  # not in the transcript at all: nothing known, so cut
        parent, before = found
        if before is None:
            return (parent is not None) if whole else None
        return parent is None or parent != before

    return find


PROMPT_HOOK = "UserPromptSubmit"  # the event whose words note_finder looks for


def note_hash(said: str) -> str:
    """A hook's words as the note record keeps them (standing_rules): their hash, never the words, since a note carries
    the agent's own words (its asks, its steps), which live only in its thread's log and files."""
    import hashlib

    return hashlib.sha1(said.encode()).hexdigest()


def note_finder(prompt_id: str, said_hash: str) -> Callable[[list[bytes], bool], bool | None]:
    """Whether Claude reads the prompt hook's words whose note_hash is said_hash, with the prompt prompt_id: on the chain of entries back from
    the chat's last one (each one's parentUuid, so a branch a rewind left isn't on it), the hook's words Claude Code
    keeps (a hook_additional_context of UserPromptSubmit, one string per hook's whole answer) after that prompt and
    before the next. False when they aren't
    there or the prompt isn't on the chain; None when the lines don't reach it and aren't the whole transcript. Each
    line is parsed only when it names the entry looked for."""
    from base import json_object

    def find(lines: list[bytes], whole: bool) -> bool | None:
        want: str | None = None  # the chain's next entry back; None until its last entry is found
        seen = passed = False
        for raw in reversed(lines):
            if want is not None and want.encode() not in raw:
                continue
            d = json_object(raw)
            if not d or d.get("isSidechain") or not isinstance(d.get("uuid"), str):
                continue
            if want is not None and d.get("uuid") != want:
                continue
            a = d.get("attachment")
            pid = d.get("promptId")
            if isinstance(a, dict) and (a.get("type"), a.get("hookEvent")) == ("hook_additional_context", PROMPT_HOOK):
                content = a.get("content")
                seen = seen or (
                    isinstance(content, list) and any(isinstance(c, str) and note_hash(c) == said_hash for c in content)
                )
            elif isinstance(pid, str) and _is_prompt(d, pid):
                if pid == prompt_id:
                    if seen:
                        return True
                    passed = True  # a message sent while it ran carries its promptId too: its words may be further back
                elif passed:
                    return False  # back past the prompt: not under it
                else:
                    seen = False  # a later prompt's: what was seen went with that one
            parent = d.get("parentUuid")
            if not isinstance(parent, str):
                return False  # the chat's first entry
            want = parent
        return False if whole else None

    return find


def _parent_and_before(lines: list[bytes], mark: bytes, prompt_id: str) -> tuple[str | None, str | None] | None:
    """The prompt's parentUuid and the uuid of the chat's entry written before it (None: none in the lines), or None
    when the lines don't hold the prompt. O(lines), each parsed only when it names
    the prompt, then back from it to the first entry with a uuid. A line cut off as it's written holds no record."""
    from base import json_object

    for i, raw in enumerate(lines):
        d = json_object(raw) if mark in raw else None
        if not (d and _is_prompt(d, prompt_id)):
            continue
        parent = d.get("parentUuid")
        before = next(
            (
                u
                for e in map(json_object, reversed(lines[:i]))
                if e and not e.get("isSidechain")
                for u in [e.get("uuid")]
                if isinstance(u, str)
            ),
            None,
        )
        return (parent if isinstance(parent, str) else None), before
    return None


def _is_prompt(d: dict[str, object], prompt_id: str) -> bool:
    """d is the entry that starts the turn of prompt prompt_id, the one its prompt hook ran for: not a tool's result in
    the same turn, nor Claude Code's own row in it (a Stop hook's feedback, an image's caption, an interrupt's notice).
    Claude Code (2.1.288 on) writes promptSource on that entry alone, whatever sent it: the person typing or queueing a
    message, a background task's notice, a scheduled wake-up, or another session's message (an agent's hand-back),
    which it also marks isMeta (2 Dec: read as no prompt, every turn after one looked cut, and the whole note and the
    rules said once went again). A slash command that sends a prompt carries promptSource too; a local command's line
    and a `!` shell line carry only a rowSource. An older Claude Code's prompt has no promptSource, and its own rows
    are isMeta or carry a rowSource, all but a compaction's summary, which has no parent and so reads as cut."""
    if d.get("type") != "user" or d.get("promptId") != prompt_id:
        return False
    if d.get("isSidechain") or "toolUseResult" in d:
        return False
    content = at(d, "message", "content")
    if isinstance(content, list) and any(isinstance(b, dict) and b.get("type") == "tool_result" for b in content):
        return False
    return "promptSource" in d or not (d.get("isMeta") or "rowSource" in d)


def persons_turn(e: Event) -> bool:
    """Whether the person's message started the turn this event is in, by Claude Code's record of the prompt it names
    (prompt_id, _is_prompt). False when the record doesn't show one of theirs. True where nothing can say: an agent
    whose transcript isn't Claude Code's, or a Claude Code from before its events named their prompt."""
    import asks
    from base import json_object

    t, prompt_id = own_transcript(e), e.get("prompt_id")
    if not t or not isinstance(prompt_id, str) or not prompt_id:
        return True
    mark = prompt_id.encode()

    def find(lines: list[bytes], _whole: bool) -> bool | None:
        for raw in lines:
            d = json_object(raw) if mark in raw else None
            if d and _is_prompt(d, prompt_id):
                return asks.from_person(d) is not None
        return None

    return read_back(t, find)[0] is True


def turn_path(home: str, sid: str) -> str:
    """Codex and Cursor: a line per tool call since the person's last message (the files it wrote, tab-separated)."""
    return os.path.join(home, "turn", sid)


def note_turn(e: Event, kind: str, home: str, sid: str) -> None:
    """Codex's and Cursor's turn, as Shabash's own hooks see it: their records aren't Claude Code's, so turn_facts can't
    read them. Started again at each prompt, whose time is kept (prompt_path); a line for each tool call. The person's
    message is the one keep_said keeps. For Claude Code, the prompt's line in its thread's log and the issue keys it
    names."""
    if kind == "UserPromptSubmit" and sid and not agentio.profile(e).turn_from_hooks:
        log_said(e, home, sid)
        said_keys(e, home, sid)
    if not sid or not agentio.profile(e).turn_from_hooks or kind not in ("UserPromptSubmit", "PostToolUse"):
        return
    if kind == "UserPromptSubmit":
        person_turn(e, home, sid)
        _note_prompt(e, home, sid)
    try:
        if kind == "UserPromptSubmit":
            os.remove(turn_path(home, sid))
            return
        os.makedirs(os.path.dirname(turn_path(home, sid)), exist_ok=True)
        with open(turn_path(home, sid), "a") as fh:
            fh.write("\t".join(os.path.realpath(p) for p in agentio.written(e)) + "\n")
    except FileNotFoundError:
        pass  # a prompt with no tool call before it: nothing to start again
    except OSError:
        agentio.trace("session_event turn")  # unwritten: the Stop reads this turn as one that used no tool


_TURN: dict[str, TurnFacts] = {}  # this event's turn, read once (a hook process handles one event)


def said_keys(e: Event, home: str, sid: str) -> None:
    """An issue key the person's message names exactly links the chat (issuenote.exact_in_prompt)."""
    import issuenote

    try:
        issuenote.exact_in_prompt(e, home, sid)
    except Exception:  # the chat stays unlinked; its next PR's note asks
        agentio.trace("session_event message keys")


def log_said(e: Event, home: str, sid: str) -> None:
    """Claude Code's prompt, as a `prompt` line in the log of the thread the chat is on at this moment
    (chat_marks.current_task), by that thread's ID. The line says where the prompt is, never what it says: the chat
    (sid) and when it was sent, in ms (t), the address a mark has in its chat (marks.prompt_of: the last of the chat's
    prompts sent by then), so its words are read from Claude Code's own history, which Shabash already reads. By the
    person, or by Shabash when it sent the prompt (the one it opens a chat
    with or types into one: openedchats.sent, by the mark it carries). One that is Claude Code's own entry
    (asks.own_entry, the rule asks.said reads the transcript by: a background task's notice, another session's message)
    and a chat on no thread write none. A wake-up Claude scheduled and an idle chat's notice come as plain words, and
    nothing at the prompt tells them from the person's, so theirs is a line too: an address, like any other. Codex's and
    Cursor's prompt isn't known to be the person's until its turn's Stop (keep_said), when the chat may be on another
    thread, so theirs has no line yet: the thread is never guessed."""
    import asks

    said = str(e.get("prompt") or "").strip()
    if not said or asks.own_entry(said):
        return
    import chat_marks

    cur = chat_marks.current_task(home, sid)
    if not (cur and cur[1]):
        return
    import openedchats, threadlog, time

    by = threadlog.SHABASH if openedchats.sent(said) else threadlog.YOU
    threadlog.note(home, cur[1], {"by": by, "kind": "prompt", "sid": sid, "t": int(time.time() * 1000)})
    import checklist

    # the thread's list as it stands now: a line of it left out before (the log's lock held) is written here
    checklist.log_steps(checklist.by_id(cur[1]))


def said_path(home: str, sid: str) -> str:
    """Codex and Cursor: when the person last wrote in the chat, in UTC as Claude Code's transcript says it for its own
    chats (turn_facts said_at). The ask check reads it."""
    return turn_path(home, sid) + ".said"


def prompt_path(home: str, sid: str) -> str:
    """Codex and Cursor: when the chat's latest prompt came, the person's or a send-on of Shabash's: neither agent's
    docs say whether its send-on (Cursor's followup_message, Codex's blocked Stop's new prompt) fires the prompt hook
    (27 Oct). The turn's Stop says which (stop_hook_active, Cursor's from its loop_count): a turn no send-on started
    makes it the person's (keep_said). Its first line is the time; where the agent's profile says typed_from_hooks,
    the prompt's words follow it."""
    return turn_path(home, sid) + ".prompt"


def typed_path(home: str, sid: str) -> str:
    """Cursor: what the person typed in the chat, a JSON line ({"at", "text"}) per message kept as theirs (keep_said),
    read by the ask check (typed). Only the person's own Mac holds it: nothing reads it for sending."""
    return turn_path(home, sid) + ".typed"


def write_own(p: str, text: str) -> None:
    """text written whole at p (a Stop never reads half of it), readable only by the person: it can hold their words."""
    fd = os.open(p + ".tmp", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as fh:
        fh.write(text)
    os.replace(p + ".tmp", p)


def _note_prompt(e: Event, home: str, sid: str) -> None:
    """At a Codex or Cursor prompt: its time, to the microsecond as Claude Code's, and for an agent whose history
    can't say what the person typed (typed_from_hooks) its words, cut at levers.ASK_CHARS as the ask check cuts each
    message it reads."""
    import datetime, levers

    at = datetime.datetime.now(datetime.timezone.utc).isoformat()
    said = str(e.get("prompt") or "").strip()[: levers.ASK_CHARS] if agentio.profile(e).typed_from_hooks else ""
    p = prompt_path(home, sid)
    try:
        os.makedirs(os.path.dirname(p), exist_ok=True)
        write_own(p, f"{at}\n{said}" if said else at)
    except OSError:
        agentio.trace("session_event prompt")  # unwritten: the ask check keeps the message before


def keep_said(e: Event, home: str, sid: str) -> None:
    """At a Codex or Cursor Stop of a turn no send-on of Shabash's started: its prompt was the person's. A turn a
    send-on started leaves it: the person's next prompt writes over a send-on's before any Stop of theirs, so a
    send-on's prompt is never kept, and one whose Stop never came (stopped by the person) is written over too."""
    if not sid or not agentio.profile(e).turn_from_hooks or e.get("stop_hook_active"):
        return
    try:
        os.replace(prompt_path(home, sid), said_path(home, sid))
    except FileNotFoundError:
        return  # kept already at this turn's Stop, or no prompt seen
    except OSError:
        agentio.trace("session_event said")
        return
    if agentio.profile(e).typed_from_hooks:
        _keep_typed(home, sid)


def _keep_typed(home: str, sid: str) -> None:
    """The prompt just kept as the person's (said_path), added to what they typed in the chat (typed_path) when it
    has words. Only the Stop whose move kept it gets here, so each message is added once."""
    try:
        with own.open_text(said_path(home, sid)) as fh:
            at, _, said = fh.read().partition("\n")
        if not said:
            return  # a prompt with no words, or one noted before its words were kept
        fd = os.open(typed_path(home, sid), os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
        with os.fdopen(fd, "a") as fh:
            fh.write(json.dumps({"at": at, "text": said}) + "\n")
    except OSError:
        agentio.trace("session_event typed")  # unkept: the ask check names no file for this message


def typed(home: str, sid: str) -> list[tuple[str, str]]:
    """What the person typed in a chat whose prompt hook keeps it (typed_path), oldest first, as (text, when sent);
    [] for a chat from before it was kept, whose check falls back to the time the turn's record keeps."""
    try:
        with own.open_text(typed_path(home, sid)) as fh:
            lines = fh.read().splitlines()
    except OSError:
        return []
    out: list[tuple[str, str]] = []
    for x in lines:
        try:
            d = json.loads(x)
        except ValueError:
            agentio.trace("session_event typed line")  # a line cut short by a full disk: the others still read
            continue
        if isinstance(d, dict) and isinstance(d.get("text"), str):
            out.append((d["text"], str(d.get("at") or "")))
    return out


def turn_of(e: Event, home: str, sid: str) -> TurnFacts:
    """turn_facts for any agent: Claude Code's from its own transcript; Codex's and Cursor's from Shabash's record of
    the turn (note_turn) and of the person's last message (said_path), with a Codex run no one typed in read from its
    session file (codex_untyped). Claude Code's record is read once per event: the Stop's gate and its senders all ask."""
    if not agentio.profile(e).turn_from_hooks:
        t = own_transcript(e)
        key = f"{t}\t{e.get('hook_event_name')}"
        if key not in _TURN:
            _TURN.clear()
            _TURN[key] = turn_facts(t)
        return _TURN[key]
    try:
        with own.open_text(turn_path(home, sid)) as fh:
            lines = fh.read().splitlines()
    except OSError:
        lines = []  # no tool call since the person's message
    edited = {p for x in lines for p in x.split("\t") if p}
    untyped = UNTYPED[agentio.profile(e).id]
    out: TurnFacts = {"tools": len(lines), "edited": edited, "scripted": bool(untyped and untyped(e))}
    try:
        with own.open_text(said_path(home, sid)) as fh:
            out["said_at"] = fh.read().partition("\n")[0].strip()  # its words, where kept, follow the time
    except FileNotFoundError:
        pass  # no message of the person's timed yet (a chat from before this was kept)
    except OSError:
        base.log_failure("turns.turn_of")  # anything else is a failure, said; the same fallback follows
    return out


def run_steps(home: str, sid: str | None) -> str | None:
    """Where a background playbook run's tool steps are counted: there only while Shabash runs that session
    (runs._background makes it and removes it). None for an ID that isn't a name, never a path."""
    if not sid or os.path.basename(sid) != sid or sid.startswith("."):
        return None
    return os.path.join(home, "run-steps", sid)


def codex_session(e: Event) -> str | None:
    """The Codex session file the event names, only with a yes to Codex's history (flags.history_yes) and the file in
    Codex's folder (CLAUDE.md rule 1), else None."""
    t = os.path.realpath(str(e.get("transcript_path") or ""))
    if not flags.history_yes("codex") or not t.startswith(
        os.path.realpath(os.path.expanduser(agents.get("codex").home)) + os.sep
    ):
        return None
    return t


def codex_untyped(e: Event) -> bool:
    """A Codex session no one types in (`codex exec`, an MCP or subagent run): its session file's first line says its
    source, as codex.py reads it. Read only when Codex's history is ticked in Setup (CLAUDE.md rule 1). Where
    nothing says who types (its history is off; the file is missing, another chat's or doesn't read; it names no
    source), it counts as one no one types in, so a script is never sent on to turns the person pays for."""
    import kinds

    t = codex_session(e)
    if not t or not t.endswith(f"-{e.get('session_id')}.jsonl"):
        return True
    sessions = reads.at(os.path.dirname(t), "codex-history")  # the Codex session, named on its folder's line
    try:
        with sessions.open_text(t) as fh:
            d = json.loads(fh.readline())
    except (OSError, ValueError):
        return True  # no session file there, or a first line that doesn't read
    if not isinstance(d, dict):
        return True
    payload = d.get("payload")
    meta = payload if isinstance(payload, dict) else d  # the old layout has no payload
    src = meta.get("source")
    src = next(iter(src), "") if isinstance(src, dict) else src  # {"subagent": {...}}: its first key
    return not src or str(src).lower() in kinds.CODEX_UNTYPED


# A run no one types in, as each agent's own record says it, for turn_of: Codex's session file (codex_untyped); Cursor's,
# Grok Build's, Copilot CLI's, Goose's and OpenCode's hooks and records don't say; Claude Code's transcript does, and turn_facts reads it there
UNTYPED: dict[str, Callable[[Event], bool] | None] = {
    "claude": None,
    "codex": codex_untyped,
    "cursor": None,
    "grok": None,
    "copilot": None,
    "goose": None,
    "opencode": None,
}
