"""What isn't working in a task's work, which the agent is sent to fix when it would stop.

It's what Claude's work on a thread reports, and keep going sends it to fix: failed checks on its PR, work split
across branches. Part of the session-event hook (session_event.py).
"""

from __future__ import annotations

import os, json  # datetime and subprocess load where they're used: after most tool calls neither is needed
import base, flags, kinds, levers, own, reads, gitplace, programpaths, programruns  # the hooks' shared modules, most of them copies of the engine's
import note_text, work_level  # the prompt hook's other parts (session_event.py)
import agentio
import chat_lines  # every line the person sees in the chat

TYPE_CHECKING = False  # never true when it runs: the hook starts on every prompt, so typing isn't loaded
if TYPE_CHECKING:
    from records_carried import GhPR
    from session_types import Event, ChatPlace


def kept_pr(home: str, root: str, branch: str) -> GhPR | None:
    """Return the open PR GitHub last said is on a branch, or None when that answer isn't fresh.

    It's read from the answers the app keeps about this repo (_kept), while that answer is fresh (_fresh), and matched
    by the branch's name, which is git's own ref for it. None, too, with no open PR on it or no answer kept.

    Nothing is asked of GitHub here.
    """
    kept = _kept(home, root)
    if kept is None or not _fresh(home, root, branch, kept[0]):
        return None
    import cistate

    return next((p for p in kept[1] if cistate.is_gh_pr(p) and p.get("headRefName") == branch), None)


def kept_number(home: str, root: str, n: int) -> GhPR | None:
    """Return the open PR with a number as GitHub last said it, or None when it isn't known to be open.

    It's PR number n of this repo in the answer the app keeps (_kept), while that answer is fresh for its branch
    (_fresh).
    """
    kept = _kept(home, root)
    if kept is None:
        return None
    import cistate

    pr = next((p for p in kept[1] if cistate.is_gh_pr(p) and p.get("number") == n), None)
    head = base.maybe_text(pr.get("headRefName")) if pr else None
    return pr if pr and head and _fresh(home, root, head, kept[0]) else None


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


def _fresh(home: str, root: str, branch: str, at: float) -> bool:
    """Whether GitHub's answer is recent enough to be about the branch as it is now.

    The answer was read at `at`. It is when it was read after the branch's last push (Claude's, last_push, or anyone's
    from this checkout, by hand too: origin_updated; the app reads GitHub when something happens, so its answer at a
    Stop is often minutes old, and one read after the push is about what was pushed), else only while it's younger
    than levers.GITHUB_FRESH_SECONDS (a check re-run since may have passed).
    """
    import time

    pushes = [t for t in (last_push(home, root), origin_updated(root, branch)) if t is not None]
    after_push = bool(pushes) and at >= max(pushes)  # not a guess: the newest push is the fact asked for
    return after_push or time.time() - at <= levers.GITHUB_FRESH_SECONDS


def origin_updated(root: str, branch: str) -> float | None:
    """Return when git last moved this checkout's copy of a branch on GitHub, or None with no record of it.

    It's origin's copy of the branch, moved by a push from here, by Claude or by hand, or a fetch that brought it,
    from its reflog's last line (logs/refs/remotes/origin/<branch>, git's own file), as seconds since 1970; None when
    git keeps no such record.
    """
    ok = gitplace.ref_name_ok(branch) and flags.is_folder_ticked(root, "chat-tracking")
    place = gitplace.find_checkout(root, "chat-tracking") if ok else None
    if not place:
        return None
    try:
        with reads.at(place.common_dir, "chat-tracking").open_text(
            os.path.join("logs", "refs", "remotes", "origin", branch)
        ) as fh:
            lines = [x for x in fh.read().splitlines() if x.strip()]
        # "<old> <new> <name> <email> <seconds> <zone>\t<message>": the newest update is the last line
        return float(lines[-1].split("\t", 1)[0].split()[-2]) if lines else None
    except (
        OSError,
        ValueError,
        IndexError,
    ):  # no reflog for it (never pushed or fetched here), or a line git didn't write
        return None


def last_push(home: str, root: str) -> float | None:
    """Return when the agent last pushed or opened a PR in this repo, or None when none is on record.

    It's read from Claude's Pushed lines in events.jsonl whose folders are in root, in the log's last 300 KB, and
    given as seconds since 1970.
    """
    import datetime

    try:
        with own.open_bytes(os.path.join(home, "events.jsonl")) as fh:
            fh.seek(0, 2)
            fh.seek(max(0, fh.tell() - 300_000))
            lines = fh.read().decode("utf-8", "replace").splitlines()
    except OSError:  # no events yet: no push on record
        return None
    top = os.path.realpath(root)
    for line in reversed(lines):  # not a guess: the newest push is the fact asked for (lines are in the order written)
        if '"Pushed"' not in line:
            continue
        try:
            e = json.loads(line)
            folders = [os.path.realpath(f) for f in e.get("folders") or [] if isinstance(f, str)]
            if kinds.logged_event(e) == "Pushed" and any(f == top or f.startswith(top + os.sep) for f in folders):
                return datetime.datetime.fromisoformat(e["at"]).timestamp()
        except (ValueError, KeyError, TypeError, AttributeError):
            continue  # a line cut by the window or half-written: the one before says it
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

    It's kept_pr's, and the commit is the one the agent is on (headRefOid is HEAD: a commit since may change it); None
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
    e: Event, home: str, w: ChatPlace | None, lv: str | None, tid: str | None = None, sid: str = ""
) -> tuple[str, str] | None:
    """Return what sends the agent to merge its open PRs, or wait for their checks, or None.

    It's stop_sends.keep_going's send once every step is ticked, (the row's label, what the agent is told), to merge
    the PR on its branch, or to wait for its checks while they run (_running), where the person's settings make that
    merge the agent's (lv "pr" and work_level.merges_own: Who does git and Who merges) and GitHub last said, for this
    commit, that its checks pass (or it has none) and nothing holds it (mergeStateStatus CLEAN: a teammate's approval,
    a required check or the base moving on all hold it). Read from the answers the app keeps, never a new ask of
    GitHub; else the send for the session's other finished PRs (chats_prs), or None, and the turn ends where the
    settings end the work: the person comes back to work done as far as their settings say.
    """
    if lv != "pr" or not w:
        return None
    pr = pr_at_head(e, home, w) if work_level.merges_own(w.project, w.folder, tid) else None
    if pr and _ready(pr):
        n = pr.get("number")
        return (
            agentio.for_caller(chat_lines.SENT_MERGE).format(n=n),
            f"Shabash: every step of the work is ticked and PR #{n}'s checks pass: merge it (`gh pr merge {n} --merge`).",
        )
    if pr and _running(pr):
        n = pr.get("number")
        return (
            agentio.for_caller(chat_lines.SENT_MERGE_WAIT).format(n=n),
            f"Shabash: every step of the work is ticked and {_wait(n)}.",
        )
    return chats_prs(home, sid, w, lv)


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
        f" (`gh pr merge {n} --merge`), or fix what fails, push, and merge it once they pass"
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


