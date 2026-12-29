"""Find the background work a Claude Code session started and hasn't heard back from.

It's read from the session's transcript.

Shared by the engine (chatjobs.background_jobs, which caches the read per file) and the Stop hook (open_jobs: nothing is
sent while a job runs; list_detached_commands: the commands it asks Claude to stop once its list is done).

Imports nothing outside the standard library but reads.py (what it reads, recorded), own.py (its own keep file),
base.py (its JSON readers), flags.py (whether Claude Code's history is on) and shellread.py (what a command line
runs): the hook carries a copy of each (mac/build.sh).
"""

from __future__ import annotations
import collections, hashlib, heapq, os
import base, json, re, reads
import flags, own, shellread

TYPE_CHECKING = False  # true only for a type checker
if TYPE_CHECKING:
    from typing import Callable, Iterable, Iterator, Mapping, Sequence
    from records_files import JobEvent, JobsState, TranscriptJobs

# ---------- Background work a session started and hasn't heard back from ----------
# A Bash command run in the background, an agent started in the background, a workflow or a Monitor watch keeps working
# after Claude's reply has ended: Claude Code records it in the tool's result, and says when it's over in a
# <task-notification> it hands Claude, or in TaskStop's result. Between the two the chat looks finished to the hooks
# (Stop), and Done must never close a chat whose job is still running. Starts and stops are read
# from the fields Claude Code itself writes beside a tool's result (toolUseResult), never from the result's text: a
# file read, a diff or a log that quotes "Command running in background with ID: ..." starts nothing.
NOTICE_RE = re.compile(r"<task-notification>(.*?)</task-notification>", re.S)
NOTICE_ID = re.compile(r"<task-id>([^<]+)</task-id>")
NOTICE_STATUS = re.compile(r"<status>([^<]*)</status>")
NOTICE_CALL = re.compile(r"<tool-use-id>([^<]+)</tool-use-id>")
NOTICE_SUMMARY = re.compile(r"<summary>(.*?)</summary>", re.S)
EXIT_0 = re.compile(r"\(exit code 0\)\s*$")  # how a notice's summary ends for a command that exited 0
# a notice's status that says the job is still going; any other status ends it. Seen in real transcripts:
# completed and failed; killed and stopped also end it. None still-running was seen; "running" is kept as one so a
# progress notice, if Claude Code sends one, doesn't end a job early
JOB_STILL_RUNNING = frozenset({"running"})
NOTICE_ORIGIN = "task-notification"  # how Claude Code marks a message it wrote to hand Claude a notice
# Claude Code queues each notice the moment its job ends, as {"type": "queue-operation", "operation": "enqueue",
# "content": "<task-notification>..."}, and hands it over later, or never: a notice only enqueued, with the dequeue
# after it handing over another message, would leave its job running for the rest of the session. The enqueue is the
# end, whatever happens to delivery
QUEUED_NOTICE = ("queue-operation", "enqueue", "<task-notification>")


# the keys of a tool's result that can start or stop a job (job_change): an agent started in the background by its
# isAsync, not its agentId, which an agent's own transcript writes on every line, so it would match every line of a
# chat's agents
RESULT_KEYS = (b'"backgroundTaskId"', b'"isAsync"', b'"resumedAgentId"', b'"task_id"', b'"taskId"')
# the name each transcript's read is kept under in a chat's keep file: a new one when what's kept changes shape, so an
# old file's events, where an agent's start was a kind of its own, are read again
KEPT = "chat-jobs"


def lines_with(raw: bytes, marks: Sequence[bytes]) -> list[bytes]:
    """Return the lines of a transcript that hold any of the given marks, in order.

    Found by _spans.
    """
    return [raw[s:e] for s, e, _ in _spans(raw, marks)]


