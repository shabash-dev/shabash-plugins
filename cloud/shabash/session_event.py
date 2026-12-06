#!/usr/bin/env python3
"""UserPromptSubmit / Stop / Notification hook: what each Claude Code session is doing right now, as facts.

  UserPromptSubmit  you sent a prompt: Claude is working
  Stop              Claude finished its turn: it's waiting for you (and if it ended with a "NEEDS YOU:" line,
                    that line says what it needs)
  Notification      Claude Code asked for your attention (a permission prompt, or idle waiting for input)
  PostToolUse       a tool ran: if Claude was asking, you answered and it's working again (written once, not per tool);
                    in a background playbook run Shabash is running, each step counted in its run-steps file

On every prompt it also tells Claude the task this session is on, and to name the new one when the work moves on, with
its to-do list (a short file Claude writes in ~/.shabash/checklists/_now/). After the next tool runs, it moves that mark
into ~/.shabash/marks/<session>.jsonl, adds a "Task" line to events.jsonl, and writes the list as the task's checklist
(checklists/<company>/thread-<id>.md, never over one it has). Shabash splits the session at the marks.

On a prompt in a folder Shabash knows, it also hands Claude the current task's checklist (where it is, how far along,
what's next; found by the task, else the branch or session) so Claude keeps it true as the conversation changes what
the work needs.

Appends one short line to ~/.shabash/events.jsonl (or $SHABASH_HOME): the session id, the event, the time, the
folder, the first words of a prompt, and for Stop/Notification a short reason. It stays on this Mac. Never blocks or fails the session; returns at once.
"""

from __future__ import annotations

import os, sys, json  # datetime and subprocess load where they're used: after most tool calls neither is needed

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import agentio  # Codex and Cursor call this hook too
import openedchats  # the chats Shabash opened, each claimed by the prompt carrying its mark
import flags  # what this build turns on, the folders ticked in Setup, the data folder
import kinds  # the closed sets, the events filed among them (agents loads it already)
import levers  # the product's counts and windows (a copy of the engine's, like flags)
import own  # the data folder's files
import shabash_line  # the line the person sees when Shabash steps in
from base import text

# the hook's parts, one concern each: this file is its main() and the events it answers alone. A module is compiled
# once and kept between runs; the file a hook starts as is compiled on every run
import after_tool, chat_branch, chat_place, compact_note, day_start, event_log, filed_chat, mark_box, parks, prompt_note
import standing_rules, stop_sends, turns

os.umask(0o077)  # what this hook writes in ~/.shabash (transcript copies, prompt heads) is yours alone

TYPE_CHECKING = False  # never true when it runs: this hook starts on every prompt, so typing isn't loaded
if TYPE_CHECKING:
    from collections.abc import Mapping
    from session_types import Callable, Event, PlaceFn


def _asking(mark: str, kind: str, e: Event, rec: Mapping[str, object]) -> None:
    """The marker file that says Claude is asking: made by a notification that asks, removed once the person has
    answered (a tool ran, a prompt came, the turn ended). An idle notice isn't a question."""
    try:
        idle = kind == "Notification" and (
            e.get("notification_type") == "idle_prompt" or "waiting for your input" in text(rec.get("msg")).lower()
        )
        if kind == "Notification" and not idle:
            os.makedirs(os.path.dirname(mark), exist_ok=True)
            open(mark, "w").close()
        elif kind in ("Resumed", "UserPromptSubmit", "Stop") and own.exists(mark):
            os.remove(mark)
    except OSError:  # the marker is a courtesy: the next event sets it right
        pass


# the events answered on their own, before any session is recorded: a chat starting (Cursor's is told its notes;
# Claude's, compacted or resumed, its rules again), an agent the chat sent starting or finishing (agentwork: its work
# goes onto its thread's branch at the chat's Stop), and Claude Code about to compact the chat (compact_note: what its
# summary keeps)
ANSWERED_ALONE: dict[str, Callable[[Event], None]] = {
    "SessionStart": lambda e: given_again(e) if agentio.profile(e).note_each_prompt else start_note(e),
    "SubagentStart": lambda e: agent_started(e),
    "SubagentStop": lambda e: agent_stopped(e),
    "PostToolUseFailure": lambda e: step_failed(e),
    "PreCompact": lambda e: compact_note.answer(e),
}


def step_failed(e: Event) -> None:
    """A shell step failed (Claude Code's PostToolUseFailure, Cursor's postToolUseFailure): when the agent marked it
    as a run of one of its thread's checks, that check's failed result is kept (after_tool.check_ran). Nothing else is
    read or kept of it, and the agent is told nothing."""
    home, sid = flags.home(), agentio.session_id(e)
    e["cwd"] = chat_place.chat_cwd(e.get("cwd"), home, sid)
    after_tool.check_ran(e, home, sid, tell=False)


