"""What Shabash tells the agent at each moment a recorded thread's record (threadrecord.fold) still needs something of
it: a decision for a commit outside the plan, the check to run once an ask has its commit, what a PR opened short of,
and, in Claude Code, its own plan mode ended with no plan saved (docs/THREAD-RECORD.md step 4, the step plan's section 3). One
function a moment, each -> one short line naming its call (a Said), or None. Only for a typed thread: an old thread, a
chat with no task and a subagent are told nothing here, and early stays an old thread's. Part of the prompt hook
(after_tool._after_tool calls each one where it stamps); none is behind a switch but the plan-mode line, which
speaks for the hold before an edit (R-plan-first) and is under Plan checks as it is."""

from __future__ import annotations

import agentio, agents, chat_marks, fixcheck

TYPE_CHECKING = False  # never true when it runs: the hook starts on every prompt, so typing isn't loaded
if TYPE_CHECKING:
    from commit_stamps import PrStamp
    from rulebook import Said
    from session_types import Event
    from threadrecord import Commit, Record

# the run of an agent's check, as the Stop's Next line names it too (stop_sends.next_move): short enough that a
# three-ask change, its /pr included, stays under levers.THREAD_WORDS_MAX with one at each commit
RUN = "Run {check}, ending `#SHABASH_CHECK={check}`."
OUTSIDE = "commit {sha} changed files outside {asks}'s folders. Call add_decision with that ask, commit, text and why."
NO_ASK = (
    "commit {sha} counts for no ask. Call add_decision with its ask, commit, text and why; start_ask before the next."
)
PR_SHORT = "PR #{number} opened with {left}. Finish each, or call add_decision with what shipped and why."
# said whether the person approved the plan or not: the hook can't tell which
PLAN_ENDED = "Plan mode ended: save the plan with save_plan before editing."
ELSEWHERE = "commit {sha} is on `{default}`; this thread's work goes on {mine}."
# gh pr create's own flags that take a value, so a value such as `--body -d` is never read as --draft
CREATE_VALUED = {"-B", "--base", "-b", "--body", "-F", "--body-file", "-H", "--head", "-t", "--title", "-a",
                 "--assignee", "-l", "--label", "-m", "--milestone", "-p", "--project", "-r", "--reviewer", "-R",
                 "--repo", "-T", "--template", "--recover"}  # fmt: skip
# a Performance ask's fix in (row 101: what ticking a fix about speed asked, fixcheck.tick_note's words before the record)
SPEED = (
    "{ask} is about how long something takes or how much it holds: say what you measured before and after (time, "
    "queries, calls or memory) at the size that showed the problem and at ten times it, and don't call it fast, "
    "linear or fixed at scale without those numbers."
)
SAID = "thread-moments"  # ~/.shabash/thread-moments/<session>: each commit and PR already told (fixcheck.once)


def record_of(home: str, tid: str | None) -> Record | None:
    """Thread tid's Record when it's typed (the rule threadfiles.recorded asks of a list), else None."""
    if not tid:
        return None
    import threadlog, threadrecord

    record = threadrecord.fold(threadlog.read(home, tid))
    return record if record["typed"] else None


def chat_record(e: Event, home: str, sid: str) -> tuple[str, Record] | None:
    """(thread, its Record) of the chat's current thread when it's typed and the step is the chat's own: a subagent
    can't call the helper for its chat, so it is told none of these."""
    now = chat_marks.current_task(home, sid) if sid and not e.get("agent_id") else None
    record = record_of(home, now[1]) if now else None
    return (str(now[1]), record) if now and record else None


def to_run(record: Record, ask: str) -> list[str]:
    """The agent's checks of ask not passed since its last commit (todo, or rerun), by ID."""
    return [
        x["id"]
        for x in record["checks"]
        if x["ask"] == ask and x["whose"] == "agent" and x["state"] in ("todo", "rerun")
    ]


def _open(record: Record) -> list[str]:
    return [a["id"] for a in record["asks"] if a["state"] not in ("done", "closed")]


