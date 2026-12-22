"""Work out the state of each check in a task's record.

It reads the check's results, the task's commits and its PR's CI jobs.
"""

from __future__ import annotations

import os
import callwords, kinds, recordlines, logshapes

TYPE_CHECKING = False  # true only for a type checker: the imports below are for hints, and typing isn't loaded
if TYPE_CHECKING:
    from typing import Mapping, Optional
    import records_task


def list_checks(
    log: recordlines.TaskLines,
    by_ask: Mapping[str, list[tuple[int, str]]],
    kept: list[records_task.Commit],
    files: Optional[records_task.Files],
    heads: records_task.Heads,
    ancestry: records_task.Ancestry,
) -> tuple[list[records_task.Check], dict[str, list[records_task.Check]]]:
    """Return the thread's checks, each with its state, and each ask's checks that hold it.

    Only the agent's checks that no decision closed hold an ask. A moved check keeps its day, and what went wrong
    while its result is still the move's.
    """
    checks: list[records_task.Check] = []
    held: dict[str, list[records_task.Check]] = {}
    for cid in recordlines.sort_by_id({*log.checks, *log.moved_checks}):
        stands = log.results.get(cid)
        c: logshapes.PlanCheck | logshapes.MovedCheck = log.checks.get(cid) or log.moved_checks[cid]
        # a commit the check ran on changed nothing since, though its line came later: a claim's does (claims)
        ran_on = stands[-1][1].get("sha") if stands else None
        its = by_ask.get(c.get("ask") or "", [])
        changed = max((at for at, sha in its if not ran_on or sha != ran_on), default=0)
        changed = max(changed, log.unfinished.get(c.get("ask") or "") or 0)  # a result from before it was started again
        check = _check(c, stands or [], cid in log.closed, changed, log.makers)
        if files is not None:
            _by_commits(check, kept, files)
        _by_ci(check, heads, log.pr_url, kept, ancestry)
        was = log.moved_checks.get(cid)
        if was:
            check["until"] = was.get("until")
            moved_fail = log.moved and stands and stands[-1][1]["n"] == log.moved["n"] and check["state"] == "failed"
            check["problem"] = was.get("problem") if moved_fail else None
        checks.append(check)
        if check["whose"] == "agent" and check["state"] != "closed" and check["ask"]:
            held.setdefault(check["ask"], []).append(check)
    return checks, held


def _check(
    c: logshapes.PlanCheck | logshapes.MovedCheck,
    stands: list[tuple[int, logshapes.Event]],
    closed: bool,
    changed: int,
    makers: Mapping[int, str],
) -> records_task.Check:
    """Build a saved check's record, with its state worked out from its results that stand.

    Each result is its place in the log and its line, the last the check's own.

    Changed: the place of the line that last changed its ask's commits, 0 for none. makers: who made each result, by
    its line's `n`, for a carried result's run. Flaky when, on the commit its last result ran on, a pass and a fail
    both stand, each run with no uncommitted changes, so both ran on that commit's files alone; its state is still its
    last result's, since what changed between the two may be outside git (a program installed, a server started). A
    run with changes ran on other files, and a fail keeps no record of which (check_runs), so it is never compared; a
    result on another commit is another test.
    """
    at, r = stands[-1] if stands else (0, None)
    carried = r.get("carried_from") if r else None
    passed = r.get("passed") if r else None
    stale = r is not None and (at < changed or (passed is True and r.get("dirty", False)))
    sha = r.get("sha") if r else None
    clean = {e.get("passed") for _, e in stands if sha and e.get("sha") == sha and not e.get("dirty")}
    flaky = clean == {True, False}
    state: kinds.CheckState = (
        "closed" if closed else "todo" if r is None else "rerun" if stale else "passed" if passed else "failed"
    )
    # a moved check has no way or run, nor a plan's from before they were asked: an agent's reads as a command, none said
    agents = c["whose"] == "agent"
    way = WAYS.get(callwords.read_said(c.get("way")), "command")
    run = c.get("run")
    return {
        "id": c["id"],
        "ask": c.get("ask"),
        "text": c["text"],
        "whose": c["whose"],
        "way": way if agents else None,
        "run": run if agents and isinstance(run, str) and run else None,
        "plain": c.get("plain") is True,
        "state": state,
        "passed": passed,
        "stale": stale,
        "flaky": flaky,
        "changed": False,
        "jobs": None,
        "url": None,
        "by": (makers.get(carried, r["by"]) if carried is not None else r["by"]) if r else None,
        "sha": r.get("sha") if r else None,
        "dirty": r.get("dirty", False) if r else False,
        "files": r.get("files", []) if r else [],
        "carried_from": carried,
        "n": r["n"] if r else None,
        "at": r["at"] if r else None,
        "agent": r.get("agent") if r else None,
        "problem": None,
        "until": None,
    }


