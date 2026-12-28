"""Hold an agent's commit or merge until its chat has passed the repo's checks since its last change.

The checks are the person's own, run before a commit and kept on their Mac in repochoices, never commands from a file
in the repo; Shabash never runs them itself. The chat's transcript (the event's transcript_path, its own Claude Code
record; for an agent's commit, the agent's own, in <chat>/subagents/, with the chat's in time order: _together) is
read for its tool calls: the last Edit, Write, MultiEdit or NotebookEdit of a file in the commit's checkout, then each
check as a part of a shell command run in that checkout.

An agent's shell starts in the chat's folder, so a check run as `cd <its checkout> && <check>` counts as run there. A
command that only names a commit inside a heredoc or quotes isn't one, an edit of a file outside the repo (the
thread's checklist) doesn't restart the checks, and an agent's commit is read against its own record and its chat's.

A check counts only when its last run since the last edit passed, read from the run's own result in the transcript
(_result, _notice), never its printed words: the hold asks for the checks to pass, not just run.

  held(e, cmd)                   the reason the commit waits, naming each check not passed since the last edit, or None
  merge_held(e, folder, named, default, head)  the same for a merge into the default branch (repochoices checks_main);
                                 a merge of origin's default branch in since needs only the checks before a commit

Every agent whose record says how a run ended is read into the same calls, so both holds answer the same way for it:
Codex's session file records each command, its folder and its exit code, and each file an edit changed (_codex);
Copilot CLI's session events.jsonl records each shell step's exit code and each file an edit changed (_copilot); and
Goose's (_goose) and OpenCode's (_opencode) databases keep each shell step's result with its exit code. Cursor's
transcripts carry no result, so what its hooks said of each step is kept as it runs and read back (hook_steps,
_cursor). Grok Build's have no session to check against, so theirs go on.

A git step that changes a checkout's files with no edit (`git reset --hard <other>`, `git checkout <other> -- .`,
`git stash pop`, `gh pr checkout`...) would let a commit or a merge through on code the checks never ran on, so each
one (_moves) is a change there, for both holds. Every copy of the repo is one place for a merge (_shared): reading
only the PR's own work copy leaves ways past the hold.

Every copy stays one place for git steps and checks, but an edit counts for a merge only in the merge's own copy or
one on the PR's branch (as mergestage read it from the PR), and a push from another copy counts when it may send that
branch (_pushed_from): an edit in another session's work copy, or a check run there for its own commit, never holds
this one's merge, and code from there still can't reach the PR unchecked, by a merge into a copy here (BRINGS), a
move (_moves) or a push of its branch.
"""

from __future__ import annotations

TYPE_CHECKING = False
if TYPE_CHECKING:
    from session_types import Event

import itertools, json, os, re, shlex, sqlite3
from typing import Callable, Iterator, List, Literal, Optional

import agent_goose, agent_opencode, agent_shared, agentio, agents, base, bgjobs, gitcmd, gitplace, reads, rulebook, shwords
import cmdwords, mergegate, repotop, tool_call  # a checkout's top and its choices, a command's words and folders
from tool_call import EDIT_TOOLS as EDITS  # the tools that edit a file

WHY = "chat-tracking"
_OPS = ("&&", "||", "|", ";", "&")  # what joins two parts of a command line
_AGENT_ID = re.compile(r"[A-Za-z0-9_-]+")  # Claude Code's agent IDs: a file name, never a path
# the agents whose record of a run says how it ended: Claude Code's transcript, Codex's rollout, Copilot CLI's events,
# Goose's and OpenCode's databases, and what Cursor's hooks said (hook_steps) (each profile's checks_unread, which
# Settings and Workflow say too)
READS = tuple(a for a, p in agents.PROFILES.items() if p.checks_unread is None)

# How a check's last run since the last change ended: "passed", or one of these, each with its words; "none"
# for no run since. "waiting": sent to the background with no notice of its end yet, or no result written; "hidden":
# the command's exit code isn't the check's (a `;`, `||`, `&`, or a pipe without pipefail after it)
_SAID = {
    "none": "haven't run since your last edit: {named}. Run each one in this repo (a `cd` to it first is fine)",
    "failed": "failed in their last run since your last edit: {named}. Fix what it reports and run it again",
    "waiting": "haven't finished their last run: {named}. Run each first and this command once it ends, never both "
    "in one step (a run in the background counts once its notice says it exited 0)",
    "hidden": "ran with something after them that hides their exit code: {named}. Run each on its own, or end the "
    "command with it (`&&` after it is fine), or put `set -o pipefail;` before a pipe",
}

# (tool, command or "", the shell's folder, the file an edit changes or "", when or "", the tool call's id or "")
Call = tuple[str, str, str, str, str, str]
# (tool, command, folder, file, when, how a Bash call ended (passed, or a _SAID key), "" for any other tool)
Judged = tuple[str, str, str, str, str, str]


def _read(path: str) -> tuple[List[Call], dict[str, str], dict[str, bool]]:
    """Read a Claude Code transcript's tool calls in order, with each call's folder and time.

    The transcript's tool calls (Call), in order: each line of Claude Code's transcript carries the shell's folder
    at that step, and the time it was written. With them, how each call's result ended by its id (_result), and, for
    each job sent to the background, whether its notice said it exited 0 (_notice), all read in one pass."""
    out: List[Call] = []
    results: dict[str, str] = {}
    notices: dict[str, bool] = {}
    try:
        with reads.open_text(path, WHY, errors="ignore") as fh:
            marks = ('"tool_use"', '"tool_result"', "<task-notification>")
            for d in base.json_records(line for line in fh if any(mark in line for mark in marks)):
                results.update(_result(d))
                notices.update(_notice(d))
                # Claude Code's own calls only: an `api-request-blob` line copies messages already in the file, with no
                # time or folder: an old Edit copied after a check would restart it, and the agent's and chat's
                # calls could never be put in time order
                if d.get("type") != "assistant":
                    continue
                cwd, at = str(d.get("cwd") or ""), str(d.get("timestamp") or "")
                for b in base.ensure_list(base.find_value_at(d, "message", "content")):
                    if not (isinstance(b, dict) and b.get("type") == "tool_use"):
                        continue
                    name, inp = str(b.get("name") or ""), b.get("input") or {}
                    cmd = inp.get("command") if name == "Bash" else ""
                    f = (inp.get("file_path") or inp.get("notebook_path")) if name in EDITS else ""
                    f = os.path.realpath(os.path.join(cwd, f)) if isinstance(f, str) and f else ""
                    out.append((name, str(cmd or "").strip(), cwd, f, at, str(b.get("id") or "")))
    except OSError:  # no transcript to read: nothing shows a check ran
        return [], {}, {}
    return out, results, notices


def _codex_text(command: object) -> str:
    """Give the command a Codex shell step ran.

    The command a Codex shell step ran: the text its `zsh -lc` (or bash, sh, `-c`) runs, else its words joined."""
    if isinstance(command, str):
        return command.strip()
    if not isinstance(command, list):
        return ""
    words = [w for w in command if isinstance(w, str)]
    if not words or len(words) != len(command):
        return ""
    if len(words) == 3 and os.path.basename(words[0]) in cmdwords.SHELLS and words[1] in ("-lc", "-c"):
        return words[2].strip()  # Codex runs each command as [its shell, -lc, the text]
    return shlex.join(words)


