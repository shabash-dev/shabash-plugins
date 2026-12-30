#!/usr/bin/env python3
"""Record what each session is doing right now, and tell its agent what Shabash has for it.

It's the UserPromptSubmit / Stop / Notification hook, and what it records are facts:

  UserPromptSubmit  you sent a prompt: Claude is working
  Stop              Claude finished its turn: it's waiting for you (and if it ended with a "NEEDS YOU:" line,
                    that line says what it needs)
  Notification      Claude Code asked for your attention (a permission prompt, or idle waiting for input), or
                    OpenCode says you answered it
  PostToolUse       a tool ran: if it was asking, you answered and it's working again (written once, not per tool);
                    in a background playbook run Shabash is running, each step counted in its run-steps file

On every prompt it also tells Claude the task this session is on, and to name the new one when the work
moves on, with its to-do list (a short file Claude writes in ~/.shabash/checklists/_now/). After the
next tool runs, it moves that mark into ~/.shabash/marks/<session>.jsonl, adds a "Task" line to
events.jsonl, and writes the list as the task's checklist (checklists/<company>/thread-<id>.md, never
over one it has). Shabash splits the session at the marks.

A message the person wrote on the session's row (sessionmessage) goes with the next prompt or tool step, whichever
comes first, and is told apart from a newer prompt.

On a prompt in a folder Shabash knows, it also hands Claude the current task's checklist (where it is,
how far along, what's next; found by the task, else the branch or session) so Claude keeps it true as
the conversation changes what the work needs.

Appends one short line to ~/.shabash/events.jsonl (or $SHABASH_HOME): the session id, the event, the
time, the folder, the first words of a prompt, and for Stop/Notification a short reason. It stays on
this Mac. It never fails the session, and returns at once. It can hold one back in two places: a Stop
can be answered with more work (stop_sends.stop_send), and a subagent that left changes uncommitted is
sent back once (agent_stopped).
"""

from __future__ import annotations

import os, sys, json  # datetime and subprocess load where they're used: after most tool calls neither is needed

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import agentio  # Codex and Cursor call this hook too
import openedchats  # the chats Shabash opened, each claimed by the prompt carrying its mark
import flags  # what this build turns on, the folders ticked in Setup, the data folder
import kinds  # the closed sets, the events filed among them (agents loads it already)
import levers  # the product's counts and windows (a copy of the engine's, like flags)
import othersessions  # what the person's own agent's sessions are made from
import own  # the data folder's files
import shabash_line  # the line the person sees when Shabash steps in
import base

# the hook's parts, one concern each: this file is its main() and the events it answers alone. A module is compiled
# once and kept between runs; the file a hook starts as is compiled on every run
import after_tool, chat_branch, chat_place, cleanup_ask, day_start, event_log, give_message, mark_box, prompt_note
import said_record, sessionmessage, standing_rules, step_folder, turns  # parks and stop_sends load for the events that use them: most are tool steps

os.umask(0o077)  # what this hook writes in ~/.shabash (transcript copies, prompt heads) is yours alone

TYPE_CHECKING = False  # never true when it runs: this hook starts on every prompt, so typing isn't loaded
if TYPE_CHECKING:
    from collections.abc import Mapping
    from records_session import TookMark
    from session_types import Callable, Event, PlaceFn


def _keep_checks(e: Event, home: str, sid: str) -> None:
    """Record the repo's checks this turn says it did.

    checks_note.keep_done keeps them.
    """
    import checks_note

    # the turn ends as it would; the PR's receipt still finds the line in the chat
    with agentio.traced("session_event checks done"):
        checks_note.keep_done(home, sid, event_log.last_message(e), chat_place.where(e.get("cwd"), home))


def _asker(e: Event) -> str:
    """Return who in the session an event is from: the ID of an agent it sent, or "" for the session's own."""
    return str(e.get("agent_id") or "")


