"""A check's result, recorded when the agent runs it (docs/THREAD-RECORD.md step 3): the agent runs a check its thread's
plan names as its own with the check's ID in the command, `<command> # SHABASH_CHECK=C2`, and the hook that already
sees that shell step writes one `result` line in the thread's log: the check's ID, pass or fail (agents.ran: what the
agent's own hooks say of the step), the commit the folder was on, whether tracked files had uncommitted changes, the
chat and the agent. The check is matched by that ID and nothing else.

Never kept: the command, or anything it printed. Nothing is written for an ID the thread's plan doesn't have, a check
that is the person's or a teammate's, a thread that isn't typed, a folder that isn't ticked (git isn't asked there)
or has no commit, or a step whose hook doesn't say whether it passed.

A pass with uncommitted changes to tracked files (dirty) also keeps each uncommitted file the check could have read,
as `git status` lists it just before the step (inputs), new ones included (but what .gitignore ignores): a hash of its
path from the repo's top (name_id; the log never holds a path in clear), with its size and last-changed time (ctime)
by lstat, opening none (Robin, 27 Nov). A new file the step itself made, changed or deleted is what it wrote (a
test's cache, its own log), never what it read (tested), so a commit that leaves it out still holds what the check ran
on. At the commit the pass ran before, a pass that stands for it is carried there (carry): a `result` line by Shabash
on the commit, so the step reads done without the run again; one that can't be is told once, at that commit (carry's
answer).

The commit a result is held against is the one the check ran on: the folder's HEAD and its uncommitted files are read
before the step (started, by the hook before a tool runs), HEAD again after it, and a step during which it changed
records nothing. Whenever a marked run of the agent's own check is seen and nothing is recorded for a reason the agent
can act on (WHY), it is told so in one line (unrecorded), once a check and reason between two commits.

Imports only what the hooks carry, so they carry a copy (plugin/hooks/check_runs.py, mac/build.sh)."""

from __future__ import annotations

import hashlib, json, os, re

import base, commit_asks, own, threadfiles, threadlog, threadrecord

TYPE_CHECKING = False  # never true when it runs: the hooks carry this file and load no typing
if TYPE_CHECKING:
    from typing import Optional, Tuple
    from commit_asks import Changed

    Inputs = Tuple[bool, Optional[list[threadlog.Seen]], list[str]]  # inputs' answer

# the marker: after the command as a comment, so an allow rule the person has for the command still matches (Claude
# Code refuses the assignment form without asking: tools/hook_probe.py, docs/SETTINGS.md §4.9); the assignment is read too
_AFTER = re.compile(r"(?:^|\s)#[ \t]*SHABASH_CHECK=(C[0-9]+)\s*\Z")
_BEFORE = re.compile(r"\s*SHABASH_CHECK=(C[0-9]+)[ \t]+\S")
# how the agent is told to run a check so its result is kept, where a step has it run its thread's checks (the /test
# and /pr commands, thread_cmd.RAN): the marker, after the command
MARK = 'Run each check of yours with " # SHABASH_CHECK=<its ID>" after its command, so its result is kept.'
MARK_ONE = 'run it with " # SHABASH_CHECK={}" after its command'  # one check's, by its ID (srv_launch.test_run_prompt)
DIRTY = "{check} passed with uncommitted changes: it counts for a commit of exactly these changes; else run it again."
RERUN = "{check} passed before this commit, but the commit isn't exactly what it tested: run it again."
# why a marked run of the agent's own check left no result, each as what the agent is told to do about it
WHY = {
    "joined": "run it on its own, without a pipe or ;, so its exit code is the check's.",  # cmdwords.chained
    "two": "its step has two markers. Run each check in a step of its own.",
    "background": "it ran in the background. Run it in the foreground.",  # agents.unsaid
    "unsaid": "its exit code wasn't given. Run it on its own, as a command that exits 0 only when it passes.",
    "moved": "the folder's commit changed while it ran. Run it again.",
    "unseen": "Shabash didn't see it start. Run it again.",
}
STARTS = "check-starts"  # each marked step's folder, HEAD and inputs before it, by chat, till the step's end reads it


def unrecorded(check: str, why: str) -> str:
    """What the agent is told of a marked run that left no result: the check, and for why (one of WHY) what to do."""
    return f"{check} not recorded: {WHY[why]}"