def _codex_ended(item: dict[str, object]) -> str:
    """Say how a Codex command ended: passed, waiting or failed.

    How a Codex command ended: "passed" for exit code 0 (with status completed, when it has one), "waiting" while
    it's in progress, else "failed" (a non-zero exit, a declined or failed run)."""
    status = item.get("status")
    if status == "in_progress":
        return "waiting"
    return "passed" if item.get("exit_code") == 0 and status in (None, "completed") else "failed"


def _codex(path: str) -> List[Judged]:
    """Read Codex's session file into the same calls a Claude Code transcript gives.

    Codex's rollout (the event's transcript_path, under ~/.codex/sessions) read into the calls _together gives for
    Claude Code: each finished command (`item_completed` of a CommandExecution, or an older session's
    `exec_command_end`) with its folder and how it ended, and each file an edit changed (a FileChange's, or an older
    patch's `changes`) as an Edit; a declined change changed nothing. A path that isn't absolute can't be placed, so it
    counts as an edit anywhere. The step being held isn't there yet: Codex writes a command once it ends."""
    import asks

    out: List[Judged] = []
    try:
        for ts, kind, p in asks.codex_lines(path, WHY):
            t = p.get("type")
            if kind != "event_msg" or t not in ("item_completed", "exec_command_end", "patch_apply_begin"):
                continue
            item = p.get("item") if t == "item_completed" else p
            if not isinstance(item, dict):
                continue
            what, when = item.get("type") if t == "item_completed" else t, str(ts or "")
            if what in ("CommandExecution", "exec_command_end"):
                cmd = _codex_text(item.get("command"))
                if cmd:
                    out.append(("Bash", cmd, str(item.get("cwd") or ""), "", when, _codex_ended(item)))
            elif what in ("FileChange", "patch_apply_begin") and item.get("status") != "declined":
                changes = item.get("changes")
                for f in changes if isinstance(changes, dict) else []:
                    out.append(("Edit", "", "", os.path.realpath(f) if os.path.isabs(f) else "", when, ""))
    except OSError:  # no rollout to read: nothing shows a check ran
        return []
    return out


def _copilot_ended(data: dict[str, object], detached: bool) -> str:
    """Say how a Copilot shell step ended: passed, failed or waiting.

    How a Copilot shell step ended: "passed" for exit code 0, "failed" for another or a step that didn't run (a
    refusal: success false, no exit code), "waiting" for one sent to the background with no exit code yet."""
    shell = data.get("shellExecution")
    code = shell.get("exitCode") if isinstance(shell, dict) else None
    if isinstance(code, int):
        return "passed" if code == 0 and data.get("success") is True else "failed"
    return "waiting" if detached and data.get("success") is True else "failed"


def _copilot(e: Event) -> List[Judged]:
    """Read Copilot CLI's events for this session into the same calls a Claude Code transcript gives.

    Copilot CLI's events for this session (~/.copilot/session-state/<session_id>/events.jsonl, the file its history
    is read from) read into the calls _together gives for Claude Code: each finished shell step
    (tool.execution_complete after its tool.execution_start, matched by toolCallId) with its exit code, run in the
    session's folder (session.start's or a resume's context.cwd: each step gets a shell of its own), and each file a
    finished edit changed (its fileEdits) as an Edit. In Copilot CLI 1.0.114: `false`
    ends with shellExecution.exitCode 1 and success true, a refused step with success false and no exit code. The step
    being held isn't there yet: a step is read once it ends."""
    sid = e.get("session_id")
    if not isinstance(sid, str) or not _AGENT_ID.fullmatch(sid):
        return []  # an ID that isn't one names no file of its: nothing shows a check ran
    path = os.path.join(os.path.expanduser(agentio.profile(e).home), "session-state", sid, "events.jsonl")
    out: List[Judged] = []
    started: dict[str, tuple[str, str, bool]] = {}  # a shell step's command, folder and whether it was detached
    cwd = ""
    try:
        with reads.open_text(path, WHY, errors="ignore") as fh:
            for d in base.json_records(line for line in fh if '"tool.execution_' in line or '"session.' in line):
                data = d.get("data")
                if not isinstance(data, dict):
                    continue
                kind, when, tid = d.get("type"), str(d.get("timestamp") or ""), str(data.get("toolCallId") or "")
                ctx = data.get("context")
                if kind in ("session.start", "session.resume") and isinstance(ctx, dict):
                    cwd = str(ctx.get("cwd") or cwd)
                elif kind == "tool.execution_start" and data.get("toolName") == "bash":
                    args = data.get("arguments")
                    cmd = args.get("command") if isinstance(args, dict) else None
                    if isinstance(args, dict) and isinstance(cmd, str) and cmd.strip():
                        started[tid] = (cmd.strip(), cwd, args.get("detach") is True or args.get("mode") == "async")
                elif kind == "tool.execution_complete":
                    run = started.pop(tid, None)
                    if run:
                        out.append(("Bash", run[0], run[1], "", when, _copilot_ended(data, run[2])))
                    edits = data.get("fileEdits") if data.get("success") is True else None
                    for f in edits if isinstance(edits, list) else []:
                        p = f.get("path") if isinstance(f, dict) else None
                        if isinstance(p, str) and p:
                            out.append(("Edit", "", "", os.path.realpath(p) if os.path.isabs(p) else "", when, ""))
    except OSError:  # no events to read: nothing shows a check ran
        return []
    return out


def _goose_ok(result: object) -> bool:
    """Tell whether a Goose tool's result says it did what it was asked.

    Whether a Goose tool's toolResult says it did what it was asked: status success, not flagged isError."""
    value = result.get("value") if isinstance(result, dict) and result.get("status") == "success" else None
    return isinstance(value, dict) and value.get("isError") is not True


def _goose_ended(result: object) -> str:
    """Say how a Goose shell step ended, from its tool result.

    How a Goose shell step ended, from its toolResponse's toolResult: "passed" for exit code 0, "failed" for
    another, a step it flagged isError (a timeout, output it couldn't collect) or one that didn't run (status error)."""
    value = result.get("value") if isinstance(result, dict) else None
    out = value.get("structuredContent") if isinstance(value, dict) else None
    code = out.get("exit_code") if isinstance(out, dict) else None
    return "passed" if code == 0 and _goose_ok(result) else "failed"


def _goose_call(part: dict[str, object]) -> tuple[str, dict[str, object]]:
    """Read a Goose tool request's tool and its arguments.

    A Goose toolRequest's tool, by the part of its name after the last "__" (as its tool_hooks.rs
    categorize_tool), and its arguments; ("", {}) for one it couldn't parse."""
    call = part.get("toolCall")
    value = call.get("value") if isinstance(call, dict) and call.get("status") == "success" else None
    if not isinstance(value, dict):
        return ("", {})
    args = value.get("arguments")
    return (str(value.get("name") or "").rsplit("__", 1)[-1], args if isinstance(args, dict) else {})


