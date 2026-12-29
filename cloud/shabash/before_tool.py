#!/usr/bin/env python3
"""The hook before an agent's step runs, which holds the steps the person's switches and choices cover.

It's the PreToolUse hook, for Claude Code, Codex and Cursor.

Every refusal of a commit, push, PR or merge holds only where the person added its block for the repo the step runs in
(blocks.py; a repo has none until the person adds one), the block named last on its line below. Never fails a session:
any error is written down and means no opinion.

  a merge around gh pr merge  gh api, curl or GitHub's MCP tool merging or marking a PR ready is refused, naming the
                              gh pr command to run instead: mergeroutes.py; checks-before-merge,
                              and for a merge every block that holds one (_routes_held)
  gh pr merge, gh pr ready    wait for the PR's checks (checks-before-merge), its review (review-first) and the
                              person's choice of who merges and the PR's stage (mergestage.py: no block for the
                              first; thread-order, teammate-approves), never for its size; a merge into the default branch, until each of
                              the person's checks before one passed in its chat's last run since its last edit
                              (commitchecks.merge_held; main-checks); a merge with --admin (mergegate.admin_held;
                              checks-before-merge). A merge that names another ticked repo meets that repo's
                              holds (_named_held, _routes_named), not the folder's
  git commit, gh pr create    one thread per branch (threadgate.py; own-branch, and right-base for a PR's base); an
  (an agent's git push)       agent's push and PR (agentwork.py, through threadgate; who-does-git)
  a git step past your choice a commit, push or PR past the person's Who does git choice: whogate.py; who-does-git
  a force-push or rebase      a force-push, or a rebase of a branch already on GitHub: historygate.py; no-force-push;
                              against the person's Merge or Rebase, merge-or-rebase
  a push that merges          one landing work on a branch the person merges into: pushgate.py (who merges, picked
                              or left to them by who-does-git: blocks.agent_merges)
  gh pr create                a PR past the team's size, counted against the branch it goes into, unless its
                              description says why it can't be split: sizegate.py; pr-size
  git commit                  in a repo with checks before a commit, waits until each passed in its chat's last run
                              of it since its last edit (repochoices.py, commitchecks.py; commit-checks); a key in
                              what it adds (keygate.py; no-keys); a known shortcut (qualitygate.py; no-shortcuts)
  an edit of your choices     Claude changing the person's checks before a commit or a merge into the default branch
                              (~/.shabash/repo-choices.json) or
                              their Settings (~/.shabash/shabash.config.json) is refused: only the person sets them;
                              so is changing Claude Code's chat records, where the commit checks read what ran
  a chat Shabash opened       never opens Claude Code's settings files, and one opened to write named files writes only those
                              (chatlock.py)
  a helper agent sent        by any agent, waited for or not, into the session's own folder, that can change files,
                              unless its prompt says why (`Same folder:`): _agent_folder; Git reminders
  an edit of a tracked file   with Plan before coding on, in a recorded change past levers.PLAN_LINES while an open ask has
                              no saved plan, or in a recorded question, until it is sized again; with the
                              plan-approval block, in a recorded fix or change until the person approved its last
                              saved plan: _plan_first
  a turn's first step         the prompt's note given back when a rewind cut it out (standing_rules.rewound)
  a wait on others' processes a shell loop that sleeps until processes found by name are gone (or there): a note
                              naming the fix, a wait on the agent's own process; never a hold (waitcheck.py)
  a heavy job                 a session's first test run, build or headless browser outside the Mac's shared lock: a
                              note to take turns on it with lockf; never a hold (loadcheck.py)

A command that names none of these costs a few string tests, one look for opened-chats.json and one for the
chat's note-given record.
"""

from __future__ import annotations

import json, os, sys, time  # subprocess loads in shared_checkout_answer, the one place that runs one

TYPE_CHECKING = False  # typing is for the type checker only: this runs on every step Claude takes
if TYPE_CHECKING:
    import subprocess
    from chat_place import ChatPlace, OnGitHub
    from session_types import Event
    from typing import Callable, Mapping

os.umask(0o077)  # what this hook writes in ~/.shabash is yours alone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

if TYPE_CHECKING:
    from rulebook import Said, Yes  # a rule that is on, and its refusal
import agentio  # Codex and Cursor run this hook too
import agents  # each agent's profile: whether a hook can hand it a note (takes_notes)
import blocks  # the blocks the person added for each repo, each refusal of a commit, push, PR or merge
import flags, programpaths  # the person's own switches, and the folders they ticked in Setup
import othersessions  # what the person's own agent's sessions are made from
import own  # the data folder's files
import programruns, reads
import chat_lines  # the person's words for each hold
import shabash_line  # the line the person sees when Shabash steps in
import standing_rules  # the prompt's note, given back before a turn's first step when a rewind cut it out
import whose_chat  # whether this chat is one Shabash is in
import kinds  # the hook events' names


def main() -> None:
    if flags.app_gone():
        return  # Shabash was deleted or is in the Trash: do nothing
    try:
        raw = json.load(sys.stdin)
    except ValueError:
        return  # not JSON: no step to check
    if not isinstance(raw, dict):
        raise TypeError("the step Claude sent isn't an object")  # written down by the caller, as any failure here
    e = agentio.normalize(raw)
    if e.get("hook_event_name") not in (None, kinds.PRE_TOOL) or not agentio.refused(e):
        return  # not a step about to run, or an agent that's off: nothing it does is held (rule 1)
    if not whose_chat.ours(e):
        outside = held(e, flags.find_data_home(), ours=False)
        if outside and not agentio.twin(e, "before_tool"):
            refuse(e, *outside)
        return
    if agentio.agent_of(e) == "other":  # Setup shows that its steps reach Shabash, so a block can hold them
        with agentio.traced("before_tool other agent"):
            othersessions.note_event(agentio.session_id(e), kinds.PRE_TOOL, e.get("cwd"))
    if agentio.twin(e, "before_tool"):
        return  # Cursor's copy of a step its own entry checks
    if agentio.profile(e).runs_checkout_guard:
        guarded = shared_checkout_answer(e)
        if guarded:
            print(json.dumps(guarded))
            return
    why = held(e, flags.find_data_home())
    if why:
        refuse(e, *why)
        return
    if not agentio.answered(e):
        return  # a settings file that can't be read: the refusals above hold, and nothing is kept or said
    _tidy_step(e)
    kept_step(e)
    check_starts(e)
    commit_count(e)
    # the turn's prompt is in the transcript by now: a rewind that cut out the note it got as one line (standing_rules)
    # gives the note back before this first step runs
    back = standing_rules.rewound(e, flags.find_data_home(), agentio.session_id(e))
    import turns

    turns.note_said(
        e, kinds.PRE_TOOL, flags.find_data_home(), agentio.session_id(e)
    )  # who sent the prompt is known by now too
    told = tuple(t for t in (back, _wait_note(e), _load_note(e)) if t)
    said = shabash_line.add(e, agentio.context(e, "\n\n".join(told)), *told) if told else shabash_line.alone(e)
    if said:  # else a step let through that Shabash checked (a merge) has its line
        print(json.dumps(said))


def _wait_note(e: Event) -> Said | None:
    """Return the note for a shell loop about to run that waits on processes other sessions start too.

    The note names the fix (waitcheck.note) and is given before the loop runs, in the foreground or the background, since a foreground loop's step ends
    only when the loop does. Guidance in the agent's context, never a hold (trust rule 3)."""
    with agentio.traced("before_tool wait note"):  # never in the way: written down, and the step goes on
        import waitcheck

        return waitcheck.note(e)
    return None


def _load_note(e: Event) -> Said | None:
    """Return the note for a session's first heavy job, such as a test run, a build or a headless browser.

    It asks the agent to take turns with the other sessions on this Mac through one shared lock (loadcheck.note), once
    a session. Guidance in the agent's context, never a hold (trust rule 3)."""
    with agentio.traced("before_tool load note"):  # never in the way: written down, and the step goes on
        import loadcheck

        return loadcheck.note(e, flags.find_data_home(), agentio.session_id(e))
    return None