def name_id(name: str) -> str:
    """A file's ID as a dirty pass keeps it: the first 16 hex digits of the sha256 of its path from the repo's top,
    so the log never holds a path in clear. It isn't a secret: a short path's hash can be found by guessing the path,
    and the log never leaves the Mac. One hash among 2^64, so two files of a change never share one; clashcheck.
    file_id is the same rule for a path."""
    return hashlib.sha256(name.encode("utf-8", "surrogateescape")).hexdigest()[:16]


def seen(top: str, names: list[str]) -> list[threadlog.Seen] | None:
    """Each file of names (paths from the repo's top) as it is now, looked up by name (a link's own, never what it
    points to), opening none: its name_id, its size and its last-changed time (ctime, in ns: the time no tool can
    set back, as `touch -r`, `cp -p` or `rsync -t` set back mtime, and which a `chmod` moves too); a file that isn't
    there (the change deletes it) is its ID alone. Recorded as one look at the repo's folder, naming no file.

    None, so no commit is shown to hold what a check read: when one is a folder (a submodule, a repo inside the
    repo), whose size and time don't say what's in it; and when one can't be looked up, said in errors.log by the
    error's kind alone, never its message or traceback, which hold the path."""
    import stat
    import reads

    place = reads.at(top, "check-run")
    out: list[threadlog.Seen] = []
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
    """The top of folder's repo, as git names it; None where git gave no answer. Raises what reads.run_captured
    raises."""
    import flags, reads

    argv = [flags.program("git"), "-C", folder, "rev-parse", "--show-toplevel"]
    r = reads.run_captured(argv, "check-run", timeout=3)
    return None if r.returncode else r.stdout.strip()


def inputs(folder: str) -> Inputs | None:
    """What a check run in folder could read that its commit doesn't hold, just before the step: (whether tracked
    files have uncommitted changes (dirty), for dirty each uncommitted file as seen keeps it (None where seen can't
    say; else []), the name_id of each of those git doesn't track); None where git gave no answer. Raises what
    reads.run_captured raises."""
    changed = uncommitted(folder)
    if changed is None:
        return None
    if not any(tracked for _, tracked in changed):
        return False, [], []
    top = top_of(folder)
    files = seen(top, [f for f, _ in changed]) if top else None
    return True, files, [name_id(f) for f, tracked in changed if not tracked]


def tested(folder: str, was: list[threadlog.Seen], new: list[str]) -> list[threadlog.Seen] | None:
    """Of was (the files inputs kept just before a step; new: the IDs of those git didn't track), what the check
    read, now the step has ended: each as it was then, but a new file the step changed or deleted, which is what it
    wrote (a test's cache, rewritten), never what it read. A new file the step made isn't in was at all. A tracked
    file it changed stays as it was before, which the commit then can't hold, so the pass is never carried to it.
    None where git or seen can't say."""
    ids = set(new)
    if not ids:
        return was
    now, top = uncommitted(folder), top_of(folder)
    if now is None or top is None:
        return None
    after = seen(top, [f for f, tracked in now if not tracked and name_id(f) in ids])
    if after is None:
        return None
    kept = {f["id"] for f in after if f in was}  # each new one left as it was
    return [f for f in was if f["id"] not in ids or f["id"] in kept]


def uncommitted(folder: str) -> list[tuple[str, bool]] | None:
    """The files with uncommitted changes in folder's repo, (its path from the repo's top, whether git tracks it)
    each, as `git status --porcelain -z --untracked-files=all` lists them: a rename by its new name, every new file
    but those .gitignore ignores, each on its own. None where git gave no answer. Raises what reads.run_captured
    raises."""
    import flags, reads

    argv = [flags.program("git"), "-C", folder, "status", "--porcelain", "-z", "--untracked-files=all"]
    r = reads.run_captured(argv, "check-run", timeout=3)
    if r.returncode:
        return None
    out, parts = [], iter(r.stdout.split("\0"))
    for entry in parts:
        if len(entry) > 3:
            out.append((entry[3:], entry[:2] != "??"))
            if entry[0] in "RC":
                next(parts, None)  # a rename's or copy's old name
    return out


def markers(command: str) -> int:
    """How many check markers a command holds, wherever they are: more than one records nothing (WHY's `two`)."""
    return command.count("SHABASH_CHECK=")


def head(folder: str | None) -> str | None:
    """The commit folder is on, as git names it whole; None where git may not be asked (a folder that isn't ticked)
    or has no answer (no repo, no commit yet). Raises what reads.run_captured raises."""
    import flags, reads

    if not flags.ticked(folder, "check-run"):
        return None
    argv = [flags.program("git"), "-C", str(folder), "rev-parse", "-q", "--verify", "HEAD^{commit}"]
    r = reads.run_captured(argv, "check-run", timeout=3)
    return None if r.returncode else r.stdout.strip()