def _edit_of(path: str, cwd: str, when: str) -> Judged:
    """Make an edit call for a path, made whole against the chat's folder.

    An edit of path, as _together gives one: made whole against the chat's folder cwd (a path relative to none
    names no file)."""
    full = path if os.path.isabs(path) else os.path.join(cwd, path) if cwd else ""
    return ("Edit", "", "", os.path.realpath(full) if full else "", when, "")


def _chat_rows(database: str, folder_sql: str, rows_sql: str, sid: str) -> tuple[str, list[tuple[object, ...]]]:
    """Read a session's folder and its rows, in order, from its agent's database, opened read-only.

    database: the agent's own (agent_goose, agent_opencode). folder_sql and rows_sql ask it for the session sid.
    ("", []) where it can't be read."""
    db = reads.at(os.path.expanduser(database), WHY)
    if not db.isfile():
        return ("", [])
    try:
        con = db.connect("mode=ro", 3)
        try:
            row = con.execute(folder_sql, (sid,)).fetchone()
            rows = con.execute(rows_sql, (sid,)).fetchall()
        finally:
            con.close()
    except sqlite3.Error:  # a database it can't open now: nothing shows a check ran
        return ("", [])
    return (str(row[0] or "") if row else "", rows)


# a Goose session's working folder, and its messages
GOOSE_FOLDER = "SELECT working_dir FROM sessions WHERE id = ?"
GOOSE_MESSAGES = "SELECT content_json, created_timestamp FROM messages WHERE session_id = ? ORDER BY id"
# an OpenCode session's folder, and its parts' data
OPENCODE_FOLDER = "SELECT directory FROM session WHERE id = ?"
OPENCODE_PARTS = (
    "SELECT p.data FROM part p JOIN message m ON m.id = p.message_id WHERE p.session_id = ? "
    "ORDER BY m.time_created, p.id"
)


def _goose(e: Event) -> List[Judged]:
    """Read Goose's messages for this session into the same calls a Claude Code transcript gives.

    Goose's messages for this session (its sessions.db, the database its history is read from) read into the calls
    _together gives for Claude Code: each shell step (a toolRequest for shell, then the toolResponse of the same id)
    with how it ended, run in the session's working_dir, and each file a write or edit changed as an Edit. From its
    source (aaif-goose/goose developer/shell.rs, conversation/message.rs, tool_result_serde.rs): a shell
    result is {status: success, value: {isError, structuredContent: {exit_code}}}, isError true for a non-zero exit
    or a timeout. The step being held isn't there yet: a step is read once Goose saves its result."""
    sid = e.get("session_id")
    if not isinstance(sid, str) or not _AGENT_ID.fullmatch(sid):
        return []  # an ID that isn't one names no session of its: nothing shows a check ran
    cwd, rows = _chat_rows(agent_goose.SESSIONS_DB, GOOSE_FOLDER, GOOSE_MESSAGES, sid)
    out: List[Judged] = []
    asked: dict[str, tuple[str, dict[str, object]]] = {}
    for raw, ts in rows:
        try:
            parts = json.loads(str(raw))
        except ValueError:  # a message it couldn't have written whole: the rest still counts
            continue
        for part in parts if isinstance(parts, list) else []:
            pid = str(part.get("id") or "") if isinstance(part, dict) else ""
            if not pid:
                continue
            if part.get("type") == "toolRequest":
                asked[pid] = _goose_call(part)
                continue
            if part.get("type") != "toolResponse" or pid not in asked:
                continue
            tool, args = asked.pop(pid)
            result, cmd, path = part.get("toolResult"), args.get("command"), args.get("path")
            if tool == "shell" and isinstance(cmd, str) and cmd.strip():
                out.append(("Bash", cmd.strip(), cwd, "", str(ts), _goose_ended(result)))
            elif tool in ("write", "edit", "text_editor") and cmd != "view" and isinstance(path, str) and path:
                if _goose_ok(result):
                    out.append(_edit_of(path, cwd, str(ts)))
    return out


def _opencode(e: Event) -> List[Judged]:
    """Read OpenCode's parts for this chat into the same calls a Claude Code transcript gives.

    OpenCode's parts for this chat (its opencode.db, the database its history is read from; a subagent's step reads
    its own child session, agent_id, as Claude Code's reads its agent's transcript) read into the calls _together
    gives for Claude Code: each finished bash step with its exit code (state.metadata.exit), run in its workdir or
    the session's directory, and each file an edit, write or apply_patch changed as an Edit. From its source, read
    (anomalyco/opencode v1.19.6 tool/shell.ts, edit.ts, write.ts, apply_patch.ts): a tool part is {type: tool,
    tool, state: {status, input, metadata, time}}, its exit null for a step killed by a timeout or an abort. The step
    being held isn't there yet: a step is read once it ends."""
    sid = e.get("agent_id") if e.get("agent_type") == "subagent" else e.get("session_id")
    if not isinstance(sid, str) or not _AGENT_ID.fullmatch(sid):
        return []  # an ID that isn't one names no session of its: nothing shows a check ran
    cwd, rows = _chat_rows(agent_opencode.SESSIONS_DB, OPENCODE_FOLDER, OPENCODE_PARTS, sid)
    out: List[Judged] = []
    for (raw,) in rows:
        try:
            d = json.loads(str(raw))
        except ValueError:  # a part it couldn't have written whole: the rest still counts
            continue
        state = d.get("state") if isinstance(d, dict) and d.get("type") == "tool" else None
        if not isinstance(state, dict) or state.get("status") not in ("completed", "error"):
            continue  # a step still running is read once it ends
        args, meta, at = state.get("input"), state.get("metadata"), state.get("time")
        args, meta = (args if isinstance(args, dict) else {}), (meta if isinstance(meta, dict) else {})
        when, done = str(at.get("end") or "") if isinstance(at, dict) else "", state.get("status") == "completed"
        cmd = args.get("command")
        if d.get("tool") == "bash" and isinstance(cmd, str) and cmd.strip():
            code = meta.get("exit")
            ended = "passed" if done and code == 0 and type(code) is int else "failed"
            out.append(("Bash", cmd.strip(), agent_shared.step_folder(cwd, args.get("workdir")), "", when, ended))
            continue
        if not done or d.get("tool") not in ("edit", "write", "apply_patch"):
            continue
        files = meta.get("files") if d.get("tool") == "apply_patch" else [{"filePath": args.get("filePath")}]
        for f in files if isinstance(files, list) else []:
            for k in ("filePath", "movePath"):
                path = f.get(k) if isinstance(f, dict) else None
                if isinstance(path, str) and path:
                    out.append(_edit_of(path, cwd, when))
    return out


def _result(r: dict[str, object]) -> dict[str, str]:
    """Read how each tool call in a Claude Code result line ended, by the call's ID.

    {tool call id: how it ended} for a Claude Code tool result line: "failed" for an error (a non-zero exit, a
    refusal), a non-zero exit Claude Code read as fine (grep's "No matches found": returnCodeInterpretation) or a run
    stopped part way (interrupted); "bg:<job id>" for one sent to the background, which its notice ends; else
    "passed". toolUseResult is read only beside a line's one result, the only shape Claude Code writes."""
    m = r.get("message")
    content = m.get("content") if r.get("type") == "user" and isinstance(m, dict) else None
    blocks = (
        [b for b in content if isinstance(b, dict) and b.get("type") == "tool_result"]
        if isinstance(content, list)
        else []
    )
    tr = r.get("toolUseResult") if len(blocks) == 1 else None
    tr = tr if isinstance(tr, dict) else {}
    out: dict[str, str] = {}
    for b in blocks:
        tid = b.get("tool_use_id")
        if not isinstance(tid, str) or not tid:
            continue
        bg = tr.get("backgroundTaskId")
        if b.get("is_error") is True or tr.get("returnCodeInterpretation") or tr.get("interrupted") is True:
            out[tid] = "failed"
        elif isinstance(bg, str) and bg:
            out[tid] = "bg:" + bg
        elif len(blocks) == 1:
            out[tid] = "passed"
        # several results in one line: whether one was sent to the background can't be told, so none is read
    return out


