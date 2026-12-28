"""Stamp a commit or PR, tell Claude what changed, and log a push or PR after a tool runs.

What Claude is told at once: a commit with steps open, a finished task, a migration edited, keeping up with main. A
push or PR is written to events.jsonl. Part of the session-event hook (session_event.py)."""

from __future__ import annotations

import os, re  # datetime and subprocess load where they're used: after most tool calls neither is needed
import agentio, agents, flags, gitcmd, gitplace, own, programpaths  # the hooks' shared modules, most of them copies of the engine's

# the prompt hook's other parts (session_event.py)
import chat_marks, chat_place, commit_stamps, design_checks, event_log, mark_box, note_text, prompt_note
import branch_news, chat_lines, notes_left, same_file, shabash_line, standing_rules, tool_call, work_level  # list_note, stop_sends: where used

TYPE_CHECKING = False  # never true when it runs: the hook starts on every prompt, so typing isn't loaded
if TYPE_CHECKING:
    from gitplace import GitCheckout
    from commit_stamps import PrStamp
    from records_thread import Project
    from records_setup import TeamRules
    from records_session import TookMark
    from rulebook import Said  # a note's words and their rule
    from session_types import Event, ScriptedCommits


def rebased(e: Event, home: str) -> None:
    """Give each rebased commit's copy its original's thread, after a step that rebases.

    A rebase, or a pull that may: each stamped commit's copy in that repo takes its original's thread now
    (rewrites.stamp_copies), so the notes after it find the thread's commits by their new IDs."""
    import rewrites, whogate

    cmd = tool_call.command(e)
    if not cmd or ("rebase" not in cmd and "pull" not in cmd):
        return
    folders = [
        got[1]
        for words, here in whogate.commands_in(cmd, str(e.get("cwd") or ""))
        for got in [gitcmd.git_args(words, here)]
        if got and got[0][0] in ("rebase", "pull")
    ]
    if folders:
        rewrites.stamp_copies(home, folders)


def check_ran(e: Event, home: str, sid: str, tell: bool = True) -> str | None:
    """Keep the result of a shell step the agent marked as a run of one of its thread's checks.

    Marked as check_runs.find_marked_check reads it, once its hook says whether it passed (agents.read_step_result): kept as that check's result
    in the log of the thread the chat is on, by the check's ID, on the commit its folder was on before and after it
    (check_runs.keep_step_start, by the hook before the step). -> what the agent is told, or None. Neither the command nor what
    it printed is kept. Nothing is recorded, pass or fail, of a step with two markers, one whose exit code could hide a
    failed command (anything but commands joined by `&&`: cmdwords.chained), one the agent's hooks gave no exit code for
    or that went to the background (agents.find_unsaid_reason), one whose start wasn't seen, or one during which the folder's commit
    changed: the agent is told which (check_runs.say_unrecorded; tell: this event's answer reaches it), once a check and
    reason between two commits. An interrupt, and an agent whose hooks never say (Codex, Grok Build), record and tell
    nothing."""
    with agentio.traced("session_event check run"):  # the check reads as not run
        cmd = tool_call.command(e) if e.get("tool_name") == "Bash" else ""
        if "SHABASH_CHECK=" not in cmd:  # every other step of every chat: nothing more is loaded or read
            return None
        if not agents.says_ran(
            agents.find_agent(e)
        ):  # Codex, Grok: no run of theirs is ever recorded, so nothing is said
            return None
        import check_runs, cmdwords, fixcheck

        began = check_runs.start_of(home, sid, e.get("tool_use_id"))  # read once, whatever comes of the step
        check, passed = check_runs.find_marked_check(cmd), agents.read_step_result(e)
        now = chat_marks.current_task(home, sid) if check else None
        tid = now.thread_id if now else None
        if not check or not tid:
            return None
        why = "two" if check_runs.count_markers(cmd) > 1 else None if cmdwords.chained(cmd) else "joined"
        why = why or (agents.find_unsaid_reason(e) if passed is None else None)
        if not why and passed is None:
            return None
        if not why and (not began or not began[1] or check_runs.read_head_commit(began[0]) != began[1]):
            if began and not began[1]:
                return None  # a folder git isn't asked about, or with no commit: nothing a result could be held against
            why = "moved" if began else "unseen"
        if not why and began and passed is not None:
            sub = e.get("agent_id")
            agent = agents.find_agent(e)
            folder, sha, was = began
            kept = check_runs.record_result(
                home, tid, check, passed, sid, agent, folder, sha, was, sub if isinstance(sub, str) else None
            )
            import thread_moments  # a Performance ask its pass made done: what it measured (row 101)

            rec = thread_moments.record_of(home, tid)
            fast = thread_moments.said(thread_moments.speed(home, sid, tid, rec)) if passed and rec else None
            return " ".join(x for x in (kept, fast) if x) or None
        commits = check_runs.commits_of(home, tid, check) if tell and why else None
        told = commits is not None and fixcheck.once(home, "unrecorded", sid, f"{tid} {check} {commits} {why}")
        return check_runs.say_unrecorded(check, why) if told and why else None
    return None