def after_commit(e: Event, home: str, sid: str, made: list[tuple[str, str]], told: set[str]) -> Said | None:
    """Right after commits made (stamp_commit's short shas) on the chat's typed thread: for each one Record.undecided
    names, the add_decision that gives it its ask (OUTSIDE, or NO_ASK for one that counts for none), and for each ask
    it counts for that isn't done, the run of each agent check not passed since (RUN); a check already told by the
    commit's own note (told: not_carried's) is left out. A commit on the default branch while the thread has a branch
    of its own (threadgate.on_default) is told where its work goes (ELSEWHERE) in place of its checks. Each commit,
    by the sha it was first stamped under (an amend is its copy), and each check once. None when nothing is due."""
    got = chat_record(e, home, sid)
    if not got or not made:
        return None
    tid, record = got
    mine = [c for c in record["commits"] if any(c["sha"].startswith(h) for h, _ in made)]
    undecided = {c["sha"] for c in record["undecided"]}
    decide = agentio.helper_ready(agents.of(e), "add_decision")
    import threadgate, tool_call

    off = threadgate.on_default(home, tool_call.commit_folder(e), tid)
    out: list[str] = []
    for c in mine:
        if off and fixcheck.once(home, SAID, sid, f"{tid} {c['first']} off"):
            out.append(ELSEWHERE.format(sha=c["sha"], default=off[0], mine=" or ".join(f"`{b}`" for b in off[1])))
        if decide and c["sha"] in undecided and fixcheck.once(home, SAID, sid, f"{tid} {c['first']}"):
            out.append(_decision(c))
    asks = {a["id"]: a for a in record["asks"]}
    for ask in dict.fromkeys(a for c in ([] if off else mine) for a in c["asks"]):
        if asks[ask]["state"] in ("done", "closed"):
            continue
        last = asks[ask]["commits"][-1]  # the commit each run must come after
        runs = [x for x in to_run(record, ask) if x not in told and fixcheck.once(home, SAID, sid, f"{tid} {last} {x}")]
        out += [RUN.format(check=x) for x in runs]
    out += speed(home, sid, tid, record)
    return said(out)


def speed(home: str, sid: str, tid: str, record: Record) -> list[str]:
    """SPEED for each of the thread's Performance asks done now (its commit in and its checks passed), once each in a
    session: said where it gets done, after its commit (after_commit) or its last check's pass (after_tool.check_ran)."""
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


def opened(e: Event, home: str, sid: str, stamps: list[PrStamp] | None) -> Said | None:
    """Right after `gh pr create` opened PRs (stamp_pr's stamps) that aren't drafts: at_pr for each typed thread's."""
    if not stamps or not opens_ready(e):
        return None  # a draft opens before the work is done: marking it ready says the line
    return at_pr(e, home, sid, [(int(s["number"]), str(s["id"])) for s in stamps if s.get("id")])


def _gh_pr(e: Event, verb: str) -> list[list[str]]:
    """The words of each `gh pr <verb>` in the step's command."""
    import mergegate

    return [w for w in mergegate.segment_words(_shell(e)) if w and w[0].endswith("gh") and w[1:3] == ["pr", verb]]


def opens_ready(e: Event) -> bool:
    """Whether a `gh pr create` in the step opens a PR that isn't a draft."""
    return any(not _draft(w[3:]) for w in _gh_pr(e, "create"))


def marks_ready(e: Event) -> bool:
    """Whether the step marks a PR ready: `gh pr ready`, never its --undo."""
    return any("--undo" not in w for w in _gh_pr(e, "ready"))


def _draft(words: list[str]) -> bool:
    """Whether gh pr create's own words (after `create`) hold --draft or -d as a flag, never as another flag's value."""
    i = 0
    while i < len(words):
        if words[i] in ("-d", "--draft"):
            return True
        i += 2 if words[i] in CREATE_VALUED else 1
    return False