def _notice(r: dict[str, object]) -> dict[str, bool]:
    """Read whether each background job a notice in this line says is over exited 0, by the job's ID.

    {job id: whether it exited 0}, as bgjobs.notice_ends reads the notices Claude Code itself writes
    (bgjobs.read_task_notices), never a quote of one."""
    return {job: passed for job, _, passed in bgjobs.notice_ends(bgjobs.read_task_notices(r))}


def _judged(calls: List[Call], results: dict[str, str], notices: dict[str, bool]) -> List[Judged]:
    """Put how each shell call ended in place of its ID.

    The calls with how each Bash call ended in place of its id: its result, a background job's by its notice
    ("waiting" until one comes), "waiting" for a call with no result written yet."""

    def ended(tool: str, tid: str) -> str:
        if tool != "Bash":
            return ""
        got = results.get(tid, "waiting") if tid else "waiting"
        if not got.startswith("bg:"):
            return got
        ok = notices.get(got[3:])
        return "waiting" if ok is None else "passed" if ok else "failed"

    return [(t, c, at, f, when, ended(t, tid)) for t, c, at, f, when, tid in calls]


def _tokens(cmd: str) -> List[str]:
    """Split a command into its words and the operators between its parts.

    cmd's words and the operators between its parts, heredocs' text out and each new line a `;`. A redirect shlex
    splits at its & (`2>&1` as `2>`, `&`, `1`) is one word again. [] when a quote doesn't close: nothing in it counts."""
    text = cmdwords.uncommented(tool_call.shell(cmd)).replace("\\\n", " ").replace("\n", ";")
    try:
        toks = shwords.split_words(text, ";&|")
    except ValueError:
        return []
    out: List[str] = []
    for t in toks:
        if out and out[-1] == "&" and len(out) > 1 and out[-2].endswith(">") and t not in _OPS:
            out[-2:] = [out[-2] + "&" + t]  # 2> & 1 → 2>&1
        elif out and out[-1] == "&" and t.startswith(">"):
            out[-1] = "&" + t  # & > log → &>log: both outputs to a file, not sent to the background
        else:
            out.append(t)
    return out


def _run(w: List[str]) -> List[str]:
    """Give a part's words as what it runs, without wrappers or redirects.

    A part's words as what it runs: wrappers off (VAR=x, env, timeout), and its redirects, which only say where
    its output goes."""
    out: List[str] = []
    skip = False
    for t in cmdwords.strip(w):
        if skip:
            skip = False
            continue
        r = t.lstrip("0123456789")  # 2>&1, >out.txt, >> log, <in, &>out
        if not r.startswith((">", "<", "&>")):
            out.append(t)
            continue
        target = r.lstrip("&<>")
        skip = not target  # `>` alone: the next word is its file
    return out


def _parts(cmd: str, cwd: str, every: bool = False) -> List[tuple[List[str], Optional[str]]]:
    """List each part of a command that surely runs to its end, with the folder it runs in.

    Each part of cmd that surely runs to its end (not after `||`, not sent off with `&`; every: all of them), as
    what it runs (_run), with the folder it runs in (_split); never a `cd`."""
    return [(w, d) for w, d, before, after in _split(cmd, cwd) if w[0] != "cd" and (every or _surely(before, after))]


def _surely(before: str, after: str) -> bool:
    """Tell whether a part surely runs to its end.

    A part that surely runs to its end: not after `||`, not sent off with `&`."""
    return before != "||" and after != "&"


def _split(cmd: str, cwd: str) -> List[tuple[List[str], Optional[str], str, str]]:
    """List each part of a command with its words, its folder and the operators around it.

    Each part of cmd with words, `cd`s too, as (what it runs (_run), the folder it runs in, the operator before it,
    the operator after it (";" for the last)). The folder: cwd, then each `cd <dir>` joined on by `&&`, or by anything
    else when <dir> is a folder on the Mac; None once that can't be told (a `cd` to a variable, or to a folder that
    isn't there that the next part runs after even when it failed)."""
    out: List[tuple[List[str], Optional[str], str, str]] = []
    folder: Optional[str] = cwd or None
    words: List[str] = []
    before = ";"
    for t in _tokens(cmd) + [";"]:
        if t not in _OPS:
            words.append(t)
            continue
        w = _run(words)
        if w and w[0] == "cd":
            d = os.path.expanduser(w[1] if len(w) > 1 else "~")
            to = os.path.normpath(os.path.join(folder or "", d))
            # joined by && the next part runs only once it worked; joined otherwise (`cd x; check`, which must
            # count too, or the check is run again), a folder that's there is where it went
            ok = folder is not None and "$" not in d and "`" not in d and (t == "&&" or reads.is_folder(to, WHY))
            folder = to if ok else None
            out.append((w, folder, before, t))
        elif w:
            out.append((w, folder, before, t))
        words, before = [], t
    return out


def _pipefail(w: List[str]) -> bool:
    """Tell whether a part makes a pipe's exit code its first failing part's.

    A part that makes a pipe's exit code its first failing part's: `set -o pipefail`, `set -euo pipefail`,
    `setopt pipefail` (zsh, Claude Code's shell on a Mac)."""
    if w and w[0] == "setopt":
        return any(x.replace("_", "").lower() == "pipefail" for x in w[1:])
    return (
        bool(w)
        and w[0] == "set"
        and any(x == "pipefail" and w[i].startswith("-") and "o" in w[i] for i, x in enumerate(w[1:]))
    )


def _exit_is_its(parts: List[tuple[List[str], Optional[str], str, str]], k: int, pipefail: bool) -> bool:
    """Tell whether the command's exit code 0 means part k exited 0.

    Whether the command's exit code 0 means part k exited 0: every operator after it is `&&`, or a pipe once
    pipefail is set. After a `;`, `||` or `&`, or a pipe without pipefail, the code is another part's. Part k itself
    is one that surely runs to its end (_surely, checked before)."""
    return all(after == "&&" or (after == "|" and pipefail) for _, _, _, after in parts[k:-1])


def _commit_in(cmd: str, cwd: str) -> Optional[str]:
    """Give the folder a command's commit runs in, or None when it runs none.

    The folder cmd's `git commit` runs in, or None when it runs none (commit_of)."""
    got = commit_of(cmd, cwd)
    return got[0] if got else None