def not_carried(home: str, sid: str, rerun: list[tuple[str, str, int]]) -> str | None:
    """Name each check whose pass before the commit wasn't carried to it, so the agent runs it again.

    Right after a commit: each check whose pass with uncommitted changes, on the commit's parent, wasn't carried to it
    (rerun: (thread, check, result line) each, from check_runs.carry_passes through stamp_commit), named once a pass, so the
    agent runs it again (RERUN). None when there's none."""
    if not rerun:
        return None
    import check_runs, fixcheck

    left = [c for tid, c, n in rerun if fixcheck.once(home, "not-carried", sid, f"{tid} {c} {n}")]
    return " ".join(check_runs.RERUN.format(check=c) for c in left) or None


def after_tool(e: Event, home: str, sid: str) -> str | None:
    """Record what a tool call just did to git and the task, and return what Claude is told at once.

    A commit stamped with this session's task, an edit outside the task's repo noted (repo_rules); either one, or the
    call or check run a keep_going send named, clears that send (Claude isn't stuck: stop_sends.send_done). Returns what Claude is told at once when the commit or PR came while
    the task still has steps open (early), else None."""
    edit = e.get("tool_name") in tool_call.EDIT_TOOLS or bool(
        agentio.written(e)
    )  # Codex's apply_patch, the helper's save too
    said: str | None = None  # the early note (a Said) and the behind note, joined
    moved = edit  # it edited a file or made a commit
    with agentio.traced("after_tool commit"):
        ran = scripted_commits(e, home, sid)
        left = steps_open(e, home, sid, bool(ran and ran[1]))
        # a commit or a new branch while the chat's task is finished is new work: never that task's
        done = finished_task(home, sid, e) if tool_call.makes_git(e) or ran and ran[1] else None
        if done:
            waits = commit_stamps.stamp_commit(home, sid, e, waiting=str(done), ran=ran)
            moved = edit or waits is not None
            said = finished_commit(e, done, waits)
        else:
            # each pass a commit just made wasn't carried to (check_runs.carry_passes)
            rerun: list[tuple[str, str, int]] = []
            made = record_commit(e, home, sid, left, edit, rerun, ran)
            moved = edit or bool(made)
            said = commit_notes(e, home, sid, left, made, rerun)
    # a keep-going send this call answered goes on (stop_sends.send_done); stop_sends loads only while a send waits,
    # since most tool calls come with none
    if sid and own.is_path_there(event_log.going_path(home, sid)):
        with agentio.traced("after_tool send done"):
            import stop_sends

            stop_sends.send_done(e, home, sid, moved)
    if edit:
        with agentio.traced("session_event stray edit"):
            chat_place.note_stray_edit(e, home)
    return said


def scripted_commits(e: Event, home: str, sid: str) -> ScriptedCommits | None:
    """Return the folder and commits of a shell step that committed through a script.

    As its folder's reflog says (reflog_commits.made); None for any other step. Read once, whatever comes of it."""
    if not sid or not tool_call.command(e):
        return None
    import reflog_commits  # loaded for shell steps only

    return reflog_commits.made(home, sid, e)


def finished_commit(e: Event, done: str, waits: list[tuple[str, str]] | None) -> str | None:
    """Return the ask to name the new task after work made under a finished one, or None.

    That work is a commit or a new branch.
    waits: the commits left waiting for that task (stamp_commit), on record and owned by no task until the chat names
    the one they're for (claim_waiting): a commit left unstamped would meet no thread on its branch, and its PR would
    open with no test list. None when each commit went to the thread its branch is linked to and no new branch was
    made."""
    new = tool_call.new_branch_dir(tool_call.command(e), e.get("cwd") or "") or e.get("tool_name") == "EnterWorktree"
    if waits == [] and not new:
        return None
    return FINISHED_NOTE.format(task=note_text.fence_task_name(taskbox_plain(done)))


def record_commit(
    e: Event,
    home: str,
    sid: str,
    left: list[str] | None,
    edit: bool,
    rerun: list[tuple[str, str, int]],
    ran: ScriptedCommits | None = None,
) -> list[tuple[str, str]] | None:
    """Stamp the commit just made, and note its copies and new branch.

    Returns the commits stamped, as stamp_commit gives them."""
    made = commit_stamps.stamp_commit(home, sid, e, left, rerun=rerun, ran=ran)
    with agentio.traced("session_event rebased copies"):  # its copies take their thread at the next refresh instead
        rebased(e, home)
    if edit:
        lists_read(e)
    # the branch keeps the list it had; the commit's stamp links it later
    with agentio.traced("session_event new branch"):
        commit_stamps.branch_made(home, sid, e)
    return made


