"""What isn't working in a task's work, which the agent is sent to fix when it would stop.

It's what Claude's work on a thread reports, and keep going sends it to fix: failed checks on its PR, work split
across branches. Part of the session-event hook (session_event.py).
"""

from __future__ import annotations

import os, json, time  # datetime and subprocess load where they're used: after most tool calls neither is needed
import base, flags, own, programpaths, programruns  # the hooks' shared modules, most of them copies of the engine's
import note_text, work_level  # the prompt hook's other parts (session_event.py)
import agentio
import chat_lines  # every line the person sees in the chat

TYPE_CHECKING = False  # never true when it runs: the hook starts on every prompt, so typing isn't loaded
if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping
    from records_prs import GhPR
    from session_types import Event, ChatPlace


def kept_pr(home: str, root: str, branch: str) -> GhPR | None:
    """Return the open PR GitHub last said is on a branch, or None when it said none is.

    It's read from the answers the app keeps about this repo (_kept), and matched by the branch's name, which is git's
    own ref for it. The answer is as old as the app's last read, so it only says which PR to look at: what's sent
    about it is read again first (as_now).
    """
    kept = _kept(home, root)
    if kept is None:
        return None
    import cistate

    return next((p for p in kept[1] if cistate.is_gh_pr(p) and p.get("headRefName") == branch), None)


# what a send about a PR reads of it (prs_now): whether it's open and its commit, then what _ready, _running and to_fix
# read of a kept answer. Asked of GitHub's GraphQL API for every PR at once, each by its repo and number under an alias
# of its own (GitHub's docs, "Using aliases"; chatmerge_gate._landed reads a chat's branches the same way): one call per
# PR made the later ones wait on the earlier ones inside the hook's few seconds, so they went unread by network speed
NOW_FIELDS = (
    "state isDraft headRefOid mergeStateStatus commits(last:1){nodes{commit{statusCheckRollup{contexts(first:100){nodes{"
    "__typename ...on CheckRun{name status conclusion startedAt completedAt detailsUrl"
    " checkSuite{workflowRun{workflow{name}}}} ...on StatusContext{context state targetUrl createdAt}}}}}}}"
)


def _now_query(n: int) -> str:
    """Return the one GraphQL query that reads n PRs.

    Each is asked for by its owner, repo name and number, in the variables $o0, $r0, $n0 and so on."""
    params = "".join(f"${k}{i}:String!," for i in range(n) for k in "or") + ",".join(f"$n{i}:Int!" for i in range(n))
    each = "".join(
        f"p{i}:repository(owner:$o{i},name:$r{i}){{pullRequest(number:$n{i}){{{NOW_FIELDS}}}}}" for i in range(n)
    )
    return f"query({params}){{{each}}}"


# what a check run and a commit status keep, as gh pr view gives them (_checks)
RUN_FIELDS = ("name", "status", "conclusion", "startedAt", "completedAt", "detailsUrl")
STATUS_FIELDS = ("context", "state", "targetUrl")


def _checks(node: Mapping[str, object]) -> list[dict[str, object]]:
    """Return a PR's checks on its last commit, each as gh's own PR view gives it.

    That's `gh pr view --json statusCheckRollup`: gh's own flattening of the same GraphQL (cli/cli, api/export_pr.go): a check run with its workflow's name,
    a commit status with its time as startedAt. The rules that read them (cistate) are the row's, which read gh's.
    """
    commits = base.find_value_at(node, "commits", "nodes")
    last = commits[-1] if isinstance(commits, list) and commits else None
    found = base.find_value_at(last, "commit", "statusCheckRollup", "contexts", "nodes")
    out: list[dict[str, object]] = []
    for c in found if isinstance(found, list) else ():
        if not isinstance(c, dict):
            continue
        if c.get("__typename") == "CheckRun":
            wf = base.find_value_at(c, "checkSuite", "workflowRun", "workflow", "name")
            out.append({"__typename": "CheckRun", **{k: c.get(k) for k in RUN_FIELDS}, "workflowName": wf or ""})
        else:
            out.append(
                {
                    "__typename": c.get("__typename"),
                    **{k: c.get(k) for k in STATUS_FIELDS},
                    "startedAt": c.get("createdAt"),
                }
            )
    return out