def agent_started(e: Event) -> None:
    """SubagentStart: an agent the chat sent is written down with its thread (agentwork), and told before its first
    step how to work for it: Claude Code hands this context to the agent alone. Shabash's plan reader is also told
    first which files to read, and its start is kept in the thread's log (planread). agentwork's note still goes with
    it, since an agent of the reader's name may be the person's own (rule 3: the one-branch note), and when planread
    has nothing to say it goes alone, as for any agent."""
    import agentwork, planread  # only for an agent's start and stop

    home = flags.home()
    note = agentwork.started(e, home)
    reader = planread.started(e, home) if planread.is_reader(e) else None
    said = "\n\n".join(x for x in (reader, note) if x)
    if said:
        print(json.dumps({"hookSpecificOutput": {"hookEventName": "SubagentStart", "additionalContext": said}}))


def agent_stopped(e: Event) -> None:
    """SubagentStop: an agent the chat sent finished. Held back once if it left changes uncommitted in a folder of its
    own (Claude Code delivers the reason to the agent alone); else its last commit is written down (agentwork), and
    what Shabash's plan reader made of its plan is kept in the thread's log (planread)."""
    import agentwork, planread

    home = flags.home()
    why = agentwork.finished(e, home)
    if why:
        print(json.dumps({"decision": "block", "reason": why}))
    elif planread.is_reader(e):
        planread.finished(e, home)


def main() -> None:
    e = agentio.event()
    if e is None:
        return  # Shabash was deleted or is in the Trash, or the input isn't JSON: do nothing
    # Cursor runs Shabash's own entry in ~/.cursor/hooks.json and the copy in ~/.claude/settings.json: the copy steps
    # aside wherever the entry is there, so each event is counted once
    if agentio.twin(e, "session_event") or not agentio.answered(e):
        return  # counted by the other entry, or a Codex or Cursor not ticked in Setup
    kind = e.get("hook_event_name") or ""
    if kind == "PermissionRequest":
        kind = "Notification"  # Codex is about to ask you: what Claude's permission prompt says
    if kind in ANSWERED_ALONE:
        return ANSWERED_ALONE[kind](e)
    if kind not in kinds.FILED_EVENTS:
        return
    openedchats.on_event(kind, agentio.session_id(e), e.get("prompt"))  # a chat Shabash opened, by its session ID
    if day_start.day_chat_logged(e, kind):
        prompt_note.opens_row(
            e, kind
        )  # /thread in a Start chat still opens the app, on All threads: it has no thread of its own
        return
    home = flags.home()
    # while Claude is asking, a marker file says so; the first tool that runs after means you answered
    sid = agentio.session_id(e)
    e["cwd"] = chat_place.chat_cwd(e.get("cwd"), home, sid)
    mark = os.path.join(home, "asking", sid) if sid else None
    # where this folder is in Shabash, asked once by whoever wants it first; a cloud session's branch is the cloud's
    cloud = (e["branch"] if isinstance(e.get("branch"), str) else None,) if e.get("cloud") is True else None
    place = chat_place.place_of(e.get("cwd"), home, sid, cloud)
    filed_chat.note_filed(home, sid, e.get("prompt") if kind == "UserPromptSubmit" else None)
    took = mark_box._take_task(e, kind, home, sid, place)
    mark_box.log_task(home, e.get("session_id"), took)
    turns.note_turn(e, kind, home, sid)
    chat_branch.note_branch(kind, home, sid, place)
    if prompt_note.opens_row(e, kind):
        return
    if kind == "PostToolUse":
        _run_step(home, sid)
        said = after_tool._said_after_tool(e, home, sid, took)
        after = after_tool._after_tool(e, home, sid)
        if after and not mark_box.noted(took):
            said.append(after)
        # one answer per call, in each agent's shape; the line alone when Claude is told nothing
        out = shabash_line.add(e, agentio.context(e, " ".join(said)), *said) if said else shabash_line.alone(e)
        if out:
            print(json.dumps(out))
        after_tool.log_sent(e, home)
        after_tool.log_applied(e, home)
        if not (mark and own.exists(mark)):
            return  # the usual case: two stats, nothing written
        kind = "Resumed"
    os.makedirs(home, exist_ok=True)
    rec = event_log._record(e, kind)
    if mark:
        _asking(mark, kind, e, rec)
    if kind == "Stop":
        standing_rules.rewound(e, home, sid)  # a turn with no tool step (else checked at its first): nothing to say
        e["stop_hook_active"] = agentio.carried_on(e, home)  # Cursor's is read from its loop_count
    go = stop_sends._stop_send(e, home, sid, rec) if kind == "Stop" else None
    # Claude writes its notes' files itself; Codex saves them with Shabash's helper, so it gets notes once that's set
    # up; Cursor's prompt hook can't carry notes, so Cursor gets them when a chat starts (start_note), and a thread
    # command's with its first tool step (keep_command)
    p = agentio.profile(e)
    if kind == "UserPromptSubmit" and (not p.helper_file or agentio.helper_ready(p.id)):
        (_say_notes if p.note_each_prompt else prompt_note.keep_command)(e, home, sid, place)
    event_log.log(home, rec)
    parks._hand_over(kind, home, sid)  # after the turn's last word is logged: the decision is never older than the row
    out = shabash_line.add(e, agentio.carry_on(e, home, go), go) if go else shabash_line.alone(e)
    if out:
        print(json.dumps(out))