def _spans(raw: bytes, marks: Sequence[bytes], start: int = 0) -> list[tuple[int, int, int]]:
    """Find where each line holding any of the given marks starts and ends, and which marks it holds.

    Each is (where it starts, where it ends, which marks it holds: bit n for marks[n]), in order. They're found by
    searching for each mark (bytes.find; a regex of the marks together was five times slower on 626 MB), so the rest
    is never split, copied or parsed: a caller copies only the lines it keeps, never the whole transcript.

    Only lines that end: one still being written is left. start: where a line starts (0, or just
    past a newline): only the lines from there on.
    """
    end = raw.rfind(b"\n") + 1
    found: dict[tuple[int, int], int] = {}
    for n, mark in enumerate(marks):
        i = raw.find(mark, start, end)
        while i != -1:
            s, e = raw.rfind(b"\n", 0, i) + 1, raw.find(b"\n", i, end)
            e = end if e == -1 else e
            found[(s, e)] = found.get((s, e), 0) | 1 << n
            i = raw.find(mark, e, end)
    return [(s, e, bits) for (s, e), bits in sorted(found.items())]


# what a line that can start or end a job holds: a notice (read_task_notices), or a tool's result (job_change reads only
# toolUseResult) holding one of RESULT_KEYS; bits 0 and 1 of a _spans search that starts with them
JOB_MARKS = (b"<task-notification>", b'"toolUseResult"')


def _is_job(raw: bytes, s: int, e: int, bits: int) -> bool:
    """Whether a line of a transcript can start or end a background job.

    The line is raw's from s to e, found by _spans holding marks bits of JOB_MARKS (in that order). Its RESULT_KEYS
    are looked for in raw itself, so a line that can't is never copied.
    """
    return bool(bits & 1) or bool(bits & 2) and any(raw.find(k, s, e) != -1 for k in RESULT_KEYS)


def job_lines(raw: bytes) -> list[bytes]:
    """Return the lines of a transcript that can start or end a background job, in order.

    _is_job decides.
    """
    return [raw[s:e] for s, e, bits in _spans(raw, JOB_MARKS) if _is_job(raw, s, e, bits)]


def read_task_notices(r: Mapping[str, object]) -> str:
    """Return the text of the task notices a transcript record hands Claude, or an empty string.

    That's a user message Claude Code wrote for one (its own turn after the reply ended), or one it slipped in
    mid-turn (a queued command), each marked as a notice by Claude Code, or a notice Claude Code queued when its job
    ended (QUEUED_NOTICE), handed over or not.

    A notice queued and then handed over ends its job twice, which changes nothing (apply_events). Never Claude's own
    words, a tool's output or a person's prompt that quotes one. The queue's record carries no mark of who wrote it,
    so a prompt typed mid-turn that starts with a pasted notice of a running job would end that job: the only case
    read from the text, and it needs the job's own id.
    """
    m, origin, a, c = r.get("message"), r.get("origin"), r.get("attachment"), r.get("content")
    kind, op, starts = QUEUED_NOTICE
    if r.get("type") == kind and r.get("operation") == op:
        return c if isinstance(c, str) and c.startswith(starts) else ""
    if r.get("type") == "user" and isinstance(origin, dict) and origin.get("kind") == NOTICE_ORIGIN:
        x = m.get("content") if isinstance(m, dict) else None
        return x if isinstance(x, str) else ""
    if r.get("type") == "attachment" and isinstance(a, dict) and a.get("type") == "queued_command":
        o = a.get("origin")
        said = a.get("commandMode") == NOTICE_ORIGIN or (isinstance(o, dict) and o.get("kind") == NOTICE_ORIGIN)
        p = a.get("prompt")
        return p if said and isinstance(p, str) else ""
    return ""