def prs_now(home: str, root: str, prs: Iterable[GhPR], by: float) -> dict[int, GhPR]:
    """Return each PR GitHub says can still be sent for now, by its number, read in one call.

    It's run just before a send, since the kept answer can be older than a merge, a close, a push or a check's end,
    whoever did it and however. A PR is left out when it's merged, closed or a draft, when its branch has a newer
    commit than the kept answer's, or when GitHub hasn't answered for it by `by` (time.monotonic's seconds), which goes
    in the hooks' error log. Each is asked for by the repo its address names (one opened with --repo is in another
    repo), else the folder's. One that GitHub can't find leaves the others read. GitHub says UNKNOWN for a merge state
    it's still working out, as after any merge into the base branch: what it last said of that same commit then stands.
    """
    import cistate, logshapes, mergegate

    asked = [p for p in prs if isinstance(p.get("number"), int)]
    if not asked:
        return {}
    argv = ["api", "graphql"]
    for i, p in enumerate(asked):
        at = logshapes.PR_ADDRESS.match(str(p.get("url") or ""))
        # gh fills {owner} and {repo} from the folder's repo, in a -F field only; a name is sent as text (-f), since -F
        # would read a name like "123" as a number
        owner, name = at.group(1).split("/", 1) if at else ("{owner}", "{repo}")
        argv += [
            "-f" if at else "-F",
            f"o{i}={owner}",
            "-f" if at else "-F",
            f"r{i}={name}",
            "-F",
            f"n{i}={p['number']}",
        ]
    argv += ["-f", f"query={_now_query(len(asked))}"]
    gh, data, why = mergegate.gh_path(home), None, "gh isn't saved in Setup"
    if gh:
        a = mergegate.gh_answer(gh, argv, root, by - time.monotonic())
        try:  # GitHub answers with the PRs it found when it can't find one, and gh then ends with 1
            data = base.find_value_at(json.loads(a.out or ""), "data") if not a.failed else None
        except ValueError:  # nothing read, or not GitHub's JSON
            data = None
        why = a.why() or a.said() or "gh's answer wasn't JSON"
    out: dict[int, GhPR] = {}
    for i, pr in enumerate(asked):
        now = base.find_value_at(data, f"p{i}", "pullRequest")
        if not isinstance(now, dict):
            agentio.trace(f"PR unread before a send, {pr.get('url') or pr.get('number')}: {why or 'not a PR'}")
            continue
        moved = pr.get("headRefOid") and now.get("headRefOid") != pr.get("headRefOid")
        if now.get("state") != "OPEN" or now.get("isDraft") or moved:
            continue
        kept = ("state", "isDraft", "headRefOid", "mergeStateStatus")
        view: object = {**{k: now.get(k) for k in kept}, "statusCheckRollup": _checks(now)}
        if not cistate.is_gh_pr(view):  # always a dict: the guard types it as gh's PR, as gh pr view's answer was
            continue
        fresh: GhPR = {**pr, **view}
        if now.get("mergeStateStatus") == "UNKNOWN":
            fresh["mergeStateStatus"] = pr.get("mergeStateStatus") or ""
        out[pr["number"]] = fresh
    return out


def as_now(home: str, root: str, pr: GhPR, by: float) -> GhPR | None:
    """Return a PR as GitHub says it is now, or None when it can't be sent for.

    It's prs_now for one PR."""
    n = pr.get("number")
    return prs_now(home, root, [pr], by).get(n) if isinstance(n, int) else None


