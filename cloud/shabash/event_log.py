"""Write Shabash's log of each agent event, and its log of what each send at a turn's end did.

The line events.jsonl gets for each event says when, where, the agent's process and terminal, and how a turn
ended (its NEEDS YOU line). going.jsonl's line is for each send at a turn's end and what the turn after it
did (note_going).

Part of the session-event hook (session_event.py).
"""

from __future__ import annotations

import os, json, re  # datetime and subprocess load where they're used: after most tool calls neither is needed
import agentio, agents, base, flags, kinds, levers, own, programruns, reads  # the hooks' shared modules, most of them copies of the engine's

TYPE_CHECKING = False  # never true when it runs: the hook starts on every prompt, so typing isn't loaded
if TYPE_CHECKING:
    from collections.abc import Iterator, Mapping

    from kinds import LoggedEvent
    from session_types import Event


def _newest_entries(transcript: str, why: str) -> Iterator[dict[str, object]]:
    """Give the records at the end of a transcript, newest first, or none when there is no transcript.

    They're the ones in its last 60 KB.
    """
    chats = reads.at(os.path.dirname(transcript), why)  # the chat, named on its folder's line
    try:
        with chats.open_bytes(transcript) as fh:
            fh.seek(0, 2)
            fh.seek(max(0, fh.tell() - 60000))
            tail = fh.read().decode("utf-8", "ignore").splitlines()
    except (OSError, TypeError):  # no transcript there: no message to read
        return
    for line in reversed(tail):
        try:
            d = base.ensure_object(json.loads(line))
        except ValueError:
            continue  # a line cut by the 60 KB window, or half-written: skip it
        if d:
            yield d


def _texts(d: Mapping[str, object]) -> Iterator[str]:
    """Give the text of each text block in a transcript's message, the last block first."""
    for block in reversed(base.ensure_list(base.find_value_at(d, "message", "content"))):
        if isinstance(block, dict) and block.get("type") == "text":
            yield str(block.get("text") or "")


def last_said(transcript: str, why: str) -> str | None:
    """Return the text of the agent's last message in a transcript, or None if there isn't one.

    It reads a Claude Code transcript or a Cursor one ({"role": "assistant", "message": {"content": [...]}}),
    with Cursor's [REDACTED] reasoning stand-ins taken out.
    """
    for d in _newest_entries(transcript, why):
        if (d.get("type") or d.get("role")) != "assistant":
            continue
        for text in _texts(d):
            t = re.sub(r"(?:(?<!\s)|(?!\s))\s*\[REDACTED\]\s*", " ", text).strip()
            if t:
                return t
        if d.get("type") == "assistant":
            return None  # Claude's last message had no words; Cursor's may be a tool step
    return None


# a line that starts "NEEDS YOU:" (after a list mark or bold), never the words quoted mid-sentence: a reply that
# explains the convention ("it ends with `NEEDS YOU:`, and the app notifies you…") isn't Claude asking
NEEDS = re.compile(r"^[ \t>*_-]*NEEDS YOU:[*_]*[ \t]*(\S.*)$", re.M)


def needs_line(transcript: str, why: str) -> str | None:
    """The last assistant message's 'NEEDS YOU: …' line, if the turn ended with one."""
    last = next((d for d in _newest_entries(transcript, why) if d.get("type") == "assistant"), None)
    text = next(_texts(last), None) if last else None
    m = NEEDS.search(text) if text else None
    return m.group(1).strip()[: levers.TURN_NEEDS_CHARS] if m else None


def process() -> tuple[str | None, int | None]:
    """Return the terminal and process id of the agent running this hook, each None when not found.

    The terminal (/dev/ttys003) lets Shabash bring that window forward, and the pid keeps a terminal reused by a
    later session from being mistaken for this one. It walks up from this hook's parent; (None, pid or None) in
    an editor or the desktop app.
    """
    tty, pid, _ = _walk(surroundings=False)
    return tty, pid


def note_window(rec: dict[str, object], tty: str | None, pid: int | None) -> None:
    """Add the window a session runs in to its record: its terminal and the agent's process id.

    Each is added when it's known (process()).
    """
    if tty:
        rec["tty"] = tty
    if pid:
        rec["pid"] = pid


def surroundings() -> tuple[str | None, int | None, dict[str, object]]:
    """Return the agent's terminal and process id, and which app or tmux the session runs in.

    The first two are process()'s, and the rest comes from the same process list walked further up (rule 2:
    never the environment): {"app": the first program inside an .app above Claude (Terminal, iTerm, an editor,
    Claude's desktop app), "tmux": True inside tmux, "terminal": True when it has a terminal}.
    """
    return _walk(surroundings=True)