def _change_askers(home: str, mark: str, change: Callable[[set[str]], set[str]]) -> bool:
    """Change who is asking in a session's mark, and return whether anyone still is.

    The mark (asking/<session>) holds a line for each asker (_asker). Agents a session sent run at once, each event in a
    hook process of its own, so the read and the write are under one lock. Raises OSError, TimeoutError when the lock
    stays held.
    """
    os.makedirs(os.path.dirname(mark), exist_ok=True)
    with own.held(os.path.join(home, "asking.lock"), levers.THREAD_LOG_WAIT_SECONDS):
        had: set[str] = set()
        if own.is_path_there(mark):
            with own.open_text(mark) as fh:
                had = set(fh.read().splitlines()) or {""}  # an empty one, from before askers were kept: the session's
        now = change(had)
        if now:
            own.write_text(mark, "".join(f"{a}\n" for a in sorted(now)))
        else:
            base.remove_if_there(mark)
    return bool(now)


def _asking(mark: str, kind: str, e: Event, rec: Mapping[str, object], home: str) -> None:
    """Mark who is asking the person something, or that nobody is once a prompt came or the turn ended.

    The asker is the one the event names (_asker). Claude Code's permission notice names no agent, but its
    PermissionRequest, which fires first, does: so a notice that names none, while someone is marked, is that same
    question, and adds nobody (taking it as the session's would keep the session asking after the helper's answer).
    The marks a tool step ends are _answered's.
    """

    def ask(had: set[str]) -> set[str]:
        return had if had and _repeats_request(e) else had | {_asker(e)}

    with agentio.traced("session_event asking"):  # the event is logged all the same
        if kind == kinds.NOTIFICATION and kinds.is_asking_notice(rec.get("type"), rec.get("msg")):
            _change_askers(home, mark, ask)
        elif kind in (kinds.PROMPT, kinds.STOP) and own.is_path_there(mark):
            _change_askers(home, mark, lambda _: set())


def _answered(e: Event, home: str, mark: str | None) -> bool:
    """Whether this step means the person answered the last open question, which is then no longer marked.

    Only a step of the one that asked says so: another agent's in the same session runs while the question is still open.
    Who asked is the agent its PermissionRequest named (_asking); with no such entry in the agent's settings, a notice
    that names none is taken as the session's own, and a sent agent's question then stays marked until the session's
    next step, or its next prompt or Stop. A sent agent's SubagentStop ends its question too (agent_stopped). Ending it
    at any agent's step would hide a question that's still open, and leave the person untold. OpenCode's
    steps run side by side and its plugin says when a question is answered, so no step of its ends one (answers_told).
    One stat when nothing is asked.
    """
    if e.get("answers_told") or not mark or not own.is_path_there(mark):
        return False
    with agentio.traced("session_event answered"):  # still marked: the next step ends it
        asked: list[bool] = []

        def without(had: set[str]) -> set[str]:
            asked.append(_asker(e) in had)
            return had - {_asker(e)}

        return not _change_askers(home, mark, without) and asked == [True]
    return False


def _went_on(e: Event, home: str, sid: str) -> None:
    """Log that the session goes on when this event answers what was asked.

    For an event with no line of its own. Marked as a chore's in a chore session, as chore_event marks its lines. A step
    the person stopped ends the question and logs nothing: the session doesn't go on (live.is_chat_interrupted says it's
    stopped).
    """
    mark = _mark_of(home, sid)
    if _answered(e, home, mark) and not e.get("is_interrupt"):
        rec = _record(e, "Resumed", home, False, mark)
        event_log.log(home, {**rec, "chore": True} if openedchats.chore_chat(sid) else rec)


# the events answered on their own, before any session is recorded: a chat starting (Cursor's is told its notes;
# Claude's and Codex's, compacted, their note again), an agent the chat sent starting or finishing (agentwork: its work
# goes onto its thread's branch at the chat's Stop), and a compaction about to start, which nothing is said or kept of: an
# older install's hook still runs it in a session open since before the update
ANSWERED_ALONE: dict[str, Callable[[Event], None]] = {
    kinds.SESSION_START: lambda e: started(e),
    "SubagentStart": lambda e: agent_started(e),
    kinds.SUBAGENT_STOP: lambda e: agent_stopped(e),
    kinds.TOOL_FAILED: lambda e: step_failed(e),
    kinds.PRE_COMPACT: lambda _e: None,
}