def commit_count(e: Event) -> None:
    """Keep the folder a shell step starts in, and how many entries HEAD's reflog has before it runs.

    The step's end reads what it did to git from that folder (step_folder), never from where its `cd`s left the shell.
    The step's end stamps the commits it gained (reflog_commits): one made in a script, a make target or an alias,
    when the step's text runs no git commit. Nothing of the command is kept; a step that isn't a shell command loads nothing."""
    if e.get("tool_name") != "Bash" or not agentio.session_id(e):
        return
    with agentio.traced("before_tool step folder"):  # the step is read from where it ends, as before
        import step_folder

        step_folder.keep(e)
    with agentio.traced("before_tool reflog entry"):  # the step runs; its commits go unstamped, as before
        import reflog_commits

        reflog_commits.keep_newest(e)


def kept_step(e: Event) -> None:
    """Keep a shell step or edit this hook lets run, for the agents whose hooks say how a step ended.

    That's hook_steps.KEPT_FOR (Cursor): its own record says no step's result, so the hook after the step keeps how
    it ended (session_event.kept_end). Kept only once the step is let run in a chat Shabash is in, as every refusal
    above has been asked: a refused step never ran. Kept only in a repo with checks set, the only one whose steps are
    read back (commitchecks.reads_step). Any other agent's step keeps nothing."""
    import hook_steps, tool_call

    if agentio.agent_of(e) not in hook_steps.KEPT_FOR:
        return
    tool, inp = e.get("tool_name"), agentio.tool_input(e)
    home, sid, cwd, step = flags.find_data_home(), agentio.session_id(e), str(e.get("cwd") or ""), e.get("tool_use_id")
    cmd = inp.get("command")
    with agentio.traced("before_tool hook step"):  # the step runs; the commit checks read it as never run
        import commitchecks

        shell = cmd.strip() if tool == "Bash" and isinstance(cmd, str) else ""
        paths = agentio.edited_paths(str(tool), inp) if tool in tool_call.EDIT_TOOLS else []
        if not commitchecks.reads_step(shell, paths, cwd):
            return
        if shell:
            clean = commitchecks.clean_step(shell, cwd)
            hook_steps.keep_step(home, sid, step if isinstance(step, str) else "", clean, cwd)
        else:
            hook_steps.keep_edits(home, sid, paths, cwd)


def check_starts(e: Event) -> None:
    """Keep the folder and commit a check starts on, so its result is recorded for that commit only.

    It's for a shell step the agent marked as a run of one of its thread's checks. The folder is the one the step's
    last command runs in, and both are kept for the step's end (check_runs.keep_step_start), which records a result
    only when the commit is the same then.

    Nothing of the command is kept, and a step with no marker loads nothing. Not for an agent whose hooks never say
    whether a step passed (agents.says_ran: Codex, Grok Build): nothing is recorded of its checks, so git isn't asked
    and nothing is kept.
    """
    cmd = agentio.tool_input(e).get("command") if e.get("tool_name") == "Bash" else None
    if not isinstance(cmd, str) or "SHABASH_CHECK=" not in cmd:
        return
    with agentio.traced("before_tool check start"):  # the step runs; its end says its start wasn't seen
        import agents, check_runs, whogate

        if not agents.says_ran(agents.find_agent(e)):
            return

        import agent_shared

        cwd = agent_shared.step_folder(str(e.get("cwd") or ""), agentio.tool_input(e).get("workdir"))  # OpenCode's own
        folder = whogate.last_folder(cmd, cwd)
        check_runs.keep_step_start(flags.find_data_home(), agentio.session_id(e), e.get("tool_use_id"), folder)


def shared_guard_run(argv: list[str], timeout: int, input_text: str | None = None) -> subprocess.CompletedProcess[str]:
    """Run the repo-local check through the logged Git read path."""
    return programruns.run_process(argv, "git", capture_output=True, text=True, timeout=timeout, input=input_text)


def shared_checkout_answer(e: Event) -> dict[str, object] | None:
    """Return what Codex is told when this repo's shared checkout guard refuses a step, else None.

    Only a Shabash checkout has the guard. One that's there but can't be run, or gives no answer that reads, refuses
    the step too.

    The guard lives in the repo so it can identify that repo's main worktree from its git common dir. Call that copy
    from the workspace Codex is actually using; a global hook's own __file__ can't identify the workspace.
    """
    import subprocess  # lazy: start-up, for its SubprocessError: ~4 ms on every step otherwise

    cwd = e.get("cwd")
    if not isinstance(cwd, str) or not cwd:
        return None
    guard = ""
    try:
        top = shared_guard_run(["git", "-C", cwd, "rev-parse", "--show-toplevel"], 5)
        if top.returncode != 0 or not top.stdout.strip():
            return None
        guard = os.path.join(os.path.realpath(top.stdout.strip()), "tools", "shared_checkout_guard.py")
        if not reads.is_path_there(guard, "git"):
            return None
        # macOS's python3, as .claude/settings.json runs the guard: the app's hook holds Python itself, so there's no
        # program at its sys.executable
        result = shared_guard_run(["/usr/bin/python3", guard], 10, json.dumps(e))
        if result.returncode != 0:
            raise ValueError("the shared-checkout guard returned no answer")
        if not result.stdout.strip():
            return None
        answer = json.loads(result.stdout)
        if type(answer) is not dict:
            raise ValueError("the shared-checkout guard returned an invalid answer")
        return answer
    except (OSError, subprocess.SubprocessError, ValueError):
        if guard and reads.is_path_there(guard, "git"):
            agentio.trace("shared_checkout")
            return {
                **agentio.decide(
                    e,
                    "Shabash couldn't check whether this changes the shared checkout. Keep the step blocked until its worktree guard can run.",
                )
            }
        return None


def held(e: Event, home: str, ours: bool = True) -> tuple[Said, str | None] | None:
    """Decide whether Shabash holds a step, and give the reason and the person's line, or None.

    It gives (the reason for the agent, the line the person sees or None).
    ours: the chat is one Shabash is in (whose_chat.ours). In any other, only what goes by the repo a command acts on
    is held (the person's blocks for a ticked repo, which `git -C` reaches from anywhere) and what would change
    Shabash's own files, which would turn those blocks off.
    """
    # what asks GitHub or a remote below ends mergegate.GH_SECONDS from here, not from the hook's own start
    began = time.monotonic()
    tool = e.get("tool_name") or ""
    inp = e.get("tool_input") or {}
    cmd = inp.get("command") if tool == "Bash" else None
    cmd = cmd if isinstance(cmd, str) else None
    import chat_place

    github = chat_place.OnGitHub(home, began)
    # a merge made around `gh pr merge` (gh api, curl, GitHub's MCP tool): a few string tests for a step that names none
    routed = tool.startswith("mcp__") or cmd is not None and ("api" in cmd or "curl" in cmd)
    around = _around_gh(e, tool, inp, cmd or "", github) if routed else None
    if around:
        return around
    steps = _pr_steps(cmd) if cmd is not None else set()
    merging = _pr_held(e, home, str(cmd), began, github) if steps else None
    if not merging and "merge" in steps:
        merging = _named_held(e, home, str(cmd), began, github)
    if merging:
        return merging
    # one thread per branch (threadgate.py)
    if cmd is not None and ("commit" in cmd or "pr create" in cmd or e.get("agent_id") and "push" in cmd):
        import threadgate

        try:
            gate = threadgate.held(e, home, ours)
        except Exception:  # never in the way: written down, and the command goes on
            agentio.trace("threadgate")
            gate = None
        if gate:
            return gate
    held_step = _step_holds(e, home, cmd, began, github)
    if held_step:
        return held_step
    why = _choices_change(tool, inp, e.get("cwd")) or _thread_files(tool, inp, e.get("cwd"))
    if why:
        return why, None
    if not ours:
        return _commit_holds(e, home, cmd, ours) if cmd is not None and "commit" in cmd else None
    return _last_holds(e, home, tool, inp, cmd)


def _around_gh(
    e: Event, tool: str, inp: Mapping[str, object], cmd: str, github: OnGitHub
) -> tuple[Said, str | None] | None:
    """Return the refusal of a merge made another way than with gh's own command, or None.

    It's refused where the holds on a `gh pr merge` run (mergeroutes.py): under each block that would hold it there
    (_routes_held), then under those of a ticked repo it names.
    """
    cwd, agent = e.get("cwd"), agentio.agent_of(e)
    here = _routes_held(tool, inp, cmd, cwd, github, agent)
    return here or (_routes_named(tool, inp, cwd, github, agent) if "merge" in (cmd or tool) else None)


