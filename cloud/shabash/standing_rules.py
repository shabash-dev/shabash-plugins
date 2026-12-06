"""The standing rules a chat is told: in full the first time for a thread, short after, and in full again once
Claude Code compacts the chat. Part of the prompt hook (session_event.py)."""

from __future__ import annotations

import os  # datetime and subprocess load where they're used: after most tool calls neither is needed
import own  # the hooks' shared modules, most of them copies of the engine's

TYPE_CHECKING = False
if TYPE_CHECKING:
    from session_types import Event


# a standing rule (the git standard for the branch, the repo's ship rules, how to name, file and park work) goes to a
# chat in full once, then nothing until it changes (Robin, 20 Oct: about 700 words on every message, the same rules each
# time; 29 Oct: the notes say each thing once). The record is fixcheck.once's, of this kind, one file per chat
GIVEN = "given"


def standing(home: str, sid: str | None, tid: str | None, part: str, full: str) -> str:
    """full the first time this chat gets these words for this thread (tid; None for words that name no thread: once
    a chat) since it started or Claude Code last compacted, resumed or cleared it (forget_given), else "": a new thread, a changed setting or checkout, new words, all go in
    full. Codex and Cursor (tool) too, once a thread (Robin, 14 Nov: the right rule at the right time); Shabash isn't
    told when they compact a chat, so a rule said once may be lost there until their next session."""
    if not full or not sid:
        return full
    import fixcheck, hashlib

    key = f"{part}\t{tid or ''}\t{hashlib.sha1(full.encode()).hexdigest()[:16]}"
    if key in fixcheck.marks(home, GIVEN, sid):
        return ""
    _GIVING.append((key, full))  # recorded once Claude is told it (gave)
    return full


_GIVING: list[tuple[str, str]] = []  # this hook run's standing rules in full, for gave()


def gave(home: str, sid: str, said: str) -> None:
    """The note was printed: each standing rule in full whose words are in it is given (standing). One built but
    left out of what was said (a part that went another way, or failed after) isn't, so it goes in full next time."""
    import fixcheck

    for key, full in _GIVING:
        if full in said:
            fixcheck.once(home, GIVEN, sid, key)
    _GIVING.clear()


# what's said after a merge, in full once a chat (gitwho.AFTER_MERGE, about 1,300 characters), and after that this line in its
# place (13 Nov: one chat was given it 21 times, in notes on each message and at each turn's end)
AFTER_MERGE_AGAIN = (
    "Right after a merge you make, remove the merged branch's work copies and delete the branch, the way Shabash said "
    "earlier in this chat. "
)


_ONCE: list[tuple[str, str]] = []  # this hook run's long words said once a chat (once_text), for said_once


def once_text(full: str, again: str) -> str:
    """full, as a note says it now: said_once gives it in full the first time this chat is told it (since it started or
    Claude Code last compacted, resumed or cleared it) and again, its one short line, in its place after that (Robin,
    1 Dec: each step re-reads the whole chat, so a long rule said again is read again at every later step)."""
    if full:
        _ONCE.append((full, again))
    return full


def said_once(e: Event, text: str) -> str:
    """text as the agent is told it now: a long rule it was already told in full in this chat (since it started or
    Claude Code last compacted, resumed or cleared it: forget_given) given as its one short line instead, and one told
    now in full kept as given: the clean-up after a merge (gitwho.AFTER_MERGE) and the words a note marked with
    once_text. Agents whose compactions Shabash isn't told of (Codex, Cursor) get it in full each time.
    Any hook's answer goes through here (agentio.context, agentio.carry_on), so every note says it the same way."""
    import gitwho, rulebook

    longs: list[tuple[str, str, str]] = [
        (gitwho.AFTER_MERGE, AFTER_MERGE_AGAIN.strip(), rulebook.told("R-work-copies", gitwho.AFTER_MERGE))
    ]
    longs += [(full, again, full) for full, again in _ONCE]
    _ONCE.clear()
    if e.get("agent_id") or not any(full in text for full, _, _ in longs):
        return text  # an agent the chat sent: its notes neither use up nor shorten the chat's
    import agentio, fixcheck, flags, hashlib

    sid = agentio.session_id(e)
    if not sid or not agentio.profile(e).says_compacted:
        return text
    home = flags.home()
    given = fixcheck.marks(home, GIVEN, sid)
    for full, again, tagged in longs:
        if full not in text:
            continue
        key = (
            ("after-merge" if full == gitwho.AFTER_MERGE else "once")
            + "\t"
            + hashlib.sha1(full.encode()).hexdigest()[:16]
        )
        if key in given:
            first, _, rest = text.partition(full)  # said once in the note, however many of its parts carry it
            for copy in (tagged, full):  # a later copy goes with its tag (rulebook.tag)
                rest = rest.replace(copy + " ", "").replace(copy, "")
            text = first + again + rest
        else:
            fixcheck.once(home, GIVEN, sid, key)
    return text


