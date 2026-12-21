"""Read what the person typed in every session on a task, for the PR review.

The review checks the PR did all they asked.

These are the person's own messages, read from transcripts. Not a thread's asks (threadlog's `ask` lines and
records_task.Ask, the steps an agent saved) nor commit_asks (which ask each commit was for).

  typed_by_person(d)      a transcript entry the person typed, as Claude Code marks it (the engine's sort reads it too)
  read_typed_words(line)  the words the person typed in an entry: a prompt, or one sent while Claude was working (a
                          queued message, absorbed mid-turn), never a tool's result, a command's text or Claude's words
  codex_typed_at(path)    the same messages from a Codex session file (codex.py reads its lines with codex_lines)
  write_asks_file(lst, sids, ...)
                          <list>.asks.md, beside the thread's spec and plan: each chat's messages under its own id,
                          read fresh from Claude Code's transcripts whenever the review starts, within a time limit; a
                          chat not read (no transcript, or the limit reached) is named, never left out quietly. With
                          Claude Code history off in Settings, only the transcript of the chat the review starts in is
                          read, and the others have what the hooks had already kept (design_checks._keep_typed)

Read at /pr, not kept as each prompt comes: a transcript of hundreds of MB reads in under a second with the
line test below, so nothing has to be stored between reviews, and a message sent before the switch was on is
there too. Reads only Claude Code's own projects folder (AGENTS.md rule 1), through reads.at. Standard
library only: the hooks carry a copy (mac/build.sh).
"""

from __future__ import annotations

import json, os, time

TYPE_CHECKING = False  # typing.TYPE_CHECKING without importing typing (a hook's start-up time); mypy reads it as True
if TYPE_CHECKING:
    from collections.abc import Iterator, Mapping

import own, reads
from base import json_object, ensure_list, ensure_object

SUFFIX = ".asks.md"  # beside the list's .spec.md and .plan.md
SAID_HEADING = "# What the person typed in this chat\n\n"  # a chat's own file of them (chatbranches.chat_said_path)
HEADING = "## Chat {}"  # each chat's part, by its session id (E1: the id the source gives)


INTERRUPTED = "[Request interrupted by user"  # how Claude Code notes that the person pressed Esc, as a line of theirs


def notes_interrupt(d: Mapping[str, object]) -> bool:
    """Whether a transcript entry is Claude Code's own note that the person pressed Esc.

    The same words the person typed, or in a file or an answer Claude read or wrote, are never that note.
    """
    if d.get("type") != "user" or typed_by_origin(d):
        return False
    content = ensure_object(d.get("message")).get("content")
    text = content if isinstance(content, str) else join_text_blocks(content)
    return text.startswith(INTERRUPTED)


# how Claude Code begins an entry for a command it ran itself, with no turn of Claude's: `! ls`, /model, /clear
_OWN_COMMANDS = ("<bash-", "<command-", "<local-command-")


def starts_no_turn(d: Mapping[str, object]) -> bool:
    """Whether a user entry in a transcript is one Claude Code wrote that Claude isn't answering.

    That's its own row (own_row) or a command it ran itself, with no origin on it. A background task's notice and
    another session's message have one, and start a turn as a prompt does. A command that is a prompt starts one too,
    known by its UserPromptSubmit event and by what Claude writes next.
    """
    if d.get("type") != "user" or d.get("origin") is not None:
        return False
    content = ensure_object(d.get("message")).get("content")
    return own_row(d) or (isinstance(content, str) and content.startswith(_OWN_COMMANDS))


def typed_by_person(d: Mapping[str, object]) -> bool:
    """Whether a person typed this prompt, going by the origin Claude Code marks on it.

    Older and non-terminal apps may not mark origin, so fall back to the entrypoint. An origin that isn't an
    object marks no one.
    """
    origin = d.get("origin")
    if origin is not None:
        return ensure_object(origin).get("kind") == "human"
    return not own_row(d) and not str(d.get("entrypoint") or "sdk").startswith("sdk")