def notice_ends(notices: str) -> list[tuple[str, str, bool]]:
    """List each job the notices in a text say is over, with its tool call and whether it exited 0.

    Each is (job ID, the tool call's ID or "" when the notice names none, exited 0). The text is read_task_notices'
    (the notices Claude Code itself writes). A notice whose status says the job still runs (JOB_STILL_RUNNING) ends
    nothing. Only "completed" with a summary ending "(exit code 0)" exited 0: Claude Code also says completed for a
    grep's exit 1 (seen 82 times in 150 of this Mac's transcripts).
    """
    out: list[tuple[str, str, bool]] = []
    for block in NOTICE_RE.findall(notices):
        jid, status = NOTICE_ID.search(block), NOTICE_STATUS.search(block)
        said = status.group(1).strip().lower() if status else ""
        if not jid or not status or said in JOB_STILL_RUNNING:
            continue
        call, summary = NOTICE_CALL.search(block), NOTICE_SUMMARY.search(block)
        passed = said == "completed" and summary is not None and bool(EXIT_0.search(summary.group(1)))
        out.append((jid.group(1).strip(), call.group(1).strip() if call else "", passed))
    return out


def job_change(r: Mapping[str, object]) -> tuple[str, str] | None:
    """Say whether a transcript record started or stopped a background job, and which, or None.

    It's ("start", id) or ("stop", id) when the record is a tool's result that did, from the fields Claude Code writes
    beside it: a Bash command's backgroundTaskId (run in the background, or moved there at its timeout), an agent
    started in the background (agentId, isAsync), one resumed by a message (resumedAgentId), a workflow or a Monitor
    watch (taskId), or TaskStop's task_id.

    Each only with the fields Claude Code's own tool writes beside it (Bash's stdout and interrupted, the agent's and
    workflow's status "async_launched" and the workflow's taskType, the Monitor's persistent and timeoutMs, the
    resume's success, TaskStop's task_type), so another tool's result stored with one of those keys (an MCP server's,
    say) counts for nothing. A Monitor sends a notice for each event it sees and has no end of its own but its expiry
    notice: its first notice ends it here, as the safe side (Claude is woken by that notice anyway, and a watch read
    as running after its script exited would hold Done back).
    """
    tr = r.get("toolUseResult")
    if r.get("type") != "user" or not isinstance(tr, dict):
        return None

    def text(k: str) -> str | None:
        v = tr.get(k)
        return v if isinstance(v, str) and v else None

    if (b := text("backgroundTaskId")) and "stdout" in tr and "interrupted" in tr:
        return "start", b
    if (a := text("agentId")) and tr.get("isAsync") is True and tr.get("status") == "async_launched":
        return "start", a
    t = text("taskId")
    if t and isinstance(tr.get("taskType"), str) and tr.get("status") == "async_launched":
        return "start", t  # a workflow: its row pulses while its Claude runs one
    if t and isinstance(tr.get("persistent"), bool) and "timeoutMs" in tr:
        return "start", t  # a Monitor watch
    if (ra := text("resumedAgentId")) and tr.get("success") is True:
        return "start", ra
    if (s := text("task_id")) and "task_type" in tr:
        return "stop", s
    return None


def read_json_records(lines: Iterable[str | bytes]) -> Iterator[dict[str, object]]:
    """Give each line that reads as a JSON object, in the order given, skipping the rest.

    The lines are a transcript's records, or any JSON-lines file's (base.json_object, which takes bytes lines too).

    A line cut off or still being written is skipped.
    """
    return (d for d in map(base.json_object, lines) if d is not None)


def events_of(r: Mapping[str, object]) -> list[JobEvent]:
    """List what one transcript record says of background jobs: started, stopped or ended.

    Each is [kind, job id, its time]: "start", "stop" (TaskStop), or "ended" (a notice saying it's over).

    [] for the rest: small enough to keep per file (keep_events), never the record itself.
    """
    at = base.maybe_text(r.get("timestamp"))
    ch = job_change(r)
    out: list[JobEvent] = [[ch[0], ch[1], at]] if ch else []
    for block in NOTICE_RE.findall(read_task_notices(r)):
        jid, status = NOTICE_ID.search(block), NOTICE_STATUS.search(block)
        if jid and (status.group(1) if status else "").strip().lower() not in JOB_STILL_RUNNING:
            out.append(["ended", jid.group(1).strip(), at])
    return out