def made_ready(e: Event, home: str, sid: str) -> Said | None:
    """Right after `gh pr ready`: at_pr for the PR it names by its number or link, by the thread its stamp names
    (prmarks.thread_of), by its branch's PR as gh names it in that folder (pr_of_branch), or with none named, the one
    PR stamped for the chat's own thread in its repo. `gh pr ready --undo` makes it a draft again: nothing."""
    import chat_place, mergegate, prmarks

    shell = _shell(e)
    # the words of each `gh pr merge` or `gh pr ready`, in merges' order, for the one flag merges doesn't keep
    words = [
        w
        for w in mergegate.segment_words(shell)
        if w and w[0].endswith("gh") and w[1:2] == ["pr"] and w[2:3] in (["merge"], ["ready"])  # merges' verbs
    ]
    prs: list[tuple[int, str]] = []
    for (verb, pick, folder, _), said in zip(mergegate.merges(shell, e.get("cwd")), words):
        w = chat_place.where(folder, home) if verb == "ready" and "--undo" not in said else None
        if not w:
            continue
        repo = str(w[0]["key"])
        named = pick[0] if pick and not pick[0].startswith("-") else None  # merges puts the PR first, then -R
        number = named.rstrip("/").rsplit("/", 1)[-1] if named else ""
        number = pr_of_branch(named, folder) if named and not number.isdigit() else number
        if number.isdigit():
            tid = prmarks.thread_of(repo, int(number), home=home, sure=True)
            prs += [(int(number), tid)] if tid else []
        elif not named:
            now = chat_marks.current_task(home, sid)
            ns = prmarks.of_thread(repo, str(now[1]), home=home) if now and now[1] else []
            prs += [(ns[0], str(now[1]))] if now and len(ns) == 1 else []
    return at_pr(e, home, sid, prs)


def pr_of_branch(branch: str, folder: str | None) -> str:
    """The number of the PR whose branch is branch, as `gh pr view <branch> --json number` answers in folder (where
    `gh pr ready` ran, so gh reads the same repo), or "" when gh isn't found or can't say."""
    import flags, json, mergegate

    gh = flags.find_program("gh")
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


def at_pr(e: Event, home: str, sid: str, prs: list[tuple[int, str]]) -> Said | None:
    """For each (PR number, its thread) of a typed thread whose record has an ask neither done nor closed, or a commit
    in Record.undecided: PR_SHORT, naming them, once a PR. None for a subagent's step and when nothing is due."""
    if e.get("agent_id"):
        return None
    out: list[str] = []
    for number, tid in prs:
        record = record_of(home, tid)
        left = _open(record) if record else []
        shas = [c["sha"] for c in record["undecided"]] if record else []
        if not (left or shas) or not fixcheck.once(home, SAID, sid, f"{tid} PR {number}"):
            continue
        parts = [f"{' and '.join(left)} not done"] if left else []
        parts += [f"commit{'s' if len(shas) > 1 else ''} {' and '.join(shas)} outside the plan"] if shas else []
        out.append(PR_SHORT.format(number=number, left=" and ".join(parts)))
    return said(out)


def plan_ended(e: Event, home: str, sid: str) -> Said | None:
    """After Claude Code's own plan mode ends (PostToolUse of ExitPlanMode, by the tool's name: its plan is never
    read, and whether the person approved it isn't known), with Plan checks on, on a typed change's thread that needs
    a plan (Record.plan_needed) with an open ask that no saved plan has (Record.unplanned): PLAN_ENDED, under the
    hold's rule. Claude Code alone has the tool."""
    if e.get("tool_name") != "ExitPlanMode" or agents.of(e) != "claude":
        return None
    import flags

    got = chat_record(e, home, sid) if flags.person_on("design_checks") else None
    if not got or not got[1]["plan_needed"] or not got[1]["unplanned"]:
        return None
    if not agentio.helper_ready("claude", "save_plan"):
        return None
    import rulebook

    return rulebook.told("R-plan-first", PLAN_ENDED)


def said(out: list[str]) -> Said | None:
    """The moment's lines as one note of R-record-true's, or None with none."""
    if not out:
        return None
    import rulebook

    return rulebook.told("R-record-true", " ".join(out))


def _shell(e: Event) -> str:
    import tool_call

    return tool_call.shell(tool_call.command(e))
