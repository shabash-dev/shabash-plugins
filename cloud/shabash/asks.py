"""What the person asked in every chat on a thread, for the PR review (Robin, 26 Oct: "part of
the pr review should be checking if the pr actually addressed all of my user messages ... from the thread ... like a
lot of times i'm just trying to figure out if the work done by AI is actually the work i asked for").

  typed_by_person(d)    a transcript entry the person typed, as Claude Code marks it (the engine's sort reads it too)
  said(line)            the words the person typed in an entry: a prompt, or one sent while Claude was working (a
                        queued message, absorbed mid-turn), never a tool's result, a command's text or Claude's words
  codex_typed_at(path)  the same messages from a Codex session file (codex.py reads its lines with codex_lines)
  write(lst, sids, ...) <list>.asks.md, beside the thread's spec and plan: each chat's messages under its own id, read
                        fresh from Claude Code's transcripts whenever the review starts, within a time limit; a chat not
                        read (no transcript, or the limit reached) is named, never left out quietly

Read at /pr, not kept as each prompt comes: the largest transcript on Robin's Mac (268 MB, 26 Oct) reads in 0.4 s with
the line test below, so nothing has to be stored between reviews, and a message sent before the switch was on is there
too. Reads only Claude Code's own projects folder (CLAUDE.md rule 1), through reads.at. Standard library only: the
hooks carry a copy (mac/build.sh)."""

from __future__ import annotations

import json, os, time

TYPE_CHECKING = False  # typing.TYPE_CHECKING without importing typing (a hook's start-up time); mypy reads it as True
if TYPE_CHECKING:
    from collections.abc import Iterator, Mapping

import reads
from base import json_object, listed, obj

SUFFIX = ".asks.md"  # beside the list's .spec.md and .plan.md
HEADING = "## Chat {}"  # each chat's part, by its session id (E1: the id the source gives)


def typed_by_person(d: Mapping[str, object]) -> bool:
    """A prompt a person typed. Older and non-terminal apps may not mark origin, so fall back to the entrypoint. An
    origin that isn't an object marks no one."""
    origin = d.get("origin")
    if origin is not None:
        return obj(origin).get("kind") == "human"
    return not own_row(d) and not str(d.get("entrypoint") or "sdk").startswith("sdk")


def own_row(d: Mapping[str, object]) -> bool:
    """A user entry Claude Code marks as its own: a meta line, or the summary it writes when it compacts a chat, which
    has no origin and the chat's own entrypoint, as an older Claude Code's typed prompt does."""
    return bool(d.get("isMeta") or d.get("isCompactSummary"))


def said(line: object) -> str | None:
    """The words the person typed in this transcript entry (a line as JSON gives it; its text parts where it has an
    image or pasted parts: words), or None. A slash command's entry (`<command-name>…`) and a subagent's (isSidechain)
    are not the person's ask, nor a line of another shape (not an object, or its message or origin not one)."""
    d = obj(line)
    if d.get("isSidechain"):
        return None
    if d.get("type") == "user" and typed_by_person(d):
        content = obj(d.get("message")).get("content")
        # parts only from an entry Claude Code marks as the person's: its own "[Request interrupted by user]" is a part
        # in an entry with no origin
        text: object = content if isinstance(content, str) else words(content) if typed_by_origin(d) else None
    elif d.get("type") == "attachment" and isinstance(d.get("attachment"), dict):
        a = obj(d["attachment"])  # a message sent while Claude was working, delivered into its turn
        human = obj(a.get("origin")).get("kind") == "human"
        text = (
            a.get("prompt")
            if a.get("type") == "queued_command" and a.get("commandMode") == "prompt" and human
            else None
        )
    else:
        return None
    return text if isinstance(text, str) and text.strip() and not own_entry(text) else None


def words(content: object) -> str:
    """The text blocks of a message with an image or pasted parts (a list of blocks), joined; never a tool's result,
    which is a block of its own kind. "" for anything else."""
    return "\n".join(
        t for b in listed(content) for t in [obj(b).get("text")] if obj(b).get("type") == "text" and isinstance(t, str)
    )


def typed_by_origin(d: Mapping[str, object]) -> bool:
    """An entry Claude Code marks as the person's by its origin, never by typed_by_person's fallback."""
    return obj(d.get("origin")).get("kind") == "human"


def own_entry(text: str) -> bool:
    """A message Claude Code wrote into the chat itself, not words the person typed: a slash command's entry
    (`<command-name>…`), a background task's notification, a command's output. Each starts `<`. The one rule for the
    transcript's reader (said) and the prompt hook's line in a thread's log (turns.log_said)."""
    return text.lstrip().startswith("<")


def _could_be(line: str) -> bool:
    """A cheap test before parsing: most of a transcript is tool results and Claude's own words."""
    return ('"type":"user"' in line and '"tool_result"' not in line) or '"queued_command"' in line