def own_row(d: Mapping[str, object]) -> bool:
    """Whether Claude Code marks this user entry as its own, not the person's.

    That's a meta line, or the summary it writes when it compacts a chat, which has no origin and the chat's own
    entrypoint, as an older Claude Code's typed prompt does.
    """
    return bool(d.get("isMeta") or d.get("isCompactSummary"))


def from_person(line: object) -> tuple[str, object] | None:
    """Return a message the person sent and how it was sent, or None for any other transcript entry.

    As Claude Code's record marks it: ("typed", its content) for a prompt, ("queued", its content) for one sent
    while Claude was working and delivered into its turn. Any other entry is a tool's result, a background task's
    notice, another session's message, a scheduled wake-up, a Stop hook's feedback or a subagent's. The content
    is a string, or parts where it has an image or pasted text. The one rule for whose message an entry is:
    read_typed_words reads its words, turns.turn_facts when it was sent.
    """
    d = ensure_object(line)
    if d.get("isSidechain"):
        return None
    if d.get("type") == "user" and typed_by_person(d):
        content = ensure_object(d.get("message")).get("content")
        # parts only from an entry Claude Code marks as the person's: its own "[Request interrupted by user]" is a part
        # in an entry with no origin, as a tool's result is
        return ("typed", content) if isinstance(content, str) or typed_by_origin(d) else None
    a = ensure_object(d.get("attachment")) if d.get("type") == "attachment" else {}
    if a.get("type") == "queued_command" and a.get("commandMode") == "prompt" and typed_by_origin(a):
        return "queued", a.get("prompt")
    return None


def read_typed_words(line: object) -> str | None:
    """Return the words the person typed in this transcript entry, or None when they typed none.

    line is an entry as JSON gives it; its text parts are joined where it has an image or pasted parts
    (join_text_blocks). A slash command's entry (`<command-name>…`) and a subagent's (isSidechain) are not the
    person's ask, nor a line of another shape (not an object, or its message or origin not one).
    """
    got = from_person(line)
    if not got:
        return None
    text = got[1] if isinstance(got[1], str) else join_text_blocks(got[1])
    return text if text.strip() and not own_entry(text) else None


def join_text_blocks(content: object) -> str:
    """Join the text blocks of a message that has an image or pasted parts.

    content is its list of blocks. A tool's result is a block of its own kind, and never joined. "" for anything
    else.
    """
    return "\n".join(
        t
        for b in ensure_list(content)
        for t in [ensure_object(b).get("text")]
        if ensure_object(b).get("type") == "text" and isinstance(t, str)
    )


def typed_by_origin(d: Mapping[str, object]) -> bool:
    """Whether Claude Code marks this entry as the person's by its origin.

    It never uses typed_by_person's fallback.
    """
    return ensure_object(d.get("origin")).get("kind") == "human"


def own_entry(text: str) -> bool:
    """Whether Claude Code wrote this message into the session itself, not the person.

    That's a slash command's entry (`<command-name>…`), a background task's notification or a command's output.
    Each starts `<`. The one rule for the transcript's reader (read_typed_words) and the prompt hook's line in a
    thread's log (turns.log_said).
    """
    return text.lstrip().startswith("<")


def could_be(line: str) -> bool:
    """A cheap test before parsing: most of a transcript is tool results and Claude's own words."""
    return ('"type":"user"' in line and '"tool_result"' not in line) or '"queued_command"' in line


def find_transcript(projects: reads.at, sid: str) -> str | None:
    """Find a session's transcript in Claude Code's projects folder, or return None when there's none.

    The folder has one folder per project, the file named by the session id.
    """
    if not projects.isdir():
        projects.looked()
        return None
    for d in projects.listdir():
        rel = os.path.join(d, sid + ".jsonl")
        if projects.isfile(rel):
            return rel
    return None