def commit_of(cmd: str, cwd: str) -> Optional[tuple[str, List[str]]]:
    """Find the commit a command runs, with the folder it runs in, or None when it runs none.

    (the folder cmd's `git commit` runs in, that command's words), or None when it runs none. Read part by part, so
    a quoted word that only names a commit (a grep, an echo, a message) isn't one, and `bash -c '…'` or `eval '…'` is
    read inside. The folder: its `git -C <dir>`, else after its cds; cwd when a cd went to a variable. The words are
    keygate's, to read the commit's own flags from the same parse. This is the holds' reading (keygate, held): a
    commit after a loop's or an if's own words, by git's path, or in a `$(…)` isn't one here, since reading them would
    widen both refusals (docs/architecture/gate.md, finding 2); runs_commit reads them for stamping."""
    return next(_commits(cmd, cwd, whole=False), None)


def runs_commit(cmd: str, cwd: str) -> bool:
    """Tell whether a command runs git commit anywhere in it, as the shell runs it.

    For stamping a commit with its task and the after-hook's notes: commit_of's reading, and also a part after a loop's
    or an if's own words (`do`, `then`, `{`, `!`; cmdwords.led), git named by its path (`/usr/bin/git commit`), and
    each `$(…)` or backquoted command (cmdwords.runs). Only text that names a commit without running it (a grep's
    pattern, an echo, a message) isn't one."""
    return next(_commits(cmd, cwd, whole=True), None) is not None


def _commits(cmd: str, cwd: str, whole: bool) -> Iterator[tuple[str, List[str]]]:
    """Give each commit a command runs, with the folder it runs in and its words.

    whole: read it as the shell runs it (runs_commit); else as the holds read it (commit_of)."""
    for part, d in _parts(cmd, cwd, every=True):
        w = cmdwords.led(part) if whole else part
        if not w:
            continue
        name = os.path.basename(w[0])
        inner = cmdwords.shell_c(w)
        if inner is None and name == "eval":
            inner = " ".join(w[1:])
        if inner is not None:
            yield from _commits(inner, d or cwd, whole)
        elif name == "git" and gitcmd.COMMIT_CMD.match(shlex.join(["git", *w[1:]] if whole else w)):
            step = gitcmd.git_args(w, d or cwd)
            yield (step[1], w) if step else (d or cwd, w)
    if whole:
        for _, _, inside in cmdwords.runs(cmdwords.without_heredocs(cmd)):
            yield from _commits(inside, cwd, whole)


def _guarded(w: List[str]) -> bool:
    """Tell whether a part of a command is a step these holds guard.

    A part of a command that's a step these holds guard: `git commit` or `gh pr merge`."""
    name = os.path.basename(w[0]) if w else ""
    if name == "git":
        return bool(gitcmd.COMMIT_CMD.match(shlex.join(w)))
    return "merge" in mergegate.steps_in(shlex.join(w))


def _ran(cmd: str, at: str, ended: str) -> tuple[List[tuple[List[str], Optional[str], str, str]], str]:
    """Give a shell call's parts and how it ended.

    A Bash call's parts (_split) and how it ended. For the call being held ("held"), only the parts before its
    guarded step, joined to it by `&&`: that step runs only once they exit 0, so they passed; joined by anything else
    (`;`, `||`, `|`), none of them is known to."""
    parts = _split(cmd, at)
    if ended != "held":
        return parts, ended
    g = next((k for k, (w, _, _, _) in enumerate(parts) if _guarded(w)), None)
    return (parts[:g] if g is not None and parts[g][2] == "&&" else []), "passed"


def _without_held(e: Event, calls: List[Call], results: dict[str, str]) -> List[Call]:
    """Leave out the call being held from the calls.

    calls without the one being held: Claude Code writes a call to its transcript before its PreToolUse hook runs,
    so with no result yet it would read as a run still going, and hold itself every time. Found by the
    event's tool_use_id; with none, the last call when it's that same Bash command with no result written."""
    tid = e.get("tool_use_id")
    if isinstance(tid, str) and tid:
        return [c for c in calls if c[5] != tid]
    inp = e.get("tool_input") or {}
    cmd = inp.get("command") if isinstance(inp, dict) else None
    last = calls[-1] if calls else None
    if last and last[0] == "Bash" and isinstance(cmd, str) and last[1] == cmd.strip() and last[5] not in results:
        return calls[:-1]
    return calls


def _held_call(e: Event) -> List[Judged]:
    """Give the shell call being held, as the last call.

    The Bash call being held, as the last call, its parts before the guarded step read by _ran."""
    inp = e.get("tool_input") or {}
    cmd = inp.get("command") if isinstance(inp, dict) else None
    if e.get("tool_name") != "Bash" or not isinstance(cmd, str):
        return []
    return [("Bash", cmd.strip(), str(e.get("cwd") or ""), "", "", "held")]


def _cursor(e: Event) -> List[Judged]:
    """Read what Cursor's hooks said of this chat's steps into the calls a Claude Code transcript gives.

    Cursor's transcripts carry no step's result, so its hooks' are read (hook_steps): each shell step the hook before
    it let run, with its command and folder, ended as the hook after it said by the same tool_use_id ("passed" or
    "failed"), "waiting" while no end says either; and each file an edit changed. The step being held was never let
    run, so it isn't there."""
    import flags, hook_steps

    out: List[Judged] = []
    at: dict[str, int] = {}  # a shell step's place in out, by its tool_use_id
    for d in hook_steps.read(flags.find_data_home(), agentio.session_id(e)):
        step, cwd, when = str(d.get("step") or ""), str(d.get("cwd") or ""), str(d.get("at") or "")
        cmd, edit, ended = d.get("cmd"), d.get("edit"), d.get("ended")
        if isinstance(cmd, str):
            at[step] = len(out)
            out.append(("Bash", cmd, cwd, "", when, "waiting"))
        elif isinstance(edit, str) and edit:
            out.append(_edit_of(edit, cwd, when))
        elif ended in ("passed", "failed") and step in at:
            out[at[step]] = (*out[at[step]][:5], str(ended))
    return out


def _checks_near(cmd: str, paths: List[str], cwd: str) -> List[str]:
    """List the checks the person set for each repo a step names, before a commit and before a merge.

    By every folder it names, as not_passed places it (_folders): the one it runs in, each its command goes to, and
    each edited file's."""
    calls: List[Judged] = [_edit_of(p, cwd, "") for p in paths] + ([("Bash", cmd, cwd, "", "", "")] if cmd else [])
    repos = map(repotop.choices, dict.fromkeys(_folders(calls)))
    return [check for c in repos for check in (*c["checks"], *c["checks_main"])]


def reads_step(cmd: str, paths: List[str], cwd: str) -> bool:
    """Whether a step Cursor is about to run is in a repo with checks set.

    Only there do commits or merges read it back. In any other repo nothing reads the step, so nothing of it is kept
    (before_tool.kept_step)."""
    return bool(_checks_near(cmd, paths, cwd))


# A redirect at each end of a part clean_step wrote. _run drops both and takes no wrapper from behind the first, so the
# part is read as the words it was written with: `2>&1 A=b` runs `A=b`, which alone would be read as no part at all.
_EDGE = "2>/dev/null"