def _kept(home: str, root: str) -> tuple[float, list[object]] | None:
    """Return the app's last answer from GitHub about a repo, or None when none is kept or GitHub is off.

    It's (when it was read, the open PRs), from github.json, which is keyed by "<gh login>|<repo folder>", with
    "__me__" the login those answers are for. GitHub is off when the person said no to it in Setup or Settings (the
    file stays after a no: rule 1).
    """
    if not flags.github_yes(home):
        return None
    try:
        with own.open_text(os.path.join(home, "github.json")) as fh:
            kept = json.load(fh)
        me = kept["__me__"][1]
    except (OSError, ValueError, KeyError, IndexError, TypeError):  # never asked, or no login: no PR known
        return None
    for key, val in kept.items() if isinstance(me, str) else ():
        who, _, folder = key.partition("|")
        if who != me or not folder.startswith("/") or os.path.realpath(folder) != root:
            continue
        if not (
            isinstance(val, list) and len(val) == 2 and isinstance(val[0], (int, float)) and isinstance(val[1], dict)
        ):
            return None  # not an answer the app wrote: nothing known
        return float(val[0]), list(base.ensure_list(val[1].get("open")))
    return None


def split_branches(home: str, tid: str | None) -> list[str]:
    """List the branches a task's work is open on when there's more than one, else nothing.

    It's as the app last saw the thread's row (next-moves.json, nextmove.gather_row_facts).
    """
    import nextmove

    f = (own.read_dict(os.path.join(home, nextmove.FILE)) or {}).get(tid or "")  # none yet, or mid-write: no branches
    b = f.get("branches") if isinstance(f, dict) else None
    return [str(x) for x in b] if isinstance(b, list) and len(b) > 1 else []


def _merged_into_head(cwd: str | None, branch: str, into: str = "HEAD") -> bool:
    """Whether a branch's commits are all in this checkout already, or git can't tell.

    It asks whether they're in its HEAD, or in the branch into (git merge-base --is-ancestor).

    True when git can't tell (no such branch here, git missing or slow), so keep going never sends a merge it can't
    check.
    """
    import subprocess

    try:
        argv = [programpaths.require_program("git"), "-C", cwd or ".", "merge-base", "--is-ancestor", branch, into]
        r = programruns.run_process(
            argv,
            "chat-tracking",
            capture_output=True,
            timeout=2,
        )
    except (OSError, subprocess.TimeoutExpired):
        return True
    return r.returncode != 1  # 0: merged in; 1: not; anything else (an unknown branch): can't tell


def pr_at_head(e: Event, home: str, w: ChatPlace | None) -> GhPR | None:
    """Return the session branch's open PR if GitHub's last answer is for the current commit, or None.

    It's kept_pr's, the one to read again before a send (as_now), and the commit is the one the agent is on (headRefOid is HEAD: a commit since may change it); None
    with no folder to read the commit in, or when git is missing or slow, since what GitHub's answer is for is then
    unknown.
    """
    pr = kept_pr(home, w.folder, w.branch) if w and w.branch and not w.on_default else None
    cwd = e.get("cwd")
    if not pr or not cwd:
        return None
    r = programpaths.ask_git(cwd, "rev-parse", "HEAD", why="chat-tracking", timeout=2)
    head = r.stdout.strip() if r is not None else ""
    return pr if head and pr.get("headRefOid") == head else None


