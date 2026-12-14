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
from base import ensure_text

# the hook's parts, one concern each: this file is its main() and the events it answers alone. A module is compiled
# once and kept between runs; the file a hook starts as is compiled on every run
import after_tool, chat_branch, chat_place, cleanup_ask, compact_note, day_start, event_log, mark_box, parks, prompt_note
import standing_rules, stop_sends, turns

os.umask(0o077)  # what this hook writes in ~/.shabash (transcript copies, prompt heads) is yours alone

TYPE_CHECKING = False  # never true when it runs: this hook starts on every prompt, so typing isn't loaded
if TYPE_CHECKING:
    from collections.abc import Mapping
    from records_session import TookMark
    from session_types import Callable, Event, PlaceFn


def _keep_checks(e: Event, home: str, sid: str) -> None:
    """The repo's checks this turn says it did (checks_note.keep_done)."""
    import checks_note

    # the turn ends as it would; the PR's receipt still finds the line in the chat
    with agentio.traced("session_event checks done"):
        checks_note.keep_done(home, sid, event_log.last_message(e), chat_place.where(e.get("cwd"), home))


def _asking(mark: str, kind: str, e: Event, rec: Mapping[str, object]) -> None:
    """The marker file that says Claude is asking: made by a notification that asks, removed once the person has
    answered (a tool ran, a prompt came, the turn ended). An idle notice isn't a question."""
    try:
        idle = kind == kinds.NOTIFICATION and (
            e.get("notification_type") == "idle_prompt"
            or "waiting for your input" in ensure_text(rec.get("msg")).lower()
        )
        if kind == kinds.NOTIFICATION and not idle:
            os.makedirs(os.path.dirname(mark), exist_ok=True)
            open(mark, "w").close()
        elif kind in ("Resumed", kinds.PROMPT, kinds.STOP) and own.exists(mark):
            os.remove(mark)
    except OSError:  # the marker is a courtesy: the next event sets it right
        pass


# the events answered on their own, before any session is recorded: a chat starting (Cursor's is told its notes;
# Claude's, compacted or resumed, its rules again), an agent the chat sent starting or finishing (agentwork: its work
# goes onto its thread's branch at the chat's Stop), and Claude Code about to compact the chat (compact_note: what its
# summary keeps)
ANSWERED_ALONE: dict[str, Callable[[Event], None]] = {
    kinds.SESSION_START: lambda e: given_again(e) if agentio.profile(e).note_each_prompt else start_note(e),
    "SubagentStart": lambda e: agent_started(e),
    kinds.SUBAGENT_STOP: lambda e: agent_stopped(e),
    kinds.TOOL_FAILED: lambda e: step_failed(e),
    kinds.PRE_COMPACT: lambda e: compact_note.answer(e),
}


def step_failed(e: Event) -> None:
    """A shell step failed (Claude Code's PostToolUseFailure, Cursor's postToolUseFailure): when the agent marked it
    as a run of one of its thread's checks, that check's failed result is kept (after_tool.check_ran). Nothing else is
    read or kept of it, and the agent is told nothing."""
    home, sid = flags.home(), agentio.session_id(e)
    tidy_event(e, kinds.POST_TOOL)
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


def _wrote(tool: str, said: object) -> tuple[str | None, str] | None:
    """The text of the file an Edit or Write changed, before and after it, as Claude Code's result says (tidystate.after);
    None when it doesn't: another tool, a step that failed, or a file too long for its result to carry."""
    if not isinstance(said, dict):
        return None
    was, old, new = said.get("originalFile"), said.get("oldString"), said.get("newString")
    if (
        tool == "Write"
        and isinstance(said.get("content"), str)
        and (isinstance(was, str) or said.get("type") == "create")
    ):
        return (was if isinstance(was, str) else None), said["content"]
    if tool != "Edit" or not (isinstance(was, str) and isinstance(old, str) and isinstance(new, str)):
        return None
    if not old:  # an Edit that makes a file, or fills an empty one
        return was, new
    # taking lines out takes the end of the last one too, as Claude Code does
    cut = old + "\n" if not new and not old.endswith("\n") and old + "\n" in was else old
    return was, was.replace(cut, new, -1 if said.get("replaceAll") is True else 1)