def forget_given(home: str, sid: str) -> None:
    """Claude Code compacted, resumed, cleared or rewound this chat: what it had been told may be gone from what it
    reads, so each standing rule, and the note on its next prompt, goes in full again."""
    for kind in (GIVEN, NOTE):
        try:
            os.remove(os.path.join(home, kind, sid))
        except FileNotFoundError:
            pass  # nothing given yet


# The note on a chat's prompt (prompt_note.notes) goes in full when anything in it changed since it last went in full,
# else this line in its place (Robin, 1 Dec: each step re-reads the whole chat, and the same note went with every
# message). The whole note, never only its changed parts, so Claude never pieces where the work stands from older
# notes, and the line only once the full note is seen in the chat's transcript, under its prompt on the chain Claude
# reads now: a hook's answer Claude Code dropped (a timeout, another prompt hook that blocked, a prompt stopped during
# the hook) was never read. The record, one file per chat, holds no words of the note, which carries the agent's own
# (its asks and steps live only in its thread's log and files): {"hash": the note last said in full (_note_key),
# "said_hash": its words as Claude was given them (turns.note_hash), "pid": the prompt they went with, "check": the
# prompt whose turn isn't yet checked for a rewind, "short": whether that turn got this line}. A record from before
# 3 Dec also has "text" and "said", the words: never read, and gone at its next write
NOTE = "note-given"
SAME_NOTE = "Shabash: the note on your last message still holds; nothing in it changed."

_SEEN: list[bool] = []  # this prompt's look in the transcript (settle_note): the last full note is there to read


def _keeps_notes(e: Event) -> bool:
    """Notes said once a chat only where Shabash is told when what the chat reads is cut (Claude Code: compact,
    resume, clear; a rewind found from its transcript), and never in an agent the chat sent."""
    import agentio

    return bool(agentio.profile(e).says_compacted and not e.get("agent_id"))


def _note_record(home: str, sid: str) -> dict[str, object]:
    """The chat's record; none, or one that can't be read (cut off as it was written), is {}: the note goes in full."""
    return own.read_dict(os.path.join(home, NOTE, sid)) or {}


def _no_words(rec: dict[str, object]) -> dict[str, object]:
    """A record without the words a record from before 3 Dec kept ("text", "said"): never read, and not written again."""
    return {k: v for k, v in rec.items() if k not in ("text", "said")}


def _keep_note(home: str, sid: str, rec: dict[str, object]) -> None:
    p = os.path.join(home, NOTE, sid)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    own.write_json(p, _no_words(rec))


def _note_key(ctx: str) -> str:
    """The note as the chat holds it once it's said: the standing rules it gives in full now taken out, since later
    notes leave them out (standing), and its spacing made one."""
    import hashlib, re

    for _, full in _GIVING:
        ctx = ctx.replace(full, "")
    return hashlib.sha1(re.sub(r"\s+", " ", ctx).strip().encode()).hexdigest()


def settle_note(e: Event, home: str, sid: str) -> None:
    """Before a prompt's note is built, in one read of the transcript's end: a turn not yet checked for a rewind (one
    stopped before its first tool step or its end) is checked now, its prompt being in the transcript by then, and on
    a cut everything goes in full again (forget_given), standing rules included, so they're due as this note is built;
    and whether the last full note is there for Claude to read (_SEEN, for note_as_said)."""
    _SEEN.clear()
    if not (sid and _keeps_notes(e)):
        return
    import turns

    rec = _note_record(home, sid)
    check, pid, said = rec.get("check"), rec.get("pid"), rec.get("said_hash")
    checking = isinstance(check, str) and check != e.get("prompt_id")
    seeing = isinstance(pid, str) and isinstance(said, str)
    if not (checking or seeing):
        return
    cut, seen = turns.read_back(
        turns.own_transcript(e),
        turns.cut_finder(check) if checking and isinstance(check, str) else None,
        turns.note_finder(pid, said) if seeing and isinstance(pid, str) and isinstance(said, str) else None,
    )
    if checking and _settled(home, sid, cut is not False):
        return  # cut: nothing said in full is left to point back to
    _SEEN.append(seen is True)