def _pr_held(e: Event, home: str, cmd: str, began: float, github: OnGitHub) -> tuple[Said, str | None] | None:
    """Return what holds a command's merge or mark-ready of a PR, or None when nothing does.

    It reads the `gh pr merge` and `gh pr ready` in cmd, by the blocks of the repos they run in.

    A merge that names another repo isn't theirs to hold (mergegate._steps).
    """
    import mergegate, repotop, reviewstep

    cwd = e.get("cwd")
    steps = mergegate.steps_in(cmd, cwd, github)
    if not steps:
        return None
    # a merge waits for its checks (checks-before-merge) and for its review (review-first: the `## Review` part the
    # reviewer agent writes in its description), each where the person added its block for the repo the command runs
    # in; the review only for an agent that runs the reviewer agent (reviewstep.runs_review: Setup gives it to Claude Code)
    # and for the person's merge choices and the PR's stage (mergestage.py): a merge only, where one of its blocks is on
    due = repotop.due(*mergegate.folders(cmd, cwd, github))  # each folder one may run in, after a `cd`
    checks = due.rule("R-merge-checks")
    review = due.rule("R-pr-review") if reviewstep.runs_review(agentio.profile(e).id) else None
    staged = due.rule("R-merge-choices") if "merge" in steps else None
    past_rules = due.rule("R-merge-admin") if "merge" in steps and "--admin" in cmd else None
    if past_rules:  # past GitHub's own rules (mergegate.admin_held)
        admin = mergegate.admin_held(past_rules, cmd, cwd, github)
        if admin:
            return admin, f"{chat_lines.HELD_MERGE}: {chat_lines.ADMIN}"
    if checks or review or staged:
        gh = mergegate.gh_path(home)
        passed: dict[str, str] = {}  # what a merge let through was read for: its line
        stage = (staged, home) if staged else None
        if gh:
            hold = mergegate.hold(cmd, gh, cwd, checks, review, stage, passed, e, began, github)
            stopped = hold[1:] if hold else None
        else:
            stopped = mergegate.unread(cmd, cwd, home, checks, review, staged, github)
        if stopped:
            reason, line = stopped
            held = chat_lines.HELD_MERGE if "merge" in steps else chat_lines.HELD_READY
            return reason, chat_lines.after(held, line)
        if "merge" in steps and passed:  # said only of what was read: the checks, the review
            allowed = chat_lines.MERGE_ALLOWED + " · ".join(passed[k] for k in MERGE_PASSED if k in passed)
            if allowed not in shabash_line.said():  # said once, for a merge asked of the repo it names too
                shabash_line.say(allowed)
    return None


def _last_holds(
    e: Event, home: str, tool: str, inp: Mapping[str, object], cmd: str | None
) -> tuple[Said, str | None] | None:
    """Return the first of the holds that come after the git steps' that stops this step, or None.

    In order: a chat Shabash opened never opens Claude Code's settings files (chatlock.py), a helper agent sent into
    the chat's own folder (_agent_folder), a tracked file's edit before its thread's plan (_plan_first), then a
    commit's (_commit_holds).
    """
    if _opened_chats():
        import chatlock

        why = chatlock.refusal(e, tool, inp, e.get("cwd"))
        if why:
            return why, None
    if tool == "Agent":
        why = _agent_folder(e, home, inp)
        return (why, None) if why else None
    why = _plan_first(e, home, tool, inp)
    if why:
        return why, chat_lines.HELD_PLAN
    return _commit_holds(e, home, cmd) if cmd is not None and "commit" in cmd else None


def _opened_chats() -> bool:
    """Whether Shabash has ever opened a session itself.

    It goes by its record of them being there (opened-chats.json, or sort-chats.json, the older name, which
    openedchats moves on first use).
    """
    return any(
        own.is_path_there(os.path.join(flags.find_data_home(), f)) for f in ("opened-chats.json", "sort-chats.json")
    )


def _tidy_step(e: Event) -> None:
    """Keep how each file is before a cleanup session changes it, so the person's own edits are known.

    It's for a Tidy up chat about to change files: each one it may change is kept as it is now, so an edit of the
    person's since the last step is known as theirs (tidystate.record_before_step).

    Never in the step's way.
    """
    step = agentio.writes(e)
    if not step or not _opened_chats():
        return
    with agentio.traced("tidystate.before"):
        import openedchats

        tidy = openedchats.tidy_of(agentio.session_id(e))
        if tidy:
            import tidystate

            tidystate.record_before_step(tidy, *step)


def _commit_holds(e: Event, home: str, cmd: str, ours: bool = True) -> tuple[Said, str | None] | None:
    """Return what holds a commit under the blocks the person added for its repo, or None.

    The repo is the one the commit runs in (blocks.py), and the holds are: the person's checks not passed since the
    last edit (commit-checks: commitchecks.py), a key in the lines it adds (no-keys: keygate.py, E11), and a known
    shortcut in them (no-shortcuts: qualitygate.py), the lines read once for both; and, with Plan before coding on, as
    _plan_first, a commit of a thread none of whose steps is started (_step_first), only in a chat Shabash is in
    (ours), as no other has a thread. Each is never in the way when it fails, as the holds above.
    """
    import commitchecks, keygate, repotop, tool_call

    due = repotop.due(tool_call.commit_folder(e) or e.get("cwd"))
    checks = due.rule("R-commit-checks")
    why = commitchecks.held(checks, e, cmd) if checks else None
    if why:
        return why, chat_lines.HELD_COMMIT_CHECKS
    keys, shortcuts = due.rule("E11"), due.rule("R-new-shortcuts")
    got, key = None, None
    if keys or shortcuts:
        try:
            got = keygate.added(e, home, cmd)
            key = keygate.held(keys, got) if got and keys else None  # no commit, or not ticked: nothing to look at
        except Exception:
            agentio.trace("keygate")
            got, key = None, None
    if key:
        return key, chat_lines.HELD_KEY
    step = _step_first(e, home, cmd) if ours else None
    if step:
        return step, chat_lines.HELD_STEP
    if not got or not shortcuts:
        return None
    try:
        import qualitygate

        shortcut = qualitygate.held(shortcuts, got)
    except Exception:
        agentio.trace("qualitygate")
        shortcut = None
    return (shortcut, chat_lines.HELD_SHORTCUT) if shortcut else None


def _step_holds(e: Event, home: str, cmd: str | None, began: float, github: OnGitHub) -> tuple[Said, str | None] | None:
    """Return what holds a git step by who does git, its history, where it merges or its size, or None.

    It's refused when it's past the person's Who does git choice (whogate.py), a force-push or a rebase of a branch on
    GitHub (historygate.py), a push that merges what the person merges themselves (pushgate.py) and a PR past the
    team's size (sizegate.py: a rule that must hold is refused at its step), each reading its own block where the step
    runs (blocks.py). Each never in the way: an error is written down and the command goes on. began: when held()
    started, for the one that asks a remote (pushgate). github: for a merge that names another ticked repo (whogate).
    """
    if cmd is None:
        return None
    import importlib

    for name, on, line in (
        ("whogate", "git" in cmd or "gh" in cmd, chat_lines.HELD_YOURS),
        (
            "historygate",
            "push" in cmd or "rebase" in cmd or "pull" in cmd or "merge" in cmd,
            chat_lines.HELD_HISTORY,
        ),
        ("pushgate", "push" in cmd, chat_lines.HELD_PUSH),
        (
            "sizegate",
            "pr create" in cmd,
            chat_lines.HELD_SIZE,
        ),
    ):
        if not on:
            continue
        try:
            gate = importlib.import_module(name)
            why = gate.held(e, home, *({"pushgate": (began,), "whogate": (github,)}.get(name, ())))
        except Exception:
            agentio.trace(name)
            why = None
        if why:
            # historygate holds two kinds of step: one writing over GitHub's history, and one against the person's
            # Merge or Rebase, each said as what it is
            return why, chat_lines.HELD_CHOICE if why.rule.id == "R-bring-in-choice" else line
    return None


MERGE_PASSED = ("checks", "review")  # the order a merge's line names what it passed (mergegate.hold)