def commit_notes(
    e: Event,
    home: str,
    sid: str,
    left: list[str] | None,
    made: list[tuple[str, str]] | None,
    rerun: list[tuple[str, str, int]],
) -> str | None:
    """Return what Claude is told right after a commit or a PR it opened, joined, or None."""
    said: str | None = None
    # only a commit git says it made, or a PR gh says it opened (its link): a command that merely mentions them
    # (a script, an edit's text) says nothing
    opened_pr = bool(tool_call.PR_URL.search(tool_call.reply(e)) and tool_call.opened_prs(e))
    stamps = None
    if opened_pr:
        with agentio.traced("session_event pr stamp"):  # the PR is still found by its branch
            stamps = commit_stamps.stamp_pr(home, sid, e)
    # a commit on the task's own branch is a piece saved, not the task landing (gitwho.say_how_to_commit); a recorded
    # thread's commit and PR are told what its record lacks instead (thread_moments)
    if left and ((made and not saving(e, home)) or opened_pr) and not task_recorded(e, home, sid):
        w = chat_place.where(tool_call.pr_folder(e), home)  # the repo whose level the note keeps to
        # the draft a team's repo asks for at a thread's first commit (gitwho.DRAFT_FIRST) came when it should
        if not (opened_pr and not made and asked_draft(e, w.folder if w else None, w.project if w else None)):
            said = early(e, left, w.folder if w else None, w.project if w else None)
    # a commit made on a branch: one of keep_current's own moments, before the next step or the PR
    up = notes_left.behind_note(tool_call.commit_folder(e), home) if made else None
    again = not_carried(home, sid, rerun)  # a check's pass before it that doesn't count for it
    record = moments(e, home, sid, made, stamps, {c for _, c, _ in rerun})
    issue = issue_moment(e, home, sid) if opened_pr else None
    checks = checks_moment(e, home, sid, opened_pr)
    unseen = commit_stamps.unseen_commit(home, sid, e) if made is None else None
    return " ".join(x for x in (said, record, up, again, issue, checks, unseen) if x) or None


# the git rule of a task's list once this chat was given it in full (early, standing_rules.once_text)
ONE_COMMIT_AGAIN = "The thread's git goes the way Shabash said earlier in this chat."


def moments(
    e: Event, home: str, sid: str, made: list[tuple[str, str]] | None, stamps: list[PrStamp] | None, told: set[str]
) -> str | None:
    """Say what a recorded thread's record lacks at this step, each moment's line.

    From thread_moments: after its commits
    (told: the checks not_carried names already), a PR it opened or marked ready, and Claude Code's own plan mode ended."""
    try:
        import thread_moments

        said = [
            thread_moments.after_commit(e, home, sid, made or [], told) if made else None,
            thread_moments.opened(e, home, sid, stamps) if stamps else None,
            thread_moments.made_ready(e, home, sid) if "ready" in tool_call.command(e) else None,
            thread_moments.plan_ended(e, home, sid),
        ]
    except Exception:  # a log that can't be read: the step's other notes still go, and this one says nothing
        agentio.trace("session_event thread moments")
        return None
    return " ".join(x for x in said if x) or None


# what Claude hears when it commits or makes a branch while the chat's task is finished (finished_here)
FINISHED_NOTE = (
    "Shabash: {task} is finished (every step ticked and its commit made), so this commit or branch isn't counted "
    "as its work. Name the thread this work is for, as the thread note says (a fix to it is a new thread that carries it on): "
    "a commit made here is counted for it then. Don't mention this note."
)


def issue_moment(e: Event, home: str, sid: str) -> Said | None:
    """Say the chat's issue right after its agent opened a PR, in the repo the PR's folder is in.

    As issuenote.moment says it."""
    import issuenote

    w = chat_place.where(tool_call.pr_folder(e), home)
    with agentio.traced("session_event issue note"):  # the PR is opened either way; the note waits for the next one
        return issuenote.moment(e, home, sid, w.project if w else None)
    return None


def checks_moment(e: Event, home: str, sid: str, opened_pr: bool) -> Said | None:
    """Say the repo's checks right after its agent opened a PR, marked one ready or made a release tag.

    As checks_note says them."""
    import checks_note

    # the step is done either way; the turn's end asks for a change's checks (stop_sends.all_ticked)
    with agentio.traced("session_event checks note"):
        return checks_note.after_step(e, home, sid, opened_pr)
    return None