def step_failed(e: Event) -> None:
    """Keep what a failed shell step still tells: a check's failed result, and any commit it made.

    The event is Claude Code's PostToolUseFailure or Cursor's postToolUseFailure. When the agent marked the
    step as a run of one of its thread's checks, that check's failed result is kept (after_tool.check_ran),
    and a commit a script made before it failed is stamped (after_tool.scripted_commits). A run of the check a
    keep-going send named answers that send, failed or not (stop_sends.send_done). A step that ran and failed was
    allowed, as one that passed was, so it ends its question too (_went_on), whatever the tool (agent_claude.FAILED_STEP);
    check_ran and scripted_commits read shell steps alone.

    Nothing else is read or kept of it, and the agent is told nothing.
    """
    home = flags.find_data_home()
    tidy_event(e, kinds.POST_TOOL)
    sid, _ = _chat_of(e, home)
    ended = e.get("cwd")
    step_folder.give_back(e, home, sid)
    after_tool.check_ran(e, home, sid, tell=False)
    if sid and own.is_path_there(event_log.going_path(home, sid)):  # a send waits: stop_sends loads only then
        with agentio.traced("step failed send done"):  # a failed run of the check a send named is still that run
            import stop_sends

            stop_sends.send_done(e, home, sid, False)
    with agentio.traced("step failed commit"):  # git gave no answer in time: the question it ends still ends
        ran = after_tool.scripted_commits(e, home, sid)  # read once, so nothing of the step is left
        if ran and ran[1]:
            import commit_stamps

            commit_stamps.stamp_commit(home, sid, e, ran=ran)
    e["cwd"] = ended  # its line says where the agent is now
    _went_on(e, home, sid)


def agent_started(e: Event) -> None:
    """Record a subagent the session sent with its task, and tell it how to work for that task.

    That's at SubagentStart: agentwork writes it down with its thread, and it's told before its first step:
    Claude Code hands this context to the agent alone.

    Shabash's plan reader is told instead which files to read, and its start is kept in the thread's log (planread):
    it can only read, and agentwork's note is about changing, committing and pushing files. When planread has nothing
    to say (Plan checks off, so Shabash asked for no reader), an agent of the reader's name may be the person's own,
    and gets agentwork's note as any agent does (rule 3: the one-branch note).
    """
    import agentwork, planread  # only for an agent's start and stop

    home = flags.find_data_home()
    note = agentwork.started(e, home)
    reader = planread.started(e, home) if planread.is_reader(e) else None
    said = reader or note
    if said:
        print(json.dumps({"hookSpecificOutput": {"hookEventName": "SubagentStart", "additionalContext": said}}))


def agent_stopped(e: Event) -> None:
    """Record what a finished subagent did, or hold it back once when it left changes uncommitted.

    That's at SubagentStop. It's held for changes left in a folder of its own (Claude Code delivers the
    reason to the agent alone); else its last commit is written down (agentwork), and what Shabash's plan
    reader made of its plan is kept in the thread's log (planread).
    """
    home = flags.find_data_home()
    with agentio.traced("session_event agent finished"):  # what it did isn't on record; its question still ends
        import agentwork, planread

        why = agentwork.finished(e, home)
        if why:
            print(json.dumps({"decision": "block", "reason": why}))
        elif planread.is_reader(e):
            planread.finished(e, home)
    # a question it asked and the person refused has no step after it to end it
    _went_on(e, home, agentio.session_id(e))


