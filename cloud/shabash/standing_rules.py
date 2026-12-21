"""Keep track of the standing rules a session is told, so each goes in full only when it's needed.

That's in full the first time for a thread, short after, and in full again once Claude Code compacts the
chat.

Part of the session-event hook (session_event.py).
"""

from __future__ import annotations

import os  # datetime and subprocess load where they're used: after most tool calls neither is needed
import base, own  # the hooks' shared modules, most of them copies of the engine's
import kinds  # the hook events' names

TYPE_CHECKING = False
if TYPE_CHECKING:
    from rulebook import Yes
    from session_types import Event


# a standing rule (the git standard for the branch, the repo's ship rules, how to name, file and park work) goes to a
# chat in full once, then nothing until it changes: the notes say each thing once, never the same rules with every
# message. The record is fixcheck.once's, of this kind, one file per chat
GIVEN = "given"
OFF = "off"  # in a mark's hash cell: the chat was told this rule is off or replaced (gave)


def standing(
    home: str, sid: str | None, tid: str | None, part: str, full: str, yes: Yes | None = None, root: str = ""
) -> str:
    """Return a rule's words the first time a session is due them for a task, else an empty text.

    The words are full, the thread tid (None for words that name no thread: once a chat). The first time
    counts since the chat started or Claude Code last compacted, cleared or resumed it (forget_given,
    due_again): a new thread, a changed setting or checkout, new words, all go in full. Codex and Cursor
    too, once a thread; Shabash isn't told when they compact a chat, so a rule said once may be lost there
    until their next session.

    The mark names the rule full was made from (its own, or yes, for words without its tag) and the repo (root), so
    it's taken back when the person turns the rule off (taken_back). A rule with its own tag, or whose part is its id
    (hold_words), holds as it was last said: its words before are forgotten, so a number changed and changed back is
    said each time.
    """
    if not full or not sid:
        return full
    import fixcheck, hashlib

    rule = getattr(full, "rule", None) or (yes.rule if yes else None)
    of = f"\t{rule.id if rule else ''}\t{root}"
    start = f"{part}\t{tid or ''}\t"
    key = start + hashlib.sha1(full.encode()).hexdigest()[:16] + of
    given = fixcheck.marks(home, GIVEN, sid)
    if key in given:
        return ""
    one = getattr(full, "rule", None) or (rule and part == rule.id)  # the words are the whole of what the rule says
    before = [k for k in given if k.startswith(start) and k.endswith(of) and (one or k == start + OFF + of)]
    _GIVING.append((key, full, before))  # recorded once Claude is told it (gave)
    return full


def whole(line: str) -> None:
    """Mark a line that says several standing rules as theirs, so the note's record leaves all of it out.

    The line says them after one tag (hold_words); the record takes all of it out (_note_key), not only
    their words.
    """
    _GIVING.append(("", line, []))


# said with the first message after the app updates, to a chat an older Shabash gave rules
REPLACED = (
    "Shabash: the rules Shabash gave with this chat's earlier messages are replaced: only what it says from here on "
    "applies."
)


def replaced(home: str, sid: str) -> str | None:
    """Return the line that says a session's earlier rules are replaced, or None when it has no old ones.

    It's REPLACED, said once until the chat is resumed or rewound (due_again), in a chat with rules from a
    Shabash whose marks didn't name them (three cells), so it can't be told which the person has turned off
    since.

    Each rule that's on goes in full again by itself: its mark is written another way now. A long rule said once does
    too (said_once).
    """
    import fixcheck

    cells = (k.split("\t") for k in fixcheck.marks(home, GIVEN, sid))
    old = ["\t".join(c) for c in cells if len(c) == 3 and c[2] != OFF]
    if not old:
        return None
    _GIVING.append(("", REPLACED, old))
    return REPLACED


