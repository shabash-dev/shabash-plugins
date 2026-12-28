"""Tell the agent what a task's record still needs from it, at the moment it's needed.

The record is a recorded thread's (threadrecord.fold_events), and what it needs is a decision for a commit
outside the plan, the check to run once an ask has its commit, what a PR opened short of, and, in Claude
Code, its own plan mode ended with no plan saved (docs/THREAD-RECORD.md step 4, the step plan's section 3).

One function a moment, each -> one short line naming its call (a Said), or None. Only for a typed thread: an old
thread, a chat with no task and a subagent are told nothing here, and early stays an old thread's. Part of the
session-event hook (after_tool.after_tool calls each one where it stamps); none is behind a switch but the plan-mode
line, which speaks for the hold before an edit (R-plan-first) and is under Plan before coding as it is.
"""

from __future__ import annotations

import agentio, agents, chat_marks, fixcheck

TYPE_CHECKING = False  # never true when it runs: the hook starts on every prompt, so typing isn't loaded
if TYPE_CHECKING:
    from commit_stamps import PrStamp
    from rulebook import Said, Yes
    from session_types import Event
    from records_task import Ask, Commit, Record

OUTSIDE = "commit {sha} changed files outside {asks}'s folders. Call add_decision with that ask, commit, text and why."
NO_ASK = (
    "commit {sha} counts for no ask. Call add_decision with its ask, commit, text and why; start_ask before the next."
)
PR_SHORT = "PR #{number} opened with {left}. Finish each, or call add_decision with what shipped and why."
# in a repo that asks for it (_decisions_due). Before the merge and not now: what PR_SHORT asks for comes after
DECIDED = "Before merging PR #{number}, list this thread's decisions, each with its why, under `## Decisions` in its description."
# said whether the person approved the plan or not: the hook can't tell which
PLAN_ENDED = "Plan mode ended: save the plan with save_plan before editing."
ELSEWHERE = "commit {sha} is on `{default}`; this thread's work goes on {mine}."
# a commit that finished an ask no check of the agent's holds: a small first commit finishes it too
TICKED = (
    "{ask} is ticked: it has a commit and no check to run. Not finished? Call add_decision with `ask` {ask}, "
    "`result` Not finished, text and why."
)
# a Performance ask's fix in (row 101: what ticking a fix about speed asked, fixcheck.tick_note's words before the record)
SPEED = (
    "{ask} is about how long something takes or how much it holds: say what you measured before and after (time, "
    "queries, calls or memory) at the size that showed the problem and at ten times it, and don't call it fast, "
    "linear or fixed at scale without those numbers."
)
SAID = "thread-moments"  # ~/.shabash/thread-moments/<session>.jsonl: each commit and PR already told (fixcheck.once)


def record_of(home: str, tid: str | None) -> Record | None:
    """Return a task's record when the task is typed, else None.

    Typed goes by the rule threadfiles.is_recorded_list asks of a list. tid: the thread's ID.
    """
    if not tid:
        return None
    import threadlog, threadrecord

    record = threadrecord.fold_events(threadlog.read_events(home, tid))
    return record if record["typed"] else None


def chat_record(e: Event, home: str, sid: str) -> tuple[str, Record] | None:
    """Return the session's current task and its record, or None when the agent should be told nothing.

    Gives (thread, its Record) when that thread is typed and the step is the chat's own: a subagent can't call
    the helper for its chat, so it is told none of these.
    """
    now = chat_marks.current_task(home, sid) if sid and not e.get("agent_id") else None
    record = record_of(home, now.thread_id) if now else None
    return (str(now.thread_id), record) if now and record else None


def _open(record: Record) -> list[str]:
    return [a["id"] for a in record["asks"] if a["state"] not in ("done", "closed")]