def _wrote(tool: str, said: object) -> tuple[str | None, str] | None:
    """Return a file's text before and after an edit, or None when the step's result doesn't say.

    The step is an Edit or Write, and the text is as Claude Code's result says
    (tidystate.record_after_step). None for another tool, a step that failed, or a file too long for its
    result to carry. The text before is None for a file a Write made.
    """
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
    """Record whose each change is in a clean-up session, so it can be undone.

    That's in a Tidy up chat, when a step that can change files ended, or the turn did, or the person's next
    message came: whose each change since is, is kept for Undo (tidystate). Never in the chat's way.
    """
    with agentio.traced("tidystate.after"):
        tidy = openedchats.tidy_of(agentio.session_id(e))
        if not tidy:
            return
        import tidystate

        if kind in (kinds.STOP, kinds.PROMPT):
            tidystate.record_turn_end(tidy)
        elif kind == kinds.POST_TOOL and (step := agentio.writes(e)):
            tidystate.record_after_step(tidy, *step, _wrote(str(e.get("tool_name")), e.get("tool_response")))


def chore_event(e: Event, kind: str, ours: bool) -> None:
    """Log an event of a session Shabash opened for one small job, with no task made of it.

    It's a chore chat (openedchats.chore_chat: a clean-up, Tidy up, Share...).

    What it's doing is logged, marked "chore", so the app knows the window and the folder are in use and makes no
    thread of it (live.read_last_events, rows.new_sessions), and what it sends to GitHub is. No task is taken, no
    list, branch or issue is linked to it, and its Stop is never answered with more work, so it never joins the thread
    whose list its job names (Generate steps). /thread is answered (row_link.open_row). ours: Shabash sent this
    prompt, so the line about macOS's popup may show (prompt_note.say_popup).
    """
    tidy_event(e, kind)
    home = flags.find_data_home()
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
    """Whether this event is from a session that never has a task, logged here when it is.

    Nothing more is done for it: it's Start of day's chat, or a chore chat Shabash opened. ours says Shabash
    sent this prompt (openedchats.on_event).
    """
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


def kept_end(e: Event) -> None:
    """Keep how a shell step ended, for an agent whose commit checks read what its hooks said.

    That's hook_steps.KEPT_FOR (Cursor), by the tool_use_id its start was kept under (before_tool.kept_step): passed
    or failed as its hooks say (agents.read_step_result). An end that says neither keeps nothing, so the step reads as
    still waiting for its result; a step whose start wasn't kept, or any other agent's, keeps nothing."""
    import agents, hook_steps

    step = e.get("tool_use_id")
    if agentio.agent_of(e) not in hook_steps.KEPT_FOR or e.get("tool_name") != "Bash" or not isinstance(step, str):
        return
    passed = agents.read_step_result(e)
    if step and passed is not None:
        with agentio.traced("session_event hook step end"):  # the step reads as still waiting for its result
            home, sid = flags.find_data_home(), agentio.session_id(e)
            if any(d.get("step") == step for d in hook_steps.read(home, sid)):
                hook_steps.keep_end(home, sid, step, passed)