def _walk(surroundings: bool) -> tuple[str | None, int | None, dict[str, object]]:
    """Walk up the processes above this hook to find the agent, its terminal and, if asked, its app.

    process() and surroundings() share it: with surroundings it goes further up and fills the third part.
    """
    import subprocess

    pid, tty, claude, app, tmux = os.getppid(), None, None, None, False
    # with surroundings the walk goes up to 20 processes: two reads of the process list (_ps_table; the list the
    # app already reads, Setup names it) instead of a `ps -p` per step. Without, it usually stops at the first or
    # second: one `ps -p` each
    steps = 20 if surroundings else 5
    table = _ps_table(pid, steps) if surroundings else None
    for i in range(steps):
        if table is not None:
            out = _ps_row(table, pid)
        else:
            ps = ["ps", "-o", "ppid=,tty=,comm=", "-p", str(pid)]
            try:
                out = programruns.run_captured(ps, "chat-tracking", timeout=2).stdout.split(None, 2)
            except (OSError, subprocess.TimeoutExpired):  # ps can't run: the walk stops with what it has
                break
        if len(out) < 3:
            break
        comm = out[2].strip()
        if out[1] not in ("??", "-") and not tty:
            tty = "/dev/" + out[1]
        if (
            claude is None and i < 5 and os.path.basename(comm) in agentio.AGENT_PROCS
        ):  # Claude Code, Codex or the Cursor CLI
            claude = pid
            if not surroundings:
                break
        if surroundings:
            if os.path.basename(comm).split(":")[0] == "tmux":
                tmux = True
            if "iTermServer" in os.path.basename(comm):
                app = "/Applications/iTerm.app"
                break  # iTerm's own session keeper
            m = re.match(r"^(/.+?\.app)/Contents/", comm)
            if m:
                app = m.group(1)
                break
        if not out[0].isdigit() or int(out[0]) <= 1:
            break
        pid = int(out[0])
    if not surroundings:
        return tty, claude, {}
    w: dict[str, object] = {k: v for k, v in (("app", app), ("tmux", tmux), ("terminal", bool(tty))) if v}
    return tty, claude, w


def _ps_table(start: int, steps: int) -> dict[bytes, bytes]:
    """Read the rows of the process list that the walk up from one process can reach.

    It gives {pid: the bytes `ps -o ppid=,tty=,comm= -p <pid>` prints for it (ppid, tty, then comm, which may
    hold spaces)}, for the processes the walk can reach from start, read in two.

    First every process's parent alone (`ps -A -o pid=,ppid=`), to find the chain of up to steps processes above
    start; then the tty and name of that chain only, which ps is slow to look up for every process (about 60 ms of a
    prompt's hook for 1,000 processes, 17 ms for the parents). The walk reads only these rows, so it steps as one read
    of every process did. Kept as bytes: a row is decoded only when the walk reaches it (_ps_row), as `ps -p` text
    was. {} when ps can't run: the walk stops at once.
    """
    links = _ps_out(["ps", "-A", "-o", "pid=,ppid="])
    parent: dict[bytes, bytes] = {}
    for line in (links or b"").split(b"\n"):
        pid, _, rest = line.lstrip().partition(b" ")
        if pid:
            parent.setdefault(pid, rest.strip())
    chain: list[bytes] = []
    pid = str(start).encode()
    while pid in parent and len(chain) < steps:
        chain.append(pid)
        pid = parent[pid]
        if not pid.isdigit() or int(pid) <= 1:
            break
    if not chain:
        return {}
    out = _ps_out(["ps", "-o", "pid=,ppid=,tty=,comm=", "-p", b",".join(chain).decode()])
    table: dict[bytes, bytes] = {}
    for line in (out or b"").split(b"\n"):
        pid, _, rest = line.lstrip().partition(b" ")
        if pid:
            table.setdefault(pid, rest)
    return table


def _ps_out(ps: list[str]) -> bytes | None:
    """What ps printed, or None when it can't run."""
    import subprocess

    try:
        return programruns.run_process(ps, "chat-tracking", capture_output=True, timeout=2).stdout
    except (OSError, subprocess.TimeoutExpired):
        return None


def _ps_row(table: dict[bytes, bytes], pid: int) -> list[str]:
    """Return one process's parent, terminal and name from the table, or fewer when it's gone.

    It's the walk's step: what `ps -p` text gave, split the same way ([ppid, tty, comm]).

    Decoded as subprocess's text mode decodes (the locale's encoding, strict, universal newlines).
    """
    import io

    raw = table.get(str(pid).encode())
    if raw is None:
        return []
    enc = io.TextIOWrapper(io.BytesIO()).encoding
    return raw.decode(enc).replace("\r\n", "\n").replace("\r", "\n").split(None, 2)


def terminal() -> str | None:
    return process()[0]