def tidy_event(e: Event, kind: str) -> None:
    """In a Tidy up chat, a step that can change files ended, or the turn did, or the person's next message came: whose
    each change since is, is kept for Undo (tidystate). Never in the chat's way."""
    with agentio.traced("tidystate.after"):
        tidy = openedchats.tidy_of(agentio.session_id(e))
        if not tidy:
            return
        import tidystate

        if kind in (kinds.STOP, kinds.PROMPT):
            tidystate.turn(tidy)
        elif kind == kinds.POST_TOOL and (step := agentio.writes(e)):
            tidystate.after(tidy, *step, _wrote(str(e.get("tool_name")), e.get("tool_response")))


def chore_event(e: Event, kind: str, ours: bool) -> None:
    """Log any message in a chore chat Shabash opened (openedchats.chore_chat: a clean-up, Tidy up, Share...).

    What it's doing is logged, marked "chore", so the app knows the window and the folder are in use and makes no
    thread of it (live.events, rows.new_sessions), and what it sends to GitHub is. No task is taken, no list, branch or
    issue is linked to it, and its Stop is never answered with more work, so it never joins the thread whose list its
    job names (Generate steps). /thread is answered (row_link.open_row). ours: Shabash sent this prompt, so the line
    about macOS's popup may show (prompt_note.say_popup)."""
    tidy_event(e, kind)
    home = flags.home()
    sid, mark = _chat_of(e, home)
    turns.note_said(e, kind, home, sid)
    if prompt_note.opens_row(e, kind):
        return
    logged = _logged_as(e, kind, home, mark)
    if logged is None:
        return
    rec = _record(e, logged, home, ours, mark)
    event_log.log(home, {**rec, "chore": True})
    _answer(shabash_line.alone(e))


def no_thread(e: Event, kind: str, ours: bool) -> bool:
    """Whether this event is a chat's that never has a thread, logged here and nothing more: Start of day's, or a chore
    chat Shabash opened. ours: Shabash sent this prompt (openedchats.on_event)."""
    if day_start.day_chat_logged(e, kind, ours):
        prompt_note.opens_row(e, kind)  # /thread in a Start chat still opens the app, on All threads
        return True
    if openedchats.chore_chat(agentio.session_id(e), e.get("prompt")):
        chore_event(e, kind, ours)
        return True
    return False


def heard() -> Event | None:
    """The event on stdin, or None for one this hook does nothing about."""
    e = agentio.event()
    if e is None:
        return None  # Shabash was deleted or is in the Trash, or the input isn't JSON
    # an agent that's off, a chat Shabash isn't in, or the copy in ~/.claude/settings.json Cursor runs beside Shabash's
    # own entry in ~/.cursor/hooks.json, which steps aside so each event is counted once
    return e if agentio.heard(e, "session_event") else None


def main() -> None:
    """Answer one hook event: log it on its chat's line, and say what Shabash tells the agent, if anything."""
    e = heard()
    if e is None:
        return
    kind = e.get("hook_event_name") or ""
    if kind == kinds.PERMISSION_REQUEST:
        kind = kinds.NOTIFICATION  # Codex is about to ask you: what Claude's permission prompt says
    if kind in ANSWERED_ALONE:
        return ANSWERED_ALONE[kind](e)
    if kind not in kinds.FILED_EVENTS:
        return
    # whether Shabash sent this prompt: a chat it opened, by its session ID
    ours = openedchats.on_event(kind, agentio.session_id(e), e.get("prompt"))
    if no_thread(e, kind, ours):
        return
    home = flags.home()
    sid, mark = _chat_of(e, home)
    place, took = _note_turn(e, kind, home, sid)
    if prompt_note.opens_row(e, kind):
        return
    if kind == kinds.POST_TOOL:
        _answer_tool(e, home, sid, took)
    logged = _logged_as(e, kind, home, mark)
    if logged is None:
        return  # the usual tool step: two stats, nothing written
    rec = _record(e, logged, home, ours, mark)
    _answer_turn(e, logged, home, sid, rec, place)


def _chat_of(e: Event, home: str) -> tuple[str, str | None]:
    """Return the event's chat and its asking mark, and set the event's folder to the chat's.

    chat_place.chat_cwd finds that folder.     While Claude is asking, the mark (a file) says so; the first tool that runs after means the person answered."""
    sid = agentio.session_id(e)
    e["cwd"] = chat_place.chat_cwd(e.get("cwd"), home, sid)
    return sid, (os.path.join(home, "asking", sid) if sid else None)