def taken_back(home: str, sid: str, root: str) -> str | None:
    """Say which standing rules this session was given that the person has turned off since, or None.

    They're the ones given in this repo, so a switch flipped in Settings reaches the chat, said once: their
    marks say OFF after it (gave), so one turned on again goes in full.

    A resume or a rewind may have cut the line out of what Claude reads and left the rule, so it's said again after
    one (due_again). By the rule's control alone (rulebook.Due), never by what its words say now.
    """
    import fixcheck

    of: dict[str, list[str]] = {}
    for key in fixcheck.marks(home, GIVEN, sid):
        cells = key.split("\t")
        if len(cells) == 5 and cells[2] != OFF and cells[4] == root:
            of.setdefault(cells[3], []).append(key)
    if not of:
        return None
    import repotop, rulebook

    due = repotop.due(root) if root else repotop.due()
    # a rule an older Shabash gave and this one doesn't have is no rule now either, with no words left to name it by
    off = [rulebook.BY_ID[r] for r in of if r in rulebook.BY_ID and not due.rule(r)]
    if not off:
        return None
    said = (
        "Shabash: the person turned these off, so what Shabash said earlier in this chat about each no longer applies: "
        + "; ".join(r.says for r in off)
        + "."
    )
    _GIVING.append(("", said, [k for r in off for k in of[r.id]]))
    return said


# this hook run's standing rules in full, for gave(): (its mark, its words, the marks that go once it's said). A line
# that takes rules back has no mark of its own: the marks with it are those rules', which say OFF once it's said
_GIVING: list[tuple[str, str, list[str]]] = []


def _with_hash(mark: str, cell: str) -> str:
    """Return a standing rule's mark with another value in place of the hash of its words.

    The mark has three or five cells; cell is the value.
    """
    cells = mark.split("\t")
    return "\t".join([*cells[:2], cell, *cells[3:]])


def gave(home: str, sid: str, said: str) -> None:
    """Record the standing rules that were in a note once it's printed.

    Each standing rule in full whose words are in it is given (standing), and each taken back or replaced in
    it is marked OFF (taken_back, replaced).

    One built but left out of what was said (a part that went another way, or failed after) isn't, so it goes in full
    next time.
    """
    import fixcheck

    steps = [
        (gone, [key] if key else [_with_hash(k, OFF) for k in gone])
        for key, full, gone in _GIVING
        if full in said and (key or gone)
    ]
    _GIVING.clear()
    if not steps:
        return

    def made(was: list[str]) -> list[str]:  # each rule's change in turn, written as one line of the log
        for gone, new in steps:
            was = [k for k in was if k not in gone] + new
        return was

    fixcheck.change(home, GIVEN, sid, made)


# what's said after a merge, in full once a chat (gitwho.AFTER_MERGE, about 1,300 characters), and after that this line in its
# place, never in full again in notes on each message and at each turn's end
AFTER_MERGE_AGAIN = (
    "Right after a merge you make, remove the merged branch's work copies and delete the branch, the way Shabash said "
    "earlier in this chat. "
)


_ONCE: list[tuple[str, str]] = []  # this hook run's long words said once a chat (once_text), for said_once


def once_text(full: str, again: str) -> str:
    """Mark a long rule to be said in full once a session and as one short line after, and return it.

    full is as a note says it now: said_once gives it in full the first time this chat is told it (since it
    started or Claude Code last compacted, resumed or cleared it) and `again`, its one short line, in its
    place after that, since each step re-reads the whole chat, so a long rule said again is read again at
    every later step.
    """
    if full:
        _ONCE.append((full, again))
    return full


def said_once(e: Event, text: str) -> str:
    """Shorten each long rule in a note that the session was already told in full.

    A rule told in full in this chat (since it started or Claude Code last compacted, cleared or resumed it:
    forget_given, due_again) is given as its one short line instead, and one told now in full is kept as
    given: the clean-up after a merge (gitwho.AFTER_MERGE) and the words a note marked with once_text.

    Agents whose compactions Shabash isn't told of (Codex, Cursor) get it in full each time. Any hook's answer goes
    through here (agentio.context, agentio.carry_on), so every note says it the same way. One that says the chat's
    earlier rules are replaced (REPLACED) leaves none of these to point back to.
    """
    import gitwho, rulebook

    tagged_merge = rulebook.write_rule_tag(rulebook.BY_ID["R-work-copies"]) + gitwho.AFTER_MERGE  # as its note says it
    longs: list[tuple[str, str, str]] = [(gitwho.AFTER_MERGE, AFTER_MERGE_AGAIN.strip(), tagged_merge)]
    longs += [(full, again, full) for full, again in _ONCE]
    _ONCE.clear()
    anew = REPLACED in text
    if e.get("agent_id") or not (anew or any(full in text for full, _, _ in longs)):
        return text  # an agent the chat sent: its notes neither use up nor shorten the chat's
    import agentio, fixcheck, flags, hashlib

    sid = agentio.session_id(e)
    if not sid or not agentio.profile(e).says_compacted:
        return text
    home = flags.find_data_home()
    if anew:
        long = ("after-merge\t", "once\t")
        fixcheck.change(home, GIVEN, sid, lambda was: [k for k in was if not k.startswith(long)])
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
            for copy in (tagged, full):  # a later copy goes with its tag (rulebook.write_rule_tag)
                rest = rest.replace(copy + " ", "").replace(copy, "")
            text = first + again + rest
        else:
            fixcheck.once(home, GIVEN, sid, key)
    return text