def _chat_file(e: Event) -> tuple[str, str] | None:
    """Return the transcript an event names and the reason it may be read, or None when it may not be.

    The reason is flags.chat_why's. None too when the event names no transcript.
    """
    path, why = e.get("transcript_path"), flags.chat_why(agentio.profile(e).id)
    return (path, why) if path and why else None


def transcript_of(home: str, sid: str) -> str | None:
    """Return the transcript the hooks last named for this session, or None.

    It's read from the chat's lines in events.jsonl.
    """
    try:
        with own.open_bytes(os.path.join(home, "events.jsonl")) as fh:
            lines = fh.read().splitlines()
    except OSError:
        return None  # no events yet
    for line in reversed(lines):
        rec = _parsed(line) if sid.encode() in line else None
        if rec and rec.get("sid") == sid and isinstance(rec.get("transcript"), str):
            return str(rec["transcript"])
    return None


def last_message(e: Event) -> object:
    """Return the turn's last message, from the event or else from the transcript.

    Claude Code and Codex hand it to the hook; Cursor and older Claude Codes only the transcript, read where it
    may be (_chat_file).
    """
    last = e.get("last_assistant_message")
    chat = None if isinstance(last, str) or agentio.profile(e).stop_gives_last else _chat_file(e)
    return last_said(*chat) if chat else last


def _turn_end(e: Event) -> dict[str, str]:
    """Say how a turn ended: what the agent asked the person, else the last line it said.

    It's for the turn's record: {"needs": the NEEDS YOU line} when Claude asked the person something, else
    {"said": its last line}, else {}.
    """
    last = last_message(e)
    m = NEEDS.search(last) if isinstance(last, str) else None
    chat = None if isinstance(last, str) else _chat_file(e)
    need = m.group(1).strip()[: levers.TURN_NEEDS_CHARS] if m else needs_line(*chat) if chat else None
    if need:
        return {"needs": need}
    if isinstance(last, str) and last.strip():  # no question, but a turn that ended: what Claude said last
        line = last.strip().splitlines()[-1] if last.strip().splitlines() else last
        return {"said": re.sub(r"\s+", " ", line)[: levers.TURN_SAID_CHARS]}
    return {}


def record(e: Event, kind: str) -> dict[str, object]:
    """Build the line the event log gets for this event.

    It's events.jsonl's line: when, where, the agent, what a notification or prompt said, the window the session
    runs in (one ps), and how a turn ended.
    """
    import datetime

    rec: dict[str, object] = {
        "sid": e.get("session_id"),
        "event": kind,
        "at": datetime.datetime.now().isoformat(timespec="seconds"),
        "cwd": e.get("cwd"),
    }
    rec.update(agents.make_agent_field(e["agent"]))
    if e.get("transcript_path"):
        rec["transcript"] = e["transcript_path"]  # its last write says whether Claude is still going
    if kind == kinds.NOTIFICATION:
        if (
            e.get("hook_event_name") == kinds.PERMISSION_REQUEST
        ):  # Codex: what it wants to run, as Claude's prompt would say it
            inp = agentio.tool_input(e)
            what = inp.get("description") or inp.get("command") or e.get("tool_name") or ""
            rec["msg"] = ("Codex needs your permission: " + re.sub(r"\s+", " ", str(what)))[:200]
            rec["type"] = "permission_prompt"
        else:
            rec["msg"] = str(e.get("message") or "")[:200]
            if e.get("notification_type"):
                rec["type"] = e["notification_type"]
    if kind == kinds.PROMPT:
        # its latest prompt: finds a PR's review chat (rows.review_sessions); never a title
        rec["prompt"] = str(e.get("prompt") or "").strip()[:120]
    if e.get("cloud") is True:
        # a Claude cloud session's event, handed on by the Mac from its sealed inbox (cloudinbox.py): it runs on
        # Anthropic's servers, so no process here is its own, and it happened when the cloud said, not when the Mac
        # took it in
        rec["where"] = "cloud"
        if e.get("server"):
            rec["server"] = e["server"][:80]  # on a server of the person's own, by its name (cloudserver.server_script)
        if isinstance(e.get("at"), str) and re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d", e["at"]):
            rec["at"] = e["at"]
    elif kind in (kinds.STOP, kinds.NOTIFICATION, kinds.PROMPT, "Resumed"):
        # where this session lives, so Shabash can bring the right window forward: tmux, a terminal app, an editor
        # (VS Code, JetBrains) or the desktop app, from the process list above Claude, never the environment (rule 2).
        # Every line that can be a session's latest says its pid, so it's open only by its own process (live._from_procs)
        tty, pid, around = surroundings()
        note_window(rec, tty, pid)
        if around:
            rec["where"] = around
    if kind == kinds.STOP:
        rec.update(_turn_end(e))
    return rec