def _routes_held(
    tool: str, inp: Mapping[str, object], cmd: str, cwd: str | None, github: OnGitHub, agent: str
) -> tuple[Said, str] | None:
    """Return the refusal of a PR step made around gh's own commands, by the repos it runs in, or None.

    It goes by the blocks (_routes_in) of the repo the chat is in, and of each repo it runs gh or curl in after a
    `cd`: no other folder is looked up, as each can cost a git call and a hook has 5 seconds. A merge that names
    another ticked repo is judged by that one's blocks instead (OnGitHub.judged_there, _routes_named).
    """
    folders = [cwd or ""]
    if "cd " in cmd:
        import stepwrites

        ran = stepwrites.commands_in(cmd, cwd or "")
        folders += [here for words, here in ran if any("gh" in w or "curl" in w for w in words)]
    for folder in dict.fromkeys(folders):

        def own(repo: str, folder: str = folder) -> bool:
            return not repo or not github.judged_there(folder, repo)

        why = _route_refused(tool, inp, folder, _routes_in(folder, agent), own, github.names)
        if why:
            return why
    return None


def _route_refused(
    tool: str,
    inp: Mapping[str, object],
    folder: str,
    routes: tuple[str, ...],
    own: Callable[[str], bool],
    names: Callable[[], tuple[str, ...]],
) -> tuple[Said, str] | None:
    """Return the refusal of a call made around gh that does one of the refused steps, or None.

    It's judged in the repo folder is in, and the refused steps are routes (mergeroutes.held).
    names: the ticked repos' names (OnGitHub.names), asked only where one of routes is held here.
    """
    if not routes:
        return None
    import mergeroutes, repotop

    yes = repotop.due(folder).rule("R-merge-routes")
    return mergeroutes.held(yes, tool, inp, routes, own, names) if yes else None


def _named_held(e: Event, home: str, cmd: str, began: float, github: OnGitHub) -> tuple[Said, str | None] | None:
    """Return what holds a merge that names another repo the person chose and runs outside it, or None.

    It's a `gh pr merge` in cmd that names a ticked repo (mergegate.outside).

    Each hold the same merge meets when it's run in that repo, with nothing read in the folder it runs in.
    """
    import mergegate

    for merge, folder in mergegate.outside(cmd, e.get("cwd"), github):
        there: Event = {**e, "cwd": folder, "tool_input": {"command": merge}}
        why = _pr_held(there, home, merge, began, github) or _step_holds(there, home, merge, began, github)
        if why:
            return why
    return None


def _routes_named(
    tool: str, inp: Mapping[str, object], cwd: str | None, github: OnGitHub, agent: str
) -> tuple[Said, str] | None:
    """Return the refusal of a merge made around gh that names another repo the person chose, or None.

    The merge isn't made in that ticked repo (mergegate.named_in), and is held under that repo's blocks (_routes_in).

    A merge only: never a mark-ready or a PR opened.
    """
    import mergegate, mergeroutes

    for repo in mergeroutes.named(tool, inp, github.names):
        for folder in mergegate.named_in(repo, [cwd], github):
            merge = tuple(line for line in _routes_in(folder, agent) if line == chat_lines.HELD_ROUTE)
            why = _route_refused(tool, inp, folder, merge, repo.__eq__, github.names)
            if why:
                return why
    return None


def _routes_in(folder: str, agent: str) -> tuple[str, ...]:
    """List which PR steps are refused in a repo when they're made around gh's own commands.

    Each is named by the line the person sees, for the repo folder is in: a merge, a mark-ready and a PR opened with
    checks-before-merge added, and a merge with any other block that holds one, or where the person merges one kind of
    PR themselves, since none of them can check a merge Shabash can't read. A block counts only where it holds a `gh
    pr merge`: review-first in an agent that runs the reviewer (reviewstep.runs_review), and main-checks in an agent
    whose record says how a check ended; who-does-git by who merges (blocks.agent_merges).
    """
    import repotop, reviewstep

    choices = repotop.choices(folder)
    on = set(choices["blocks"])
    if "checks-before-merge" in on:
        return chat_lines.HELD_ROUTE, chat_lines.HELD_MARKED_READY, chat_lines.HELD_OPENED
    on &= {*blocks.MERGE_STAGE, "review-first"}
    if not reviewstep.runs_review(agent):
        on.discard("review-first")
    if "main-checks" in on:
        import commitchecks

        if agent not in commitchecks.READS:
            on.remove("main-checks")
    return (chat_lines.HELD_ROUTE,) if on or blocks.person_merges(choices) else ()


def _pr_steps(cmd: str) -> set[str]:
    """Return which of merging a PR and marking one ready a command does with gh.

    It's merge and ready as `gh pr` runs them in cmd (mergegate.steps_in), read with a few string tests for a command
    with none.
    """
    if not ("pr" in cmd and ("merge" in cmd or "ready" in cmd)):  # gh itself may be in a variable: $GH
        return set()
    import mergegate

    return mergegate.steps_in(cmd)


# the person's own files of choices, which only they change, in Shabash: Claude changing one could switch off the very
# hold that's stopping it. (file, what it holds)
def _own_files() -> list[tuple[str, str]]:
    import repochoices

    return [
        (
            repochoices.find_choices_file(),
            "your checks before a commit and before a merge into the default branch, the blocks you added, who merges "
            "PRs, and which repos are yours or a team's",
        ),
        (os.path.join(flags.find_data_home(), "shabash.config.json"), "your Shabash settings"),
        # whogate reads it for a Save or Restore chat's pass: Claude writing "answered" there could let itself commit
        (
            os.path.join(flags.find_data_home(), "opened-chats.json"),
            "the chats Shabash opened, and your answers in them",
        ),
        (os.path.join(flags.find_data_home(), "sort-chats.json"), "the chats Shabash opened, and your answers in them"),
    ]


OWN_REFUSED = "this changes {what} ({where}), which only you set, in Shabash. Go on without changing it."


# the records approve_plan reads as the person's yes (callrefusals.refuse_approval): an agent that writes a later message time,
# or an `approved` line in a task's log, could approve its own plan. (folder, what its files hold)
def _own_records() -> list[tuple[str, str]]:
    import said_record, threadlog

    home = flags.find_data_home()
    return [
        (
            os.path.join(home, said_record.SAID),
            "when you last sent a message, which Shabash reads as your yes to a plan",
        ),
        (os.path.join(home, threadlog.FOLDER), "a thread's record, where Shabash keeps your yes to its plan"),
    ]


RECORD_REFUSED = "this changes {what} ({where}), which only Shabash writes. Go on without changing it."
# Claude Code's record of the person's chats, where commitchecks reads what the chat ran: Claude writing a line there
# could let itself past the checks before a commit. Only the chats (.jsonl), never the memory files beside them
CHATS_REFUSED = (
    "this changes Claude Code's record of the person's chats ({where}), which Shabash reads as what they said. Go on "
    "without changing it."
)


def _a_chat(p: str, into: bool = False) -> bool:
    """Whether a path is one of Claude Code's session records.

    The path is made whole first. into: a folder of records counts too, for a command that copies or moves a record
    into it.
    """
    top = os.path.realpath(os.path.join(flags.claude_dir(), "projects")).lower() + os.sep
    low = p.lower()
    if not low.startswith(top):
        return False
    if low.endswith(".jsonl"):
        return True
    import reads

    # a folder of chats the command itself names, checked by name only: part of looking at the step (the yes to the
    # hooks), and no chat is listed or opened
    return into and "/memory" not in low[len(top) :] and reads.at(p, "before_tool").isdir()