def note_as_said(e: Event, home: str, sid: str, ctx: str) -> str:
    """What the chat is told with this prompt: ctx, the note, in full when it changed since it last went in full (or
    the chat started, or was compacted, resumed, cleared or rewound since), when a standing rule in it goes in full
    now, or when the last full note isn't in the transcript for Claude to read; else SAME_NOTE. Codex, Cursor and
    agents get ctx every time. A prompt with no prompt_id (an older Claude Code) can't be checked for a rewind, so it
    gets ctx too. Each prompt that has one is checked for a rewind at its turn's first step or end (rewound)."""
    if not (ctx and sid and _keeps_notes(e)):
        return ctx
    _GIVING[:] = [(k, full) for k, full in _GIVING if full in ctx]  # due but not in the note: not said, so not counted
    key = _note_key(ctx)
    pid = e.get("prompt_id")
    if not (isinstance(pid, str) and pid):
        _keep_note(home, sid, {"hash": key})
        return ctx
    rec = _note_record(home, sid)
    if not _GIVING and _SEEN == [True] and rec.get("hash") == key:
        _keep_note(home, sid, {**_no_words(rec), "check": pid, "short": True})
        return SAME_NOTE
    _keep_note(home, sid, {"hash": key, "pid": pid, "check": pid, "short": False})
    return ctx


def note_given(e: Event, home: str, sid: str, said: str) -> None:
    """The full note went out as said (after said_once): its hash kept, to look for in the transcript."""
    if not (sid and _keeps_notes(e)):
        return
    import turns

    rec = _note_record(home, sid)
    if rec.get("short") is False and rec.get("pid") == e.get("prompt_id"):
        _keep_note(home, sid, {**rec, "said_hash": turns.note_hash(said)})


def rewound(e: Event, home: str, sid: str) -> str | None:
    """At the first tool step of a turn (before it runs; after it, for a tool the step hook isn't set to see) or its
    end: whether a rewind cut out what came before its prompt (turns.cut_before). If one did, everything goes in full
    again from the next prompt, and at a tool step of a turn that got SAME_NOTE the note is given now, before Claude
    acts on it, built again from where the chat stands (prompt_note.notes; the record keeps none of its words), in full
    whether or not it's the note last said: it's what's true now. Else the turn is marked checked."""
    if not (sid and _keeps_notes(e)):
        return None
    rec = _note_record(home, sid)
    check = rec.get("check")
    if not (isinstance(check, str) and check == e.get("prompt_id")):
        return None  # the usual case: this turn already checked
    import turns

    if not _settled(home, sid, turns.cut_before(turns.own_transcript(e), check)):
        return None
    if not (e.get("hook_event_name") in ("PreToolUse", "PostToolUse") and rec.get("short")):
        return None
    import prompt_note, shabash_line

    queued, lines = len(_GIVING), shabash_line.said()
    text = prompt_note.notes(e, home, sid, dry=True)  # only its words: no part writes a file
    # nor says a line, and its standing rules aren't counted as given (gave), as the words given back before 3 Dec
    # weren't: the next message gets them in full again. What this hook run queued before stays queued
    shabash_line.back_to(lines)
    del _GIVING[queued:]
    return text or None


def _settled(home: str, sid: str, cut: bool) -> bool:
    """A checked turn: if its prompt was cut off from what came before it, forget_given; if not, the turn is checked."""
    if cut:
        forget_given(home, sid)
        return True
    _keep_note(home, sid, {**_note_record(home, sid), "check": None})
    return False


def prune(folder: str, days: float) -> None:
    """A folder of one record per chat, its files older than days taken out: long past any chat that reads them."""
    import time

    try:
        names = own.listdir(folder)
    except FileNotFoundError:
        return  # nothing kept yet
    for f in names:
        try:
            if time.time() - own.getmtime(os.path.join(folder, f)) > days * 86400:
                os.remove(os.path.join(folder, f))
        except OSError:
            pass  # another session tidied it first