def forget_given(home: str, sid: str) -> None:
    """Forget what a session was told once it's compacted or cleared, so it all goes in full again.

    What it had been told is gone from what Claude Code reads, so each standing rule, and the note on its
    next prompt, goes in full again, and there's nothing to take back.
    """
    import fixcheck

    fixcheck.change(home, GIVEN, sid, lambda _: [])
    _forget_note(home, sid)


def _forget_note(home: str, sid: str) -> None:
    base.remove_if_there(os.path.join(home, NOTE, sid))  # no note yet


def due_again(home: str, sid: str) -> None:
    """Make a resumed or rewound session's rules and note go in full again, but keep which rules it had.

    They go as after a compaction, but Claude may still read the rules it was given, so which they were is
    kept, for the line that says they're off or replaced (taken_back, replaced), said again if it was said
    before: their marks without the hash of their words, or OFF, which no words match (standing).
    """
    import fixcheck

    # a mark of other cells is a long rule or a status said once, which only goes in full again (said_once)
    fixcheck.change(home, GIVEN, sid, lambda was: [_with_hash(k, "") for k in was if len(k.split("\t")) in (3, 5)])
    _forget_note(home, sid)


# The note on a chat's prompt (prompt_note.notes) goes in full when anything in it changed since it last went in full,
# else this line in its place, since each step re-reads the whole chat. The whole note, never only its changed parts, so Claude never pieces where the work stands from older
# notes, and the line only once the full note is seen in the chat's transcript, under its prompt on the chain Claude
# reads now: a hook's answer Claude Code dropped (a timeout, another prompt hook that blocked, a prompt stopped during
# the hook) was never read. The record, one file per chat, holds no words of the note, which carries the agent's own
# (its asks and steps live only in its thread's log and files): {"hash": the note last said in full (_note_key),
# "said_hash": its words as Claude was given them (turns.note_hash), "pid": the prompt they went with, "check": the
# prompt whose turn isn't yet checked for a rewind, "short": whether that turn got this line}. An older record
# also has "text" and "said", the words: never read, and gone at its next write
NOTE = "note-given"
SAME_NOTE = "Shabash: the note on your last message still holds; nothing in it changed."

_SEEN: list[bool] = []  # this prompt's look in the transcript (settle_note): the last full note is there to read


def _keeps_notes(e: Event) -> bool:
    """Whether a note can be said once in this session, as Shabash is told when what it reads is cut.

    That's only Claude Code (compact, resume, clear; a rewind found from its transcript), and never in an
    agent the chat sent.
    """
    import agentio

    return bool(agentio.profile(e).says_compacted and not e.get("agent_id"))


def _note_record(home: str, sid: str) -> dict[str, object]:
    """Return what's kept about a session's last note, empty when there's none to read.

    One that can't be read (cut off as it was written) is {} too: the note goes in full.
    """
    return own.read_dict(os.path.join(home, NOTE, sid)) or {}


def _no_words(rec: dict[str, object]) -> dict[str, object]:
    """Return a record without the words an older record kept, which are never read and not written again."""
    return {k: v for k, v in rec.items() if k not in ("text", "said")}


def _keep_note(home: str, sid: str, rec: dict[str, object]) -> None:
    p = os.path.join(home, NOTE, sid)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    own.write_json(p, _no_words(rec))


def _note_key(ctx: str) -> str:
    """Return a hash of a note without the standing rules in it, to tell whether the note changed.

    It's the note as the chat holds it once it's said: the standing rules it gives in full now taken out,
    since later notes leave them out (standing), and its spacing made one.
    """
    import hashlib, re

    for full in sorted((g[1] for g in _GIVING), key=len, reverse=True):  # a line before the rules in it (whole)
        ctx = ctx.replace(full, "")
    return hashlib.sha1(re.sub(r"\s+", " ", ctx).strip().encode()).hexdigest()