def _choices_change(tool: str, inp: Mapping[str, object], cwd: str | None) -> Said | None:
    """Say why a step that changes the person's choices or session records is refused, or None.

    It's a step that writes, moves or deletes one of the person's own files of choices, a file in a folder of
    Shabash's own records or that folder (_own_records), or one of Claude Code's session records.

    Only a command whose text names one is read part by part: a path written out, with ~ or $HOME, in any case, from
    the folder it runs in or a `cd` in it, or in a variable the command sets; a folder of records a record is copied
    into; and a target in a variable in a command that names the records' folder.
    Not covered: a glob, or a program that writes the file itself (python3 -c).
    """
    import stepwrites

    files = [(os.path.realpath(f), OWN_REFUSED, what) for f, what in _own_files()]
    folders = [(os.path.realpath(d), RECORD_REFUSED, what) for d, what in _own_records()]

    def hit(path: str, records: bool = False) -> Said | None:
        import rulebook

        p = stepwrites.whole(path, cwd)
        if _a_chat(p, into=records):
            return rulebook.get_always_yes("R-chat-records").refuse(CHATS_REFUSED.format(where=_shown(p)))
        low = p.lower()  # the disk ignores case
        for at, words, what in files + folders:
            if low == at.lower() or (words is RECORD_REFUSED and low.startswith(at.lower() + os.sep)):
                return rulebook.get_always_yes("R-own-files").refuse(words.format(what=what, where=_shown(p)))
        return None

    if tool in agentio.EDITS:
        for p in stepwrites.written(tool, inp):
            got = hit(p)
            if got:
                return got
    cmd = inp.get("command") if tool == "Bash" else None
    low = cmd.lower() if isinstance(cmd, str) else ""
    records = ".jsonl" in low  # a command that names a chat record: its folder targets count too (cp, mv into one)
    if isinstance(cmd, str) and (records or any(os.path.basename(x[0]).lower() in low for x in files + folders)):
        for p in stepwrites.paths(tool, inp, cwd):  # each from the folder its own command runs in
            got = hit(p, records)
            if got:
                return got
        for p in stepwrites.written(tool, inp):
            got = hit(_set_path(cmd, p) or p, records)
            if got:
                return got
            if records and _names_records(low) and "$" in p.replace("$HOME", "").replace("${HOME}", ""):
                if _set_elsewhere(cmd, p, hit) or (_named_other(p) and not _links(cmd)):
                    continue
                # a target in a variable, in a command that names the records' folder: it can't be read, so held
                import rulebook

                return rulebook.get_always_yes("R-chat-records").refuse(
                    CHATS_REFUSED.format(where="a path in a variable")
                )
    return None


# a typed thread's list, spec and plan are Shabash's copy of its record (threadfiles.write_files): an agent changes the
# record through the helper's calls, never the copy
THREAD_FILES_REFUSED = (
    "Shabash writes this file from the thread's record. To change a step call save_task; its plan, save_plan; a "
    "decision, add_decision."
)


def recorded_file(path: str, home: str) -> bool:
    """Whether a file is one Shabash writes from a task's record.

    That's the list, `.spec.md` or `.plan.md` of a thread its log makes typed (logshapes.is_typed), the thread found
    by the index (listindex.threads_of_file). Never an old thread's files, a list's `.notes.md`, a chat's `.asks.md`
    or `.said.md`, or the mailbox: the index files none of those under a typed thread. A log or index that can't be
    read is said in errors.log and the file let through.
    """
    import base, listindex, threaddocs, threadid, logshapes, threadlog

    doc = next((s for s in threaddocs.DOC_FILES if path.endswith(s)), None)
    try:
        tids = listindex.threads_of_file(path[: -len(doc)] + ".md" if doc else path)
        resolve = threadid.load_resolver()
        return any(logshapes.is_typed(threadlog.read_events(home, resolve(t))) for t in tids)
    except OSError:
        base.log_failure(f"before_tool.recorded_file {os.path.basename(path)}")
        return False


def _as_named(path: str, top: str) -> str:
    """Return a path with its letter case as the disk has it, for a disk that ignores case.

    It's for a path below the folder top (`Thread-X.MD` is `thread-x.md` on such a disk): each part given its folder's
    own name for the same file. Left as written where the disk tells case apart, the part isn't there yet (a new
    file), or a folder can't be listed.
    """
    at = top.rstrip(os.sep)
    if not path.lower().startswith(top.lower()):
        return path
    try:
        if not os.path.samefile(path[: len(at)], at):
            return path
        for part in path[len(top) :].split(os.sep):
            here = own.list_folder(at)
            same = (os.path.join(at, e) for e in here if e.lower() == part.lower())
            twin = (e for e in same if os.path.samefile(e, os.path.join(at, part)))
            at = os.path.join(at, part) if part in here else next(twin, os.path.join(at, part))
    except OSError:
        return path
    return at


def _thread_files(tool: str, inp: Mapping[str, object], cwd: str | None) -> Said | None:
    """Say why a change by hand to a task's checklist, spec or plan is refused, or None.

    It's a step that writes, moves or deletes one of a typed thread's: an edit tool, or a shell step that names the
    file, by its whole path or from a folder the step moved to with `cd` (stepwrites.paths), in any letter case where
    the disk ignores case (_as_named). Not caught: the file named inside `bash -c`, through a variable, by `xargs`, by
    `find -delete` or by a glob, written by a program the step runs (`python3 -c`), or the folder itself moved or
    deleted. The next event writes the file again from the record, so such an edit changes nothing that lasts.
    """
    if tool not in agentio.EDITS and ".md" not in str(inp.get("command") or "").lower():
        return None  # no step that names one: nothing parsed, as for every other shell step
    import stepwrites

    home = flags.find_data_home()
    top = os.path.realpath(os.path.join(home, "checklists")) + os.sep
    named = (_as_named(p, top) for p in stepwrites.paths(tool, inp, cwd))
    if any(p.startswith(top) and p.endswith(".md") and recorded_file(p, home) for p in named):
        import rulebook

        return rulebook.get_always_yes("R-thread-files").refuse(THREAD_FILES_REFUSED)
    return None


# a change's edit of a file git tracks, once its branch is past levers.PLAN_LINES, waits until each of its open asks is
# in a saved plan (docs/THREAD-RECORD.md step 4; a fix's edits never wait), and a question's waits until the work is
# sized as a fix or a change
PLAN_FIRST = (
    "this change grew past {limit} changed lines, and {asks} no saved plan. Call save_plan first, then go on. A new "
    "file isn't held."
)
PLAN_FIRST_QUESTION = (
    "this step changes a file git tracks, and this thread is a question. Call save_task with work fix or change and "
    "its asks, then start_ask."
)
# a question with a commit stays a question (callrefusals.refuse_task: "work stays question"): the change is a thread of its own
PLAN_FIRST_NEW = (
    "this step changes a file git tracks, and this thread is a question. Call save_task without its id to start a new "
    "thread for this change, with work fix or change, then start_ask."
)
# with the plan-approval block added for the repo, every fix's and change's tracked file's edit waits for its plan, then
# for the person's yes to it
PLAN_APPROVAL_SAVE = (
    "this repo waits for the person's yes to each plan before a tracked file changes, and {asks} no saved plan. Call "
    "save_plan, show the person the plan, and end your turn for their yes or their notes. A new file isn't held."
)
PLAN_APPROVAL_WAIT = (
    "this repo waits for the person's yes to the plan before a tracked file changes. Show them the plan and end your "
    "turn; change it with save_plan on their notes, and once they say yes, call approve_plan. A new file isn't held."
)
PLAN_FIRST_AGENT = " You were sent by a chat: stop and tell it this."  # a subagent has no session to save a plan with
# the session the call it names takes: an agent no other hook can hand a note to (takes_notes) learns it here alone
PLAN_FIRST_SESSION = " Your session is `{}`."


# the reason that lets an agent work in its chat's own folder: a line of its own in the agent's prompt (rulebook.reason_given)
SAME_FOLDER = "Same folder"