def apply_events(evs: Iterable[Sequence[str | None]], st: JobsState) -> None:
    """Add job events to a running state, in order: each job started, stopped or noticed as over.

    The state is st. A job started again is running again.

    An event without its job's id names no job (keep_events always writes one).
    """
    for kind, jid, at in evs:
        if jid is None:
            continue
        if kind == "start":
            st["started"][jid] = at
            st["over"].discard(jid)
        else:
            st["over"].add(jid)
            if kind == "ended":
                st["noticed"] = max(st["noticed"] or "", at or "") or None


def _chat(path: str, why: str) -> reads.at:
    """A chat's transcript's folder: each transcript read is named on its line."""

    return reads.at(os.path.dirname(path), why)


def new_state() -> JobsState:
    """What a transcript says of its jobs before any of it is read."""
    return {"started": {}, "over": set(), "noticed": None}


def open_jobs(path: str, keep: str | None = None, since: str = "") -> list[str]:
    """List the background jobs a session started and hasn't seen end, oldest first.

    They're the jobs' ids; [] when its transcript can't be read.

    The chat's agents count as the chat: Claude Code keeps each agent's transcript in <chat>/subagents/, and a command
    an agent ran past its time limit is moved to the background there, never named in the chat's own file until it
    ends, so a job an agent left running after the chat stopped is seen only there. Every file's events are taken in
    time order, since a job one file starts can end in another (TaskStop in the chat, or its notice reaching it).
    keep: a file of Shabash's where each transcript's events are kept by its version (time, size, inode), so a Stop
    reads only the files that changed (one chat's 137 agents held 626 MB; a finished agent's file never
    changes, and can still name a job that runs). since: a transcript's stamp (UTC); a job started before it ended
    with the process that ran it.
    """
    files = per_file(path, keep, KEPT, _what_started)
    if files is None:
        return []  # no transcript there: nothing known to be running
    st = in_order(f["jobs"] for _, f in files)
    return [j for j, at in st["started"].items() if j not in st["over"] and (at or "") >= since]


def per_file(
    path: str, keep: str | None, kind: str, read: Callable[[bytes, TranscriptJobs | None], TranscriptJobs]
) -> list[tuple[str, TranscriptJobs]] | None:
    """Read a session's transcript and each of its agents', reusing the kept answer for unchanged files.

    It gives [(transcript, read(its bytes, its last read kept))] for the chat's transcript, then each of its agents'
    (agent_files); None when the chat's can't be read, and an agent's gone since it was listed is left out.

    Keep: a file of Shabash's where each answer is kept under kind by its transcript's version (time, size, inode), so
    only the files that changed are read again, and read gets the changed file's last answer to go on from
    (_what_started).
    """
    chat = _chat(path, "chat-tracking")  # a chat's transcript and its agents', recorded by its folder
    every = _kept(keep)
    got_kept = every.get(kind)
    kept: dict[str, object] = got_kept if isinstance(got_kept, dict) else {}
    now: dict[str, list[object]] = {}
    out: list[tuple[str, TranscriptJobs]] = []
    for p in [path, *agent_files(chat, path)]:
        try:
            s = chat.stat(p)
            version = [s.st_mtime_ns, s.st_size, s.st_ino]
            hit = kept.get(p)
            pair: list[object] = hit if isinstance(hit, list) and len(hit) == 2 else [None, None]
            was = _kept_read(pair[1])
            if was is not None and pair[0] == version:
                got = was
            else:
                with chat.open_bytes(p) as fh:
                    got = read(fh.read(), was)
        except OSError:
            if p == path:
                return None
            continue  # an agent's, gone since it was listed: nothing of it to count
        now[p] = [version, got]
        out.append((p, got))
    if keep and now != kept:
        _save(keep, {kind: now})  # only what's read now: a read kept under an older name (KEPT before) goes
    return out