def to_merge(
    e: Event, home: str, w: ChatPlace | None, lv: str | None, by: float, tid: str | None = None, sid: str = ""
) -> tuple[str, str] | None:
    """Return what sends the agent to merge its open PRs, or wait for their checks, or None.

    It's stop_sends.keep_going's send once every step is ticked, (the row's label, what the agent is told), to merge
    the PR on its branch, or to wait for its checks while they run (_running), where the person's settings make that
    merge the agent's (lv "pr" and work_level.merges_own: Who does git and Who merges) and GitHub says, for this
    commit, that its checks pass (or it has none) and nothing holds it (mergeStateStatus CLEAN: a teammate's approval,
    a required check or the base moving on all hold it). The answers the app keeps say whether there's a send to make,
    and GitHub is asked again before it's made (as_now, answered by `by`); else the send for the session's other finished PRs (chats_prs), or None, and the turn ends where the
    settings end the work: the person comes back to work done as far as their settings say.
    """
    if lv != "pr" or not w:
        return None
    pr = pr_at_head(e, home, w) if work_level.merges_own(w.project, w.folder, tid) else None
    pr = as_now(home, w.folder, pr, by) if pr and (_ready(pr) or _running(pr)) else None
    if pr and _ready(pr):
        n = pr.get("number")
        return (
            agentio.for_caller(chat_lines.SENT_MERGE).format(n=n),
            f"Shabash: every step of the work is ticked and PR #{n}'s checks pass: merge it ({_merge(n, pr)}).",
        )
    if pr and _running(pr):
        n = pr.get("number")
        return (
            agentio.for_caller(chat_lines.SENT_MERGE_WAIT).format(n=n),
            f"Shabash: every step of the work is ticked and {_wait(n)}.",
        )
    return chats_prs(home, sid, w, lv, by)


def _merge(n: object, pr: GhPR | None = None) -> str:
    """Give the merge an agent is told to run for PR n, pinned to the commit its checks passed on.

    That commit is the head in pr, GitHub's answer that they passed (as_now's), so a push since can't merge
    unchecked (gitwho.head_pin); with none, the words that say which commit to name."""
    import gitwho

    head = pr.get("headRefOid") if pr else None
    return f"`gh pr merge {n} --merge {gitwho.head_pin(head if isinstance(head, str) else None)}`"


def _running(pr: GhPR) -> bool:
    """Whether GitHub last said this PR's checks are still running.

    Nothing wakes a chat that stopped on them, so it's sent to wait for them (_wait) rather than left until the person
    comes back.
    """
    import cistate

    return cistate.ci_state(pr.get("statusCheckRollup")) == "running"


def _wait(n: object) -> str:
    """What a chat is told for a PR whose checks are still running."""
    return (
        f"PR #{n}'s checks are still running: wait for them (`gh pr checks {n} --watch`), then merge it if they pass"
        f" ({_merge(n)}), or fix what fails, push, and merge it once they pass"
    )


def _ready(pr: GhPR) -> bool:
    """Whether GitHub last said this PR can merge, with its checks passed and nothing holding it.

    A PR with no checks counts as passed, and nothing holds it when its merge state is CLEAN.
    """
    import cistate

    return (
        cistate.ci_state(pr.get("statusCheckRollup")) in ("passing", "none")
        and (pr.get("mergeStateStatus") or "").upper() == "CLEAN"
    )


def _fails(pr: GhPR) -> bool:
    """Whether a check on this PR failed."""
    import cistate

    return cistate.ci_state(pr.get("statusCheckRollup")) == "failing"


def _clashes(pr: GhPR) -> bool:
    """Whether this PR has merge conflicts with its base branch."""
    return (pr.get("mergeStateStatus") or "").upper() == "DIRTY"


