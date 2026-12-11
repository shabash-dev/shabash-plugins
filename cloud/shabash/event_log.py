"""The line events.jsonl gets for each event: when, where, the agent's process and terminal, and how a turn ended
(its NEEDS YOU line); and going.jsonl's line for each send at a turn's end and what the turn after it did
(note_going). Part of the prompt hook (session_event.py)."""

from __future__ import annotations

import os, json, re  # datetime and subprocess load where they're used: after most tool calls neither is needed
import agentio, agents, base, flags, kinds, own, reads  # the hooks' shared modules, most of them copies of the engine's

TYPE_CHECKING = False  # never true when it runs: the hook starts on every prompt, so typing isn't loaded
if TYPE_CHECKING:
    from collections.abc import Mapping

    from session_types import Event


def last_said(transcript: str, why: str) -> str | None:
    """The last assistant message's text, from a Claude Code transcript or a Cursor one ({"role": "assistant",
    "message": {"content": [...]}}), with Cursor's [REDACTED] reasoning stand-ins taken out; None if there isn't one."""
    chats = reads.at(os.path.dirname(transcript), why)  # the chat, named on its folder's line
    try:
        with chats.open_bytes(transcript) as fh:
            fh.seek(0, 2)
            fh.seek(max(0, fh.tell() - 60000))
            tail = fh.read().decode("utf-8", "ignore").splitlines()
    except (OSError, TypeError):  # no transcript there: no last message to read
        return None
    for line in reversed(tail):
        try:
            d = json.loads(line)
        except ValueError:
            continue  # a line cut by the 60 KB window, or half-written: skip it
        if not isinstance(d, dict) or (d.get("type") or d.get("role")) != "assistant":
            continue
        for block in reversed((d.get("message") or {}).get("content") or []):
            if isinstance(block, dict) and block.get("type") == "text":
                t = re.sub(r"(?:(?<!\s)|(?!\s))\s*\[REDACTED\]\s*", " ", block.get("text") or "").strip()
                if t:
                    return t
        if d.get("type") == "assistant":
            return None  # Claude's last message had no words; Cursor's may be a tool step
    return None


# a line that starts "NEEDS YOU:" (after a list mark or bold), never the words quoted mid-sentence: on 7 Oct a reply
# that explained the convention ("it ends with `NEEDS YOU:`, and the app notifies you…") showed as Claude asking
NEEDS = re.compile(r"^[ \t>*_-]*NEEDS YOU:[*_]*[ \t]*(\S.*)$", re.M)


def needs_line(transcript: str, why: str) -> str | None:
    """The last assistant message's 'NEEDS YOU: …' line, if the turn ended with one."""
    chats = reads.at(os.path.dirname(transcript), why)  # the chat, named on its folder's line
    try:
        with chats.open_bytes(transcript) as fh:
            fh.seek(0, 2)
            fh.seek(max(0, fh.tell() - 60000))
            tail = fh.read().decode("utf-8", "ignore").splitlines()
    except OSError:  # no transcript there: nothing asked
        return None
    for line in reversed(tail):
        try:
            d = json.loads(line)
        except ValueError:
            continue  # a line cut by the 60 KB window, or half-written: skip it
        if d.get("type") != "assistant":
            continue
        for block in reversed((d.get("message") or {}).get("content") or []):
            if isinstance(block, dict) and block.get("type") == "text":
                m = NEEDS.search(block.get("text") or "")
                return m.group(1).strip()[:240] if m else None
        return None
    return None


def process() -> tuple[str | None, int | None]:
    """(terminal, pid) of the Claude Code process running this hook: its terminal (/dev/ttys003), so Shabash can bring
    that window forward, and its pid, so a terminal reused by a later session isn't mistaken for this one. Walks up
    from this hook's parent; (None, pid or None) in an editor or the desktop app."""
    tty, pid, _ = _walk(surroundings=False)
    return tty, pid


def note_window(rec: dict[str, object], tty: str | None, pid: int | None) -> None:
    """Puts the window a record's session runs in on it: its terminal and Claude's pid (process()), each when known."""
    if tty:
        rec["tty"] = tty
    if pid:
        rec["pid"] = pid


