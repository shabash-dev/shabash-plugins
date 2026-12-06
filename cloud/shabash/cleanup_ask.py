"""The clean-up ask at a list's end: the background jobs and commands a chat started that may still run, each
named, for Claude to stop. Part of the prompt hook (session_event.py)."""

from __future__ import annotations

import os  # datetime and subprocess load where they're used: after most tool calls neither is needed
import own  # the hooks' shared modules, most of them copies of the engine's
import chat_marks, note_text, turns  # the prompt hook's other parts (session_event.py)

TYPE_CHECKING = False  # never true when it runs: the hook starts on every prompt, so typing isn't loaded
if TYPE_CHECKING:
    from rulebook import Said  # a note's words and their rule
    from session_types import Event


def cleanup_path(home: str, sid: str) -> str:
    """What Shabash has asked this chat to stop: the task last asked for, then the ids of the jobs and commands it
    named, one a line. Ids only: a command's text stays in the chat's own transcript."""
    return os.path.join(home, "cleanup", sid)


def clean_up_due(e: Event, home: str, sid: str, task: str) -> list[tuple[str, str]] | None:
    """At a Stop or tick with the task's list all ticked: [(id, what it is)] for what this chat started that may still
    be running and it hasn't been asked to stop yet, else None. Read from its own transcript under Claude Code's folder:
    the background jobs it hasn't seen end (bgjobs.open_jobs, named by id) and the shell commands that detach
    (bgjobs.detached, named by the command). A chat that started nothing is never asked (Robin, 23 Oct: 86 of 126 asks
    in ten days came with nothing to stop), and one asked once isn't asked again about the same things, whatever task
    it's on. Never an agent or workflow (Shabash's PR reviewer among them): each ends on its own and tells Claude when
    it does (14 Nov: 88 of 167 asks in four days were answered "left running on purpose", most of them the reviewer a
    merge hold needs). Whether a detached command is still up is Claude's to check: Shabash never looks at the Mac's processes.
    A chat whose transcript Shabash can't read (Codex's, Cursor's) can't be seen starting anything, so it isn't asked
    (Robin, 23 Oct: the ask is for Claude Code, which starts processes and sometimes forgets them)."""
    import bgjobs

    t = turns.own_transcript(e)
    if not t:
        return None
    try:
        with own.open_text(cleanup_path(home, sid)) as fh:
            _, *named = fh.read().split("\n")
    except OSError:  # never asked: the usual case
        named = []
    new = [
        x
        for x in [(j, j) for j in bgjobs.open_jobs(t, jobs_kept(home, sid), agents=False)]
        + bgjobs.detached(t, jobs_kept(home, sid), named)
        if x[0] not in named
    ]
    if not new:
        return None
    os.makedirs(os.path.dirname(cleanup_path(home, sid)), exist_ok=True)
    with open(cleanup_path(home, sid), "w") as fh:
        fh.write("\n".join([task, *named, *(i for i, _ in new)]))
    return new


def started_list(items: list[tuple[str, str]]) -> str:
    """What the chat started, each in backticks: a job by its id, a command by its first line, cut at 80 characters."""

    def one(what: str) -> str:
        lines = what.strip().split("\n")
        cut = len(lines) > 1 or len(lines[0]) > 80
        return note_text.fence(lines[0][:80].rstrip() + ("…" if cut else "")).replace("`", "'")

    return ", ".join(f"`{one(w)}`" for _, w in items[:10])


def end_ticked(e: Event, home: str, sid: str) -> str | None:
    """After an edit that leaves the list all ticked: the clean-up ask (clean_up) when the chat started something not
    yet asked about (clean_up_due), so a chat with keep_going off, whose Stop never asks, is still told to stop what it
    started (15 Oct: new lists lost their clean-up step, the thread's plan having taken over the standards). On a list
    from before, with the clean-up step (standards.END_STEP) ticked: the same, said as following that tick, since a
    step can be ticked from memory. Either answer, even none, stands in for the clean-up asked at a Stop."""
    import checklist, fixcheck, standards

    real = checklist.listed(fixcheck._tool_input(e).get("file_path"))
    if not real:
        return None
    c = checklist.read_file(real)
    items = c["items"] if c else []
    tasks = chat_marks.session_tasks(home, sid)
    task = tasks[-1][0] if tasks else str((c["title"] if c else None) or "")
    if any(i.get("done") and standards.is_end(i.get("text")) for i in items):
        got = clean_up_due(e, home, sid, task)
        if not got:
            return None
        return (
            f"Shabash: you ticked `{standards.END_STEP}`, and this chat started these, which may still be running: "
            f"{started_list(got)}. Stop each with TaskStop (a job) or by its process (a command), or say in one line "
            "why it stays. Don't mention this note unless asked."
        )
    if not items or not all(i.get("done") for i in items):
        return None
    got = clean_up_due(e, home, sid, task)
    return None if got is None else clean_up(task, got)


def clean_up(task: str, started: list[tuple[str, str]]) -> Said:
    """What Claude is told when its list is done: stop the things it started that may still run, each named."""
    import rulebook

    return rulebook.told(
        "R-stop-jobs",
        (
            f'Shabash: every step of "{task}" is ticked. Before you finish, stop what you started in this chat that may '
            f"still be running: {started_list(started)}. A background job stops with TaskStop. For a command, check "
            "whether what it started is still up (its port with `lsof -iTCP -sTCP:LISTEN`, `docker ps`, `ps`) and stop "
            "it. Leave anything the person asked you to keep running. Then say in one line what you stopped, and what you "
            "left running and why."
        ),
    )


def bgjobs_running(t: str | None, home: str, sid: str) -> bool:
    """Something this chat or its agents started still runs: Claude Code wakes Claude when it ends."""
    import bgjobs

    return bool(t and bgjobs.open_jobs(t, jobs_kept(home, sid)))


def jobs_kept(home: str, sid: str) -> str:
    """Where a chat's transcripts' job events are kept by version (bgjobs.open_jobs), so a Stop reads only what changed."""
    return cleanup_path(home, sid) + ".jobs.json"
