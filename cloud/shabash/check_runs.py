"""Record a check's result when the agent runs it, matched by the check's ID in the command.

It's docs/THREAD-RECORD.md step 3. The agent runs a check its thread's plan names as its own with the check's ID in
the command, `<command> # SHABASH_CHECK=C2`, and the hook that already sees that shell step writes one `result` line
in the thread's log: the check's ID, pass or fail (agents.read_step_result: what the agent's own hooks say of the
step), the commit the folder was on, whether tracked files had uncommitted changes, the chat and the agent. Nothing
else matches a result to its check.

Never kept: the command, or anything it printed. Nothing is written for an ID the thread's plan doesn't have, a check
that is the person's or a teammate's, a thread that isn't typed, a folder that isn't ticked (git isn't asked there) or
has no commit, or a step whose hook doesn't say whether it passed.

A pass with uncommitted changes to tracked files (dirty) also keeps each uncommitted file the check could have read,
as `git status` lists it just before the step (read_check_inputs), new ones included (but what .gitignore ignores): a hash of its
path from the repo's top (name_id; the log never holds a path in clear), with its size and last-changed time (ctime)
by lstat, opening none. A new file the step itself made, changed or deleted is what it wrote (a
test's cache, its own log), never what it read (find_tested_files), so a commit that leaves it out still holds what the check ran
on. At the commit the pass ran before, a pass that stands for it is carried there (carry_passes): a `result` line by Shabash
on the commit, so the step reads done without the run again; one that can't be is told once, at that commit (carry_passes'
answer).

The commit a result is held against is the one the check ran on: the folder's HEAD and its uncommitted files are read
before the step (keep_step_start, by the hook before a tool runs), HEAD again after it, and a step during which it changed
records nothing. Whenever a marked run of the agent's own check is seen and nothing is recorded for a reason the agent
can act on (WHY), it is told so in one line (say_unrecorded), once a check and reason between two commits.

Imports only what the hooks carry, so they carry a copy (plugin/hooks/check_runs.py, mac/build.sh).
"""

from __future__ import annotations

import hashlib, json, os, re, stat, subprocess

import base, commit_asks, flags, own, programpaths, programruns, reads, threadfiles, logshapes, threadlog, threadrecord

TYPE_CHECKING = False  # never true when it runs: the hooks carry this file and load no typing
if TYPE_CHECKING:
    from typing import Optional, Tuple
    import records_task
    from commit_asks import Changed

    Inputs = Tuple[bool, Optional[list[logshapes.Seen]], list[str]]  # read_check_inputs' answer

# the marker: after the command as a comment, so an allow rule the person has for the command still matches (Claude
# Code refuses the assignment form without asking: tools/hook_probe.py, docs/SETTINGS.md §4.9); the assignment is read too
_AFTER = re.compile(r"(?:^|\s)#[ \t]*SHABASH_CHECK=(C[0-9]+)\s*\Z")
_BEFORE = re.compile(r"\s*SHABASH_CHECK=(C[0-9]+)[ \t]+\S")
# how the agent is told to run a check so its result is kept, where a step has it run its thread's checks (the /test
# and /pr commands, thread_cmd.RAN): the marker, after the command
MARK = 'Run each check of yours with " # SHABASH_CHECK=<its ID>" after its command, so its result is kept.'
# the run of an agent's check, as the Stop's Next line names it too (stop_sends.next_move): short enough that a
# three-ask change, its /pr included, stays under levers.THREAD_WORDS_MAX with one at each commit
RUN = "Run {check}, ending `#SHABASH_CHECK={check}`."
DIRTY = "{check} passed with uncommitted changes: it counts for a commit of exactly these changes; else run it again."
RERUN = "{check} passed before this commit, but the commit isn't exactly what it tested: run it again."
# why a marked run of the agent's own check left no result, each as what the agent is told to do about it
WHY = {
    "joined": "run it on its own, without a pipe or ;, so its exit code is the check's.",  # cmdwords.chained
    "two": "its step has two markers. Run each check in a step of its own.",
    "background": "it ran in the background. Run it in the foreground.",  # agents.find_unsaid_reason
    "unsaid": "its exit code wasn't given. Run it on its own, as a command that exits 0 only when it passes.",
    "moved": "the folder's commit changed while it ran. Run it again.",
    "unseen": "Shabash didn't see it start. Run it again.",
}
STARTS = "check-starts"  # each marked step's folder, HEAD and inputs before it, by chat, till the step's end reads it