def _run_step(home: str, sid: str | None) -> None:
    """A background playbook run's tool step: its count in run-steps/<session>, in Shabash's own folder, which the
    app's file watcher tells the engine of, so the run's card reads what it wrote partway (runs.STEPS_DIRTY). The
    engine makes that file as the run starts and removes it as it ends (runs._background); the hook only counts in a
    file that's there, never makes one, so a session that isn't a running run (one resumed after its run ended, any
    other chat) writes nothing. A count that can't be written is lost, and the rest of the hook goes on."""
    if not sid or os.path.basename(sid) != sid or sid.startswith("."):
        return  # a session ID is a name, never a path
    try:
        fd = own.os_open(os.path.join(home, "run-steps", sid), os.O_RDWR)  # no O_CREAT: only a running run's file
    except OSError:
        return  # not a running run's session (the usual case), or its file can't be opened
    try:
        try:
            n = int(os.read(fd, 20) or 0)
        except ValueError:  # a count cut off: counted from here
            n = 0
        os.lseek(fd, 0, os.SEEK_SET)
        os.ftruncate(fd, 0)
        os.write(fd, str(n + 1).encode())
    except OSError:
        pass  # not a shortcut: the count is the card's early look, and the run's end still shows all it wrote
    finally:
        os.close(fd)


def given_again(e: Event) -> None:
    """Claude Code started, resumed, cleared or compacted this chat (SessionStart): the standing rules it was told
    (standing) go in full again. After a compaction they go at once, with the note, since the rest of a turn can
    run after it before the person's next message; a resumed or cleared chat gets them with its next message."""
    home, sid = flags.home(), agentio.session_id(e)
    if not sid or not agentio.profile(e).says_compacted:
        return
    standing_rules.forget_given(home, sid)
    if e.get("source") == "startup":  # once a chat: each chat's records, kept a while, then taken out
        import status_note

        for kind in (standing_rules.GIVEN, standing_rules.NOTE, "keptup", "migrationtold", status_note.GOAL):
            standing_rules.prune(os.path.join(home, kind), levers.CHAT_RECORDS_KEPT_DAYS)
    # Start of day's chat gets no task note (day_chat_logged), unless Claude named other work there
    if e.get("source") == "compact" and not (
        day_start.day_chat(e, "SessionStart", home, sid) and not mark_box._box_waiting(home, sid)
    ):
        e["cwd"] = chat_place.chat_cwd(e.get("cwd"), home, sid)
        _say_notes(e, home, sid, chat_place.place_of(e.get("cwd"), home, sid))


def _say_notes(e: Event, home: str, sid: str, place: PlaceFn) -> None:
    """The prompt's note (notes()), given to the agent with the prompt when there is one: in Claude Code, in full only
    when it changed since it last went (standing_rules.note_as_said). The person's line is the full note's."""
    standing_rules.settle_note(e, home, sid)
    ctx = prompt_note.notes(e, home, sid, place=place)
    if ctx:
        said = standing_rules.note_as_said(e, home, sid, ctx)
        out = agentio.context(e, said)
        print(json.dumps(shabash_line.add(e, out, ctx)))
        sys.stdout.flush()
        standing_rules.gave(home, sid, said)
        standing_rules.note_given(e, home, sid, out.get("hookSpecificOutput", {}).get("additionalContext", said))


def start_note(e: Event) -> None:
    """Cursor's chat is starting: logged, so Shabash knows the chat and its folder before its first prompt, and told
    how to name its task (Cursor takes notes only here, not with each prompt)."""
    import datetime

    home = flags.home()
    sid = agentio.session_id(e)
    if sid and agentio.helper_ready(agentio.profile(e).id):
        ctx = prompt_note.notes(e, home, sid)
        if ctx:
            print(json.dumps(agentio.context(e, ctx)))
    event_log.log(
        home,
        {
            "sid": e.get("session_id"),
            "event": "SessionStart",
            "agent": e.get("agent"),
            "cwd": e.get("cwd"),
            "at": datetime.datetime.now().isoformat(timespec="seconds"),
        },
    )


if __name__ == "__main__":
    try:
        main()
    except Exception:
        agentio.trace("session_event")  # a hook must never get in the way of a session