def _start(home: str, sid: str, step: object) -> str | None:
    """Where a marked step's start is kept: by its chat and the agent's own ID for the step, each only as a file's
    name can be; None for a chat with no ID."""
    name = "".join(c for c in str(step or "") if c.isalnum() or c in "-_")[:80] or "step"
    return os.path.join(home, STARTS, sid, name) if sid and os.path.basename(sid) == sid and sid[:1] != "." else None


def started(home: str, sid: str, step: object, folder: str) -> None:
    """A marked step is about to run in folder: the folder, its HEAD and its inputs now (neither for one git can't
    be asked about, or with no commit), kept until the step's end reads it (start_of). Raises OSError, and what head
    and inputs raise."""
    p = _start(home, sid, step)
    if p:
        sha = head(folder) or ""
        was = inputs(folder) if sha else None
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with own.open(p, "w") as fh:
            fh.write(f"{folder}\n{sha}\n{json.dumps(was)}")


def ended(home: str, sid: str) -> None:
    """A chat ended: the starts it still keeps (a step that was refused, or never came back) are taken out, with
    their folder. Raises OSError."""
    at = os.path.dirname(_start(home, sid, None) or "")
    if at and own.exists(at):
        for name in own.listdir(at):
            os.remove(os.path.join(at, name))
        os.rmdir(at)


def start_of(home: str, sid: str, step: object) -> tuple[str, str, Inputs | None] | None:
    """(the folder, its HEAD or "", its inputs or None) a marked step started with (started), read once and taken
    out; None for a step whose start wasn't seen."""
    p = _start(home, sid, step)
    try:
        with own.open_text(p or "") as fh:
            folder, sha, was = fh.read().split("\n", 2)
        os.remove(p or "")
        kept = json.loads(was)
    except (OSError, ValueError):
        return None
    return folder, sha, (bool(kept[0]), kept[1], list(kept[2])) if kept else None


def marked(command: str) -> str | None:
    """The ID of the check a shell command is marked as a run of (`C2`), or None: from `# SHABASH_CHECK=C2` ending
    the command, or `SHABASH_CHECK=C2 ` starting it. Nothing else of the command is read."""
    m = _AFTER.search(command) or _BEFORE.match(command)
    return m.group(1) if m else None


def _agents(events: list[threadlog.Event], check: str) -> bool:
    """Whether the thread these lines make is typed and its plan names this check as the agent's to run."""
    record = threadrecord.fold(events)
    return record["typed"] and any(c["id"] == check and c["whose"] == "agent" for c in record["checks"])


def commits_of(home: str, tid: str, check: str) -> int | None:
    """How many commit lines thread tid's log holds, when the thread is typed and its plan names check as the
    agent's; None otherwise, and for a log that can't be read. What "once between two commits" is counted by, for a
    marked run that leaves no line of its own (unrecorded)."""
    try:
        events = threadlog.read(home, tid)
    except OSError:
        return None
    return sum(e["kind"] == "commit" for e in events) if _agents(events, check) else None


def _told(events: list[threadlog.Event], check: str) -> bool:
    """Whether the agent was told already that this check passed with uncommitted changes: the log has such a result
    of it since the thread's last commit."""
    for e in reversed(events):
        if e["kind"] == "commit":
            return False
        if e["kind"] == "result" and e.get("check") == check and e.get("passed") and e.get("dirty"):
            return True
    return False