def say_unrecorded(check: str, why: str) -> str:
    """Tell the agent that a marked run of a check left no result, and what to do about it.

    why is one of WHY's keys.
    """
    return f"{check} not recorded: {WHY[why]}"


def name_id(name: str) -> str:
    """Return the ID that stands for a file in the log, a hash of its path.

    It's how a dirty pass keeps the file: the first 16 hex digits of the sha256 of its path from the repo's top, so
    the log never holds a path in clear.

    It isn't a secret: a short path's hash can be found by guessing the path, and the log never leaves the Mac. One
    hash among 2^64, so two files of a change never share one; clashcheck. file_id is the same rule for a path.
    """
    return hashlib.sha256(name.encode("utf-8", "surrogateescape")).hexdigest()[:16]


def look_up_files(top: str, names: list[str]) -> list[logshapes.Seen] | None:
    """Record each file's ID, size and last change as it is now, opening none of them.

    names are paths from the repo's top, each looked up by name (a link's own, never what it points to). Each gives
    its name_id, its size and its last-changed time (ctime, in ns: the time no tool can set back, as `touch -r`, `cp
    -p` or `rsync -t` set back mtime, and which a `chmod` moves too); a file that isn't there (the change deletes it)
    is its ID alone. Recorded as one look at the repo's folder, naming no file.

    None, so no commit is shown to hold what a check read: when one is a folder (a submodule, a repo inside the repo),
    whose size and time don't say what's in it; and when one can't be looked up, said in errors.log by the error's
    kind alone, never its message or traceback, which hold the path.
    """

    place = reads.at(top, "check-run")
    out: list[logshapes.Seen] = []
    try:
        for f in names:  # each once, as git lists it
            try:
                st = place.stat(f, follow_symlinks=False)
            except FileNotFoundError:
                out.append({"id": name_id(f)})
                continue
            if stat.S_ISDIR(st.st_mode):
                return None
            out.append({"id": name_id(f), "size": st.st_size, "ctime_ns": st.st_ctime_ns})
    except OSError as err:
        failed = type(err).__name__
    else:
        place.looked()
        return out
    base.log_failure(f"check_runs.seen {failed}")  # outside the handler, so no traceback goes with it
    return None


def top_of(folder: str) -> str | None:
    """Return the top folder of the repo a folder is in, or None when git gives no answer.

    Raises what programruns.run_captured raises.
    """

    argv = [programpaths.require_program("git"), "-C", folder, "rev-parse", "--show-toplevel"]
    r = programruns.run_captured(argv, "check-run", timeout=3)
    return None if r.returncode else r.stdout.strip()


def read_check_inputs(folder: str) -> Inputs | None:
    """Read the uncommitted changes a check is about to run on, or None when git gives no answer.

    They're what a check run in folder could read that its commit doesn't hold, just before the step: whether tracked
    files have uncommitted changes (dirty); for dirty, each uncommitted file as look_up_files keeps it (None where
    look_up_files can't say; else []); and the name_id of each of those git doesn't track. Raises what
    programruns.run_captured raises.
    """
    changed = list_uncommitted_files(folder)
    if changed is None:
        return None
    if not any(tracked for _, tracked in changed):
        return False, [], []
    top = top_of(folder)
    files = look_up_files(top, [f for f, _ in changed]) if top else None
    return True, files, [name_id(f) for f, tracked in changed if not tracked]


