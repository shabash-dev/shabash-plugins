"""Keep each shell step and file edit an agent's hooks report, for the commit checks to read.

Some agents keep no record of how a shell step ended (Cursor's transcripts carry no result), but their hooks say so as
each step ends: Cursor's postToolUse with its exitCode, or postToolUseFailure of type error (agents.read_step_result;
docs/SETTINGS.md §4.9). For the agents in KEPT_FOR, the hook before a tool keeps each shell step it lets run (its
command, folder, time and tool_use_id: before_tool.kept_step) and each file edit (its path and folder), only in a repo
with checks set (commitchecks.reads_step), and the hook after the step keeps how it ended, by the same tool_use_id
(session_event.kept_end). commitchecks._cursor reads the
lines back into the calls every other agent's record gives, so a commit is held the same way in each.

Kept in Shabash's own data home, one file a chat (hook-steps/<chat>.jsonl, 0600), written only from what the agent's
own hook event carried: nothing more is read. The command is kept with what looks like a key or a login taken out,
each step in it still read as it ran (before_tool.kept_step, by commitchecks.clean_step); the file is cut to its newest
lines past levers.HOOK_STEPS_BYTES_MAX, and goes when the chat ends (forget, from session_end), or past the chat
records' keep window when no end was told (session_event._prune_chat_records).

  keep_step(home, sid, step, cmd, cwd)   a shell step about to run
  keep_edits(home, sid, paths, cwd)      the files an edit about to run changes
  keep_end(home, sid, step, passed)      how a shell step ended
  read(home, sid)                        the lines kept, in order
  forget(home, sid)                      the chat's file, once it has ended

The caller reads the event (agentio): this imports no module that imports it, and nothing the hooks don't carry.
"""

from __future__ import annotations


# the agents whose commit checks are read from what their hooks said here (commitchecks._READERS names _cursor)
KEPT_FOR = ("cursor",)
FOLDER = "hook-steps"  # in the data home: one file a chat


def path_of(home: str, sid: str) -> str | None:
    """Return the file a chat's steps are kept in, or None for an event with no usable session ID.

    It's own.session_file's, in FOLDER."""
    import own

    return own.session_file(home, FOLDER, sid)


def _now() -> str:
    """Return the time now, as the agents' own records write it: ISO 8601 in UTC."""
    import datetime

    return datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="milliseconds")


def _keep(home: str, sid: str, line: dict[str, object]) -> None:
    """Add one line to a chat's file, then cut a file grown too big to its newest half.

    The lever is levers.HOOK_STEPS_BYTES_MAX. Raises OSError, as base.append_log_bytes does."""
    import base, json, levers

    p = path_of(home, sid)
    if not p:
        return
    base.append_log_bytes(p, json.dumps(line).encode() + b"\n")

    def keep_newest(raw: bytes) -> bytes:
        at = raw.rfind(b"\n", 0, max(0, len(raw) - levers.HOOK_STEPS_BYTES_MAX // 2)) + 1
        return raw[at:]

    base.trim_log(p, keep_newest, over=levers.HOOK_STEPS_BYTES_MAX, said="hook_steps cut")


def keep_step(home: str, sid: str, step: str, cmd: str, cwd: str) -> None:
    """Keep a shell step about to run: its cleaned command, its folder, the time and its ID.

    cmd is the command with any key or login already taken out (commitchecks.clean_step, which this can't import: it
    imports this). step is its tool_use_id, which its end carries too. Raises OSError."""
    _keep(home, sid, {"step": step, "cmd": cmd, "cwd": cwd, "at": _now()})


def keep_edits(home: str, sid: str, paths: list[str], cwd: str) -> None:
    """Keep each file an edit about to run changes, with the folder a relative path is in and the time.

    Raises OSError."""
    for path in paths:
        _keep(home, sid, {"edit": path, "cwd": cwd, "at": _now()})


def keep_end(home: str, sid: str, step: str, passed: bool) -> None:
    """Keep whether a shell step passed, by the ID its start was kept under. Raises OSError."""
    _keep(home, sid, {"step": step, "ended": "passed" if passed else "failed"})


def read(home: str, sid: str) -> list[dict[str, object]]:
    """Return the lines a chat's file keeps, in the order they were written; none when it has none."""
    import base, own

    p = path_of(home, sid)
    try:
        lines = own.read_lines(p) if p else []
    except FileNotFoundError:  # nothing kept for this chat yet
        return []
    return [d for d in map(base.json_object, lines) if d is not None]


def forget(home: str, sid: str) -> None:
    """Delete a chat's file and its cut's lock once the chat has ended.

    Raises OSError, but for a file already gone."""
    import base

    p = path_of(home, sid)
    if p:
        base.remove_if_there(p)
        base.remove_if_there(p + ".lock")