def chats_prs(home: str, sid: str, w: ChatPlace | None, lv: str | None) -> tuple[str, str] | None:
    """Return what tells the agent to finish its session's open PRs that aren't on its branch, or None.

    They're the ones the session opened with no task (prmarks.of_chat: an agent's it sent counts, from whatever
    branch) and those of each task it has been on whose work is finished (_finished_prs). Each is taken as far as
    GitHub last said it can go (_to_finish), where that merge is the agent's (work_level.merges_own, asked for each
    task). The PR on its own branch is to_merge's and to_fix's, which know the commit it's on.

    One send for them all, named by their numbers, so a PR that stays as it was is the same target and stops at
    levers.SENDS_PER_TARGET_MAX. The settings alone say which merges are the agent's. Read from the answers the app
    keeps.
    """
    if lv != "pr" or not w or not sid:
        return None
    pulls = work_level.may_pull(w.project, w.folder, lv) is not False
    due: dict[int, tuple[int, str]] = {}
    for n, (pr, task) in _finished_prs(home, sid, w).items():
        todo = _to_finish(pr, n, pulls)
        if todo:
            name = f'for <untrusted source="a task name">{note_text.fence(task)}</untrusted>, ' if task else ""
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
    import chat_marks, prmarks

    kept = _kept(home, w.folder)
    open_ = {p.get("number") for p in kept[1] if isinstance(p, dict)} if kept else set()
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
        pr = kept_number(home, w.folder, m.number) if m.number in open_ and m.number not in out else None
        if not pr or not prmarks.is_at(m, pr.get("url")) or pr.get("headRefName") == w.branch:
            continue  # merged, closed, not known as it is now, another repo's PR of the same number, or its branch's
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
    import cistate

    merge = f"`gh pr merge {n} --merge`"
    fix = f"push, and merge it once its checks pass ({merge})"
    if _ready(pr):
        return 2, f"PR #{n}'s checks pass: merge it ({merge})"
    if (pr.get("mergeStateStatus") or "").upper() == "DIRTY" and pulls:
        return 0, (
            f"PR #{n} has merge conflicts with its base branch: merge the base branch into its branch (no rebase, no "
            f"force-push) and resolve them, keeping both sides' intent, {fix}"
        )
    if cistate.ci_state(pr.get("statusCheckRollup")) == "failing":
        return 0, f"PR #{n} has CI failing: read why with `gh pr checks {n}` and fix it, {fix}"
    return (1, _wait(n)) if _running(pr) else None


def to_fix(e: Event, home: str, w: ChatPlace | None, lv: str | None, tid: str | None = None) -> list[tuple[str, str]]:
    """List what isn't working in a task's work, which the agent is sent to fix before its next step.

    Each is (a short label for the row, what Claude is told), sent by keep going.
    Read from facts, never Claude's words: the open PR on Claude's branch, while GitHub's last answer about it is for
    the commit Claude is on (headRefOid is HEAD: a commit since may be the fix), with CI failing or merge conflicts,
    read by the row's own rules (cistate). w: chat_place.where(), the chat's place; lv: work_level.told_level there.
    Merge conflicts are Claude's to resolve only where it may fetch and merge (not "hand", and may_pull), else the
    person is told (rule 4). And the thread's work open on more than one branch (split_branches: one thread is one
    PR): brought onto one, where Claude may merge (branches_to_join).
    """
    joined = branches_to_join(e, home, w, lv, tid)
    out = [joined] if joined else []
    # a failed check is its thread's record's, said in the Stop's line for its ask (stop_sends.next_move)
    pr = pr_at_head(e, home, w)
    if not pr or not w:
        return out
    import cistate

    n = pr.get("number")
    if cistate.ci_state(pr.get("statusCheckRollup")) == "failing":
        names = ", ".join(b["name"] for b in cistate.list_failed_checks(pr.get("statusCheckRollup"))[:3])
        out.append(
            (
                f"CI failing on PR #{n}",
                f'CI is failing on PR #{n} (<untrusted source="GitHub">{note_text.fence(names)}</untrusted>): read why with '
                f"`gh pr checks {n}` and the failing run's log, and fix it",
            )
        )
    if (pr.get("mergeStateStatus") or "").upper() == "DIRTY":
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