def find_tested_files(folder: str, was: list[logshapes.Seen], new: list[str]) -> list[logshapes.Seen] | None:
    """List the uncommitted files a check read, leaving out the new ones it wrote itself.

    was is the files read_check_inputs kept just before the step, and new the IDs of those git didn't track. Now the
    step has ended, each is given as it was then, but a new file the step changed or deleted, which is what it wrote
    (a test's cache, rewritten), never what it read.

    A new file the step made isn't in was at all. A tracked file it changed stays as it was before, which the commit
    then can't hold, so the pass is never carried to it. None where git or look_up_files can't say.
    """
    ids = set(new)
    if not ids:
        return was
    now, top = list_uncommitted_files(folder), top_of(folder)
    if now is None or top is None:
        return None
    after = look_up_files(top, [f for f, tracked in now if not tracked and name_id(f) in ids])
    if after is None:
        return None
    kept = {f["id"] for f in after if f in was}  # each new one left as it was
    return [f for f in was if f["id"] not in ids or f["id"] in kept]


def list_uncommitted_files(folder: str) -> list[tuple[str, bool]] | None:
    """List the files with uncommitted changes in a folder's repo, or None when git gives no answer.

    Each is (its path from the repo's top, whether git tracks it), as `git status --porcelain -z
    --untracked-files=all` lists them: a rename by its new name, every new file but those .gitignore ignores, each on
    its own. Raises what programruns.run_captured raises.
    """

    argv = [programpaths.require_program("git"), "-C", folder, "status", "--porcelain", "-z", "--untracked-files=all"]
    r = programruns.run_captured(argv, "check-run", timeout=3)
    if r.returncode:
        return None
    out, parts = [], iter(r.stdout.split("\0"))
    for entry in parts:
        if len(entry) > 3:
            out.append((entry[3:], entry[:2] != "??"))
            if entry[0] in "RC":
                next(parts, None)  # a rename's or copy's old name
    return out


def count_markers(command: str) -> int:
    """Count the check markers in a command, wherever they are.

    More than one records nothing (WHY's `two`).
    """
    return command.count("SHABASH_CHECK=")


def read_head_commit(folder: str | None) -> str | None:
    """Return the full ID of the commit a folder is on, or None when there's none to read.

    None where git may not be asked (a folder that isn't ticked) or has no answer (no repo, no commit yet). Raises
    what programruns.run_captured raises.
    """

    if not flags.is_folder_ticked(folder, "check-run"):
        return None
    argv = [programpaths.require_program("git"), "-C", str(folder), "rev-parse", "-q", "--verify", "HEAD^{commit}"]
    r = programruns.run_captured(argv, "check-run", timeout=3)
    return None if r.returncode else r.stdout.strip()


def start_path(home: str, sid: str, step: object) -> str | None:
    """Return the file a step's start is kept in, or None for a session with no usable ID.

    It's named by the chat and the agent's own ID for the step, each only as a file's name can be: a marked check's
    here, its newest reflog entry beside it (reflog_commits).
    """
    name = "".join(c for c in str(step or "") if c.isalnum() or c in "-_")[:80] or "step"
    return os.path.join(home, STARTS, sid, name) if sid and os.path.basename(sid) == sid and sid[:1] != "." else None


def keep_step_start(home: str, sid: str, step: object, folder: str) -> None:
    """Save what a check is about to run on, until the step's end reads it.

    That's the folder, its HEAD and its inputs now (neither for one git can't be asked about, or with no commit), read
    back by start_of. Raises OSError, and what read_head_commit and read_check_inputs raise.
    """
    p = start_path(home, sid, step)
    if p:
        sha = read_head_commit(folder) or ""
        was = read_check_inputs(folder) if sha else None
        os.makedirs(os.path.dirname(p), exist_ok=True)
        own.write_text(p, f"{folder}\n{sha}\n{json.dumps(was)}")


def clear_session_starts(home: str, sid: str) -> None:
    """Delete the step starts a session still keeps once it has ended, with their folder.

    They're of a step that was refused, or never came back. One its own step's end removes at the same moment
    (start_of) doesn't keep the others. Raises OSError.
    """
    at = os.path.dirname(start_path(home, sid, None) or "")
    if at and own.is_path_there(at):
        for name in own.list_folder(at):
            base.remove_if_there(os.path.join(at, name))
        os.rmdir(at)