def settle_note(e: Event, home: str, sid: str) -> None:
    """Check the transcript for a rewind and for the last full note, before a prompt's note is built.

    It's one read of the transcript's end. A turn not yet checked for a rewind (one stopped before its first
    tool step or its end) is checked now, its prompt being in the transcript by then, and on a cut
    everything goes in full again (due_again), standing rules included, so they're due as this note is
    built. Whether the last full note is there for Claude to read is kept too (_SEEN, for note_as_said).
    """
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
    """Return the note in full when the session needs it again, else a line saying the last one holds.

    ctx, the note, goes in full when it changed since it last went in full (or the chat started, or was
    compacted, resumed, cleared or rewound since), when a standing rule in it goes in full now, or when the
    last full note isn't in the transcript for Claude to read; else SAME_NOTE.

    Codex, Cursor and agents get ctx every time. A prompt with no prompt_id (an older Claude Code) can't be checked
    for a rewind, so it gets ctx too. Each prompt that has one is checked for a rewind at its turn's first step or end
    (rewound).
    """
    if not (ctx and sid and _keeps_notes(e)):
        return ctx
    _GIVING[:] = [g for g in _GIVING if g[1] in ctx]  # due but not in the note: not said, so not counted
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
    """Keep the hash of a full note as it was said, to look for in the transcript.

    It's as said after said_once.
    """
    if not (sid and _keeps_notes(e)):
        return
    import turns

    rec = _note_record(home, sid)
    if rec.get("short") is False and rec.get("pid") == e.get("prompt_id"):
        _keep_note(home, sid, {**rec, "said_hash": turns.note_hash(said)})


def rewound(e: Event, home: str, sid: str) -> str | None:
    """Check a turn for a rewind before it, and return the note to give the agent now, or None.

    It's checked at the first tool step of a turn (before it runs; after it, for a tool the step hook isn't
    set to see) or its end (turns.cut_before).

    If one did, everything goes in full again from the next prompt, and at a tool step of a turn that got SAME_NOTE
    the note is given now, before Claude acts on it, built again from where the chat stands (prompt_note.notes; the
    record keeps none of its words), in full whether or not it's the note last said: it's what's true now. Else the
    turn is marked checked.
    """
    if not (sid and _keeps_notes(e)):
        return None
    rec = _note_record(home, sid)
    check = rec.get("check")
    if not (isinstance(check, str) and check == e.get("prompt_id")):
        return None  # the usual case: this turn already checked
    import turns

    if not _settled(home, sid, turns.cut_before(turns.own_transcript(e), check)):
        return None
    if not (e.get("hook_event_name") in (kinds.PRE_TOOL, kinds.POST_TOOL) and rec.get("short")):
        return None
    import prompt_note, shabash_line

    queued, lines = len(_GIVING), shabash_line.said()
    text = prompt_note.notes(e, home, sid, dry=True)  # only its words: no part writes a file
    # nor says a line, and its standing rules aren't counted as given (gave): the next message gets them in full
    # again. What this hook run queued before stays queued
    shabash_line.back_to(lines)
    del _GIVING[queued:]
    return text or None


def _settled(home: str, sid: str, cut: bool) -> bool:
    """Record a turn's check for a rewind, and return whether it was cut off from what came before it.

    If its prompt was cut off, due_again; if not, the turn is checked.
    """
    if cut:
        due_again(home, sid)
        return True
    _keep_note(home, sid, {**_note_record(home, sid), "check": None})
    return False


def prune(folder: str, days: float) -> None:
    """Remove the files older than some days from a folder of one record per session.

    They're long past any chat that reads them.
    """
    import time

    try:
        names = own.list_folder(folder)
    except FileNotFoundError:
        return  # nothing kept yet
    for f in names:
        try:
            if time.time() - own.read_modified_time(os.path.join(folder, f)) > days * 86400:
                os.remove(os.path.join(folder, f))
        except FileNotFoundError:
            pass  # another session tidied it first
        except OSError:
            base.log_failure("standing_rules.prune")  # anything else is a failure, said; the same fallback follows
