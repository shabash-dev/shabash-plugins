"""Ask the agent, once its checklist is done, to stop commands it started that may still be running.

Those are the commands a chat started that detach, each named, for Claude to stop.

Part of the session-event hook (session_event.py).
"""

from __future__ import annotations

import os  # datetime and subprocess load where they're used: after most tool calls neither is needed
import own  # the hooks' shared modules, most of them copies of the engine's
import chat_marks, note_text, turns  # the prompt hook's other parts (session_event.py)
import kinds  # the hook events' names

TYPE_CHECKING = False  # never true when it runs: the hook starts on every prompt, so typing isn't loaded
if TYPE_CHECKING:
    from rulebook import Said  # a note's words and their rule
    from session_types import Event


def cleanup_path(home: str, sid: str) -> str:
    """Return the path of the file that keeps what Shabash has asked this session to stop.

    It holds the task last asked for, then the ids of the commands it named, one a line.

    Ids only: a command's text stays in the chat's own transcript.
    """
    return os.path.join(home, "cleanup", sid)


def clean_up_due(e: Event, home: str, sid: str, task: str) -> list[tuple[str, str]] | None:
    """List the detached commands this session started and hasn't been asked to stop, or None when none.

    It's asked at a Stop or tick with the task's list all ticked: [(id, what it is)] for what may still be
    running.

    Read from its own transcript under Claude Code's folder: the shell commands that detach
    (bgjobs.list_detached_commands, named by the command). A chat that started nothing is never asked (most asks would
    otherwise have nothing to stop), and one asked once isn't asked again about the same things, whatever task it's
    on. Never what Claude Code tracks (a background job, an agent, a workflow: bgjobs.open_jobs): it wakes Claude when
    each ends, so asking about those stops nothing, often a test run the merge needs. So a server started as a
    background job and forgotten isn't named. Whether a detached command is still up is Claude's to check: Shabash
    never looks at the Mac's processes. A chat whose transcript Shabash can't read (Codex's, Cursor's) can't be seen
    starting anything, so it isn't asked: the ask is for Claude Code, which starts processes and sometimes forgets
    them.
    """
    import bgjobs

    t = turns.own_transcript(e)
    if not t:
        return None
    try:
        with own.open_text(cleanup_path(home, sid)) as fh:
            _, *named = fh.read().split("\n")
    except OSError:  # never asked: the usual case
        named = []
    new = bgjobs.list_detached_commands(t, jobs_kept(home, sid), named)
    if not new:
        return None
    os.makedirs(os.path.dirname(cleanup_path(home, sid)), exist_ok=True)
    with open(cleanup_path(home, sid), "w") as fh:
        fh.write("\n".join([task, *named, *(i for i, _ in new)]))
    return new


def started_list(items: list[tuple[str, str]]) -> str:
    """What the chat started, each in backticks: a command by its first line, cut at 80 characters."""

    def one(what: str) -> str:
        lines = what.strip().split("\n")
        cut = len(lines) > 1 or len(lines[0]) > 80
        return note_text.fence(lines[0][:80].rstrip() + ("…" if cut else "")).replace("`", "'")

    return ", ".join(f"`{one(w)}`" for _, w in items[:10])