def start_of(home: str, sid: str, step: object) -> tuple[str, str, Inputs | None] | None:
    """Read what a check started on and delete the record, or return None when its start wasn't seen.

    It gives what keep_step_start kept: (the folder, its HEAD or "", its inputs or None).
    """
    p = start_path(home, sid, step)
    try:
        with own.open_text(p or "") as fh:
            folder, sha, was = fh.read().split("\n", 2)
        os.remove(p or "")
        kept = json.loads(was)
    except (OSError, ValueError):
        return None
    return folder, sha, (bool(kept[0]), kept[1], list(kept[2])) if kept else None


def find_marked_check(command: str) -> str | None:
    """Return the ID of the check a shell command is marked as running, or None when it has no marker.

    The ID (`C2`) is read from `# SHABASH_CHECK=C2` ending the command, or `SHABASH_CHECK=C2 ` starting it. Nothing
    else of the command is read.
    """
    m = _AFTER.search(command) or _BEFORE.match(command)
    return m.group(1) if m else None


def _agents(events: list[logshapes.Event], check: str) -> bool:
    """Whether the thread these lines make is typed and its plan names this check as the agent's to run."""
    record = threadrecord.fold_events(events)
    return record["typed"] and any(c["id"] == check and c["whose"] == "agent" for c in record["checks"])


def commits_of(home: str, tid: str, check: str) -> int | None:
    """Count the commits in a task's log when its plan gives a check to the agent, else None.

    None, too, for a thread that isn't typed and for a log that can't be read. It's what "once between two commits" is
    counted by, for a marked run that leaves no line of its own (say_unrecorded).
    """
    try:
        events = threadlog.read_events(home, tid)
    except OSError:
        return None
    return sum(e["kind"] == "commit" for e in events) if _agents(events, check) else None


def _told(events: list[logshapes.Event], check: str) -> bool:
    """Whether the agent was already told that a check passed with uncommitted changes.

    It was when the log has such a result of the check since the thread's last commit.
    """
    for e in reversed(events):
        if e["kind"] == "commit":
            return False
        if e["kind"] == "result" and e.get("check") == check and e.get("passed") and e.get("dirty"):
            return True
    return False


def record_result(
    home: str,
    tid: str,
    check: str,
    passed: bool,
    sid: str,
    agent: str,
    folder: str,
    sha: str,
    was: Inputs | None,
    sub: str | None = None,
) -> str | None:
    """Record the result of a marked run of a check in its task's log, and return what to tell the agent.

    It writes the `result` line, then the thread's three files again from the log. passed is as the agent's hook said,
    in the chat sid, by agent (one of kinds.AGENTS; sub: its subagent that ran it, by Claude Code's ID), on the commit
    sha that folder (where the step ran) was on before and after it. The line says whether tracked files had
    uncommitted changes there just before it, and for a pass with such changes each uncommitted file it could read
    (was: read_check_inputs' answer at the step's start; find_tested_files). Nothing is written for a start git gave
    no answer to. A commit of the thread's whose line was missed is written first (commit_asks.made_good), so a run
    after it counts.

    The agent is told DIRTY, once between two commits, for a pass with uncommitted changes; else None. Never raises: a
    line that can't be written is said in errors.log, and the check reads as not run.
    """

    try:
        if (
            was is None
            or not flags.is_folder_ticked(folder, "check-run")
            or not _agents(threadlog.read_events(home, tid), check)
        ):
            return None
        # dirty by tracked files alone; a pass's files are its new ones too, which a commit may leave out
        dirty, files, new = was
        files = find_tested_files(folder, files, new) if passed and dirty and files is not None else None
        said: list[str] = []

        def make(log: int) -> logshapes.Event | None:
            events = threadlog.read_open_events(log)  # the log as it is while it's this writer's alone
            if not _agents(events, check):
                return None
            if passed and dirty and not _told(events, check):
                said.append(DIRTY.format(check=check))
            line: logshapes.Event = {
                "by": logshapes.name_agent(agent),
                "kind": "result",
                "check": check,
                "passed": passed,
            }
            return {**line, "sha": sha, "dirty": dirty, "sid": sid, "agent": sub, **({"files": files} if files else {})}

        commit_asks.made_good(home, tid)
        if threadlog.append_made(home, tid, make) is None:
            return None
        threadfiles.write_files(home, tid)
        return said[0] if said else None
    except (OSError, ValueError, subprocess.SubprocessError):
        base.log_failure(f"check_runs.record {tid}")
        return None