def find_subagents_folder(path: str) -> str:
    """Return the folder Claude Code keeps a session's agents' transcripts in.

    It's beside the chat's own (<chat>/subagents/), each agent's named agent-<agent_id>.jsonl.
    """

    return os.path.join(os.path.splitext(path)[0], "subagents")


def agent_files(chat: reads.at, path: str) -> list[str]:
    """List the transcripts of a session's agents, by name.

    Claude Code keeps them in <chat>/subagents/. [] when it has none, or with Claude Code's history off: the yes to
    its hooks covers the chat's own transcript, not these.

    Chat: the chat's transcript's folder (_chat), which these are below.
    """

    if not flags.claude_on():
        return []
    agents = find_subagents_folder(path)
    try:
        names = sorted(n for n in chat.listdir(agents) if n.endswith(".jsonl") and not n.startswith("."))
    except OSError:  # no agents in this chat: the usual case
        return []
    return [os.path.join(agents, n) for n in names]


def in_order(files: Iterable[Sequence[JobEvent]]) -> JobsState:
    """Combine several transcripts' job events, in time order, into one state of which jobs run.

    The events are keep_events', and the state has new_state's shape. Time order matters since a job one file starts
    can end in another.

    Each file's events are already in its own order.
    """

    st = new_state()
    apply_events((e[1:] for e in heapq.merge(*files, key=lambda e: e[0] or "")), st)
    return st


def keep_events(raw: bytes, at: str = "") -> list[JobEvent]:
    """List a transcript's job events in its own order, with the time each was written.

    Each is [order time, kind, id, time]: a record with no stamp takes the one before it for its order (at: the last
    time before raw).

    Only lines that end count: one still being written is read next time.
    """
    return events_in(job_lines(raw), at)


def events_in(lines: Iterable[bytes], at: str = "") -> list[JobEvent]:
    """List the job events in transcript lines already picked out.

    It's keep_events for those lines.
    """
    return _events_at(lines, at)[0]


def _events_at(lines: Iterable[bytes], at: str = "") -> tuple[list[JobEvent], str]:
    """List the job events in transcript lines, with the last time those lines gave.

    The events are events_in's. The time (at when the lines gave none) is where the lines after them go on from.
    """
    out: list[JobEvent] = []
    for r in read_json_records(lines):
        t = r.get("timestamp")
        at = t if isinstance(t, str) else at
        out += [[at, *e] for e in events_of(r)]
    return out, at


def _kept_read(v: object) -> TranscriptJobs | None:
    """Return one transcript's kept read, or None when it isn't in the shape this code writes.

    The shape is TranscriptJobs', and a file an older build wrote, or one cut off, isn't in it: that transcript is
    then read again.
    """
    jobs, det = base.find_value_at(v, "jobs"), base.find_value_at(v, "detached")
    end, digest, at = base.find_value_at(v, "end"), base.find_value_at(v, "sum"), base.find_value_at(v, "at")
    if not isinstance(jobs, list) or not isinstance(det, list):
        return None
    if not isinstance(end, int) or isinstance(end, bool) or not isinstance(digest, str) or not isinstance(at, str):
        return None  # kept before a read said where it ended: read whole once more
    events = [
        e for e in jobs if isinstance(e, list) and len(e) == 4 and all(x is None or isinstance(x, str) for x in e)
    ]
    if len(events) != len(jobs) or not all(isinstance(i, str) for i in det):
        return None
    return {"jobs": events, "detached": [i for i in det if isinstance(i, str)], "end": end, "sum": digest, "at": at}


def _kept(keep: str | None) -> dict[str, object]:
    """Return what a session's keep file holds, empty when there's none or it doesn't read.

    It's {kind: {transcript: [version, its read]}}, as per_file saves it.
    """
    if not keep:
        return {}

    return own.read_dict(keep) or {}  # in the data folder; not written yet, or cut off: every file is read again