def main() -> None:
    """Answer one hook event: log it on its chat's line, and say what Shabash tells the agent, if anything."""
    e = heard()
    if e is None:
        return
    kind = e.get("hook_event_name") or ""
    if kind == kinds.PERMISSION_REQUEST:
        kind = (
            kinds.NOTIFICATION
        )  # the agent is about to ask you, naming who asks (_asking); its answer decides nothing
    if agentio.agent_of(e) == "other":  # it has no session file Shabash reads: this log is what its row is made from
        with agentio.traced("session_event other agent"):
            home, sid = flags.find_data_home(), agentio.session_id(e)
            othersessions.note_event(sid, kind, chat_place.chat_cwd(e.get("cwd"), home, sid, keep=False))
    if kind in (kinds.POST_TOOL, kinds.TOOL_FAILED):
        kept_end(e)
    if kind in ANSWERED_ALONE:
        return ANSWERED_ALONE[kind](e)
    if kind == kinds.NOTIFICATION and e.get("notification_type") == kinds.ANSWERED_NOTICE:
        home = flags.find_data_home()
        return _went_on(e, home, _chat_of(e, home)[0])
    if kind not in kinds.FILED_EVENTS:
        return
    if _repeats_request(e) and own.is_path_there(_mark_of(flags.find_data_home(), agentio.session_id(e)) or ""):
        return  # its PermissionRequest was logged and marked the session asking: this is the same question again
    # whether Shabash sent this prompt: a chat it opened, by its session ID
    try:
        ours = openedchats.on_event(kind, agentio.session_id(e), e.get("prompt"))
    except TimeoutError:  # opened-chats.json's lock held past its wait: said, and the event is still logged
        base.log_failure("session_event: opened-chats.json's lock")
        ours = False  # no token claimed by this prompt, so it's taken as the person's, as one with no mark is
    if no_thread(e, kind, ours):
        return
    home = flags.find_data_home()
    sid, mark = _chat_of(e, home)
    place, took = _note_turn(e, kind, home, sid)
    if prompt_note.opens_row(e, kind):
        return
    ended = e.get("cwd")
    if kind == kinds.POST_TOOL:
        step_folder.give_back(e, home, sid)  # what the step did to git is read from where it started
        with agentio.traced("session_event tool answer"):  # what it sent to GitHub is still logged
            _answer_tool(e, home, sid, took)
    logged = _logged_as(e, kind, home, mark)
    if logged is None:
        return  # the usual tool step: two stats, nothing written
    e["cwd"] = ended  # its line says where the agent is now
    rec = _record(e, logged, home, ours, mark)
    _answer_turn(e, logged, home, sid, rec, place)


def _chat_of(e: Event, home: str) -> tuple[str, str | None]:
    """Return the event's chat and its asking mark, and set the event's folder to the chat's.

    chat_place.chat_cwd finds that folder, and keeps it as the session's unless the event is from an agent the session
    sent: that one works in a folder of its own. While Claude is asking, the mark (a file) says so (_answered)."""
    sid = agentio.session_id(e)
    e["cwd"] = chat_place.chat_cwd(e.get("cwd"), home, sid, keep=not _asker(e))
    return sid, _mark_of(home, sid)


def _repeats_request(e: Event) -> bool:
    """Return whether an event is the permission notice that repeats a PermissionRequest.

    Claude Code fires PermissionRequest, naming the agent that asks, then a Notification of type permission_prompt
    naming none, for the one dialog. Once the request marked the session asking, the notice adds nothing (_asking)."""
    return (
        e.get("hook_event_name") == kinds.NOTIFICATION
        and not _asker(e)
        and e.get("notification_type") == "permission_prompt"
    )


def _mark_of(home: str, sid: str) -> str | None:
    """Return the file that marks a session as asking, or None for an event with no session ID."""
    return os.path.join(home, "asking", sid) if sid else None


def _note_turn(e: Event, kind: str, home: str, sid: str) -> tuple[PlaceFn, TookMark | None]:
    """Note the event on its chat before it's logged.

    That is the task named, the turn, what was said, and the branch.

    Returns where the folder is in Shabash (asked once, by whoever wants it first; a cloud session's branch is the
    cloud's) and the task mark taken (mark_box.take_task). What was said is noted before the event's line is logged:
    the app reads both at that line. A part that fails is written down and the rest go on, so the event's line is
    logged whatever it was (event_log.log): without it the row would stay where the last event left it."""
    cloud = (e["branch"] if isinstance(e.get("branch"), str) else None,) if e.get("cloud") is True else None
    place = chat_place.place_of(e.get("cwd"), home, sid, cloud)
    took: TookMark | None = None
    with agentio.traced("session_event task"):
        took = mark_box.take_task(e, kind, home, sid, place)
        mark_box.log_task(home, e.get("session_id"), took)
    with agentio.traced("session_event turn"):
        turns.note_turn(e, kind, home, sid)
    with agentio.traced("session_event said"):
        turns.note_said(e, kind, home, sid)
    with agentio.traced("session_event branch"):
        chat_branch.note_branch(kind, home, sid, place)
    return place, took