def _note_turn(e: Event, kind: str, home: str, sid: str) -> tuple[PlaceFn, TookMark | None]:
    """Note the event on its chat before it's logged.

    That is the task named, the turn, what was said, and the branch.

    Returns where the folder is in Shabash (asked once, by whoever wants it first; a cloud session's branch is the
    cloud's) and the task mark taken (mark_box.take_task). What was said is noted before the event's line is logged:
    the app reads both at that line."""
    cloud = (e["branch"] if isinstance(e.get("branch"), str) else None,) if e.get("cloud") is True else None
    place = chat_place.place_of(e.get("cwd"), home, sid, cloud)
    took = mark_box.take_task(e, kind, home, sid, place)
    mark_box.log_task(home, e.get("session_id"), took)
    turns.note_turn(e, kind, home, sid)
    turns.note_said(e, kind, home, sid)
    chat_branch.note_branch(kind, home, sid, place)
    return place, took


def _logged_as(e: Event, kind: str, home: str, mark: str | None) -> str | None:
    """Return the kind the event is logged as, or None when it isn't logged.

    A tool step is logged only when Claude was asking (its mark is there), as "Resumed": the person answered. Its sends
    to GitHub and applied changes are logged either way (_tool_logged)."""
    if kind != kinds.POST_TOOL:
        return kind
    return "Resumed" if _tool_logged(e, home, mark) else None


def _record(e: Event, kind: str, home: str, ours: bool, mark: str | None) -> dict[str, object]:
    """Return the event's log line, with what it says of the popup and the asking mark.

    event_log.record builds the line for events.jsonl.     ours: Shabash sent this prompt, so the line about macOS's popup may show (prompt_note.say_popup)."""
    os.makedirs(home, exist_ok=True)
    rec = event_log.record(e, kind)
    prompt_note.say_popup(e, home, ours, rec.get("where"))
    if mark:
        _asking(mark, kind, e, rec)
    return rec


def _answer_turn(e: Event, kind: str, home: str, sid: str, rec: dict[str, object], place: PlaceFn) -> None:
    """Log the event's line and answer it, a Stop with what it sends and a prompt with its notes.

    Any other event gets its line alone.

    Claude writes its notes' files itself; Codex saves them with Shabash's helper, so it gets notes once that's set
    up; Cursor's prompt hook can't carry notes, so Cursor gets them when a chat starts (start_note), and a thread
    command's, and a block turned on or off since, with its first tool step (keep_command). The person's decisions are
    handed over after the turn's last word is logged, so the decision is never older than the row."""
    cleanup_ask.note_jobs(e, home, sid, rec)
    go = _stop(e, home, sid, rec) if kind == kinds.STOP else None
    p = agentio.profile(e)
    if kind == kinds.PROMPT and (not p.helper_file or agentio.helper_here(e)):
        (_say_notes if p.note_each_prompt else prompt_note.keep_command)(e, home, sid, place)
    event_log.log(home, rec)
    parks.hand_over(kind, home, sid)
    _answer(shabash_line.add(e, agentio.carry_on(e, home, go), go) if go else shabash_line.alone(e))


def _answer(out: Mapping[str, object] | None) -> None:
    """Print the hook's answer to the agent, in its shape, when there is one."""
    if out:
        print(json.dumps(out))


def _answer_tool(e: Event, home: str, sid: str, took: TookMark | None) -> None:
    """Count the run's step, then print the hook's answer for one tool call: what Shabash tells Claude after it, in
    each agent's shape, or the line alone when Claude is told nothing. Writes the step count, commit stamps and task
    state on the way (_run_step, after_tool)."""
    _run_step(home, sid)
    said = after_tool.said_after_tool(e, home, sid, took)
    after = after_tool.after_tool(e, home, sid)
    if after and not mark_box.noted(took):
        said.append(after)
    _answer(shabash_line.add(e, agentio.context(e, " ".join(said)), *said) if said else shabash_line.alone(e))


def _tool_logged(e: Event, home: str, mark: str | None) -> bool:
    """A tool step's sends to GitHub and applied changes logged; whether Claude was asking (its marker is there), so
    the step means the person answered and the event goes on as "Resumed"."""
    after_tool.log_sent(e, home)
    after_tool.log_applied(e, home)
    return bool(mark and own.exists(mark))