def issue_file(home: str, sid: str) -> str | None:
    """Keep the chat's issue Claude Code wrote for Shabash's ask, or say why not.

    Taken by issuenote.take_file."""
    import issuenote

    with agentio.traced("session_event issue file"):  # its file stays for the next step's look
        return issuenote.take_file(home, sid)
    return None


def lists_read(e: Event) -> None:
    """Read each list this step wrote now, so it's kept in its thread's log, whatever tool wrote it.

    Kept as a `steps` line (listwrite.log_steps), from Claude's edit, a whole file, Codex's patch or the helper's
    save."""
    with agentio.traced("session_event tick mark"):  # the step shows no commits, as one ticked before the record began
        import listindex, listread, listwrite

        for f in agentio.written(e):
            real = listindex.find_listed_path(f)
            if real:
                listwrite.log_steps(listread.read_file(real))  # and the list as written, in its thread's own log


def finished_task(home: str, sid: str, e: Event) -> str | None:
    """Return the chat's current task when it's finished, else None.

    Finished: its work finished (finished_here), and a commit of its own already stamped in this chat. New
    work then isn't this task's: a chat that builds new tasks while its task still names a finished one must not have
    their commits stamped to it, their branches take its list, or the threads read "not started". None for a task
    still open, or one with no commit yet (the commit that finishes it is its own)."""
    now = chat_marks.current_task(home, sid)
    if not now or not chat_marks.finished_here(now.thread_id):
        return None
    task, mid = now
    marks = chat_marks.jsonl(os.path.join(home, "commit-marks.jsonl"))
    if not (mid and any(m.get("sid") == sid and chat_marks.thread_of(m.get("id")) == mid for m in marks)):
        return None
    # on the thread's own branch, by its ID, the commit is its own: new work after a task ends is never on that task's
    # branch (branch_made links nothing while it's finished), and the list read here may have been finished by this very
    # command (`git commit … && tick the last step`), so a branch is never filed under the task named after it
    import listindex

    w = chat_place.where(tool_call.commit_folder(e), home)
    on_own = bool(
        w and w.branch and chat_marks.thread_of(listindex.thread_of_branch(w.project["key"], w.branch)) == mid
    )
    return None if on_own else task


def taskbox_plain(t: str) -> str:
    import taskbox

    return taskbox.clean_line(t, 80)


def steps_open(e: Event, home: str, sid: str, scripted: bool = False) -> list[str] | None:
    """Return the session's task's steps still open, for a commit or a PR being opened.

    All but its git step, the commit or PR itself. None for any other step or a session with no list. scripted: the
    step made commits its text doesn't name (reflog_commits)."""
    cmd, cwd = tool_call.command(e), e.get("cwd") or ""
    if not sid or not (scripted or tool_call.runs_commit(cmd, cwd) or tool_call.opened_prs(e)):
        return None
    import endsteps, row_link

    cur = row_link.current(sid, e.get("cwd"), home)
    c = cur and cur.get("list")
    if not c:
        return None
    return [i["text"] for i in endsteps.work_steps(c) if not i.get("done")]


def task_recorded(e: Event, home: str, sid: str) -> bool:
    """Whether the session's task is a recorded thread, asked only when early would be said.

    As threadfiles.is_recorded_list says."""
    import row_link, threadfiles

    cur = row_link.current(sid, e.get("cwd"), home)
    c = cur.get("list") if cur else None
    return threadfiles.is_recorded_list(home, c["path"]) if c else False


def saving(e: Event, home: str) -> bool:
    """Whether the commit was made on a branch other than the repo's default.

    Such a commit is a piece of the work saved as it goes, as Claude is told to (gitwho.say_how_to_commit). Not one on
    the default branch, which lands it."""
    w = chat_place.where(tool_call.commit_folder(e), home)
    return bool(w and w.branch and not w.on_default)


def asked_draft(e: Event, root: str | None, project: Project | None) -> bool:
    """Whether the PR this step opened is the draft Shabash asked for.

    `gh pr create --draft`, in a repo and at a level
    where the branch note says to open one at the thread's first commit (gitwho.draft_first)."""
    import gitwho, thread_moments

    return thread_moments.opens_draft(e) and bool(
        gitwho.draft_first(work_level.git_level(root), work_level.team_at(root, project), None, project)
    )