def _agent_folder(e: Event, home: str, inp: Mapping[str, object]) -> Said | None:
    """Say why a helper agent sent into its session's own folder is held, or None.

    One writer per folder: a helper in its session's checkout works beside the session or beside other helpers, and
    can lose their edits (its `git checkout -- <file>`) and leave changes that block their commits. A helper the
    session waits for is no different: Claude Code runs every Agent call sent in one message at the same time, waited
    for or not (code.claude.com/docs/en/sub-agents), as Goose runs each delegate its message sends, and a hook sees
    each call alone, so it can't tell one waited-for helper from twelve (ENGINEERING.md §1: no guess). Every agent's
    step that starts a helper comes as Claude Code's Agent (agentio.normalize: Claude Code's Agent, Copilot's task,
    Grok's spawn_subagent, OpenCode's task and subagent, Cursor's subagentStart, Goose's delegate, Codex's spawn_agent).
    Held when all of these hold:

      it can change files: its type isn't one of its agent's helpers_in_folder (agents.Profile); a type not named, or
      none, can
      it has no worktree of its own (_own_worktree)
      its input gives no `Same folder: <why>` line (rulebook.reason_given), the P1 way past
      a local session, in a ticked repo on a branch, where its agents commit (agentwork.commits_here), with the rule on

    One reason for every agent: give the helper a worktree of its own, with its tool's option where it has one, or
    one made with `git worktree add` and named in its prompt. Shabash makes none itself (decision 1).
    """
    import rulebook

    if e.get("cloud"):
        return None
    if inp.get("isolation") == "worktree":
        return None
    if inp.get("subagent_type") in agentio.profile(e).helpers_in_folder:
        return None
    said = "\n".join(v for v in inp.values() if isinstance(v, str))  # its prompt, description and type
    if rulebook.reason_given(SAME_FOLDER, said):
        return None
    with agentio.traced("before_tool agent_folder"):  # never in the way: written down, and the call goes on
        import agentwork, chat_place, repotop

        place = chat_place.place_or_copy(str(e.get("cwd") or ""), None, home)
        if not place or place.branch is None or not agentwork.commits_here(place.folder):
            return None
        if _own_worktree(place, inp, said):
            return None
        yes = repotop.due(place.folder).rule("R-agent-folder")
        if yes:
            return yes.refuse(
                "give this helper a worktree of its own. In your folder, beside you or the other helpers you send, "
                "its git steps can undo your edits and its changes can block your commits. Send it with your tool's "
                'worktree option (Claude Code\'s `isolation: "worktree"`), or make one with `git worktree add '
                "<folder> -b <branch>` and put that folder's full path in its prompt; it commits on that branch, which "
                "you merge into yours once it's done. If it only reads, it needs none: send it as your tool's "
                "read-only type (Claude Code's `Explore`) or, where it has none that fits, as it is with a line "
                f"`{SAME_FOLDER}: it only reads and changes no files` in its prompt. If it changes files and has to do "
                f"it in this folder, make that line `{SAME_FOLDER}: <why it can't work in a worktree>`."
            )
    return None


def _own_worktree(place: ChatPlace, inp: Mapping[str, object], said: str) -> bool:
    """Say whether a helper's step sends it to a worktree other than its session's.

    Either its step names the branch it works on, and that's not the session's (Cursor's git_branch), or what it's
    sent names the full path of one of the repo's worktrees that's on another branch (`git worktree list`), as one
    the session made with `git worktree add` for it. A path counts whole, never as the start of a longer one.
    """
    import chat_place, re

    branch = inp.get("git_branch")
    if isinstance(branch, str) and branch and branch != place.branch:
        return True
    copies = chat_place.worktrees(place.folder, 3) or []
    return any(b != place.branch and re.search(re.escape(path) + r"(?![\w.-])", said) for path, b in copies if path)


def _plan_first(e: Event, home: str, tool: str, inp: Mapping[str, object]) -> Said | None:
    """Say why an edit is refused while its task waits for a plan or for the person's yes to it, or None.

    The step is an agent's edit, or a shell step that names a file it writes, and the thread is the one its work
    belongs to.

    Read from the thread's log at each step, so the first edit, each one after it and an ask added after the plan are
    one case, and a second chat on the thread is held by the same log. In order:

      a cloud event, no session id, or a step that isn't an edit or names no file                    not held
      Plan before coding off and the plan-approval block added for no repo                           not held
      the chat on no thread (it named no task), or a subagent sent for none                          not held
      neither Plan before coding on nor the plan-approval block added for the repo of that thread's files, or the
      thread has no list of its own and no record, or waits for nothing (_waits)                     not held
      the agent can't make the call the refusal names without asking (agentio.helper_here with it; for the
      person's yes, the helper set up at all, as approve_plan asks them): a refusal naming a call it can't make
      would trap it                                                                                   not held
      none of that thread's files is one git tracks in a ticked folder (_tracked)                    not held
      for Plan before coding alone, a change not yet grown (Record.plan_needed) whose branch, counted in that
      tracked file's folder, is still at or under levers.PLAN_LINES changed lines (_grown); past them, a `grown`
      line is written, and it is held from then on                                                    not held
      a task with no work kind (kept in its task file, or moved in with none) under Plan before coding is a
      change: past the size, moved into the record and sized so (_sized_change), then held as one; one that can't be
      moved                                                                                           not held
      a chat that may have none of the tools, making the same step again (_held_for)                  not held
      else             held, naming the call: save_plan, approve_plan, or save_task for a question

    Not seen: a file named through a glob, or written by a program the step runs (python3 -c), as stepwrites says. A
    log, a mark or git that fails is written down and the step goes on.
    """
    sid = agentio.session_id(e)
    if not sid or e.get("cloud") or (tool not in agentio.EDITS and tool != "Bash"):
        return None
    import repochoices, repotop

    first = repotop.due().rule("R-plan-first")
    if not first and not repochoices.added_anywhere("plan-approval"):
        return None  # neither rule is on for any repo: no git is asked and no log read
    with agentio.traced("before_tool plan_first"):  # never in the way: written down, and the step goes on
        import stepwrites

        paths = stepwrites.paths(tool, inp, e.get("cwd"))
        for tid, theirs in _threads_of(e, home, sid, paths).items():
            approve = repotop.due(*{_near(p) for p in theirs}).rule("R-plan-approved")
            wait = _waits(home, tid, first, approve)
            ready = wait and agentio.helper_here(e, None if wait.ask else wait.call)
            folder = _tracked(theirs) if wait and ready else None
            if wait and folder and (wait.now or _grown(home, tid, folder)):
                if not wait.words:  # a task with no work kind, grown: recorded as a change first
                    wait = _sized_change(home, sid, tid, first, approve)
                words = _held_for(e, tid, wait.call, wait.words, "\n".join(sorted(theirs))) if wait else None
                if wait and words:
                    return wait.yes.refuse(words)
    return None


def _held_for(e: Event, tid: str, call: str, words: str, step: str = "") -> str | None:
    """Return a refusal's words for this session, or None when the step goes through.

    The words name a call; a subagent, which has no session to pass, is told to tell its chat, and an agent no hook can
    hand a note to (its profile's takes_notes), so it never heard its session, is told it here.

    A chat that may not have the tool is told to make the step again, and that one does (chat_tools.lets_by), so no
    chat is held for a call it can't make.
    """
    import chat_tools

    if e.get("agent_id"):
        words += PLAN_FIRST_AGENT
    elif not agents.get_profile(agentio.agent_of(e)).takes_notes:
        words += PLAN_FIRST_SESSION.format(agentio.session_id(e))
    if not chat_tools.may_lack(e):
        return words
    return None if chat_tools.lets_by(e, tid, call, step) else words + chat_tools.AGAIN


def _threads_of(e: Event, home: str, sid: str, paths: list[str]) -> dict[str, list[str]]:
    """Map each task to the files in this step whose work is that task's.

    It gives {thread: files}, by the facts the commit rule goes by (threadgate): a subagent's by the thread its chat
    sent it for (agentwork's start record), else each file's by the thread its folder's branch is linked to
    (listindex.thread_of_branch), else the chat's own thread now. {} for a chat on no thread, or a subagent sent for
    none: a chat that named no task isn't held.
    """
    if not paths:
        return {}
    import chat_marks

    agent = e.get("agent_id")
    if agent:
        import threadgate

        sent = threadgate.sent_for(home, sid, str(agent))
        return {sent: paths} if sent else {}
    now = chat_marks.current_task(home, sid)
    if not now or not now.thread_id:
        return {}
    out: dict[str, list[str]] = {}
    linked: dict[str, str | None] = {}  # each folder's branch's thread, looked up once
    for p in paths:
        folder = _near(p)
        if folder not in linked:
            linked[folder] = _branch_thread(home, folder)
        out.setdefault(linked[folder] or now.thread_id, []).append(p)
    return out


def _branch_thread(home: str, folder: str) -> str | None:
    """Return the task the branch checked out in a folder is linked to, or None."""
    import chat_place

    return chat_place.branch_thread(chat_place.where(folder, home))


# the hold before a commit of a thread none of whose steps is started: each commit lands under a step
STEP_FIRST = "none of this thread's steps is started, so this commit would land under none. Call start_ask with the step this work is for ({asks}), then commit."  # fmt: skip