def _carries(c: records_task.Check, changed: Changed, still: list[tuple[str, bool]] | None) -> bool:
    """Whether a check's last pass, run on uncommitted changes, stands for the commit made from them.

    c is the check, and changed the commit: its repo's top, its parent, its files, and whether it may be carried to
    (never one that changes a submodule). The pass stands when it ran on that parent with uncommitted changes to
    exactly the files the commit changed, each is as it was then, and none is still uncommitted (still: git status's
    list after the commit), so the commit holds what the check ran on.

    A part of a file committed (`git add -p`) leaves it uncommitted; a file added since is one more.
    """
    top, parent, names, may = changed
    if not (may and c["passed"] and c["dirty"] and c["files"] and c["sha"] == parent) or still is None:
        return False
    if {f["id"] for f in c["files"]} != {name_id(n) for n in names} or {f for f, _ in still} & set(names):
        return False
    now = look_up_files(top, names)
    return now is not None and sorted(c["files"], key=lambda f: f["id"]) == sorted(now, key=lambda f: f["id"])


def carry_passes(home: str, tid: str | None, sha: str, changed: Changed | None) -> list[tuple[str, int]]:
    """Carry checks that passed on uncommitted changes over to the commit that holds those changes.

    It runs after the commit sha's line in typed thread tid's log: each agent check whose last result is a dirty pass
    that stands for it (_carries) gets a `result` line by Shabash, passed on sha, not dirty, carried_from that pass's
    line, so threadrecord.fold_events reads it done on the commit. Written only while that pass is still the check's
    last result, in one hold of the log's lock.

    It returns the checks whose last result is a dirty pass on this commit's parent that wasn't carried, (its ID, that
    result's line) each, which the agent is told once each to run again (RERUN): only at the commit the pass ran
    before, never one after another commit came between. Nothing for a commit no pass can be carried to (changed:
    None).

    Cost: one search of the log's bytes for a dirty result (threadlog.has_field, as keep_list tells a typed one), and
    only when there is one a fold, which gives both what's carried and what's told, and for a pass with files one git
    status and one lstat per file the commit changed. Never raises: what can't be read or written is said in
    errors.log, and the check reads as run again.
    """

    if changed is None or not tid:
        return []
    try:
        if not threadlog.has_field(home, tid, threadlog.DIRTY_LINE):
            return []  # no pass with uncommitted changes, ever: nothing to fold for
        checks = [
            c for c in threadrecord.fold_events(threadlog.read_events(home, tid))["checks"] if c["whose"] == "agent"
        ]
        could = [c for c in checks if c["state"] != "closed" and c["passed"] and c["dirty"] and c["sha"] == changed[1]]
        still = list_uncommitted_files(changed[0]) if any(c["files"] for c in could) else None
        left = []
        for c in could:
            if not _carries(c, changed, still):
                left.append((c["id"], c["n"]))
                continue

            def make(log: int, c: records_task.Check = c) -> logshapes.Event | None:
                now = {x["id"]: x["n"] for x in threadrecord.fold_events(threadlog.read_open_events(log))["checks"]}
                if c["n"] is None or now.get(c["id"]) != c["n"]:
                    return None  # a result came since: it's the last
                line: logshapes.Event = {"by": logshapes.SHABASH, "kind": "result", "check": c["id"], "passed": True}
                return {**line, "sha": sha, "dirty": False, "carried_from": c["n"]}

            threadlog.append_made(home, tid, make)
        return [(i, n) for i, n in left if n is not None]
    except (OSError, ValueError, subprocess.SubprocessError):
        base.log_failure(f"check_runs.carry {tid}")
        return []


def to_run(record: records_task.Record, ask: str) -> list[str]:
    """List the agent's checks of one ask that haven't passed since its last commit.

    They're given by ID, and their state is todo or rerun.
    """
    return [
        x["id"]
        for x in record["checks"]
        if x["ask"] == ask and x["whose"] == "agent" and x["state"] in ("todo", "rerun")
    ]