def after_commit(e: Event, home: str, sid: str, made: list[tuple[str, str]], told: set[str]) -> Said | None:
    """Tell the agent what the commits it just made still need, or None when nothing is due.

    made: stamp_commit's short shas, on the chat's typed thread. For each one Record.undecided names, it says the
    add_decision that gives it its ask (OUTSIDE, or NO_ASK for one that counts for none), and for each ask it
    counts for that isn't done, the run of each agent check not passed since (RUN); a check already told by the
    commit's own note (told: not_carried's) is left out. An ask it finished with no agent check of its own is told
    ticked, with the call that opens it again (TICKED). A commit on the default branch while the thread has a
    branch of its own (threadgate.on_default) is told where its work goes (ELSEWHERE) in place of its checks.
    Each commit, by the sha it was first stamped under (an amend is its copy), and each check once.
    """
    got = chat_record(e, home, sid)
    if not got or not made:
        return None
    tid, record = got
    mine = [c for c in record["commits"] if any(c["sha"].startswith(h) for h, _ in made)]
    undecided = {c["sha"] for c in record["undecided"]}
    decide = agentio.helper_here(e, "add_decision")
    import threadgate, tool_call

    off = threadgate.on_default(home, tool_call.commit_folder(e), tid)
    out: list[str] = []
    for c in mine:
        if off and fixcheck.once(home, SAID, sid, f"{tid} {c['first']} off"):
            out.append(ELSEWHERE.format(sha=c["sha"], default=off[0], mine=" or ".join(f"`{b}`" for b in off[1])))
        if decide and c["sha"] in undecided and fixcheck.once(home, SAID, sid, f"{tid} {c['first']}"):
            out.append(_decision(c))
    import check_runs  # lazy: start-up

    asks = {a["id"]: a for a in record["asks"]}
    for ask in dict.fromkeys(a for c in ([] if off else mine) for a in c["asks"]):
        if asks[ask]["state"] in ("done", "closed"):
            out += ticked(home, sid, tid, record, asks[ask]) if decide else []
            continue
        last = asks[ask]["commits"][-1]  # the commit each run must come after
        runs = [
            x
            for x in check_runs.to_run(record, ask)
            if x not in told and fixcheck.once(home, SAID, sid, f"{tid} {last} {x}")
        ]
        out += [check_runs.RUN.format(check=x) for x in runs]
    out += speed(home, sid, tid, record)
    return said(out)


def ticked(home: str, sid: str, tid: str, record: Record, ask: Ask) -> list[str]:
    """Tell the agent an ask is ticked by its commits alone, once each time that happens in a session.

    Nothing for one a check of the agent's proves, or one a decision answered or closed.
    """
    proved = any(x["ask"] == ask["id"] and x["whose"] == "agent" and x["state"] != "closed" for x in record["checks"])
    if proved or ask["result"]:
        return []
    import recordlines

    reopened = sum(
        d.get("ask") == ask["id"] and d.get("result") == recordlines.NOT_FINISHED for d in record["decisions"]
    )
    key = f"{tid} {ask['id']} ticked {reopened}"
    return [TICKED.format(ask=ask["id"])] if fixcheck.once(home, SAID, sid, key) else []


def speed(home: str, sid: str, tid: str, record: Record) -> list[str]:
    """List what to tell the agent about each performance ask that is done now.

    It's SPEED for each of the thread's asks of type Performance whose commit is in and whose checks passed, once
    each in a session: said where it gets done, after its commit (after_commit) or its last check's pass
    (after_tool.check_ran).
    """
    return [
        SPEED.format(ask=a["id"])
        for a in record["asks"]
        if a["type"] == "Performance"
        and a["state"] == "done"
        and fixcheck.once(home, SAID, sid, f"{tid} {a['id']} speed")
    ]


def _decision(c: Commit) -> str:
    if c["asks"]:
        return OUTSIDE.format(sha=c["sha"], asks=" and ".join(c["asks"]))
    return NO_ASK.format(sha=c["sha"])


def opened(e: Event, home: str, sid: str, stamps: list[PrStamp] | None) -> str | None:
    """Tell the agent what the PRs it just opened fall short of, unless they're all drafts.

    It runs right after `gh pr create` (stamps: stamp_pr's), and gives at_pr for each typed thread's.
    """
    if not stamps or not opens_ready(e):
        return None  # a draft opens before the work is done: marking it ready says the line
    import tool_call

    folder = tool_call.pr_folder(e)
    return at_pr(e, home, sid, [(int(s["number"]), str(s["id"]), folder) for s in stamps if s.get("id")])


