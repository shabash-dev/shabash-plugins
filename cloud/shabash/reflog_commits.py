"""Find the commits a shell step made when its own text names none, as a script or an alias does.

Git writes one entry in HEAD's reflog each time HEAD moves, with its reason ("commit: <subject>", "commit (amend): …";
git-reflog(1)), so the commits a step made are the commit entries its folder's reflog gained while it ran: git's own
record, by sha, never a guess from the command's words or a commit's age. Before the step, the newest entry of HEAD's
reflog in the folder its last command runs in is kept (keep_newest), beside the marked checks' starts so a chat's end
clears it (check_runs.clear_session_starts); after it, the entries newer than that one are read (made), a page at a time
from the newest, as git's own reflog walk reads them, so a step costs the entries it added, never the whole reflog. Only for a session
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
# one reflog entry per line: the commit HEAD moved to, the entry's time (HEAD@{<seconds> <zone>} with --date=raw) and
# its reason, which together name the entry in git's own record however many entries come after it
ENTRY = ("--date=raw", "--format=%H%x09%gd%x09%gs")
FIRST_PAGE = 16  # entries read at once after a step; a page that doesn't reach the kept one is read again twice as long


def _path(home: str, sid: str, e: Event) -> str | None:
    """Return where a step's newest reflog entry is kept, beside its marked check's start."""
    p = check_runs.start_path(home, sid, e.get("tool_use_id"))
    return p and p + "-reflog"


def _git(folder: str, *a: str) -> str | None:
    """What git prints in folder for these arguments, or None when it answers with an error."""
    r = programruns.run_captured([programpaths.require_program("git"), "-C", folder, *a], "chat-tracking", timeout=3)
    return None if r.returncode else r.stdout.strip()


def _newest(folder: str, n: int) -> list[str] | None:
    """Return the newest n entries of HEAD's reflog in folder, newest first, or None on git's error."""
    out = _git(folder, "log", "--walk-reflogs", f"-n{n}", *ENTRY, "HEAD", "--")
    return None if out is None else [line for line in out.splitlines() if line.count("\t") == 2]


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


def keep_newest(e: Event) -> None:
    """Keep a step's folder and the newest entry of its HEAD's reflog, before the step runs.

    made reads them after it. Nothing is kept for a step that may not be watched (_folder) or a folder whose HEAD has no
    reflog yet."""
    folder = _folder(e)
    home, sid = flags.find_data_home(), agentio.session_id(e)
    p = _path(home, sid, e) if folder else None
    newest = _newest(folder, 1) if folder and p else None
    if p and folder and newest:
        os.makedirs(os.path.dirname(p), exist_ok=True)
        own.write_text(p, f"{folder}\n{newest[0]}")


def made(home: str, sid: str, e: Event) -> ScriptedCommits | None:
    """Return a finished step's folder and the commits its reflog gained while it ran.

    Oldest first, on the branch HEAD names now. The kept entry is read once and taken out. None when none was kept
    before the step; no commits when it made none, or when the kept entry is no longer in the reflog (an expire or a
    delete took it), since what came after it can't be told then: that is traced."""
    p = _path(home, sid, e)
    try:
        with own.open_text(p or "") as fh:
            folder, was = fh.read().split("\n", 1)
        os.remove(p or "")
    except (OSError, ValueError):
        return None
    n = FIRST_PAGE
    while (page := _newest(folder, n)) is not None and was not in page and len(page) == n:
        n *= 2  # the step added more entries than this page holds: git walks the reflog from its newest again
    if page is None or was not in page:
        agentio.trace("reflog_commits: the entry kept before the step is gone from its folder's reflog")
        return folder, []
    branch = (_git(folder, "symbolic-ref", "-q", "HEAD") or "").removeprefix("refs/heads/")
    got = [line.split("\t", 2) for line in page[: page.index(was)]]
    return folder, [
        (sha, COMMIT_REASON.sub("", gs)[:120], branch) for sha, _, gs in reversed(got) if COMMIT_REASON.match(gs)
    ]