def surroundings() -> tuple[str | None, int | None, dict[str, object]]:
    """process(), and where the session runs, from the same process list walked further up (rule 2: never the
    environment): {"app": the first program inside an .app above Claude (Terminal, iTerm, an editor, Claude's desktop
    app), "tmux": True inside tmux, "terminal": True when it has a terminal}."""
    return _walk(surroundings=True)


def _walk(surroundings: bool) -> tuple[str | None, int | None, dict[str, object]]:
    """The walk process() and surroundings() share: with surroundings it goes further up and fills the third part."""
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
                out = reads.run_captured(ps, "chat-tracking", timeout=2).stdout.split(None, 2)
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
    """The processes the walk can reach from start, read in two: {pid: the bytes `ps -o ppid=,tty=,comm= -p <pid>`
    prints for it (ppid, tty, then comm, which may hold spaces)}. First every process's parent alone (`ps -A -o
    pid=,ppid=`), to find the chain of up to steps processes above start; then the tty and name of that chain only,
    which ps is slow to look up for every process (about 60 ms of a prompt's hook for 1,000 processes, 17 ms for the
    parents). The walk reads only these rows, so it steps as one read of every process did. Kept as bytes: a row is
    decoded only when the walk reaches it (_ps_row), as `ps -p` text was. {} when ps can't run: the walk stops at once."""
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
        return reads.run_process(ps, "chat-tracking", capture_output=True, timeout=2).stdout
    except (OSError, subprocess.TimeoutExpired):
        return None


def _ps_row(table: dict[bytes, bytes], pid: int) -> list[str]:
    """The walk's step from the table: what `ps -p` text gave, split the same way ([ppid, tty, comm]; fewer when the
    process is gone). Decoded as subprocess's text mode decodes (the locale's encoding, strict, universal newlines)."""
    import io

    raw = table.get(str(pid).encode())
    if raw is None:
        return []
    enc = io.TextIOWrapper(io.BytesIO()).encoding
    return raw.decode(enc).replace("\r\n", "\n").replace("\r", "\n").split(None, 2)


def terminal() -> str | None:
    return process()[0]


def _chat_file(e: Event) -> tuple[str, str] | None:
    """The transcript the event names and the reason it may be read by (flags.chat_why), else None."""
    path, why = e.get("transcript_path"), flags.chat_why(agentio.profile(e).id)
    return (path, why) if path and why else None


def transcript_of(home: str, sid: str) -> str | None:
    """The transcript the hooks last named for this chat (its lines in events.jsonl), or None."""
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
    """The turn's last message: Claude Code and Codex hand it to the hook; Cursor and older Claude Codes only the
    transcript, read where it may be (_chat_file)."""
    last = e.get("last_assistant_message")
    chat = None if isinstance(last, str) or agentio.profile(e).stop_gives_last else _chat_file(e)
    return last_said(*chat) if chat else last


def _turn_end(e: Event) -> dict[str, str]:
    """How a turn ended, for its record: {"needs": the NEEDS YOU line} when Claude asked the person something, else
    {"said": its last line}, else {}."""
    last = last_message(e)
    m = NEEDS.search(last) if isinstance(last, str) else None
    chat = None if isinstance(last, str) else _chat_file(e)
    need = m.group(1).strip()[:240] if m else needs_line(*chat) if chat else None
    if need:
        return {"needs": need}
    if isinstance(last, str) and last.strip():  # no question, but a turn that ended: what Claude said last
        return {"said": re.sub(r"\s+", " ", last.strip().splitlines()[-1] if last.strip().splitlines() else last)[:160]}
    return {}