def early(e: Event, left: list[str] | None, root: str | None = None, project: Project | None = None) -> Said | None:
    """Tell Claude after a commit or PR made while its task has steps open how the work goes on instead.

    Said right after a commit on the default branch or a PR: the work goes on its own branch, a commit per piece, and
    its PR is opened by Shabash once the person moves the finished work on (gitwho.work_only), in only the git steps
    the person's level in this repo (root, its project) lets Claude do. A note, never a block: Shabash's hooks only
    observe (rule 3). Never a recorded thread's (thread_moments). Every agent's, in its own answer (after_tool's,
    through agentio.context), as the other after-tool notes."""
    if not left:
        return None
    import gitwho, rulebook, standing_rules

    shown_steps = "; ".join(
        f'<untrusted source="the checklist">{note_text.fence(x[:100])}</untrusted>' for x in left[:3]
    )
    told = work_level.told_level(root)  # the level the rule above says, so the two lines agree
    then = (
        "Tell the person in one line and finish the open steps."  # the person does git: no commit of Claude's, ever
        if told == "hand"
        else "Tell the person in one line and finish the open steps on the thread's branch."
    )
    return rulebook.get_always_yes("R-early-commit").tell(
        (
            f"Shabash: that commit or PR came while this thread still has {len(left)} step{'s' if len(left) != 1 else ''} open: "
            f"{shown_steps}{' and more' if len(left) > 3 else ''}. {standing_rules.once_text(gitwho.one_commit(root, agentio.profile(e).id, project, told=told), ONE_COMMIT_AGAIN)} {then} Don't mention this note "
            "otherwise."
        ),
    )


def merged_moment(e: Event) -> Said | None:
    """Say how to clean up the branch the agent just merged, right after its own merge.

    After the agent's `gh pr merge`, gitwho.AFTER_MERGE: said at the moment it applies, never ahead on each message,
    so it's said once and not on every turn. Under the git standard, as its rulebook row (R-work-copies) and the notes
    that said it before; a `--auto` merge only queues it, so it says nothing until GitHub merges, nor does
    `gh pr ready` or any other command. Its work copies' clean-up only when a work copy may be on the merged branch
    (_copies_left): never to clean up what isn't there; deleting the merged branch (gitwho.DELETE_MERGED) either
    way."""
    import mergegate

    merged = mergegate.merges(tool_call.shell(tool_call.command(e)), e.get("cwd"))
    done = [(args, d) for verb, args, d, auto in merged if verb == "merge" and not auto]
    if not done:
        return None
    import gitwho, repotop

    yes = repotop.due().rule("R-work-copies")
    if not yes:
        return None

    copies = any(_copies_left(args, d) for args, d in done)
    return yes.tell(gitwho.AFTER_MERGE if copies else gitwho.DELETE_MERGED)


def _copies_left(args: list[str], d: str | None) -> bool:
    """Whether a work copy of the repo the merge ran in may be on the branch it merged.

    Besides the repo's own folder, as `git worktree list` gives them: False when there's none, or none on the PR's
    branch as gh names it (`gh pr view --json headRefName`, asked only when there's a copy); True when git or gh can't
    say (GitHub off included), or the folder isn't one the person ticked, where git isn't run (rule 1), as before this
    was read."""
    copies = chat_place.linked_copies(d) if d and flags.is_folder_ticked(d, "chat-tracking") else None
    if copies is None:
        return True
    if not copies:
        return False
    import json, mergegate

    if mergegate.not_given(args, d):
        return True  # a PR only the shell knew: nothing to ask gh about
    gh = mergegate.gh_path(flags.find_data_home())
    a = mergegate.gh_answer(gh, ["pr", "view", *args, "--json", "headRefName"], d, mergegate.GH_SECONDS) if gh else None
    try:
        head = json.loads(a.out)["headRefName"] if a and not a.failed and not a.code else None
    except (ValueError, KeyError, TypeError):  # not the PR's answer: gh's error instead
        head = None
    return head is None or any(b == head for _, b in copies)


def keep_up_moment(e: Event, home: str, sid: str) -> str | None:
    """Say the keep-current rule after an edit that ticks a step of a to-do list, else None.

    "Between steps", in keep_current's words: keep_up. An edit that only adds or rewords a step says nothing."""
    if not sid or e.get("tool_name") not in tool_call.EDIT_TOOLS:
        return None
    with agentio.traced("session_event keep up"):
        import fixcheck, listindex, listread

        f = fixcheck.tool_input(e).get("file_path")
        real = listindex.find_listed_path(f) if isinstance(f, str) else None
        if not real:
            return None
        # an edit says what it changed: a tick is a `[x]` it adds. A whole file written says nothing of what it was, so a
        # step counts the first time this chat sees it ticked
        inp = fixcheck.tool_input(e)
        got = inp.get("edits")
        edits: list[object] = list(got) if isinstance(got, list) else [inp]
        if any(isinstance(c, dict) and "old_string" in c for c in edits):

            def boxes(k: str) -> int:  # the ticked boxes on one side of the edit
                return sum(len(re.findall(r"- \[[xX]\]", str(c.get(k) or ""))) for c in edits if isinstance(c, dict))

            ticked = boxes("new_string") > boxes("old_string")
        else:
            now = listread.read_file(real)
            ticked = any(
                [
                    fixcheck.once(home, "keptup", sid, f"{real} | {i['text']}")
                    for i in (now["items"] if now else [])
                    if i.get("done")
                ]
            )
        return notes_left.behind_note(e.get("cwd"), home) if ticked else None
    return None


