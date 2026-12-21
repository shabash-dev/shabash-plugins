"""Find the commits a shell step made when its own text names none, as a script or an alias does.

Git writes one entry in HEAD's reflog each time HEAD moves, with its reason ("commit: <subject>", "commit (amend): …";
git-reflog(1)), so the commits a step made are the commit entries its folder's reflog gained while it ran: git's own
record, by sha, never a guess from the command's words or a commit's age. Before the step, the count of HEAD's reflog
entries in the folder its last command runs in is kept (keep_count), beside the marked checks' starts so a chat's end
clears it (check_runs.clear_session_starts); after it, the entries added since are read (made). Only for a session
with a task, in a folder ticked for chat tracking (rule 1), and only when the command's text doesn't run git commit:
that path reads git's printed reply (commit_stamps.Made).

A script that moves into another folder before it commits isn't seen: only the folder the command line names is asked."""

from __future__ import annotations

import os, re

import agentio, chat_marks, check_runs, flags, own, programpaths, programruns, tool_call, whogate

TYPE_CHECKING = False  # never true when it runs: the hook starts on every step, so typing isn't loaded
if TYPE_CHECKING:
    from session_types import Event, ScriptedCommits

# the reasons git writes for a commit it made (builtin/commit.c): commit, commit (amend), commit (initial), commit (merge)
COMMIT_REASON = re.compile(r"^commit(?: \((?:amend|initial|merge)\))?: ")


def _path(home: str, sid: str, e: Event) -> str | None:
    """Return where a step's reflog count is kept, beside its marked check's start."""
    p = check_runs.start_path(home, sid, e.get("tool_use_id"))
    return p and p + "-reflog"


def _git(folder: str, *a: str) -> str | None:
    """What git prints in folder for these arguments, or None when it answers with an error."""
    r = programruns.run_captured([programpaths.require_program("git"), "-C", folder, *a], "chat-tracking", timeout=3)
    return None if r.returncode else r.stdout.strip()


def _folder(e: Event) -> str | None:
    """The folder a shell step's last command runs in, when the step may be watched for commits; else None.

    A step of a session with a task, whose text doesn't run git commit, in a folder ticked for chat tracking, with the
    agent's own ID for it: its end is matched to it by that ID (Codex's hooks give none)."""
    cmd, sid = tool_call.command(e), agentio.session_id(e)
    if not cmd or not sid or not e.get("tool_use_id") or tool_call.runs_commit(cmd, str(e.get("cwd") or "")):
        return None
    if not chat_marks.session_tasks(flags.find_data_home(), sid):
        return None
    folder = whogate.last_folder(tool_call.shell(cmd), str(e.get("cwd") or ""))
    return folder if folder and flags.is_folder_ticked(folder, "chat-tracking") else None


def keep_count(e: Event) -> None:
    """Keep a step's folder and its count of reflog entries, before the step runs.

    made reads them after it. Nothing is kept for a step that may not be watched (_folder) or a folder whose HEAD has no reflog yet."""
    folder = _folder(e)
    home, sid = flags.find_data_home(), agentio.session_id(e)
    p = _path(home, sid, e) if folder else None
    n = _git(folder, "rev-list", "--walk-reflogs", "--count", "HEAD") if folder and p else None
    if p and folder and n and n.isdigit():
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with own.open_text_to_write(p, "w") as fh:
            fh.write(f"{folder}\n{n}")


def made(home: str, sid: str, e: Event) -> ScriptedCommits | None:
    """Return a finished step's folder and the commits its reflog gained while it ran.

    Oldest first, on the branch HEAD names now. The count is read once and taken out. None when no count was kept
    before the step; no commits when it made none."""
    p = _path(home, sid, e)
    try:
        with own.open_text(p or "") as fh:
            folder, was = fh.read().split("\n", 1)
        os.remove(p or "")
    except (OSError, ValueError):
        return None
    now = _git(folder, "rev-list", "--walk-reflogs", "--count", "HEAD")
    gained = int(now) - int(was) if now and now.isdigit() and was.isdigit() else 0
    if gained <= 0:
        return folder, []
    log = _git(folder, "log", "--walk-reflogs", f"-n{gained}", "--format=%H%x09%gs", "HEAD") or ""
    branch = _git(folder, "symbolic-ref", "--short", "-q", "HEAD") or ""
    got = [line.split("\t", 1) for line in log.splitlines() if "\t" in line]
    return folder, [
        (sha, COMMIT_REASON.sub("", gs)[:120], branch) for sha, gs in reversed(got) if COMMIT_REASON.match(gs)
    ]