def _logged_as(e: Event, kind: str, home: str, mark: str | None) -> str | None:
    """Return the kind the event is logged as, or None when it isn't logged.

    A tool step is logged only when it ends what was asked (_answered), as "Resumed": the person answered. Its sends
    to GitHub and applied changes are logged either way (_tool_logged)."""
    if kind != kinds.POST_TOOL:
        return kind
    return "Resumed" if _tool_logged(e, home, mark) else None


def _record(e: Event, kind: str, home: str, ours: bool, mark: str | None) -> dict[str, object]:
    """Return the event's log line, with what it says of the popup and the asking mark.

    event_log.record builds the line for events.jsonl. An event of an agent the session sent keeps the session's own
    folder there, since the line says where the session is.

    ours: Shabash sent this prompt, so the line about macOS's popup may show (prompt_note.say_popup)."""
    os.makedirs(home, exist_ok=True)
    rec = event_log.record(e, kind)
    if _asker(e):
        rec["cwd"] = chat_place.kept_folder(home, agentio.session_id(e)) or rec["cwd"]
    prompt_note.say_popup(e, home, ours, rec.get("where"))
    if mark:
        _asking(mark, kind, e, rec, home)
    return rec


def _answer_turn(e: Event, kind: str, home: str, sid: str, rec: dict[str, object], place: PlaceFn) -> None:
    """Log the event's line and answer it, a Stop with what it sends and a prompt with its notes.

    Any other event gets its line alone.

    Claude writes its notes' files itself; Codex saves them with Shabash's helper, so it gets notes once that's set
    up; Cursor's prompt hook can't carry notes, so Cursor gets them when a chat starts (start_note), and a thread
    command's, and a block turned on or off since, with its first tool step (keep_command). The person's decisions are
    handed over after the turn's last word is logged, so the decision is never older than the row. What it says may
    fail (written down); its line is logged all the same."""
    go: str | None = None
    with agentio.traced("session_event jobs"):
        cleanup_ask.note_jobs(e, home, sid, rec)
    if kind in (kinds.STOP, kinds.PROMPT):
        with agentio.traced("session_event message"):
            sessionmessage.clear_given(home, sid)  # the turn that read the person's message is over
    with agentio.traced("session_event answer"):
        go = _stop(e, home, sid, rec) if kind == kinds.STOP else None
        if kind == kinds.PROMPT:
            _answer_prompt(e, home, sid, place)
    event_log.log(home, rec)
    import parks

    parks.hand_over(kind, home, sid)
    _answer(shabash_line.add(e, agentio.carry_on(e, home, go), go) if go else shabash_line.alone(e))


def _answer_prompt(e: Event, home: str, sid: str, place: PlaceFn) -> None:
    """Give a prompt's agent its note, and the person's message still waiting from before the prompt.

    An agent whose prompt hook can't carry words (Cursor) gets both with its first tool step instead."""
    p = agentio.profile(e)
    notes = not p.helper_file or agentio.helper_here(e)
    if p.note_each_prompt:
        _say_notes(e, home, sid, _prompt_note(e, home, sid, place) if notes else "")
    elif notes:
        prompt_note.keep_command(e, home, sid, place)


def _answer(out: Mapping[str, object] | None) -> None:
    """Print the hook's answer to the agent, in its shape, when there is one."""
    if out:
        print(json.dumps(out))


def _answer_tool(e: Event, home: str, sid: str, took: TookMark | None) -> None:
    """Count the run's step, then print what Shabash tells the agent after one tool call.

    It's in each agent's shape, or the line alone when Claude is told nothing.

    Writes the step count, commit stamps and task state on the way (_run_step, after_tool).
    """
    _run_step(home, sid)
    said = after_tool.said_after_tool(e, home, sid, took)
    after = after_tool.after_tool(e, home, sid)
    if after and not mark_box.noted(took):
        said.append(after)
    if not give_message.give(e, home, sid, _context_words(e, " ".join(said)), *said):
        _answer(shabash_line.alone(e))