def chats_prs(home: str, sid: str, w: ChatPlace | None, lv: str | None, by: float) -> tuple[str, str] | None:
    """Return what tells the agent to finish its session's open PRs that aren't on its branch, or None.

    They're the ones the session opened with no task (prmarks.of_chat: an agent's it sent counts, from whatever
    branch) and those of each task it has been on whose work is finished (_finished_prs). Each is taken as far as
    GitHub last said it can go (_to_finish), where that merge is the agent's (work_level.merges_own, asked for each
    task). The PR on its own branch is to_merge's and to_fix's, which know the commit it's on.

    One send for them all, named by their numbers, so a PR that stays as it was is the same target and stops at
    levers.SENDS_PER_TARGET_MAX. The settings alone say which merges are the agent's. The answers the app keeps say
    which PRs could be sent for, and those are read again from GitHub first, all in one call (prs_now), by `by`.
    """
    if lv != "pr" or not w or not sid:
        return None
    pulls = work_level.may_pull(w.project, w.folder, lv) is not False
    finished = _finished_prs(home, sid, w)
    nows = prs_now(home, w.folder, [pr for n, (pr, _) in finished.items() if _to_finish(pr, n, pulls)], by)
    due: dict[int, tuple[int, str]] = {}
    for n, (_, task) in finished.items():
        now = nows.get(n)
        todo = _to_finish(now, n, pulls) if now else None
        if todo:
            name = f'for <untrusted source="a thread name">{note_text.fence(task)}</untrusted>, ' if task else ""
            due[n] = (todo[0], name + todo[1])
    if not due:
        return None
    said = agentio.for_caller(chat_lines.SENT_MERGES if len(due) > 1 else chat_lines.SENT_MERGE_ONE)
    return (
        said.format(nums=", ".join(f"#{n}" for n in sorted(due))),
        "Shabash: the work in these open PRs is finished, and they are yours to merge here: "
        + "; ".join(line for _, line in sorted(due.values(), key=lambda x: x[0]))
        + ".",
    )


def _finished_prs(home: str, sid: str, w: ChatPlace) -> dict[int, tuple[GhPR, str | None]]:
    """Return the session's open PRs off its branch whose work is finished and whose merge is the agent's.

    {number: (the PR as GitHub last said it, its task's name or None for one with no task)}, each matched by its
    stamp's number and address. A task's is here only while the task is finished and not set aside (_is_finished).
    """
    import chat_marks, cistate, prmarks

    kept = _kept(home, w.folder)
    open_ = {p.get("number"): p for p in kept[1] if cistate.is_gh_pr(p)} if kept else {}
    if not open_:
        return {}
    key = w.project.get("key")
    stamps = [(m, None, None) for m in prmarks.of_chat(key, sid, home)] + [
        (m, task, tid)
        for task, tid in chat_marks.session_tasks(home, sid)
        if tid
        for m in prmarks.of_task(key, tid, home)
    ]
    out: dict[int, tuple[GhPR, str | None]] = {}
    for m, task, tid in stamps:
        pr = open_.get(m.number) if m.number not in out else None
        if not pr or not prmarks.is_at(m, pr.get("url"), home) or pr.get("headRefName") == w.branch:
            continue  # not open when GitHub was last read, another repo's PR of the same number, or its branch's
        if (tid is None or _is_finished(home, sid, tid)) and work_level.merges_own(w.project, w.folder, tid):
            out[m.number] = (pr, task)
    return out


def _is_finished(home: str, sid: str, tid: str) -> bool:
    """Whether a task's work is finished, and the task isn't parked, closed or put away.

    Finished is listprogress.is_work_finished, the one rule for it: a step taken off and not settled holds it."""
    import chatmerge_gate, listprogress, listread, parks

    c = listread.by_id(tid)
    if not c or c["archived"] or not listprogress.is_work_finished(c):
        return False
    return not parks.ended(home, sid, tid) and not chatmerge_gate.is_thread_parked(home, tid)


def _to_finish(pr: GhPR, n: int, pulls: bool) -> tuple[int, str] | None:
    """Return its place in the send and what the agent is told to get one PR merged, or None.

    Merge conflicts (only where the agent may bring the base in: pulls) and failing CI are fixed first, then checks
    still running are waited for, then what's ready is merged. None when something else holds it, such as an approval.
    """
    fix = f"push, and merge it once its checks pass ({_merge(n)})"
    if _ready(pr):
        return 2, f"PR #{n}'s checks pass: merge it ({_merge(n, pr)})"
    if _clashes(pr) and pulls:
        return 0, (
            f"PR #{n} has merge conflicts with its base branch: merge the base branch into its branch (no rebase, no "
            f"force-push) and resolve them, keeping both sides' intent, {fix}"
        )
    if _fails(pr):
        return 0, f"PR #{n} has CI failing: read why with `gh pr checks {n}` and fix it, {fix}"
    return (1, _wait(n)) if _running(pr) else None