def _read(projects: reads.at, rel: str, until: float, cap: int) -> list[tuple[str, str]] | None:
    """List the person's messages in one transcript with when each was sent, or None when time ran out.

    Each is cut at cap characters, and its time is as the entry says ("" when it doesn't).
    """
    out = []
    with projects.open_text(rel, errors="ignore") as fh:
        for line in fh:
            if time.monotonic() > until:
                return None
            if not could_be(line):
                continue
            try:
                d = ensure_object(json.loads(line))
            except ValueError:
                continue  # a line cut off mid-write (Claude Code is still writing it): the rest is read
            text = read_typed_words(d)
            if text:
                at = d.get("timestamp")
                out.append((text.strip()[:cap], at if isinstance(at, str) else ""))
    return out


def typed_at(transcript: str, seconds: float, cap: int = 1 << 20) -> list[tuple[str, str]] | None:
    """List every message the person typed in one Claude Code transcript, with when each was sent.

    transcript is its full path, read whole. None when it can't be read within seconds; [] when it's gone or
    can't be opened (no message of theirs can be seen).
    """
    chats = reads.at(os.path.dirname(transcript), "chat-tracking")
    try:
        return _read(chats, os.path.basename(transcript), time.monotonic() + seconds, cap)
    except OSError:
        return []


# what Codex puts in the chat as a user message but nobody typed: the environment, AGENTS.md, instructions
CODEX_INJECTED = (
    "<environment_context",
    "<user_instructions",
    "<INSTRUCTIONS>",
    "# AGENTS.md",
    "<user_shell_command",
    "<turn_aborted",
    "<subagent_notification",
)


def codex_text(content: object) -> str:
    """Return the words in the content of a Codex message.

    The content is a response item's: input_text / output_text blocks, or a plain string.
    """
    if isinstance(content, str):
        return content
    return "\n".join(t for b in ensure_list(content) for t in [ensure_object(b).get("text")] if isinstance(t, str))


def codex_said(text: str) -> str | None:
    """Return a Codex user message's words when the person typed them, else None.

    None is for a blank one, or one of CODEX_INJECTED.
    """
    return text.strip() if text.strip() and not text.lstrip().startswith(CODEX_INJECTED) else None


def codex_lines(path: str, why: str) -> Iterator[tuple[object, str, dict[str, object]]]:
    """Yield the time, type and payload of each line of a Codex session file, old and new layouts alike.

    The time is the line's timestamp as written. Recorded by its folder, for why.
    """
    sessions = reads.at(os.path.dirname(path), why)
    with sessions.open_text(path, errors="ignore") as fh:
        for i, line in enumerate(fh):
            d = json_object(line)
            if d is None:
                continue  # a line cut off mid-write: the rest is read
            kind = d.get("type")
            if "payload" in d and isinstance(kind, str):
                yield d.get("timestamp"), kind, ensure_object(d["payload"])
            elif i == 0 and "id" in d and "type" not in d:  # the old first line: the session itself
                yield d.get("timestamp"), "session_meta", d
            elif d.get("record_type"):
                continue  # old state lines
            elif isinstance(d.get("type"), str):
                yield d.get("timestamp"), "response_item", d


def codex_typed_line(kind: str, p: Mapping[str, object]) -> tuple[str, bool] | None:
    """Return the words the person typed in one line of a Codex session file, or None for any other line.

    kind and p are codex_lines' kind and payload. With the words comes whether the line is a user_message event
    (True) or, as a file with none of those has them, a user message (False).
    """
    msg = p.get("message")
    if kind == "event_msg" and p.get("type") == "user_message" and isinstance(msg, str):
        said = codex_said(msg)
        return (said, True) if said else None
    if kind == "response_item" and p.get("type") == "message" and p.get("role") == "user":
        said = codex_said(codex_text(p.get("content")))
        return (said, False) if said else None
    return None