def record(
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
    """The `result` line of a marked run of check in thread tid, and the thread's three files written again from the
    log: passed as the agent's hook said, in the chat sid, by agent (one of kinds.AGENTS; sub: its subagent that ran
    it, by Claude Code's ID), on the commit sha that folder (where the step ran) was on before and after it, with
    whether tracked files had uncommitted changes there just before it, and for a pass with such changes each
    uncommitted file it could read (was: inputs' answer at the step's start; tested), none for a start git gave no
    answer to. A commit of the thread's whose line was missed is written first
    (commit_asks.made_good), so a run after it counts. -> what the agent is told: DIRTY, once between two commits,
    for a pass with uncommitted changes; else None. Never raises: a line that can't be written is said in errors.log,
    and the check reads as not run."""
    import flags, subprocess

    try:
        if was is None or not flags.ticked(folder, "check-run") or not _agents(threadlog.read(home, tid), check):
            return None
        # dirty by tracked files alone; a pass's files are its new ones too, which a commit may leave out
        dirty, files, new = was
        files = tested(folder, files, new) if passed and dirty and files is not None else None
        said: list[str] = []

        def make(log: int) -> threadlog.Event | None:
            events = threadlog.events(log)  # the log as it is while it's this writer's alone
            if not _agents(events, check):
                return None
            if passed and dirty and not _told(events, check):
                said.append(DIRTY.format(check=check))
            line: threadlog.Event = {"by": threadlog.agent(agent), "kind": "result", "check": check, "passed": passed}
            return {**line, "sha": sha, "dirty": dirty, "sid": sid, "agent": sub, **({"files": files} if files else {})}

        commit_asks.made_good(home, tid)
        if threadlog.append_made(home, tid, make) is None:
            return None
        threadfiles.write(home, tid)
        return said[0] if said else None
    except (OSError, ValueError, subprocess.SubprocessError):
        base.log_failure(f"check_runs.record {tid}")
        return None


def _carries(c: threadrecord.Check, changed: Changed, still: list[tuple[str, bool]] | None) -> bool:
    """Whether check c's last result, a pass, stands for the commit that changed (its repo's top, its parent, its
    files; never one that changes a submodule): it ran on that parent with uncommitted changes to exactly the files the commit changed, each is as it was
    then, and none is still uncommitted (still: git status's list after the commit), so the commit holds what the
    check ran on. A part of a file committed (`git add -p`) leaves it uncommitted; a file added since is one more."""
    top, parent, names, may = changed
    if not (may and c["passed"] and c["dirty"] and c["files"] and c["sha"] == parent) or still is None:
        return False
    if {f["id"] for f in c["files"]} != {name_id(n) for n in names} or {f for f, _ in still} & set(names):
        return False
    now = seen(top, names)
    return now is not None and sorted(c["files"], key=lambda f: f["id"]) == sorted(now, key=lambda f: f["id"])


def carry(home: str, tid: str | None, sha: str, changed: Changed | None) -> list[tuple[str, int]]:
    """After the commit sha's line in typed thread tid's log: each agent check whose last result is a dirty pass that
    stands for it (_carries) gets a `result` line by Shabash, passed on sha, not dirty, carried_from that pass's line,
    so fold reads it done on the commit. Written only while that pass is still the check's last result, in one hold
    of the log's lock. -> the checks whose last result is a dirty pass on this commit's parent that wasn't carried,
    (its ID, that result's line) each, which the agent is told once each to run again (RERUN): only at the commit
    the pass ran before, never one after another commit came between. Nothing for a commit no pass can be carried to
    (changed: None). Cost: one search of the log's bytes for a dirty result (threadlog.holds, as keep_list tells a
    typed one), and only when there is one a fold, which gives both what's carried and what's told, and for a pass
    with files one git status and one lstat per file the commit changed. Never raises: what can't be read or written is said in errors.log, and the check reads as
    run again."""
    import subprocess

    if changed is None or not tid:
        return []
    try:
        if not threadlog.holds(home, tid, threadlog.DIRTY_LINE):
            return []  # no pass with uncommitted changes, ever: nothing to fold for
        checks = [c for c in threadrecord.fold(threadlog.read(home, tid))["checks"] if c["whose"] == "agent"]
        could = [c for c in checks if c["state"] != "closed" and c["passed"] and c["dirty"] and c["sha"] == changed[1]]
        still = uncommitted(changed[0]) if any(c["files"] for c in could) else None
        left = []
        for c in could:
            if not _carries(c, changed, still):
                left.append((c["id"], c["n"]))
                continue

            def make(log: int, c: threadrecord.Check = c) -> threadlog.Event | None:
                now = {x["id"]: x["n"] for x in threadrecord.fold(threadlog.events(log))["checks"]}
                if c["n"] is None or now.get(c["id"]) != c["n"]:
                    return None  # a result came since: it's the last
                line: threadlog.Event = {"by": threadlog.SHABASH, "kind": "result", "check": c["id"], "passed": True}
                return {**line, "sha": sha, "dirty": False, "carried_from": c["n"]}

            threadlog.append_made(home, tid, make)
        return [(i, n) for i, n in left if n is not None]
    except (OSError, ValueError, subprocess.SubprocessError):
        base.log_failure(f"check_runs.carry {tid}")
        return []