def _stop(e: Event, home: str, sid: str, rec: dict[str, object]) -> str | None:
    """A turn's end: a rewind with no tool step checked (else checked at its first: nothing to say), whether the turn
    was already carried on (Cursor's read from its loop_count), the checks it says it did kept, then what Stop sends."""
    standing_rules.rewound(e, home, sid)
    e["stop_hook_active"] = agentio.carried_on(e, home)
    _keep_checks(e, home, sid)
    return stop_sends.stop_send(e, home, sid, rec)


def _run_step(home: str, sid: str | None) -> None:
    """A background playbook run's tool step: its count in run-steps/<session>, in Shabash's own folder, which the
    app's file watcher tells the engine of, so the run's card reads what it wrote partway (runs.STEPS_DIRTY). The
    engine makes that file as the run starts and removes it as it ends (runs._background); the hook only counts in a
    file that's there, never makes one, so a session that isn't a running run (one resumed after its run ended, any
    other chat) writes nothing. A count that can't be written is lost, and the rest of the hook goes on."""
    path = turns.run_steps(home, sid)
    if not path:
        return
    try:
        fd = own.os_open(path, os.O_RDWR)  # no O_CREAT: only a running run's file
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
    """Give a chat its standing rules in full again when Claude Code started, resumed, cleared or compacted it.

    After a compaction they go at once, with the note, since the rest of a turn can run after it before the person's
    next message; a resumed or cleared chat gets them with its next message. A subagent's own compaction (Claude
    Code's agent_id on the event; its session_id is the chat's) is neither: the chat still holds what it was told, and
    the agent gets its SubagentStart words back from Claude Code itself. A chat's start also prunes the chats' records."""
    home, sid = flags.home(), agentio.session_id(e)
    if not sid or e.get("agent_id") or not agentio.profile(e).says_compacted:
        return
    _rules_due_again(e, home, sid)
    cleanup_ask.note_resumed(e, home, sid)
    import chat_tools

    chat_tools.began(e)
    if e.get("source") == "startup":
        _prune_chat_records(home)
    if e.get("source") == "compact":
        _compacted_note(e, home, sid)


def _rules_due_again(e: Event, home: str, sid: str) -> None:
    """Mark the standing rules due again, as the chat's start, resume, clear or compaction leaves them.

    A compacted or cleared chat no longer holds what it was told; a resumed one still reads it, so which rules it was
    told is kept."""
    if e.get("source") in ("compact", "clear"):
        standing_rules.forget_given(home, sid)
    else:
        standing_rules.due_again(home, sid)


def _prune_chat_records(home: str) -> None:
    """Take out each chat's records once they're past their keep window: once a chat, at its start.

    The record the app sorts by (turns.SAID) is kept as long as its thread is listed, so a chat left open and quiet
    keeps it."""
    import chat_tools, status_note

    for kind in (
        standing_rules.GIVEN,
        standing_rules.NOTE,
        "keptup",
        "migrationtold",
        chat_tools.KIND,
        status_note.GOAL,
    ):
        standing_rules.prune(os.path.join(home, kind), levers.CHAT_RECORDS_KEPT_DAYS)
    standing_rules.prune(os.path.join(home, turns.SAID), levers.THREAD_QUIET_DAYS)


def _compacted_note(e: Event, home: str, sid: str) -> None:
    """Give a compacted chat its note at once, since the rest of a turn can run before the next message.

    _say_notes gives it. Start of day's chat gets none (day_start.day_chat_logged), unless Claude named other work there."""
    if day_start.day_chat(e, kinds.SESSION_START, home, sid) and not mark_box.box_waiting(home, sid):
        return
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
    how to name its task (Cursor takes notes here and after a tool step, not with each prompt: keep_command)."""
    import datetime

    home = flags.home()
    sid = agentio.session_id(e)
    if sid and agentio.helper_here(e):
        ctx = prompt_note.notes(e, home, sid)
        if ctx:
            print(json.dumps(agentio.context(e, ctx)))
            standing_rules.gave(home, sid, ctx)
    event_log.log(
        home,
        {
            "sid": e.get("session_id"),
            "event": kinds.SESSION_START,
            "agent": e.get("agent"),
            "cwd": e.get("cwd"),
            "at": datetime.datetime.now().isoformat(timespec="seconds"),
        },
    )


def program_main() -> None:
    """The hook for a session's event, started by name (mac/shabash_engine.py) or as a script."""
    with agentio.traced("session_event"):  # a hook must never get in the way of a session
        main()


if __name__ == "__main__":
    program_main()
