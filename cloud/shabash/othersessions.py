"""What Shabash keeps on this Mac of each session in the person's own agent, Other agent.

That agent's own session files aren't read: Shabash doesn't know its format. So each session gets one small log in the
data folder's other folder, a line for each prompt and for the first event of each other kind: the kind, when it came
and the folder the session was in, never any words. The hooks write it (session_event.py, before_tool.py) and
all_chats.read_other makes each log a session, as read_cloud does for a cloud session's record.

A line is added in one write (base.append_log_bytes), so two hooks running at once never lose each other's.
Standard library and Shabash's primitives only: plugin/hooks/ holds a copy the hooks run.
"""

from __future__ import annotations

import datetime, json, os, re

import base, flags, kinds, own

TYPE_CHECKING = False
if TYPE_CHECKING:
    from typing import Mapping, TypedDict

    class OtherSession(TypedDict):
        """One session of the person's own agent, as its hooks told it."""

        cwd: str  # the folder its newest prompt was sent in, else its first event's
        prompts_at: list[str]  # when each prompt was sent, in order
        heard: dict[str, str]  # when each kind of event first came


NAME = re.compile(r"([A-Za-z0-9-]{1,80})\.jsonl")  # a session's log, by the ID the hooks name files by


def find_folder() -> str:
    """Where the logs are kept."""
    return os.path.join(flags.find_data_home(), "other")


def what_it_reads(_h: str | None = None) -> list[str]:
    """List the files of the agent's own that are read: none."""
    return []


def note_event(sid: str, kind: str, cwd: object) -> None:
    """Add an event to its session's log: every prompt, and the first event of each other kind.

    Nothing for an event with no session ID or folder, which no session can be made from."""
    if not sid or not kind or not isinstance(cwd, str) or not cwd:
        return
    path = os.path.join(find_folder(), sid + ".jsonl")
    if kind != kinds.PROMPT and any(x.get("kind") == kind for x in _read_lines(path)):
        return
    line = {"kind": kind, "at": datetime.datetime.now().isoformat(timespec="milliseconds"), "cwd": cwd}
    base.append_log_bytes(path, json.dumps(line).encode() + b"\n")


def _read_lines(path: str) -> list[dict[str, object]]:
    try:
        with own.open_text(path, encoding="utf-8", errors="ignore") as fh:
            return list(base.json_records(fh.read().splitlines()))
    except FileNotFoundError:
        return []  # its first event


def _read_session(path: str) -> OtherSession | None:
    out: OtherSession = {"cwd": "", "prompts_at": [], "heard": {}}
    for x in _read_lines(path):
        kind, at, cwd = x.get("kind"), x.get("at"), x.get("cwd")
        if not (isinstance(kind, str) and isinstance(at, str) and isinstance(cwd, str)):
            continue
        out["heard"].setdefault(kind, at)
        if kind == kinds.PROMPT:
            out["prompts_at"].append(at)
        if kind == kinds.PROMPT or not out["cwd"]:
            out["cwd"] = cwd
    return out if out["cwd"] else None


def read_records() -> dict[str, OtherSession]:
    """Read every session kept, by its ID."""
    logs = own.list_named_files(find_folder(), NAME)
    return {sid: got for sid, path in logs if (got := _read_session(path))}


def read_heard(cfg: Mapping[str, object]) -> dict[str, str]:
    """Return when each kind of event first came from the agent connected now, by kind.

    Only since the person saved it (flags.find_other_agent): what an agent they had there before sent isn't its."""
    since = (flags.find_other_agent(cfg) or {}).get("at") or ""
    out: dict[str, str] = {}
    for rec in read_records().values():
        for kind, at in rec["heard"].items():
            if at >= since and at < out.get(kind, "~"):
                out[kind] = at
    return out