def _save(keep: str, now: dict[str, dict[str, list[object]]]) -> None:
    """Write a session's keep file whole, leaving the old one when the write fails.

    It's a temp file, then renamed, so a reader never sees half of it. After a write that fails, the next Stop reads
    the changed files again.
    """

    try:
        os.makedirs(os.path.dirname(keep), exist_ok=True)
        own.replace_through_temp(keep, json.dumps(now), 0o666)  # a temp file of its own: two Stops never share one
    except OSError:  # the answer stands; only the next Stop's read is longer
        base.log_failure("bgjobs: keeping what was read")


# ---------- Shell commands that leave something running after they return ----------
# A command backgrounded inside the shell (`&`, nohup, a detached container) outlives the tool call, and Claude Code
# records no job for it: the transcript says only that it was run, never that it ended. The closed set of ways a
# command detaches, matched in the command Claude itself wrote; whether it's still up is Claude's to check in its chat,
# never Shabash's (AGENTS.md rule 1: Shabash doesn't look at the Mac's processes). A `cmd &` the same shell then waits
# for (`a & b & wait`, two checks run side by side) has ended by the time the command returns: _leaves_a_job.
DETACH_RE = re.compile(
    r"\b(?:nohup|disown|setsid)\b"
    r"|\bscreen\s+-\w*d|\btmux\s+new(?:-session)?\b[^\n;|]*\s-d\b"
    r"|\bdocker(?:-compose|\s+compose)?\s+(?:run|up)\b[^\n;|]*\s(?:-d\b|--detach\b|-\w*d\w*\b)"
    r"|\bdocker\s+start\b|\bssh(?=\s)[^\n;|]*\s-\w*f\w*\b"
    r"|\blaunchctl\s+(?:load|bootstrap|submit)\b|\bcrontab\s+(?!-l\b)\S|\bbrew\s+services\s+(?:start|run)\b"
    r"|\bsimctl\s+boot\b"
)
JOB_RE = re.compile(r"(?<![&>|<\w=])&(?=\s|$|\))")  # `cmd &`, not `&&`, `2>&1`, `&>` or a URL's `a=1&b=2`
# the commands that can end a shell, or skip part of it, before its `wait` runs
STOPS = frozenset({"exit", "return", "break", "continue", "exec"})
# those that can make any later command do so, or change what a word does
CHANGES = frozenset({"set", "setopt", "trap", "eval", "source", ".", "alias"})
BEFORE_COMMAND = frozenset({"builtin", "command", "time"})  # what may come before the command itself
ENDS_ANYWHERE = re.compile(r"\$\{[\w\[\]]+:?\?|^\$\$$")  # ${X:?} ends the shell when X isn't set, `kill $$` does too
NAME_RE = re.compile(r"(?<![\w$])(?<!\$\{)[A-Za-z_]\w*")  # a name as it's written to, not `$P` or `${P}`
# what a command passes on rather than runs: a here-document's lines (a script fed to python3, say), and quoted words
HEREDOC_RE = re.compile(r"<<-?\s*(['\"]?)(\w+)\1[^\n]*\n.*?(?:\n\s*\2\s*(?=\n|$)|\Z)", re.S)
QUOTED_RE = re.compile(r"'[^']*'|\"(?:[^\"\\]|\\.)*\"")


def is_detaching_command(command: str) -> bool:
    """Whether a shell command leaves something running after it returns.

    DETACH_RE says so, read from the shell's own words: a here-document's lines and quoted strings are another
    program's input, so `set(a) & set(b)` in a Python script or "nohup" in a message starts nothing. A `cmd &` does
    unless its shell is sure to have waited for it (_leaves_a_job).
    """
    words = QUOTED_RE.sub("''", HEREDOC_RE.sub("<<", command))
    if DETACH_RE.search(words):
        return True
    if not JOB_RE.search(command):
        return False
    try:
        return _leaves_a_job(shellread.read_steps(command), collections.Counter(NAME_RE.findall(command)))
    except shellread.Unread:
        return bool(JOB_RE.search(words))