def run_file(run: Optional[str]) -> Optional[str]:
    """Return the file a check's run names, from the repo's top, or None when it names none.

    It's a test ID's (tests/test_x.py::test_y) or a bare path's; None for a CI job's name or a command (words with a
    space, or no file extension).
    """

    f = (run or "").partition("::")[0]
    return os.path.normpath(f) if f and not any(ch.isspace() for ch in run or "") and os.path.splitext(f)[1] else None


def _by_commits(check: records_task.Check, commits: list[records_task.Commit], files: records_task.Files) -> None:
    """Fail a check whose test file the task's commits deleted, and mark one whose file they changed.

    It's failed when the last of the thread's own commits (not one brought in) that touched its run's file deleted it,
    and marked changed when one changed it; a commit whose files can't be read says nothing.
    """
    f = run_file(check["run"])
    if f is None:
        return
    said = [got[f] for got in (files(c["sha"]) for c in commits if not c["brought"]) if got and f in got]
    if said and said[-1] == "D" and check["state"] != "closed":
        check["state"], check["passed"], check["stale"] = "failed", False, False  # its last result no longer stands
    check["changed"] = bool(said) and said[-1] != "D"


def _by_ci(
    check: records_task.Check,
    heads: records_task.Heads,
    url: Optional[str],
    commits: list[records_task.Commit],
    ancestry: records_task.Ancestry,
) -> None:
    """Set a CI check's result from the jobs on its PR's head commit.

    The head and its jobs are heads' (cistate.read_job_states), matched by the job's name as GitHub reports it.

    Passed or failed, and rerun when the thread's last commit isn't in the head (_current), so the result is older
    than its work; left as it was when git can't tell. A name the head's whole answer doesn't report (ci_jobs) leaves
    the check as it was and lists the names it does (jobs), so the agent can fix its run (its plan's line:
    not_reported). A result keeps its job's page (url), so the Work tab links to it. No PR read: nothing.
    """
    got = (
        heads(url) if url and WAYS.get(callwords.read_said(check["way"])) == "ci" else None
    )  # the way as its closed set reads
    if got is None or check["state"] == "closed":
        return
    head, jobs, links = got
    word, known = jobs.get(check["run"] or ""), ci_jobs(got, commits, ancestry)
    check["jobs"] = known if word is None else None
    current = _current(head, commits, ancestry)
    if word not in ("passing", "failing") or current is None:
        return
    passed = word == "passing"
    state: kinds.CheckState = "passed" if current and passed else "failed" if current else "rerun"
    check.update({"state": state, "passed": passed, "stale": not current, "flaky": False, "sha": head, "dirty": False})
    check["url"] = links.get(check["run"] or "")
    check.update({"files": [], "by": None, "carried_from": None, "n": None, "at": None, "agent": None})


def _current(head: str, commits: list[records_task.Commit], ancestry: records_task.Ancestry) -> Optional[bool]:
    """Whether a result on a PR's head counts for the task's work now, or None when git can't tell.

    It does when the thread's last logged commit is the head or in it (ancestry, by ID), so a merge of main or a
    rebase onto it the log never saw still counts. True with no commit logged.
    """
    return True if not commits or commits[-1]["sha"] == head else ancestry(commits[-1]["sha"], head)


def ci_jobs(
    got: Optional[tuple[str, Mapping[str, str], Mapping[str, str]]],
    commits: list[records_task.Commit],
    ancestry: records_task.Ancestry,
) -> Optional[list[str]]:
    """List the job names a CI check may use, or None while a later job could still be the one named.

    They're the ones its PR's head reports (got: heads'), when that answer is whole, no job still queued, running or
    waiting to report (UNFINISHED), and is for the thread's current work (_current).

    The record (_by_ci) and save_plan (planrefusals._check_way) both decide by it, so a name one lets through the other never
    refuses.
    """
    if got is None or _current(got[0], commits, ancestry) is not True:
        return None
    return None if set(got[1].values()) & UNFINISHED else sorted(got[1]) or None


UNFINISHED = frozenset({"running", "waiting"})  # cistate.ci_state's words for a job not yet passed or failed


def not_reported(check: records_task.Check) -> Optional[str]:
    """Write the line for a CI check whose job its PR doesn't report, or return None when it needs none.

    The line goes in the check's plan and in save_plan's answer, with the names the PR's head does report, so the
    agent can fix its run.
    """
    return f"Not reported by CI; it reports: {', '.join(check['jobs'])}" if check["jobs"] else None


# an agent's check's way as given, read only when it's one of them (kinds.CHECK_WAYS)
WAYS: dict[str, kinds.CheckWay] = {w: w for w in kinds.CHECK_WAYS}