def _step_first(e: Event, home: str, cmd: str) -> Said | None:
    """Say why a commit is refused while its task has steps and none of them is started, or None.

    It's an agent's `git commit`, the thread is the one its branch is linked to (commit_asks.list_unstarted_asks), and
    the refusal names start_ask.

    Held only where that thread is, by ID, the one start_ask acts on: the chat's current thread
    (chat_marks.current_task, the session a subagent shares with its chat), so the call the refusal names is one that
    lets the commit through. Not held: Plan before coding off, a cloud event, a commit in a folder whose branch is
    linked to no thread (_branch_thread: off a thread's branch) or to another than the chat's, one finishing a merge,
    cherry-pick, revert or rebase (it names no step: commit_asks.read_commit_fields' brought), a folder git names no
    folder of its own for, an old thread, one with no steps or of only files git ignores, and an agent that can't call
    start_ask without asking (a refusal naming a call it can't make would trap it), and the second try of a chat that
    may not have it (_held_for). A subagent is told to go back to its chat. A log or git that fails is written down
    and the commit goes on.
    """
    cwd = e.get("cwd")
    if not cwd or e.get("cloud"):
        return None
    import repotop

    yes = repotop.due().rule("R-step-first")
    if not yes:
        return None
    with agentio.traced("before_tool step_first"):  # never in the way: written down, and the commit goes on
        import chat_marks, commit_asks, threadgate, threadlog, tool_call

        on = chat_marks.current_task(home, agentio.session_id(e))
        chats = on.thread_id if on else None  # the thread start_ask acts on
        run = threadgate.unquoted(tool_call.shell(cmd))
        for m in tool_call.COMMIT_CMD.finditer(run) if chats else ():
            d = tool_call.ran_in(run, m, cwd)
            tid = _branch_thread(home, d) if d else None
            asks = commit_asks.list_unstarted_asks(threadlog.read_events(home, tid)) if tid and tid == chats else []
            if tid and asks and threadgate.underway(d) is False and agentio.helper_here(e, "start_ask"):
                named = ", ".join(asks[:-1]) + " or " + asks[-1] if len(asks) > 1 else asks[0]
                words = _held_for(e, tid, "start_ask", STEP_FIRST.format(asks=named), cmd)
                if words:
                    return yes.refuse(words)
    return None


class _Wait:
    """What a thread's tracked file's edit waits for, as _waits finds it."""

    __slots__ = ("words", "call", "now", "yes", "ask")

    def __init__(self, *, words: str, call: str, now: bool, yes: "Yes", ask: bool) -> None:
        self.words = words  # the refusal's words
        self.call = call  # the call they name
        self.now = now  # it waits whatever the branch's size
        self.yes = yes  # the rule it's held under
        self.ask = ask  # the call asks the person (approve_plan, save_plan under the block): the helper set up will do


def _waits(home: str, tid: str, first: "Yes | None", approve: "Yes | None") -> _Wait | None:
    """What thread tid's edit of a tracked file waits for, else None.

    None for a thread with no record and no list, or one that waits for nothing under the rules on (first: Plan before
    coding's, approve: the plan-approval block's for the files' repo).

      a question    its work sized as a fix or a change (save_task with its id resizes it, unless an ask has a commit,
                    which keeps the work a question: callrefusals.refuse_task, so then a new thread), under either rule
      approve on    a fix's or change's plan saved for every open ask (Record.unplanned), then the person's yes to
                    the last one saved (callrefusals.waits_approval), whatever its size
      first on      a change's plan for every open ask, once it needs a plan (Record.plan_needed): till then, `now`
                    is False, for _grown to count; a fix waits for nothing
      no work kind  a task kept in its task file, or moved in with none, under first alone: a change not yet grown,
                    with no words, which _sized_change records as one and asks again (with a record, the block holds it
                    as the rules above say)"""
    held = approve or first
    if held is None:
        return None
    import levers, threadlog, threadrecord, callrefusals

    record = threadrecord.fold_events(threadlog.read_events(home, tid))
    unsized = not record["typed"] or record["work"] is None  # kept the file's way, or moved in with no kind
    if unsized and not (approve and record["typed"]):
        return (
            _Wait(words="", call="save_plan", now=False, yes=first, ask=False)
            if first and (record["typed"] or _listed(tid))
            else None
        )
    if record["work"] == "question":
        committed = any(a["commits"] for a in record["asks"])
        return _Wait(
            words=PLAN_FIRST_NEW if committed else PLAN_FIRST_QUESTION, call="save_task", now=True, yes=held, ask=False
        )
    asks = record["unplanned"]
    named = ", ".join(asks[:-1]) + " and " + asks[-1] + " have" if len(asks) > 1 else f"{asks[0]} has" if asks else ""
    if approve:
        if asks:
            return _Wait(words=PLAN_APPROVAL_SAVE.format(asks=named), call="save_plan", now=True, yes=approve, ask=True)
        if callrefusals.waits_approval(record):
            return _Wait(words=PLAN_APPROVAL_WAIT, call="approve_plan", now=True, yes=approve, ask=True)
        return None
    if record["work"] != "change" or not asks or not first:
        return None
    return _Wait(
        words=PLAN_FIRST.format(limit=levers.PLAN_LINES, asks=named),
        call="save_plan",
        now=record["plan_needed"],
        yes=first,
        ask=False,
    )


def _listed(tid: str) -> bool:
    """Say whether a thread has a list of its own.

    That is one an agent keeps in its task file (listread.by_id)."""
    import listread

    return listread.by_id(tid) is not None


def _sized_change(home: str, sid: str, tid: str, first: "Yes | None", approve: "Yes | None") -> _Wait | None:
    """Record a grown thread with no work kind as a change, so its asks wait for a plan.

    Thread tid, grown past levers.PLAN_LINES with no work kind, waits like any change's: a list kept the file's way
    moved in first (oldthreads.move_thread, as the app's open does for an old one), then Shabash's `sized` line with work change. Then what it waits for (_waits), or None when it
    couldn't be moved (a list no one thread's own, Shabash's draft) and so stays the file's way, never held."""
    import chat_marks, listread, oldthreads, logshapes, threadlog, threadrecord

    record = threadrecord.fold_events(threadlog.read_events(home, tid))
    c = None if record["typed"] else listread.by_id(tid)
    if c:
        mine = [dict(m) for m in chat_marks.session_marks(home, sid) if chat_marks.thread_of(m.get("id")) == tid]
        oldthreads.move_thread(c["path"], tid, {tid: mine})
        record = threadrecord.fold_events(threadlog.read_events(home, tid))

    def sized(log: int) -> "logshapes.Event | None":
        """Return the line that records the task as a change, or None when it has a work kind by now.

        It's the `sized` line, decided once the log is this hook's alone: two hooks write it once.
        """
        now = threadrecord.fold_events(threadlog.read_open_events(log))
        return (
            {"by": logshapes.SHABASH, "kind": "sized", "work": "change"}
            if now["typed"] and now["work"] is None
            else None
        )

    if record["typed"] and record["work"] is None:
        threadlog.append_made(home, tid, sized)
    wait = _waits(home, tid, first, approve)
    return wait if wait and wait.words else None


def _grown(home: str, tid: str, folder: str) -> bool:
    """Whether a change's branch is past the size that needs a plan, recording it when it is.

    The size is levers.PLAN_LINES changed lines, on change tid's branch, counted in folder, the folder of a file of
    the step's that git tracks in a ticked folder (_tracked). Past it, its `grown` line is written so the record holds
    every ask to a plan from then on (Record.plan_needed).

    Counted with the working tree, so before the commit that would pass it, against, in order, the first that git can
    diff against:

      its chat's branch as GitHub has it, then as this Mac has it (on the chat's own branch, that is its own HEAD:
      its work since the last push, then only what isn't committed), so earlier threads' lines aren't its own
      the default branch on GitHub (a repo Shabash has no project for, no chat's branch, or one not made yet, which
      would be made from it), with git's merge-base pair where `--merge-base` fails (a criss-cross history)
      none: a repo with no default branch from GitHub, or a git too slow, isn't counted, and isn't held

    Its cost: run at each edit of a change with no plan until it grows, 1 git where the chat's branch is on GitHub,
    up to 5 in a repo with no GitHub copy. A line that can't be written is written down and the step is held all
    the same; the next edit counts again. Files git doesn't track yet aren't in the count until they're added.
    """
    import chat_place, chatbranches, gates, levers, logshapes, threadlog

    w = chat_place.where(folder, home)
    into = chatbranches.chat_branch(w.project["key"], tid) if w else None
    n = None
    for against in [f"origin/{into}", into] if into else []:
        n = gates.diff_lines(folder, against, fallback=False)
        if n is not None:
            break
    if n is None:
        n = gates.diff_lines(folder)
    if n is None or n <= levers.PLAN_LINES:
        return False
    try:
        threadlog.append_event(
            home, tid, {"by": logshapes.SHABASH, "kind": "grown", "lines": n, "limit": levers.PLAN_LINES}
        )
    except (OSError, ValueError):
        agentio.trace("before_tool plan_first: the grown line")
    return True