def record(e: Event, kind: str) -> dict[str, object]:
    """The line events.jsonl gets for this event: when, where, the agent, what a notification or prompt said, the
    window the session runs in (one ps), and how a turn ended."""
    import datetime

    rec: dict[str, object] = {
        "sid": e.get("session_id"),
        "event": kind,
        "at": datetime.datetime.now().isoformat(timespec="seconds"),
        "cwd": e.get("cwd"),
    }
    rec.update(agents.stored(e["agent"]))
    if e.get("transcript_path"):
        rec["transcript"] = e["transcript_path"]  # its last write says whether Claude is still going
    if kind == "Notification":
        if (
            e.get("hook_event_name") == "PermissionRequest"
        ):  # Codex: what it wants to run, as Claude's prompt would say it
            inp = agentio.tool_input(e)
            what = inp.get("description") or inp.get("command") or e.get("tool_name") or ""
            rec["msg"] = ("Codex needs your permission: " + re.sub(r"\s+", " ", str(what)))[:200]
            rec["type"] = "permission_prompt"
        else:
            rec["msg"] = str(e.get("message") or "")[:200]
            if e.get("notification_type"):
                rec["type"] = e["notification_type"]
    if kind == "UserPromptSubmit":
        # its latest prompt: finds a PR's review chat (rows.review_sessions); never a title
        rec["prompt"] = str(e.get("prompt") or "").strip()[:120]
    if e.get("cloud") is True:
        # a Claude cloud session's event, handed on by the Mac from its sealed inbox (cloudinbox.py): it runs on
        # Anthropic's servers, so no process here is its own, and it happened when the cloud said, not when the Mac
        # took it in
        rec["where"] = "cloud"
        if e.get("server"):
            rec["server"] = e["server"][:80]  # on a server of the person's own, by its name (cloudinbox.server_script)
        if isinstance(e.get("at"), str) and re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d", e["at"]):
            rec["at"] = e["at"]
    elif kind in ("Stop", "Notification", "UserPromptSubmit", "Resumed"):
        # where this session lives, so Shabash can bring the right window forward: tmux, a terminal app, an editor
        # (VS Code, JetBrains) or the desktop app, from the process list above Claude, never the environment (rule 2).
        # Every line that can be a session's latest says its pid, so it's open only by its own process (live._from_procs)
        tty, pid, around = surroundings()
        note_window(rec, tty, pid)
        if around:
            rec["where"] = around
    if kind == "Stop":
        rec.update(_turn_end(e))
    return rec


def note_going(home: str, sid: str, **k: str) -> None:
    """One line in ~/.shabash/going.jsonl: a send and what it was for, or what the turn after it did. Counts only,
    never what was said (Robin, 8 Oct: on for everyone once fewer than about 1 send in 4 does nothing)."""
    import datetime

    try:
        with open(os.path.join(home, "going.jsonl"), "a") as fh:
            fh.write(json.dumps({"at": datetime.datetime.now().isoformat(timespec="seconds"), "sid": sid, **k}) + "\n")
    except OSError:
        agentio.trace("session_event going log")


def log(home: str, rec: Mapping[str, object]) -> None:
    """One line in ~/.shabash/events.jsonl, with an ID of its own, by which the app takes a push or a turn's end once
    (ghdue.py) and a cut of the log by size tells which lines it kept (base.append_lines)."""
    line = {**rec, "event_id": os.urandom(8).hex()}
    base.append_lines(os.path.join(home, "events.jsonl"), [line], still_running)


def still_running(head: bytes, tail: bytes) -> bytes:
    """From the lines a cut drops, each chat's last stretch (its lines from its latest prompt on) when the chat has no
    line in what's kept and its process still runs: the only record of that chat's window, which Resume brings forward,
    and of what its turn ended on (3 Nov: four chats open in Terminal had their lines cut after a day and a half quiet,
    so Resume reopened them). A few lines per open chat, so the log stays bounded; a chat whose process ended goes with
    the cut, as before."""
    kept = {rec.get("sid") for rec in map(_parsed, tail.splitlines()) if rec}
    stretch: dict[str, list[bytes]] = {}
    pids: dict[str, int] = {}
    for line in head.splitlines():
        rec = _parsed(line)
        sid = (rec or {}).get("sid")
        if not rec or not isinstance(sid, str) or sid in kept:
            continue
        if kinds.logged_event(rec) == "UserPromptSubmit" or sid not in stretch:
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
    """Whether a process with this pid runs now (signal 0 checks, sends nothing), mine: as this person. A pid taken by
    another program since reads as running here; live._from_procs counts the chat open only when ps shows an agent with
    that pid."""
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:  # running, as another user
        return not mine
    return True