def clean_step(cmd: str, cwd: str) -> str:
    """Take keys and logins out of a command so that the holds still read the same steps in it.

    For a command that's saved and read back (before_tool.kept_step). Keys go from the whole of it. A login's pattern
    (redact.LOGIN) can run on past a quote into the next command, so a command that holds one is split first, by the
    holds' own reading (_tokens, _run), and each word is cleaned alone: no login takes another word, or an operator, with
    it. One of the person's own checks stays as they typed it (repochoices keeps it too), or its run wouldn't be known
    for it. Of a command that can't be split (a quote never closes), "" is kept: the holds read no step in it, and cleaned
    whole it could lose that quote and be read."""
    import redact

    text = redact.scrub_secrets(cmd, redact.BEFORE_LOGIN)[0]
    if redact.scrub_secrets(text, redact.LOGIN_ONLY)[0] == text:
        return text
    checks = _checks_near(text, [], cwd)
    if text in (c.strip() for c in checks):
        return text
    kept = {tuple(_run(_tokens(c))) for c in checks}
    out: List[str] = []
    words: List[str] = []
    for t in _tokens(text) + [";"]:
        if t not in _OPS:
            words.append(t)
            continue
        ran = _run(words)
        clean = shlex.join(ran if tuple(ran) in kept else _without_logins(ran))
        out += [f"{_EDGE} {clean} {_EDGE}" if ran else "", t]
        words = []
    return " ".join(out[:-1])


def _without_logins(words: List[str]) -> List[str]:
    """Take the logins out of the words of one part of a command.

    A word that holds one is cut where the login starts. One written with no quotes (`echo Authorization: Bearer …`) is
    spread over words with no space in them, so each run of those is then read together. A word with a space was quoted
    and ends where its quote did, so `git -c '…: Bearer ' merge x` keeps its merge."""
    import redact

    cut: List[str] = []
    for w in words:
        clean = redact.scrub_secrets(w, redact.LOGIN_ONLY)[0]
        cut.append(w if clean == w else os.path.commonprefix([w, clean]) + redact.KEY)
    out: List[str] = []
    for spaced, group in itertools.groupby(cut, lambda w: bool(re.search(r"\s", w))):
        run = list(group)
        out += run if spaced else redact.scrub_secrets("\t".join(run), redact.LOGIN_ONLY)[0].split("\t")
    return out


def _codex_of(e: Event) -> List[Judged]:
    """Read the Codex session file this event names into calls, as _codex does; none where it names none.

    The file is the event's transcript_path."""
    path = e.get("transcript_path")
    return _codex(path) if isinstance(path, str) and path else []


# each agent whose own record isn't a Claude Code transcript, by the reader of its calls; Claude Code's is the default
_READERS: dict[str, Callable[[Event], List[Judged]]] = {
    "codex": _codex_of,
    "copilot": _copilot,
    "goose": _goose,
    "opencode": _opencode,
    "cursor": _cursor,
}


def _transcript(e: Event) -> str:
    """Find the record of the calls this commit's agent made.

    The record of the calls this commit's agent made: the chat's transcript, or for an agent Claude Code started,
    its own file beside it (<chat>/subagents/agent-<agent_id>.jsonl, as bgjobs.agent_files reads them)."""
    path = e.get("transcript_path")
    if not isinstance(path, str) or not path:
        return ""
    agent = e.get("agent_id")
    if agent is None:
        return path
    if not isinstance(agent, str) or not _AGENT_ID.fullmatch(agent):
        return ""  # an ID that isn't one names no file of its: nothing shows a check ran
    return os.path.join(bgjobs.find_subagents_folder(path), f"agent-{agent}.jsonl")


def _together(e: Event) -> List[Judged]:
    """Give the calls whose checks count for this commit, in the order they were made.

    The calls whose checks count for this commit: its agent's own, and for an agent Claude Code started, its chat's
    too, in the order they were made, so a check the chat ran after the agent's last edit counts for the agent's
    commit, and an edit the chat made after the agent's run restarts it, so an agent never reruns the whole suite its
    chat just ran. Without a time on every call they can't be put
    in order, so the agent's own are read alone, as before. Every other agent in READS: its own record (_READERS), then
    the call being held."""
    reader = _READERS.get(agentio.agent_of(e))
    if reader:
        return reader(e) + _held_call(e)
    mine, results, notices = _read(_transcript(e))
    found, mine = bool(mine), _without_held(e, mine, results)
    chat = e.get("transcript_path")
    # an agent ID that names no file of its (or isn't one) shows no call of the agent's: nothing ran for it
    if e.get("agent_id") is None or not found or not isinstance(chat, str) or not chat:
        return _judged(mine, results, notices) + _held_call(e)
    theirs, their_results, their_notices = _read(chat)
    theirs = [c for c in theirs if c[5] != e.get("tool_use_id")]
    # a job's notice can come in either file; a call's result is in its own
    every_result, every_notice = {**their_results, **results}, {**their_notices, **notices}
    both = mine + theirs
    if not both or not all(c[4] for c in both):
        return _judged(mine, every_result, every_notice) + _held_call(e)
    # stable: one line's calls keep order
    return _judged(sorted(both, key=lambda c: c[4]), every_result, every_notice) + _held_call(e)


def held(yes: rulebook.Yes, e: Event, cmd: object) -> Optional[rulebook.Said]:
    """Say why a commit waits, naming each check not passed since the last edit, or None.

    cmd: the Bash command about to run (preflight read it), else None. the agents in READS: Grok Build's
    transcripts had no session to check against, so its commits go on as before."""
    if agentio.agent_of(e) not in READS or not isinstance(cmd, str):
        return None
    folder = _commit_in(cmd, str(e.get("cwd") or ""))
    missing = not_passed(e, folder, "checks") if folder is not None else []
    if not missing:
        return None
    return yes.refuse(_said("this repo's checks before a commit", missing, "commit again"))


def _said(which: str, missing: List[tuple[str, str]], then: str) -> str:
    """Say why the step waits, with each case's checks and what to do.

    Why the step waits: each case's checks named with what to do (_SAID), then the step to take once they pass."""
    by = [(how, [c for c, h in missing if h == how]) for how in _SAID]
    parts = [f"{which} " + _SAID[how].format(named=_named(cs)) for how, cs in by if cs]
    return ". ".join(parts) + f". Once each one's last run passes, {then}."


def merge_held(
    yes: rulebook.Yes, e: Event, folder: Optional[str], named: str, default: str, head: str
) -> Optional[rulebook.Said]:
    """Say why a merge into the default branch waits for the person's checks, or None.

    At Claude's `gh pr merge` of a PR into the default branch (mergestage.held), run in folder: the person's checks
    before a merge into it (repochoices checks_main) not run since the last change there (not_passed), else None. A
    merge of the default branch in after them needs only the checks before a commit run since (_brings_default says
    which merges), so a default branch that moves faster than the whole suite runs never holds the merge for good.
    head is the PR's branch, as GitHub names it (mergestage reads it from the PR): only its copy's edits, and pushes of
    it from another copy, count against the checks. The agents in READS only, as held()."""
    if agentio.agent_of(e) not in READS or not folder:
        return None
    missing = not_passed(e, folder, "checks_main", default, head)
    if not missing:
        return None
    return yes.refuse(
        _said("this repo's checks before a merge into the default branch", missing, f"merge {named} again")
    )