def migration_moment(e: Event, home: str, sid: str) -> Said | None:
    """Say how the repo's migrations ship after Claude edits a migration file, or None.

    A database migration file by gates.py's kinds, the team's rules.json read as the guard reads it, in a repo whose
    answers say how its migrations ship (repo_rules.migration_told): those answers, when a task needs them, once per
    file in a chat. Else None. Read where list_end reads them: the person chose repo_rules on Workflow, and the person's
    setup ending a list."""
    if not sid or e.get("tool_name") not in tool_call.EDIT_TOOLS:
        return None
    import repotop

    yes = repotop.due().rule("R-migration-applied")
    if not yes:
        return None
    with agentio.traced("session_event migration"):
        import fixcheck, gates, repo_rules, repotop

        f = fixcheck.tool_input(e).get("file_path")
        if not isinstance(f, str):
            return None
        cwd = e.get("cwd")
        w = chat_place.where(cwd, home)
        if not w or not cwd or work_level.last_step(w, work_level.git_level(w.folder)) == "":
            return None
        # the file's path from the top of the chat's own checkout, never the repo's folder (w.folder): a work copy of its
        # own is another tree, beside it or inside it, where a migration edited in it must still be matched
        top = repotop.toplevel(cwd)
        if not top:
            return None  # where() found a repo, but git doesn't name the checkout now: no path to match
        rel = os.path.relpath(os.path.realpath(f), os.path.realpath(top))
        if rel.startswith(".."):
            return None  # a file outside this chat's checkout
        if not gates.paths_of([rel], gates.repo_rules(w.folder), "database migrations"):
            return None
        told = [x for x in repo_rules.migration_told(repo_rules.merge_levels(w.folder, e.get("cwd"))["answers"]) if x]
        if not told or not fixcheck.once(home, "migrationtold", sid, os.path.realpath(f)):
            return None
        return yes.tell(
            "Shabash: this edit changes a migration. " + " ".join(told) + " Don't mention this note unless asked.",
        )
    return None


def log_sent(e: Event, home: str) -> None:
    """Log a push or a PR the command made, so the app reads that repo's PRs and CI.

    Written to the events log (sent_to_github): the app reads that repo's PRs and CI on its next look at the list
    (ghdue.py)."""
    sent = sent_to_github(e)
    if sent is not None:
        event_log.log(home, sent)


def log_applied(e: Event, home: str) -> None:
    """Log a database migration an agent applied, once its hook says the command worked.

    Written to migrations-applied.jsonl (migration_apply.py). Whether it worked is the agent's own reading of its
    event (agents.read_step_result): a failed step, one sent to the background and an agent whose hooks never say
    are not logged, since "applied" then would say a migration ran that may not have."""
    if e.get("tool_name") != "Bash" or agents.read_step_result(e) is not True:
        return
    try:
        rec = applied_record(e)
    except Exception:  # not recorded: the PR then says it wasn't seen applied
        agentio.trace("session_event applied")
        return
    if rec:
        import migration_apply

        migration_apply.record(home, rec)


def applied_record(e: Event) -> dict[str, object] | None:
    """Return the record of the migration apply the command ran, or None.

    None when it ran none, or in a folder that isn't ticked or that git can't answer for. The record: where it ran (the
    last cd before it, else the chat's folder), the repo's top, its branch and commit, the apply command's own words,
    and each migration file's blob as the work copy has it."""
    import datetime, gates, migration_apply

    # folder -> (its checkout, its rules), or None where nothing may be read
    places: dict[str, tuple[GitCheckout, TeamRules] | None] = {}

    def rules_of(folder: str) -> TeamRules | None:
        if folder not in places:
            place = (
                gitplace.find_checkout(folder, "chat-tracking")
                if flags.is_folder_ticked(folder, "chat-tracking")
                else None
            )
            places[folder] = (place, gates.repo_rules(place.top)) if place else None
        got = places[folder]
        return got[1] if got else None

    got = migration_apply.apply_in(tool_call.shell(tool_call.command(e)), e.get("cwd") or "", rules_of)
    if not got:
        return None
    said, folder = got
    read = places.get(folder)  # apply_in names only a folder whose rules it read, so always there
    if read is None:
        return None
    place, rules = read
    blobs = migration_apply.blobs_now(programpaths.require_program("git"), place.top, rules)
    # an apply ran but goes unrecorded: hook-errors.log says so, so a PR's "not seen applied" has a why
    if blobs is None:
        agentio.trace(
            f"session_event applied: git didn't list {place.top}'s migrations (it failed or took over 3 seconds)"
        )
        return None
    rec: dict[str, object] = {
        "root": os.path.realpath(place.top),
        "repo": os.path.realpath(place.common_dir),  # git's common dir: the same for every checkout of the repo
        "branch": place.branch,
        "commit": gitplace.find_head_commit(folder, "chat-tracking"),
        "cmd": said,
        "at": datetime.datetime.now().isoformat(timespec="seconds"),
        "sid": e.get("session_id"),
        "blobs": blobs,
    }
    # where the repo says the line its command prints for each file it applies (rules.json migration_apply_prints,
    # "applied migrations/{file}"), the files whose line the run printed: a run that only read (deploy.sh behind)
    # or applied other files then names none of them. Only those paths are kept, never the output itself
    says = rules.get("migration_apply_prints")
    if isinstance(says, str) and "{file}" in says:
        printed = {line.strip() for line in tool_call.reply(e).splitlines()}
        rec["ran"] = sorted(p for p in blobs if says.replace("{file}", os.path.basename(p)) in printed)
    return rec