def codex_typed_at(path: str, seconds: float, cap: int) -> list[tuple[str, str]] | None:
    """List every message the person typed in one Codex session file, with when each was sent.

    It's typed_at for Codex: the file's user_message events, or, in a file with none, its user messages (as
    codex.read_rollout reads them), each cut at cap characters. None when it can't be read within seconds; []
    when it can't be opened.
    """
    until = time.monotonic() + seconds
    typed: list[tuple[str, str]] = []
    items: list[tuple[str, str]] = []
    try:
        for ts, kind, p in codex_lines(path, "codex-history"):
            if time.monotonic() > until:
                return None
            got = codex_typed_line(kind, p)
            if got:
                (typed if got[1] else items).append((got[0][:cap], ts if isinstance(ts, str) else ""))
    except OSError:
        return []
    return typed or items


def format_list_item(text: str) -> str:
    """One message as a list item, its later lines indented under it."""
    first, *rest = text.splitlines() or [""]
    return "\n".join([f"- {first}"] + [f"  {x}" if x.strip() else "" for x in rest])


def name_asks_file(lst: str) -> str:
    return (lst[:-3] if lst.endswith(".md") else lst) + SUFFIX


OFF = (
    "\nThis list may be missing messages: Claude Code history is off in Settings, so the other chats' transcripts weren't "
    "read. For them, this has only what Shabash had already kept.\n"
)


def write_asks_file(
    lst: str,
    sids: list[str],
    claude: str,
    seconds: float,
    cap: int,
    alone: tuple[str | None, Mapping[str, str]] | None = None,
) -> str:
    """Write what the person typed in a task's sessions beside its checklist, and return the file's path.

    The file is <list>.asks.md, for the chats sids (oldest first), read from Claude Code's folder (claude) within
    seconds; each message cut at cap characters. alone, with Claude Code history off in Settings: (the transcript
    of the chat the review starts in, where it's Claude Code's; what the hooks kept of each chat, by its session
    id), and no other chat's transcript is looked for or opened.
    """
    until = time.monotonic() + seconds
    parts, missed = [], []
    chat, kept = alone or (None, {})
    here = os.path.basename(chat)[: -len(".jsonl")] if chat else None
    others = alone is not None and any(sid != here for sid in sids)
    for sid in sids:
        if alone is not None and sid != here:
            if kept.get(sid):
                parts.append(HEADING.format(sid) + "\n" + kept[sid].replace(SAID_HEADING, "", 1).strip("\n"))
            else:
                missed.append(f"- chat {sid}: not read, and Shabash had kept none of its messages")
            continue
        if chat:
            projects = reads.at(os.path.dirname(chat), "chat-tracking")
            rel = os.path.basename(chat) if projects.isfile(os.path.basename(chat)) else None
        else:
            projects = reads.at(os.path.join(claude, "projects"), "claude-history")
            rel = find_transcript(projects, sid)
        try:
            got = _read(projects, rel, until, cap) if rel else None
        except OSError as e:  # there and unreadable: named below, never left out quietly
            missed.append(f"- chat {sid}: its transcript couldn't be read ({e.strerror})")
            continue
        if got is None:
            missed.append(
                f"- chat {sid}: "
                + (
                    "not read, the time for reading ran out"
                    if rel
                    else "no Claude Code transcript (another agent's chat, or deleted)"
                )
            )
        elif got:
            parts.append(HEADING.format(sid) + "\n" + "\n".join(format_list_item(t) for t, _ in got))
    text = "# What you asked in this thread's chats\n"
    if alone is None:
        text += "\nRead from each chat's transcript when the review started.\n"
    elif here in sids:
        text += "\nRead from this chat's transcript when the review started.\n"
    text += OFF if others else ""
    text += "".join(f"\n{p}\n" for p in parts) or "\nNo messages found.\n"
    if missed:
        text += "\n## Not read\n" + "\n".join(missed) + "\n"
    p = name_asks_file(lst)
    # only the person can read it, like the ask check's copy (design_checks._keep_typed); a temp file of this write's
    # own, so two reviews at once never write into each other's
    own.replace_through_temp(p, text, 0o600)
    return p