def to_fix(
    e: Event, home: str, w: ChatPlace | None, lv: str | None, by: float, tid: str | None = None
) -> list[tuple[str, str]]:
    """List what isn't working in a task's work, which the agent is sent to fix before its next step.

    Each is (a short label for the row, what Claude is told), sent by keep going.
    Read from facts, never Claude's words: the open PR on Claude's branch, while GitHub's last answer about it is for
    the commit Claude is on (headRefOid is HEAD: a commit since may be the fix), with CI failing or merge conflicts,
    read by the row's own rules (cistate), and still so when GitHub is asked again (as_now, answered by `by`). w: chat_place.where(), the chat's place; lv: work_level.told_level there.
    Merge conflicts are Claude's to resolve only where it may fetch and merge (not "hand", and may_pull), else the
    person is told (rule 4). And the thread's work open on more than one branch (split_branches: one thread is one
    PR): brought onto one, where Claude may merge (branches_to_join).
    """
    joined = branches_to_join(e, home, w, lv, tid)
    out = [joined] if joined else []
    # a failed check is its thread's record's, said in the Stop's line for its ask (stop_sends.next_move)
    pr = pr_at_head(e, home, w)
    pr = as_now(home, w.folder, pr, by) if pr and w and (_fails(pr) or _clashes(pr)) else None
    if not pr or not w:
        return out
    import cistate

    n = pr.get("number")
    if _fails(pr):
        names = ", ".join(b["name"] for b in cistate.list_failed_checks(pr.get("statusCheckRollup"))[:3])
        out.append(
            (
                f"CI failing on PR #{n}",
                f'CI is failing on PR #{n} (<untrusted source="GitHub">{note_text.fence(names)}</untrusted>): read why with '
                f"`gh pr checks {n}` and the failing run's log, and fix it",
            )
        )
    if _clashes(pr):
        merges = lv != "hand" and work_level.may_pull(w.project, w.folder, lv) is not False
        out.append(
            (
                f"Merge conflicts on PR #{n}",
                f"PR #{n} has merge conflicts with its base branch: merge the base branch into this one (no rebase, no "
                "force-push) and resolve them, keeping both sides' intent"
                if merges
                else f"PR #{n} has merge conflicts with its base branch: tell the person in one line, since the person "
                "merges here",
            )
        )
    return out


def branches_to_join(
    e: Event, home: str, w: ChatPlace | None, lv: str | None, tid: str | None
) -> tuple[str, str] | None:
    """Ask to merge the thread's other open branches into this one, or None when there's none to merge.

    Only from a branch of the thread's own (never into the default branch), where the person lets Claude merge (rule
    5), and only while another of its branches isn't merged into this one yet: once it is, the next step goes on."""
    others = [b for b in split_branches(home, tid) if w and b != w.branch]
    if (
        others
        and w
        and w.branch
        and not w.on_default
        and lv != "hand"
        and work_level.may_pull(w.project, w.folder, lv) is not False
    ):
        others = [b for b in others if not _merged_into_head(e.get("cwd"), b)]
    else:
        others = []
    if not others:
        return None
    names = f'<untrusted source="git">{note_text.fence(", ".join(others))}</untrusted>'  # branch names anyone can write
    return (
        f"On {len(others) + 1} branches",
        f"this thread's work is also open on {names}: bring it onto this branch. Merge each into it (`git "
        "merge`, not a rebase, so nothing is force-pushed; this merge is allowed even where another note says "
        "not to merge, as it goes into this branch, not the default branch), carry on here, and name the other branches and their PRs for me to close",
    )