def end_ticked(e: Event, home: str, sid: str) -> str | None:
    """Return the clean-up ask when an edit leaves the task's work finished, or None when none is due.

    Finished is listprogress.is_work_finished, the one rule for it: a step taken off and not yet settled holds it.

    It's clean_up's ask, when the chat started something not yet asked about (clean_up_due), so a chat with
    keep_going off, whose Stop never asks, is still told to stop what it started: new lists have no clean-up
    step, the thread's plan having taken over the standards.

    On a list from before, with the clean-up step (standards.END_STEP) ticked: the same, said as following that tick,
    since a step can be ticked from memory. Either answer, even none, stands in for the clean-up asked at a Stop.
    """
    import fixcheck, listindex, listprogress, listread, standards

    real = listindex.find_listed_path(fixcheck.tool_input(e).get("file_path"))
    if not real:
        return None
    c = listread.read_file(real)
    items = c["items"] if c else []
    tasks = chat_marks.session_tasks(home, sid)
    task = tasks[-1][0] if tasks else str((c["title"] if c else None) or "")
    if any(i.get("done") and standards.is_end(i.get("text")) for i in items):
        got = clean_up_due(e, home, sid, task)
        if not got:
            return None
        return (
            f"Shabash: you checked off `{standards.END_STEP}`, and this chat started these, which may still be running: "
            f"{started_list(got)}. Stop each by its process, or say in one line why it stays. Don't mention "
            "this note unless asked."
        )
    if not listprogress.is_work_finished(c):
        return None
    got = clean_up_due(e, home, sid, task)
    return None if got is None else clean_up(task, got)


def clean_up(task: str, started: list[tuple[str, str]]) -> Said:
    """Tell the agent its checklist is done and to stop each thing it started that may still run.

    Each is named.
    """
    import rulebook

    return rulebook.get_always_yes("R-stop-jobs").tell(
        (
            f"Shabash: every step of the work on {note_text.fence_task_name(task)} is ticked. Before you finish, stop what you started in this chat that may "
            f"still be running: {started_list(started)}. For each, check whether what it started is still up (its port "
            "with `lsof -iTCP -sTCP:LISTEN`, `docker ps`, `ps`) and stop it. Leave anything the person asked you to keep "
            "running. Then say in one line what you stopped, and what you left running and why."
        ),
    )


def bgjobs_running(t: str | None, home: str, sid: str) -> bool:
    """Something this chat or its agents started still runs: Claude Code wakes Claude when it ends."""
    return bool(running_jobs(t, home, sid))


def running_jobs(t: str | None, home: str, sid: str) -> list[str]:
    """List the ids of the background jobs this session or its agents started that still run.

    It's empty when no transcript is given.

    A job from before the chat was last resumed ended with the claude process that ran it (note_resumed).
    """
    import bgjobs

    return bgjobs.open_jobs(t, jobs_kept(home, sid), since=_resumed(home, sid)) if t else []


def _resumed_path(home: str, sid: str) -> str:
    return cleanup_path(home, sid) + ".resumed"


def _resumed(home: str, sid: str) -> str:
    """When Claude Code last resumed this chat, in a transcript's own stamp; "" when it never was."""
    try:
        with own.open_text(_resumed_path(home, sid)) as fh:
            return fh.read()
    except FileNotFoundError:
        return ""


def note_resumed(e: Event, home: str, sid: str) -> None:
    """Record when Claude Code resumed or forked this session, since jobs started before then are over.

    It's noted at SessionStart, before the chat can start anything. The jobs its transcript names from before
    then are over though no notice of it ever came, as when the Mac went off while a chat waited on a job.
    """
    if e.get("source") not in ("resume", "fork"):
        return
    import datetime

    now = datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")
    p = _resumed_path(home, sid)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with own.open_text_to_write(p + ".tmp", "w") as fh:
        fh.write(now)
    os.replace(p + ".tmp", p)


def note_jobs(e: Event, home: str, sid: str | None, rec: dict[str, object]) -> None:
    """Mark a turn's record when the turn ends with a background job still running.

    The mark (job_left) goes on the chat's line, so the chat stopped mid-work if its window closes before the
    job ends (live.session_state).
    """
    if sid and rec.get("event") == kinds.STOP and bgjobs_running(turns.own_transcript(e), home, sid):
        rec["job_left"] = True


def jobs_kept(home: str, sid: str) -> str:
    """Return the path of the file that keeps the job events already read from a session's transcripts.

    They're kept by each transcript's version (bgjobs.open_jobs), so a Stop reads only what changed.
    """
    return cleanup_path(home, sid) + ".jobs.json"