def going_path(home: str, sid: str) -> str:
    """Return the path of the mark kept from a keep-going send until the tool call that answers it.

    Still there at the next Stop, it means the send did nothing (stop_sends.send_done clears it). Here, beside
    going.jsonl's writer, so that the hook after each tool call can tell whether a send waits without loading
    stop_sends."""
    return os.path.join(home, "going", sid)


def note_going(home: str, sid: str, **k: str) -> None:
    """Log one send at a turn's end and what it was for, or what the turn after it did.

    It's one line in ~/.shabash/going.jsonl, cut back as it's written to about its newest base.TRIM_TO bytes, as the
    event log is (base.append_lines): its readers want the recent counts, and uncut it grows at every Stop for good.

    Counts only, never what was said: the count that shows whether sends on do something.
    """
    import datetime

    line = {"at": datetime.datetime.now().isoformat(timespec="seconds"), "sid": sid, **k}
    try:
        base.append_lines(os.path.join(home, "going.jsonl"), [line], _nothing_older)
    except OSError:
        agentio.trace("session_event going log")


def _nothing_older(_dropped: bytes, _kept: bytes) -> bytes:
    """Keep none of the lines a cut of the send log drops.

    Each is a count, read only as part of the recent ones."""
    return b""


def log(home: str, rec: Mapping[str, object]) -> None:
    """Add one line to the event log, with an ID of its own.

    The log is ~/.shabash/events.jsonl. By the ID the app takes a push or a turn's end once (ghdue.py), and a
    cut of the log by size tells which lines it kept (base.append_lines).
    """
    line = {**rec, "event_id": os.urandom(8).hex()}
    base.append_lines(os.path.join(home, "events.jsonl"), [line], still_running)


def still_running(head: bytes, tail: bytes) -> bytes:
    """Pick the lines to save from a log cut: the last stretch of each session whose process still runs.

    From the lines a cut drops, that's a chat's lines from its latest prompt on, when the chat has no line in
    what's kept. They're the only record of that chat's window, which Resume brings forward, and of what its
    turn ended on, so a quiet chat still open in Terminal isn't reopened by Resume.

    A few lines per open chat, so the log stays bounded; a chat whose process ended goes with the cut, as before.
    """
    kept = {rec.get("sid") for rec in map(_parsed, tail.splitlines()) if rec}
    stretch: dict[str, list[bytes]] = {}
    pids: dict[str, int] = {}
    for line in head.splitlines():
        rec = _parsed(line)
        sid = (rec or {}).get("sid")
        if not rec or not isinstance(sid, str) or sid in kept:
            continue
        if kinds.logged_event(rec) == kinds.PROMPT or sid not in stretch:
            stretch.pop(sid, None)  # re-added last, so the chats kept stay in the order they last wrote
            stretch[sid] = []
        stretch[sid].append(line)
        pid = rec.get("pid")
        if isinstance(pid, int) and pid > 0:
            pids[sid] = pid
    return b"".join(
        line + b"\n" for sid, lines in stretch.items() if sid in pids and alive(pids[sid]) for line in lines
    )


def _parsed(line: bytes) -> dict[str, object] | None:
    """One log line as written, or None for a line cut mid-write or not a record."""
    try:
        rec = json.loads(line)
    except ValueError:
        return None
    return rec if isinstance(rec, dict) else None


def alive(pid: int, mine: bool = False) -> bool:
    """Whether a process with this id runs now, and as this person when that's asked.

    Signal 0 checks, sends nothing. mine: as this person.

    A pid taken by another program since reads as running here; live._from_procs counts the chat open only when ps
    shows an agent with that pid.
    """
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:  # running, as another user
        return not mine
    return True


def newest_first(home: str, event: LoggedEvent) -> Iterator[tuple[float, dict[str, object]]]:
    """Give each line of one kind in the events log with when it was written, the newest first.

    From the log's last 300 KB, in seconds since 1970.
    """
    import datetime

    try:
        with own.open_bytes(os.path.join(home, "events.jsonl")) as fh:
            fh.seek(0, 2)
            fh.seek(max(0, fh.tell() - 300_000))
            lines = fh.read().splitlines()
    except OSError:  # no events yet: nothing on record
        return
    for line in reversed(lines):  # they're in the order written
        e = _parsed(line) if f'"{event}"'.encode() in line else None
        at = e.get("at") if e and kinds.logged_event(e) == event else None
        if not e or not isinstance(at, str):
            continue
        try:
            when = datetime.datetime.fromisoformat(at).timestamp()
        except ValueError:  # not a time Shabash wrote: the line before says it
            continue
        yield when, e


def is_any_in(folders: object, root: str) -> bool:
    """Whether any of these folders is the repo's folder or inside it."""
    top = os.path.realpath(root)
    real = [os.path.realpath(f) for f in base.ensure_list(folders) if isinstance(f, str)]
    return any(f == top or f.startswith(top + os.sep) for f in real)