def opens_ready(e: Event) -> bool:
    """Whether the step opens a PR that isn't a draft.

    It reads each `gh pr create` in the step.
    """
    import tool_call

    return any(not _draft(words[1:]) for words, _ in tool_call.opened_prs(e))


def opens_draft(e: Event) -> bool:
    """Whether the step opens a PR as a draft."""
    import tool_call

    return any(_draft(words[1:]) for words, _ in tool_call.opened_prs(e))


def readied_in(e: Event) -> list[str | None]:
    """List the folder of each step that marks a PR ready for review.

    That's `gh pr ready`, never its --undo. It's the chat's folder when only the shell knew it, as for a PR it opens
    (tool_call.pr_folder).
    """
    import ghsteps, mergegate

    steps = mergegate.pr_steps(_shell(e), e.get("cwd"))
    ready = [folder for w, folder in steps if w[0] == "ready" and not _undo(w[1:])]
    return [e.get("cwd") if folder == ghsteps.NOWHERE else folder for folder in ready]


def _draft(words: list[str]) -> bool:
    """Whether the words of a command that opens a PR ask for a draft.

    They're `gh pr create`'s own words (after `create`).
    """
    import tool_call

    return _flag_on(words, "--draft", "-d", tool_call.CREATE_VALUED)


def _undo(words: list[str]) -> bool:
    """Whether the words of a command that marks a PR ready turn it back into a draft."""
    import mergegate

    return _flag_on(words, "--undo", "", mergegate.VALUED)


def _flag_on(words: list[str], long: str, short: str, valued: set[str]) -> bool:
    """Whether a command's words turn one of its on and off flags on, as gh reads them.

    They're on alone or by a value after their `=` (--draft=false, -d=1), and the last one given wins.
    """
    import mergegate, tool_call

    given = [value for name, value in tool_call.gh_flags(words, valued) if name in (long, short)]
    return bool(given) and (given[-1] is None or given[-1].lower() not in mergegate.ADMIN_OFF)


def made_ready(e: Event, home: str, sid: str) -> str | None:
    """Tell the agent what a PR it just marked ready falls short of.

    It runs right after `gh pr ready`, and gives at_pr for the PR it names by its number or link, by the thread
    its stamp names (prmarks.thread_of), by its branch's PR as gh names it in that folder (pr_of_branch), or with
    none named, the one PR stamped for the chat's own thread in its repo.

    `gh pr ready --undo` makes it a draft again: nothing.
    """
    import chat_place, mergegate, prmarks

    shell = _shell(e)
    # the words of each `gh pr merge` or `gh pr ready`, in merges' order, for the one flag merges doesn't keep
    words = [w for w, _ in mergegate.pr_steps(shell, e.get("cwd")) if w[0] in ("merge", "ready")]  # merges' verbs
    prs: list[tuple[int, str, str | None]] = []
    for (verb, pick, folder, _), said in zip(mergegate.merges(shell, e.get("cwd")), words):
        w = chat_place.where(folder, home) if verb == "ready" and not _undo(said[1:]) else None
        if not w or mergegate.not_given(pick, folder):
            continue
        repo = str(w.project["key"])
        named = pick[0] if pick and not pick[0].startswith("-") else None  # merges puts the PR first, then -R
        number = named.rstrip("/").rsplit("/", 1)[-1] if named else ""
        number = pr_of_branch(named, folder) if named and not number.isdigit() else number
        if number.isdigit():
            tid = prmarks.thread_of(repo, int(number), home=home, sure=True)
            prs += [(int(number), tid, folder)] if tid else []
        elif not named:
            now = chat_marks.current_task(home, sid)
            ns = prmarks.of_thread(repo, str(now.thread_id), home=home) if now and now.thread_id else []
            prs += [(ns[0], str(now.thread_id), folder)] if now and len(ns) == 1 else []
    return at_pr(e, home, sid, prs)