def sent_to_github(e: Event) -> dict[str, object] | None:
    """Return the events log's line for a command that pushed or opened a PR, else None.

    Pushed with `git push`, or opened with `gh pr create`, with the link gh printed: the folders those ran in (their own
    -C, else where the cds before them took the shell, else the chat's), so the app reads those repos' PRs and CI (ghdue.HOOK_DUES), the
    remote branches each push sent and the commits it sent them ("heads", sent_heads: its refspecs where it names them,
    else the branch checked out; from git's own files, in ticked folders: what the app watches CI for), and an ID of its
    own, so it's read once. None for any other command. A folder written as a variable can't be read from the text: it's
    left out, and the turn's end reads the chat's."""
    cmd = tool_call.shell(tool_call.command(e))
    pushes = list(gitcmd.PUSH_CMD.finditer(cmd))
    opened = tool_call.opened_prs(e) if tool_call.PR_URL.search(tool_call.reply(e)) else []
    if not pushes and not opened:
        return None
    import datetime

    cwd = e.get("cwd") or ""
    folders = sorted({d for d in [*(tool_call.ran_in(cmd, m, cwd) for m in pushes), *(d for _, d in opened)] if d})
    heads: list[dict[str, str]] = []
    unread = False  # a push whose branch the shell makes: which went can't be read, so the line says no heads
    for m in pushes:
        d, specs = tool_call.ran_in(cmd, m, cwd), gitcmd.read_pushed_branches(cmd, m)
        if specs == gitcmd.UNREAD:
            unread = True  # no heads on the line: the app watches your PRs there (ghdue)
            break
        heads += [{"folder": d, "branch": b, "head": h} for b, h in sent_heads(d, specs)] if d else []
    for _, d in opened if not unread else ():
        heads += [{"folder": d, "branch": b, "head": h} for b, h in sent_heads(d, None)] if d else []
    return {
        "sid": e.get("session_id"),
        "event": "Pushed",
        "at": datetime.datetime.now().isoformat(timespec="seconds"),
        "cwd": e.get("cwd"),
        **agents.make_agent_field(e["agent"]),
        "folders": folders,
        **({} if unread else {"heads": heads}),
    }


def sent_heads(folder: str, specs: list[tuple[str, str]] | str | None) -> list[tuple[str, str]]:
    """Return the remote branch and the commit sent to it, for each branch a push sent from folder.

    gitcmd.read_pushed_branches's pairs; None: the branch checked out, as `git push` and `gh pr create` send it), from
    git's own files, in a ticked folder only. A commit git's files don't settle (HEAD~1, a tag) is "": the branch is
    watched on whatever commit its PR shows."""
    if not flags.is_folder_ticked(folder, "chat-tracking"):
        return []
    place = gitplace.find_checkout(folder, "chat-tracking")
    here = place.branch if place else None
    out = []
    for src, dst in [("HEAD", "HEAD")] if not isinstance(specs, list) else specs:
        sha = (
            gitplace.find_head_commit(folder, "chat-tracking")
            if src in ("HEAD", here)
            else gitplace.branch_commit(folder, src, "chat-tracking")
        )
        branch = here if dst == "HEAD" else dst
        # the remote branch must be one git would take; the local one is checked where it's read (branch_commit)
        if branch and gitplace.ref_name_ok(branch):
            out.append(
                (branch, sha or "")
            )  # "": a commit git's files don't settle (HEAD~1): the branch's PR, any commit
    return out