def _near(p: str) -> str:
    """Return the nearest folder at or above a path that is there.

    The path is a whole one: a folder the step names (`git restore .`, `rm -r src`) is itself, a new file in a new
    folder the folder that's there.
    """
    import reads

    folder = p if reads.at(p, "plan-hold").isdir() else os.path.dirname(p)
    while folder != os.path.dirname(folder) and not reads.at(folder, "plan-hold").isdir():
        folder = os.path.dirname(folder)
    return folder


def _tracked(paths: list[str]) -> str | None:
    """Return the folder of the first of these files that git tracks in a repo the person chose, or None.

    The files are whole paths, in a folder the person ticked. The size is counted (_grown) only where this found one:
    one `git ls-files` a folder, asked from the nearest folder of each that is there (_near), its name taken as it is
    (--literal-pathspecs). A file outside every ticked folder isn't asked about (rule 1), and one in a ticked folder
    that is in no repo (no .git at or above it, looked for by name: gitplace.is_outside_git) is tracked by none, said
    nowhere. A git that exits non-zero in a repo is written down and answers no; one missing or too slow raises, for
    the caller to write down.
    """
    import gitplace, keygate, programruns

    by: dict[str, list[str]] = {}
    for p in paths:
        if flags.is_folder_ticked(p, "plan-hold"):
            folder = _near(p)
            by.setdefault(folder, []).append(os.path.relpath(p, folder))
    for folder, names in by.items():
        git = [programpaths.require_program("git"), "--literal-pathspecs", "-C", folder, "ls-files", "-z", "--", *names]
        done = programruns.run_captured(git, "plan-hold", keygate.GIT_SECONDS)
        if done.returncode != 0 and not gitplace.is_outside_git(
            folder, "plan-hold"
        ):  # a repo where git refused: written down
            agentio.trace(f"before_tool plan_first: git ls-files exited {done.returncode}")
        elif done.returncode == 0 and done.stdout.strip("\0"):
            return folder
    return None


def _names_records(low: str) -> bool:
    """Whether a command may name the folder of Claude Code's session records, however it's written.

    The command comes in lower case. The ways are `.claude` (`~/.claude/projects`, `P=~/.claude; $P/projects`, `cd
    ~/.claude && … projects/…`), Claude Code's own variable for a moved folder, the folder Setup found as it was
    given, with `~` or as its real path, or `projects` under a variable (`$D/projects`), each a way a literal
    `.claude/projects` alone would let through. Another `projects` folder of `.jsonl` files named by its own path is a
    repo's (`content-kit/projects/*/media.jsonl`, say).
    """
    import re
    from base import shorten_home_path

    given = flags.claude_dir()
    forms = {
        given,
        shorten_home_path(given),
        os.path.realpath(given),
        os.path.basename(given.rstrip("/")) + "/projects",
    }
    return (
        ".claude" in low
        or "claude_config_dir" in low
        or any(f and f.lower() in low for f in forms)
        or bool(re.search(r"\$\{?\w+\}?/projects", low))
    )


def _links(cmd: str) -> bool:
    """Whether a command may make a link to a file.

    It's looked for anywhere in its text (a heredoc's script, `bash -c`, `find -exec`, `os.symlink`, macOS's `link`):
    a file of another kind by name can then be a chat record underneath (the review: `ln -s <record> $TMPDIR/l.txt;
    echo x >> $TMPDIR/l.txt`). Read from the words alone, so a command that only mentions a link is held too, which
    costs a refusal and never a record.
    """
    import re

    return bool(re.search(r"\b(ln|link|symlink|symlinks)\b", cmd.lower()))


def _named_other(target: str) -> bool:
    """Whether a target in a variable ends in a name that can't be a session record's.

    It names a file of another kind by its own last part (`$TMPDIR/msg.txt`, `$D.spec.md`): a chat record is a
    `.jsonl` file, or a folder of them, so whatever the variable holds, this one isn't: a script's output or a spec
    written to a file like these is never held.
    """
    last = target.strip("\"'").rsplit("/", 1)[-1]
    ext = last.rsplit(".", 1)[1].lower() if "." in last.lstrip(".$") and "$" not in last.rsplit(".", 1)[1] else ""
    return bool(ext) and ext != "jsonl" and ext.isalnum()


def _set_elsewhere(cmd: str, target: str, hit: Callable[[str, bool], Said | None]) -> bool:
    """Whether a target in a variable is set by the command itself to somewhere with no session records.

    It's set to somewhere that isn't a chat record or the records' folder, so
    `D=~/.shabash/checklists/x; cat > $D.spec.md <<'EOF'` is let through whatever its text names.
    """
    path = _set_path(cmd, target)
    return bool(path and hit(path, True) is None and ".jsonl" not in path.lower() and "/projects" not in path.lower())


def _set_path(cmd: str, target: str) -> str | None:
    """Return the path a target in a variable stands for, or None where the command doesn't say.

    The command sets it itself, outside any heredoc. A variable set from a heredoc (`read F <<EOF`,
    `F=$(cat <<EOF`), set twice, or not set here at all can't be read.
    """
    import cmdwords

    t = target.strip("\"'")
    if not t.startswith("$"):
        return None
    name = t[1:].lstrip("{")
    n = 0
    while n < len(name) and (name[n].isalnum() or name[n] == "_"):
        n += 1
    name, rest = name[:n], name[n:].lstrip("}")
    if not name:
        return None
    # the words the command runs, heredoc bodies out (cmdwords.split): an assignment is one word, `D=<path>`
    sets = [
        x[len(name) + 1 :]
        for w in cmdwords.split(cmdwords.without_heredocs(cmd))
        for x in w
        if x.startswith(name + "=")
    ]
    if len(sets) != 1 or not sets[0] or "$" in sets[0] or "<<" in sets[0]:
        return None
    return sets[0].strip("\"'") + rest


def _shown(path: str) -> str:
    from base import shorten_home_path  # paths as Shabash shows them: ~ for your home folder

    return shorten_home_path(path)


def refuse(e: Event, reason: Said, line: str | None = None) -> None:
    """Refuse a step with its reason, in the shape its agent reads, and show the person one line.

    agentio.decide gives the step e its agent's own answer shape.

    A Said already opens with who says it and its level (rulebook.write_rule_tag); its line is the step's only one (a
    merge's checks may have passed before another hold refused it), said as a card (chat_lines.Card), or its rule's
    own line when the hold names none. Where the person sees the card, the chat's agent is told so (chat_lines.SHOWN),
    so it does what the hold asks without restating it; a helper agent isn't, since it tells its chat.
    """
    shabash_line.forget()
    words = line or chat_lines.HELD_BY_RULE.get(reason.rule.id, "")
    if words:
        shabash_line.say(words if isinstance(words, chat_lines.Card) else chat_lines.Card(words))
    # a helper agent reports a hold to the chat that sent it, so it's never told not to
    told = reason + chat_lines.SHOWN if words and agentio.profile(e).sees_card and not e.get("agent_id") else reason
    print(json.dumps(shabash_line.add(e, agentio.decide(e, told), reason)))


def program_main() -> None:
    """Run the hook before a tool runs, writing down any error so the step goes on.

    It's started by name (mac/shabash_engine.py) or as a script.
    """
    with agentio.traced("before_tool"):  # never in the way: written down, and the step goes on
        main()


if __name__ == "__main__":
    program_main()