def pr_of_branch(branch: str, folder: str | None) -> str:
    """Ask gh for the number of a branch's PR, or return nothing when it can't say.

    It's what `gh pr view <branch> --json number` answers in folder (where `gh pr ready` ran, so gh reads the
    same repo), or "" when GitHub is off, or gh isn't found or can't say.
    """
    import flags, json, mergegate

    gh = mergegate.gh_path(flags.find_data_home())
    a = (
        mergegate.gh_answer(gh, ["pr", "view", branch, "--json", "number"], folder, mergegate.GH_SECONDS)
        if gh
        else None
    )
    try:
        n = json.loads(a.out)["number"] if a and not a.failed and not a.code else None
    except (ValueError, KeyError, TypeError):  # not the PR's answer: gh's error instead
        n = None
    return str(n) if isinstance(n, int) and not isinstance(n, bool) else ""


def at_pr(e: Event, home: str, sid: str, prs: list[tuple[int, str, str | None]]) -> str | None:
    """Tell the agent what its PRs leave unsettled, and to put the decisions in them, once for each PR.

    prs: each (PR number, its thread, the folder its command ran in). It's PR_SHORT, naming them, for a typed
    thread whose record has an ask neither done nor closed, or a commit in Record.undecided; and DECIDED, a note of
    its own rule's, in a repo that asks for it, for a thread with a decision or with one of those, which a decision
    may settle.

    None for a subagent's step and when nothing is due.
    """
    if e.get("agent_id"):
        return None
    out: list[str] = []
    listed: list[str] = []
    for number, tid, folder in prs:
        record = record_of(home, tid)
        left = _open(record) if record else []
        shas = [c["sha"] for c in record["undecided"]] if record else []
        if (left or shas) and fixcheck.once(home, SAID, sid, f"{tid} PR {number}"):
            parts = [f"{' and '.join(left)} not done"] if left else []
            parts += [f"commit{'s' if len(shas) > 1 else ''} {' and '.join(shas)} outside the plan"] if shas else []
            out.append(PR_SHORT.format(number=number, left=" and ".join(parts)))
        yes = _decisions_due(folder, home) if record and (left or shas or _decided(record)) else None
        if yes and fixcheck.once(home, SAID, sid, f"{tid} PR {number} decisions"):
            listed.append(yes.tell(DECIDED.format(number=number)))
    return " ".join(x for x in (said(out), *listed) if x) or None


def _decided(record: Record) -> bool:
    """Whether a task has a decision to give: one made as it went, or a way its plan picked or turned down."""
    plan = record["plan"] or {}
    return bool(record["decisions"] or plan.get("decisions") or plan.get("turned_down"))


def _decisions_due(folder: str | None, home: str) -> Yes | None:
    """The yes to ask for decisions in a PR, or None where its repo doesn't want them.

    The repo is the one its command ran in. The repo's own rules.json decides, else the person's choice for it on Workflow (gates.decisions_written).
    """
    import chat_place, gates, repotop, rulebook

    w = chat_place.where(folder, home)
    if w is None:
        return None
    wanted = gates.decisions_written(w.folder, repotop.choices(w.folder)["decisions"])
    return rulebook.Due({"decisions": wanted}).rule("R-pr-decisions")


def plan_ended(e: Event, home: str, sid: str) -> Said | None:
    """Tell the agent to save its plan when Claude Code's own plan mode ends without one saved.

    It's seen at PostToolUse of ExitPlanMode, by the tool's name: its plan is never read, and whether the person
    approved it isn't known. It's told with Plan before coding on, on a typed change's thread that needs a plan
    (Record.plan_needed) with an open ask that no saved plan has (Record.unplanned): PLAN_ENDED, under the hold's
    rule. Claude Code alone has the tool.
    """
    if e.get("tool_name") != "ExitPlanMode" or agents.find_agent(e) != "claude":
        return None
    import repotop

    yes = repotop.due().rule("R-plan-first")
    got = chat_record(e, home, sid) if yes else None
    if not yes or not got or not got[1]["plan_needed"] or not got[1]["unplanned"]:
        return None
    if not agentio.helper_here(e, "save_plan"):
        return None
    return yes.tell(PLAN_ENDED)


def said(out: list[str]) -> Said | None:
    """The moment's lines as one note of R-record-true's, or None with none."""
    if not out:
        return None
    import rulebook

    return rulebook.get_always_yes("R-record-true").tell(" ".join(out))


def _shell(e: Event) -> str:
    import tool_call

    return tool_call.shell(tool_call.command(e))