# the git steps that bring other code into a checkout: after one, the checks run before it ran on other code
BRINGS = ("merge", "pull", "rebase", "cherry-pick", "revert", "am")


# the git steps that change a checkout's files, or the commit its branch is at, with no edit: after one, the
# checks ran on other code. Each one's forms that leave the files alone are not among them (_moves)
MOVES = ("reset", "checkout", "switch", "restore", "stash", "apply", "clean", "rm", "mv", "update-ref")
_STASH_KEEPS = ("list", "show", "drop", "clear", "create", "store")  # `git stash <these>` leave the files alone
# `git apply` with one of these and no --apply only reads
_APPLY_READS = ("--check", "--stat", "--numstat", "--summary")
GH_MOVES = (("pr", "checkout"), ("repo", "sync"))  # gh's steps that change the checkout it runs in


def _git_step(w: List[str]) -> int:
    """Find where git's step is in a part of a command, or 0 when it's not git.

    Where git's step is in a part of a command that's `git <step>`, past git's own options (gitcmd.git_args), else
    0."""
    got = gitcmd.git_args(w, "")
    return len(w) - len(got[0]) if got else 0


def _verb(w: List[str]) -> int:
    """Find where git's step is in a part that brings other code in, or 0.

    Where git's step is in a part of a command that's `git <one of BRINGS>`, else 0."""
    i = _git_step(w)
    return i if i and w[i] in BRINGS else 0


def _moves(w: List[str]) -> bool:
    """Tell whether a part of a command changes a checkout's files with no edit.

    A part of a command that's `git <one of MOVES>` or `gh <one of GH_MOVES>`, but the forms that leave the files
    alone: a stash step that keeps them (`git stash list`), a new branch made at HEAD with nothing else named (`git
    checkout -b x`, `git switch -c x`), a restore of the index only (`git restore --staged`), an apply that only reads
    (`git apply --check`) and an rm from the index only (`git rm --cached`)."""
    if w and os.path.basename(w[0]) == "gh":
        return tuple(w[1:3]) in GH_MOVES
    i = _git_step(w)
    if not i or w[i] not in MOVES:
        return False
    step, rest = w[i], w[i + 1 :]
    flags = [x for x in rest if x.startswith("-")]
    short = "".join(x[1:] for x in flags if not x.startswith("--"))  # -SW: -S and -W
    if step == "stash":
        return not rest or rest[0] not in _STASH_KEEPS
    if step in ("checkout", "switch") and rest and rest[0] in ("-b", "-c"):
        return len(rest) != 2
    if step == "restore":
        staged = "--staged" in flags or "S" in short
        return not staged or "--worktree" in flags or "W" in short
    if step == "apply":
        return "--apply" in flags or not any(x in _APPLY_READS for x in flags)
    if step == "rm":
        return "--cached" not in flags
    return True


def _git_at(w: List[str], d: str) -> str:
    """Give the folder a git part of a command works in.

    The folder a part of a command that runs in d works in: its `git -C <dir>`s joined on, else d."""
    got = gitcmd.git_args(w, d)
    return got[1] if got else d


def _git_ats(w: List[str], d: str) -> List[str]:
    """List the folders a part of a command counts as changing.

    The folders a part of a command that runs in d counts as changing: d and, for `git -C <dir>`, that dir too
    (_git_at). Both, since a hold may never free a case main held: main placed every step at the shell's folder."""
    at = _git_at(w, d)
    return [d] if at == d else [d, at]


def _brings(w: List[str]) -> bool:
    """Tell whether a part of a command brings other code in.

    A part of a command that's `git <one of BRINGS>`."""
    return _verb(w) > 0


def _named(missing: List[str]) -> str:
    return ", ".join(f"`{c}`" for c in missing)


def _brings_default(w: List[str], default: str) -> bool:
    """Tell whether a part merges in only the remote's copy of the default branch.

    A part of a command that's `git merge` of the remote's copy of the default branch and nothing else
    (`git merge --no-edit origin/main`): its commits each passed the checks before landing there. A local copy can
    hold commits that never did, a pull can rebase by git's settings, and a second branch named brings others."""
    i = _verb(w)
    named = [x for x in w[i + 1 :] if not x.startswith("-")] if i else []
    return bool(default) and w[i] == "merge" and named in ([f"origin/{default}"], [f"upstream/{default}"])


def not_passed(
    e: Event, folder: str, key: Literal["checks", "checks_main"], default: str = "", head: str = ""
) -> List[tuple[str, str]]:
    """List each of the person's checks for a repo whose last run since the last edit didn't pass.

    (check, "none" or how its last run ended, a _SAID key) for each of the person's checks of this key for folder's
    repo (repochoices.KEYS) whose last run in that checkout since this chat's last edit there didn't pass, read from
    its transcript (_together). For checks_main, a merge of default in since isn't that edit when the checks before a
    commit ran after it (merge_held); with none set, it is. For checks_main, every work copy of the repo is one
    checkout (_shared), when every one the chat touched can be placed, where head (the PR's branch) says which copy is
    the merge's."""
    choices = repotop.choices(folder)
    checks = choices[key]
    if not checks:
        return []
    calls = _together(e)
    if key == "checks_main":
        shared: dict[str, str] = {}
        if _shared(folder, calls, shared):
            return _not_passed(calls, folder, checks, choices["checks"], default, lambda d: shared[d], _own, head)
    return _not_passed(calls, folder, checks, choices["checks"] if key == "checks_main" else [], default, _own)


def _own(d: str) -> str:
    """Give the checkout a folder is in, as for a commit.

    The checkout a folder is in, as for a commit: its own top (repotop: never a folder the person didn't tick)."""
    return repotop.toplevel(d) or os.path.realpath(d)


def _folders(calls: List[Judged]) -> List[str]:
    """List every folder the calls name.

    Every folder the calls name: each edited file's, each shell's, and each folder a command cds to."""
    out: List[str] = []
    for tool, cmd, at, path, _, _ in calls:
        if tool in EDITS and path:
            out.append(os.path.dirname(path))
        if tool == "Bash":
            out += [x for w, d in _parts(cmd, at, every=True) if d is not None for x in _git_ats(w, d)]
            if at:
                out.append(at)
    return out


def _shared(folder: str, calls: List[Judged], into: dict[str, str]) -> bool:
    """Place every work copy of a repo as one place for a merge into the default branch.

    For a merge into the default branch, every work copy of a repo is one place: fills `into` with
    each folder's place, the repo's shared git folder for one in a ticked repo (gitplace.find_git_dirs on its top, which
    needs no branch settled), else its own top. False, and the whole check reads each copy as its own (the commit's
    rule), when a ticked repo's copy can't be placed that way: a change there couldn't be told from one elsewhere."""
    for d in [folder] + _folders(calls):
        if d in into:
            continue
        top = repotop.toplevel(d)  # "" for a folder the person didn't tick: nothing in it is read
        if not top:
            into[d] = os.path.realpath(d)
            continue
        dirs = gitplace.find_git_dirs(top, WHY)
        if dirs is None:
            return False
        into[d] = os.path.realpath(dirs[1])
    return True