def transcript(projects: reads.at, sid: str) -> str | None:
    """The chat's transcript in Claude Code's projects folder (one folder per project, the file named by the session
    id), or None when there's none."""
    if not projects.isdir():
        projects.looked()
        return None
    for d in projects.listdir():
        rel = os.path.join(d, sid + ".jsonl")
        if projects.isfile(rel):
            return rel
    return None


def _read(projects: reads.at, rel: str, until: float, cap: int) -> list[tuple[str, str]] | None:
    """The person's messages in one transcript, each cut at cap characters, with when it was sent as the entry says
    ("" when it doesn't), or None when the time ran out first."""
    out = []
    with projects.open_text(rel, errors="ignore") as fh:
        for line in fh:
            if time.monotonic() > until:
                return None
            if not _could_be(line):
                continue
            try:
                d = obj(json.loads(line))
            except ValueError:
                continue  # a line cut off mid-write (Claude Code is still writing it): the rest is read
            text = said(d)
            if text:
                at = d.get("timestamp")
                out.append((text.strip()[:cap], at if isinstance(at, str) else ""))
    return out


def typed_at(transcript: str, seconds: float, cap: int = 1 << 20) -> list[tuple[str, str]] | None:
    """Every message the person typed in one Claude Code transcript (its full path, read whole: a Stop's read of its
    end can miss the person's last message), with when each was sent, or None when it can't be read within seconds;
    [] when it's gone or can't be opened (no message of theirs can be seen)."""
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
    """The words in a Codex response item's content: input_text / output_text blocks, or a plain string."""
    if isinstance(content, str):
        return content
    return "\n".join(t for b in listed(content) for t in [obj(b).get("text")] if isinstance(t, str))


def codex_said(text: str) -> str | None:
    """A Codex user message's words when the person typed them, else None (blank, or one of CODEX_INJECTED)."""
    return text.strip() if text.strip() and not text.lstrip().startswith(CODEX_INJECTED) else None


def codex_lines(path: str, why: str) -> Iterator[tuple[object, str, dict[str, object]]]:
    """(its timestamp as written, type, payload) for each line of a Codex session file, old and new layouts alike.
    Recorded by its folder, for why."""
    sessions = reads.at(os.path.dirname(path), why)
    with sessions.open_text(path, errors="ignore") as fh:
        for i, line in enumerate(fh):
            d = json_object(line)
            if d is None:
                continue  # a line cut off mid-write: the rest is read
            kind = d.get("type")
            if "payload" in d and isinstance(kind, str):
                yield d.get("timestamp"), kind, obj(d["payload"])
            elif i == 0 and "id" in d and "type" not in d:  # the old first line: the session itself
                yield d.get("timestamp"), "session_meta", d
            elif d.get("record_type"):
                continue  # old state lines
            elif isinstance(d.get("type"), str):
                yield d.get("timestamp"), "response_item", d


def codex_typed_line(kind: str, p: Mapping[str, object]) -> tuple[str, bool] | None:
    """The words the person typed in one line of a Codex session file (codex_lines' kind and payload), and whether it
    is a user_message event (True) or, as a file with none of those has them, a user message (False); None for any
    other line."""
    msg = p.get("message")
    if kind == "event_msg" and p.get("type") == "user_message" and isinstance(msg, str):
        said = codex_said(msg)
        return (said, True) if said else None
    if kind == "response_item" and p.get("type") == "message" and p.get("role") == "user":
        said = codex_said(codex_text(p.get("content")))
        return (said, False) if said else None
    return None


def codex_typed_at(path: str, seconds: float, cap: int) -> list[tuple[str, str]] | None:
    """typed_at for a Codex session file: its user_message events, or, in a file with none, its user messages (as
    codex.read_rollout reads them), or None when it can't be read within seconds; [] when it can't be opened."""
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


def item(text: str) -> str:
    """One message as a list item, its later lines indented under it."""
    first, *rest = text.splitlines() or [""]
    return "\n".join([f"- {first}"] + [f"  {x}" if x.strip() else "" for x in rest])


def path(lst: str) -> str:
    return (lst[:-3] if lst.endswith(".md") else lst) + SUFFIX


def write(lst: str, sids: list[str], claude: str, seconds: float, cap: int) -> str:
    """<list>.asks.md for the chats sids (oldest first), read from Claude Code's folder (claude) within seconds; each
    message cut at cap characters. Returns the file's path."""
    projects = reads.at(os.path.join(claude, "projects"), "claude-history")
    until = time.monotonic() + seconds
    parts, missed = [], []
    for sid in sids:
        rel = transcript(projects, sid)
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
            parts.append(HEADING.format(sid) + "\n" + "\n".join(item(t) for t, _ in got))
    text = "# What you asked in this thread's chats\n\nRead from each chat's transcript when the review started.\n"
    text += "".join(f"\n{p}\n" for p in parts) or "\nNo messages found.\n"
    if missed:
        text += "\n## Not read\n" + "\n".join(missed) + "\n"
    p = path(lst)
    tmp = p + ".tmp"
    with os.fdopen(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="utf-8") as fh:
        fh.write(text)  # only the person can read it, like the ask check's copy (design_checks._keep_typed)
    os.replace(tmp, p)
    return p