def _context_words(e: Event, text: str) -> str:
    """Return a note's words as the agent gets them, each long rule in full once a chat, or "" for no note."""
    return standing_rules.said_once(e, text) if text else ""


def _tool_logged(e: Event, home: str, mark: str | None) -> bool:
    """Log what a tool step sent or applied, and return whether it ends what was asked."""
    with agentio.traced("session_event sent"):  # not on record; the question it answers still ends
        after_tool.log_sent(e, home)
    with agentio.traced("session_event applied"):
        after_tool.log_applied(e, home)
    return _answered(e, home, mark)


def _stop(e: Event, home: str, sid: str, rec: dict[str, object]) -> str | None:
    """Settle what a turn's end leaves to check, then return what the agent is sent on with, or None.

    In order: a rewind with no tool step checked (else checked at its first: nothing to say), whether the
    turn was already carried on (Cursor's read from its loop_count), keeping the checks it says it did, tying each
    PR a background command this turn heard finish opened (background_prs), then what Stop sends, which sees them.
    """
    import background_prs, stop_sends

    standing_rules.rewound(e, home, sid)
    e["stop_hook_active"] = agentio.carried_on(e, home)
    _keep_checks(e, home, sid)
    with agentio.traced("session_event background prs"):
        background_prs.stamp_background_prs(home, sid, e)
    return stop_sends.stop_send(e, home, sid, rec)


def _run_step(home: str, sid: str | None) -> None:
    """Count one tool step of a playbook run Shabash is running in the background.

    The count is in run-steps/<session>, in Shabash's own folder, which the app's file watcher tells the
    engine of, so the run's card reads what it wrote partway (runs._steps_mark).

    The engine makes that file as the run starts and removes it as it ends (runs._background); the hook only counts in
    a file that's there, never makes one, so a session that isn't a running run (one resumed after its run ended, any
    other chat) writes nothing. A count that can't be written is lost, and the rest of the hook goes on.
    """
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


def started(e: Event) -> None:
    """Note the window a session started in, then give it what an agent like its own needs at a start."""
    window: tuple[str | None, int | None] = (None, None)
    if agentio.session_id(e) and not e.get("agent_id"):
        import datetime

        with agentio.traced("session_event start window"):  # its notes still go
            now = datetime.datetime.now().isoformat(timespec="seconds")
            window = event_log.log_window(flags.find_data_home(), e.get("session_id"), kinds.SESSION_START, now)
    if agentio.profile(e).note_each_prompt:
        given_again(e)
    else:
        start_note(e, window)