def _moved(parts: List[tuple[List[str], Optional[str], str, str]], here: str, checkout: Callable[[str], str]) -> bool:
    """Tell whether a shell call changes the checkout's files here with no edit.

    A Bash call's parts (_split) hold one that may run (after `||` or sent off with `&` too) and changes the files
    of the checkout here with no edit (_moves). A part whose folder can't be told counts."""
    return any(_moves(w) and (d is None or here in map(checkout, _git_ats(w, d))) for w, d, _, _ in parts)


def _branch_at(d: str) -> str:
    """Read the branch checked out in a folder, empty when it can't be told.

    The branch checked out in d, read from git's files now; "" when they don't settle one (detached, unread)."""
    place = gitplace.find_checkout(d, WHY)
    return place.branch or "" if place else ""


def _sends(w: List[str], at: str, head: str) -> bool:
    """Tell whether a push part may send the PR's head branch.

    A `git push` part run in at may send the PR's head branch (gitcmd.read_pushed_branches reads its refspecs; `HEAD`
    and no refspec at all are the branch checked out in at now). A head not known, a refspec the shell makes and a
    branch checked out that git's files don't settle all count."""
    text = shlex.join(w)
    m = gitcmd.PUSH_CMD.search(text)
    sent = gitcmd.read_pushed_branches(text, m) if m and head else gitcmd.UNREAD
    if isinstance(sent, str):  # UNREAD
        return True
    pairs = [("HEAD", "HEAD")] if sent is None else list(sent)
    if any(dst == "HEAD" for _, dst in pairs):
        current = _branch_at(at)
        if not current:
            return True
        pairs = [(src, current if dst == "HEAD" else dst) for src, dst in pairs]
    return any(dst == head for _, dst in pairs)


def _pushed_from(
    parts: List[tuple[List[str], Optional[str], str, str]],
    own: str,
    head: str,
    here: str,
    checkout: Callable[[str], str],
    copy_of: Optional[Callable[[str], str]],
) -> bool:
    """Tell whether a shell call may push the PR's branch from another copy of the repo.

    A Bash call's parts hold a `git push` of the PR's head branch (_sends) that may run from a copy of the repo here
    other than the merge's own: it can put code no check ran on onto the PR. A part whose folder can't be told counts.
    Never with no copy_of: each copy is its own place, where a push changes none of its files."""
    if not copy_of:
        return False
    for w, d, _, _ in parts:
        i = _git_step(w)
        if not i or w[i] != "push":
            continue
        if d is None:
            return True
        at = _git_at(w, d)
        if checkout(at) == here and copy_of(at) != own and _sends(w, at, head):
            return True
    return False


def _edited(
    path: str, own: str, head: str, here: str, checkout: Callable[[str], str], copy_of: Optional[Callable[[str], str]]
) -> bool:
    """Tell whether an edit of a path counts as a change here.

    An edit of path counts as a change here: one whose file isn't named can't be placed, so it counts; with copy_of,
    only in the merge's own copy or one with the PR's branch checked out (head), since another copy's code reaches the
    PR only by a push of that branch (_pushed_from). A check run in another copy for its own commit doesn't make it
    the PR's. With head not known (an answer with no branch), which copy holds the PR's branch can't be told: every copy counts."""
    if not path:
        return True
    d = os.path.dirname(path)
    if checkout(d) != here:
        return False
    return not copy_of or not head or copy_of(d) == own or _branch_at(d) == head


def _missing(
    calls: List[Judged],
    ran: List[tuple[List[tuple[List[str], Optional[str], str, str]], str]],
    wanted: List[str],
    since: int,
    here: str,
    checkout: Callable[[str], str],
) -> List[tuple[str, str]]:
    """List each wanted check whose last run here after a given call didn't pass, with how it ended.

    How it ended is "none" for no run. ran: each call's parts and how it ended (_ran)."""
    keys = [(c, tuple(_run(_tokens(c)))) for c in wanted]
    last: dict[str, str] = {}
    for i in range(since + 1, len(calls)):
        tool, cmd, at = calls[i][:3]
        if tool != "Bash":
            continue
        (parts, ended), pipefail = ran[i], False
        for k, (w, d, before, after) in enumerate(parts):
            pipefail = pipefail or _pipefail(w)
            if w[0] == "cd" or not _surely(before, after) or d is None or checkout(d) != here:
                continue
            for c, key in keys:
                if tuple(w) == key:
                    last[c] = ended if _exit_is_its(parts, k, pipefail) else "hidden"
        for c, _ in keys:  # a check of several parts, run as written: the command's own exit is its
            if calls[i][5] != "held" and at and c.strip() == cmd and checkout(at) == here:
                last[c] = ended
    return [(c, last.get(c, "none")) for c in wanted if last.get(c) != "passed"]


def _not_passed(
    calls: List[Judged],
    folder: str,
    checks: List[str],
    light: List[str],
    default: str,
    checkout: Callable[[str], str],
    copy_of: Optional[Callable[[str], str]] = None,
    head: str = "",
) -> List[tuple[str, str]]:
    """List each check not passed since the last change here, read from the calls.

    not_passed's reading of the calls, with `checkout` saying which place each folder is in. copy_of, given when
    every copy of the repo is one place (_shared), names each folder's own work copy: there an edit counts only in the
    merge's own copy or the PR branch's (_edited), and a push of the PR's head branch (head; "" when not known: every push) from any other copy
    counts (_pushed_from). A check run in any copy counts: every copy is one place for the checks."""
    here = checkout(folder)
    ran = [_ran(cmd, at, ended) if tool == "Bash" else ([], ended) for tool, cmd, at, _, _, ended in calls]
    mine = copy_of(folder) if copy_of else ""

    def brought(i: int) -> List[List[str]]:
        """List call i's parts that surely run here and bring other code in, by a git step in BRINGS."""
        return [
            w
            for w, d, before, after in ran[i][0]
            if w[0] != "cd"
            and _surely(before, after)
            and d is not None
            and _brings(w)
            and here in map(checkout, _git_ats(w, d))
        ]

    def changed(i: int) -> bool:
        """Tell whether call i changed the code here.

        An edit of a file here (one whose file isn't named can't be placed: it counts as here), or a git step that
        brings other code into this checkout (BRINGS: a merge of the default branch after the checks ran), or a git
        step that changes its files with no edit (moved)."""
        tool, path = calls[i][0], calls[i][3]
        if tool in EDITS:
            return _edited(path, mine, head, here, checkout, copy_of)
        moved = bool(brought(i)) or _moved(ran[i][0], here, checkout)
        return moved or _pushed_from(ran[i][0], mine, head, here, checkout, copy_of)

    def main_in(i: int) -> bool:
        """Tell whether a shell call's only changes here are merges of the default branch in."""
        here_parts = brought(i)
        return bool(here_parts) and all(_brings_default(w, default) for w in here_parts)

    # the last change here, looked for from the end
    last_edit = next((i for i in range(len(calls) - 1, -1, -1) if changed(i)), -1)
    if not light or last_edit < 0 or not main_in(last_edit):
        return _missing(calls, ran, checks, last_edit, here, checkout)
    # merges of the default branch in: the checks stand from before them, once the lighter ones ran after the last
    own = next((i for i in range(last_edit, -1, -1) if changed(i) and not main_in(i)), -1)
    return _missing(calls, ran, checks, own, here, checkout) or _missing(calls, ran, light, last_edit, here, checkout)