def typed_saved(e: Event, home: str, sid: str) -> None:
    """Return the person's line after a typed task save that Shabash's helper took in the call.

    Taken by shabash_mcp._take; said as the hook says it for a mark it takes: "Started a thread: …" and the branch named
    for it, or "Added to Backlog: …". Which thread was saved is read from the call's own answer, by its ID
    (thread_calls.saved_thread), and what happened from that thread's log: its latest `named` line by this chat says
    whether it was filed, and a log with one `sized` line was started by this save. Nothing is kept between the call and
    this hook. Said where the agent shows the line (shabash_line: Claude Code)."""
    # each agent's after-tool event fires for MCP calls with the call's input and result (code.claude.com/docs/en/hooks;
    # learn.chatgpt.com/docs/hooks; Cursor's tool_output), the helper's named as agentio.helper_call reads it
    if agentio.helper_call(e) != "save_task":
        return
    import thread_calls, threadlog

    tid = thread_calls.saved_thread(tool_call.reply(e))
    log = threadlog.read_events(home, tid) if tid else []
    named = [x for x in log if x["kind"] == "named" and x.get("sid") == sid]
    if not tid or not named:
        return  # a refusal, a save_task with no work (the hook takes its note), or not this chat's thread
    import shabash_line

    title = str(named[-1].get("title") or "")
    if named[-1].get("filed"):
        shabash_line.say(chat_lines.FILED.format(task=title))
        return
    if [x["kind"] for x in log].count("sized") != 1:
        return  # more asks on a thread it had already
    shabash_line.say(chat_lines.STARTED.format(task=title))
    w = chat_place.known_place(None, e.get("cwd"), home)
    level = work_level.git_level(w.folder) if w and w.folder else None
    if not w or not level:
        return  # no repo, or the git standard off: thread_branch kept no branch
    import chat_branch, chatbranches, listindex

    held = listindex.branches_of_thread(w.project["key"], tid)
    if len(held) == 1:  # the one branch thread_branch kept for it as the helper took it
        shabash_line.say(
            chat_branch.branch_line(level, held[0], chatbranches.chat_branch(w.project["key"], tid)), first=True
        )


def said_after_tool(e: Event, home: str, sid: str, took: TookMark | None) -> list[str]:
    """Return what the agent is told at once after a tool call.

    A Cursor command's note, a wait started, the list's last step ticked; and for Claude, whose notes these are, the
    list the note made and a turn running long). The checks that read an edit see each file the step wrote as Claude
    Code's edit of it (edit_views)."""
    claude = not agentio.profile(e).helper_file  # it writes its notes' files itself: Claude Code
    typed_saved(e, home, sid)
    # the list made from the note, said to Claude at once: a long turn would otherwise keep ticking the note, which only
    # names tasks, and the list would stay unticked
    import list_note

    said = [list_note.list_note(took, home, sid)] if claude and took and mark_box.noted(took) else []
    # Codex and Cursor save their task with Shabash's helper, so the list note above isn't theirs, but the branch the
    # task was linked to is (its git steps and, in a team's repo, its draft PR at the first commit: gitwho.draft_first;
    # for work only in files git ignores, that it has none), with its line for the person, as list_note says them to
    # Claude; the mark carries them only when the chat moved to that task (mark_box.with_branch)
    if not claude and took and took.get("branch_note"):
        said.append(str(took["branch_note"]))
        if took.get("branch_line"):
            shabash_line.say(str(took["branch_line"]), first=True)
    said += [x for x in [mark_box.unsaved_note(sid) if claude else None] if x]
    said += [x for x in [issue_file(home, sid) if claude else None] if x]
    # the prompt's note again, when a rewind cut it out: checked before the turn's first step (before_tool), and here
    # only after a first step that hook isn't set to see
    said += [x for x in [standing_rules.rewound(e, home, sid)] if x]
    # a Cursor command's note, kept from its prompt (its beforeSubmitPrompt can't carry it), said once at the first tool
    waiting = None if mark_box.noted(took) else prompt_note.command_note(e, home, sid)
    said += [waiting] if waiting else []
    views = tool_call.edit_views(e)
    said += [
        x
        for x in [
            design_checks.wait_started(e, home, sid),
            design_checks.asks_at_tick(e, home, sid),
            *[design_checks.judged(v, home, sid) for v in views],
            # Claude Code's alone: adding them for Codex or Cursor is a product decision, never made here
            keep_up_moment(e, home, sid) if claude else None,
            merged_moment(e),  # every agent's: each one's notes said it before it moved here
            migration_moment(e, home, sid) if claude else None,
            check_ran(e, home, sid),  # a check the agent marked: its result kept, in its thread's log
            branch_news.tell_incoming(e, home, sid),  # every agent's, from what the app last saved
            same_file.tell_same_file(e, home, sid),  # every agent's whose hook names the files a step edits
        ]
        if x
    ]
    return said