def given_again(e: Event) -> None:
    """Give a session that started, resumed, cleared or compacted what it needs again.

    That's for an agent noted each prompt; Claude Code and Codex say when it did (their SessionStart's source).

    After a compaction the note goes at once, since the rest of a turn can run after it before the person's next
    message; a resumed or cleared chat gets it with its next message. In Claude Code, which says a long rule once a
    chat (says_compacted), its standing rules are due in full again too. A subagent's own compaction (Claude Code's
    agent_id on the event; its session_id is the chat's) is neither: the chat still holds what it was told, and the
    agent gets its SubagentStart words back from its agent itself. A chat's start also prunes the chats' records. An
    agent whose helper isn't set up gets no note here, as at its prompts (_answer_turn).
    """
    home, sid = flags.find_data_home(), agentio.session_id(e)
    if not sid or e.get("agent_id"):
        return
    p = agentio.profile(e)
    if p.says_compacted:  # the rules said once a chat, and Claude Code's own transcript jobs and tools record
        _rules_due_again(e, home, sid)
        cleanup_ask.note_resumed(e, home, sid)
        import chat_tools

        chat_tools.began(e)
    if e.get("source") == "startup":
        _prune_chat_records(home)
    if e.get("source") == "compact" and (not p.helper_file or agentio.helper_here(e)):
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

    The record the app sorts by (said_record.SAID) is kept as long as its thread is listed, so a chat left open and quiet
    keeps it. Keep going's run records go by the same window: a run's count and scope (sends/: sends_path,
    scope_path) and its turn's marks (going/: event_log.going_path, moved_path, turns.sent_turn_path), each rewritten
    at every send, so a chat inside the window keeps them as they are."""
    import branch_news, chat_tools, hook_steps, status_note

    for kind in (
        standing_rules.GIVEN,
        standing_rules.NOTE,
        "keptup",
        "migrationtold",
        hook_steps.FOLDER,  # a chat that ended with no end event leaves its file: session_end didn't forget it
        chat_tools.KIND,
        status_note.GOAL,
        "sends",  # stop_sends.sends_path, scope_path
        branch_news.TOLD,
        "going",  # event_log.going_path, stop_sends.moved_path, turns.sent_turn_path
    ):
        standing_rules.prune(os.path.join(home, kind), levers.CHAT_RECORDS_KEPT_DAYS)
    said_record.prune_said(home, levers.THREAD_QUIET_DAYS)


def _compacted_note(e: Event, home: str, sid: str) -> None:
    """Give a compacted chat its note at once, since the rest of a turn can run before the next message.

    _say_notes gives it. Start of day's chat gets none (day_start.day_chat_logged), unless Claude named other work there."""
    if day_start.day_chat(e, kinds.SESSION_START, home, sid) and not mark_box.box_waiting(home, sid):
        return
    e["cwd"] = chat_place.chat_cwd(e.get("cwd"), home, sid)
    _say_notes(e, home, sid, _prompt_note(e, home, sid, chat_place.place_of(e.get("cwd"), home, sid)))


def _prompt_note(e: Event, home: str, sid: str, place: PlaceFn) -> str:
    """Return the note for a prompt or a compacted chat, or "" when there's none.

    The chat is checked for a rewind first (standing_rules.settle_note)."""
    standing_rules.settle_note(e, home, sid)
    return prompt_note.notes(e, home, sid, place=place) or ""


def _say_notes(e: Event, home: str, sid: str, ctx: str) -> None:
    """Give the agent the prompt's note and a waiting message, in one answer.

    ctx: the note (_prompt_note), "" for none. In Claude Code it goes in full only when it changed since it last went
    (standing_rules.note_as_said). The person's line is the full note's.
    """
    said = standing_rules.note_as_said(e, home, sid, ctx) if ctx else ""
    given = give_message.give(e, home, sid, _context_words(e, said), *([ctx] if ctx else []))
    if ctx:
        standing_rules.gave(home, sid, said)
        standing_rules.note_given(e, home, sid, given)


def start_note(e: Event, window: tuple[str | None, int | None]) -> None:
    """Log that a Cursor session is starting, and tell its agent how to name its task.

    It's logged so Shabash knows the chat and its folder before its first prompt. It's told here because
    Cursor takes notes here and after a tool step, not with each prompt (keep_command).
    window: the terminal and process it started in, each None when not found.
    """
    import datetime

    home = flags.find_data_home()
    sid = agentio.session_id(e)
    if sid and agentio.helper_here(e):
        with agentio.traced("session_event start note"):  # its start is still logged
            ctx = prompt_note.notes(e, home, sid)
            if ctx:
                print(json.dumps(agentio.context(e, ctx)))
                standing_rules.gave(home, sid, ctx)
    rec: dict[str, object] = {
        "sid": e.get("session_id"),
        "event": kinds.SESSION_START,
        "agent": e.get("agent"),
        "cwd": e.get("cwd"),
        "at": datetime.datetime.now().isoformat(timespec="seconds"),
    }
    event_log.note_window(rec, *window)
    event_log.log(home, rec)


def program_main() -> None:
    """Run the hook for one session event, so that a failure never reaches the session.

    It's started by name (mac/shabash_engine.py) or as a script.
    """
    with agentio.traced("session_event"):  # a hook must never get in the way of a session
        main()


if __name__ == "__main__":
    program_main()