def _leaves_a_job(steps: Sequence[shellread.Step], named: Mapping[str, int], sure: bool = True) -> bool:
    """Say whether a job these steps put in the background may outlive their shell.

    By the shell's own rules (Bash manual, Job Control Builtins): a plain `wait` waits for every job its shell started
    before it, and `wait $P` for the one whose id P was given (`P=$!`). A wait counts only when it's sure to run in the
    shell that started the job: a step of its own there, never after `&&` or inside an if or a loop, with nothing before
    it that could end the shell first (_may_stop). Any other job is taken as left (`wait -n`, a list of ids).

    named: how often the whole command writes each name, but for reading it ($P): one written once, by `P=$!`, is
    still that job's id at a later wait. sure: whether nothing before these steps could keep their shell from waiting.
    """
    started = False
    shells: list[list[object]] = [[]]  # each open shell's jobs not waited for
    parts: list[bool] = []  # each open part: whether it's a shell of its own, whose jobs nothing outside waits for
    ids: dict[str, object] = {}  # the job each name stands for: "!" the last one started, P after `P=$!`
    for step in steps:
        if any(_leaves_a_job(inner, named, sure) for w in step.words + step.docs for inner in w.runs):
            return True
        sure = sure and not _may_stop(step, started or bool(parts))
        if step.kind == "end":
            piped = step.ended not in ("", ";")
            if (parts.pop() or piped) and shells[-1]:
                return True
            left = shells.pop()
            shells[-1] += [object() for _ in left]  # a loop's one `cmd &` can be many jobs: no id names them all
        elif step.kind == "run" and step.words and sure and step.join in (";", "&") and step.ended in ("", ";"):
            words = [w.token for w in step.words]
            if words[0] == "wait" and all(parts):
                done = [ids.get(re.sub(r"^\$\{?([\w!]+)\}?$", r"\1", w)) for w in words[1:]]
                shells[-1] = [j for j in shells[-1] if done and j not in done]
            name, _, value = words[0].partition("=")
            if value in ("$!", "${!}") and ids.get("!") in shells[-1] and named.get(name) == 1:
                ids[name] = ids["!"]
        elif step.kind not in ("run", "else"):
            parts.append(step.kind != "maybe" or bool(step.words) or step.join == "|")
            shells.append([])
        if step.ended == "&":
            started = True
            ids["!"] = object()
            shells[-1].append(ids["!"])
    return any(shells)


def _may_stop(step: shellread.Step, late: bool) -> bool:
    """Say whether a step can keep its shell from waiting for its jobs later on.

    late: whether a job may already be running: after the first one, or inside a loop or a function, which can run again.
    """
    words = [w.token for w in step.words]
    if step.kind == "maybe":
        return "wait" in words  # a function of that name
    command = next((w for w in words if w not in BEFORE_COMMAND and not shellread.ASSIGN.match(w)), "")
    ends = any(ENDS_ANYWHERE.search(w) for w in words + step.files + step.reads)
    return ends or command in CHANGES or late and command in STOPS


def list_detached_commands(path: str, keep: str | None = None, named: Iterable[str] = ()) -> list[tuple[str, str]]:
    """List a session's Bash commands that leave something running after they return.

    Each is (the tool call's id, the command), from the chat's transcript or its agents' (agent_files), where
    is_detaching_command says so and the id isn't one of named: the chat's own first, then each agent's, each oldest
    first; [] when the chat's can't be read.

    An agent's `cmd &` runs on after the agent ends, as the chat's does. keep: as per_file's; it holds only the ids,
    since a command's words (a token set on its line, say) stay in the transcript, so a file is read again for its
    words only when it has a command not yet named.
    """
    files = per_file(path, keep, KEPT, _what_started)
    skip, out = set(named), []
    chat = _chat(path, "chat-tracking")
    for p, f in files or []:
        ids = [i for i in f["detached"] if i not in skip]
        if not ids:
            continue
        try:
            with chat.open_bytes(p) as fh:
                words = dict(_detached_in(lines_with(fh.read(), (b'"Bash"',))))
        except OSError:
            continue  # gone since: nothing of it to name
        out += [(i, words[i]) for i in ids if i in words]
    return out


def _what_started(raw: bytes, was: TranscriptJobs | None = None) -> TranscriptJobs:
    """Read one transcript for its job events and its detaching commands, going on from the last read.

    Its bytes are read once for both open_jobs and list_detached_commands: {"jobs": its events (keep_events),
    "detached": the ids of its commands that detach}, from one search for the lines either needs.

    Never a command's words. Its lines that end, up to "end", their SHA-256 ("sum") and the last time they gave
    ("at"), say what a later read goes on from. was: this file's last read: when its first was["end"] bytes are still
    the ones that read summed (Claude Code adds to a transcript and never changes a line, so a long chat isn't read
    whole at every Stop), only the lines after them are read, and their events and ids follow was's; else the whole
    file is read. Each line's events and ids are its own, and the times run on from was["at"], so the answer is the
    whole read's.
    """

    end = raw.rfind(b"\n") + 1
    start, at, jobs, det = 0, "", [], []
    summed = hashlib.sha256()
    if was is not None and 0 < was["end"] <= end:
        summed.update(memoryview(raw)[: was["end"]])
        if summed.hexdigest() == was["sum"]:
            start, at, jobs, det = was["end"], was["at"], list(was["jobs"]), list(was["detached"])
        else:
            summed = hashlib.sha256()
    summed.update(memoryview(raw)[start:end])  # on from was's bytes, or from the start: the sum of the first end bytes
    spans = _spans(raw, (*JOB_MARKS, b'"Bash"'), start=start)  # bit 2: a line naming Bash
    events, at = _events_at([raw[s:e] for s, e, bits in spans if _is_job(raw, s, e, bits)], at)
    return {
        "jobs": jobs + events,
        "detached": det + [i for i, _ in _detached_in([raw[s:e] for s, e, bits in spans if bits & 4])],
        "end": end,
        "sum": summed.hexdigest(),
        "at": at,
    }


def _detached_in(lines: list[bytes]) -> list[list[str]]:
    """List the Bash commands in one transcript's lines that leave something running.

    It's list_detached_commands for those lines, each as [id, command].

    Only a line naming all three of what one is made of (an assistant's record, a tool_use block, Bash) is parsed: a
    tool's result that quotes "Bash" is never one, and was most of the bytes parsed.
    """
    out: list[list[str]] = []
    for r in read_json_records(x for x in lines if b'"Bash"' in x and b'"assistant"' in x and b'"tool_use"' in x):
        msg = r.get("message")
        content = msg.get("content") if r.get("type") == "assistant" and isinstance(msg, dict) else None
        for b in content if isinstance(content, list) else []:
            if not (isinstance(b, dict) and b.get("type") == "tool_use" and b.get("name") == "Bash"):
                continue
            cmd, bid = base.find_value_at(b, "input", "command"), b.get("id")
            if isinstance(bid, str) and isinstance(cmd, str) and is_detaching_command(cmd):
                out.append([bid, cmd])
    return out


EDITS = ("Edit", "Write", "MultiEdit", "NotebookEdit")  # Claude Code's tools that change a file by its path


def edit_paths(r: Mapping[str, object]) -> set[str]:
    """Return the files one transcript record's edit tools changed, as real paths.

    A path given relative is the record's cwd's. Read by turns.turn_facts for one turn.
    """

    msg = r.get("message")
    content = msg.get("content") if isinstance(msg, dict) else None
    out: set[str] = set()
    for b in content if isinstance(content, list) else []:
        if not (isinstance(b, dict) and b.get("type") == "tool_use" and b.get("name") in EDITS):
            continue
        inp = b.get("input")
        p = (inp.get("file_path") or inp.get("notebook_path")) if isinstance(inp, dict) else None
        if isinstance(p, str) and p:
            out.add(os.path.realpath(p if os.path.isabs(p) else os.path.join(str(r.get("cwd") or ""), p)))
    return out
