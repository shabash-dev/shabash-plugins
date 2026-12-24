"""Work out a task's whole record from its log alone.

The task is a typed thread (docs/THREAD-RECORD.md step 3). Its record is its asks, each with its state, its checks,
each with its last result, its questions and answers, its latest plan and its decisions, worked out from the log's
lines each time and stored nowhere.

A thread is typed from its first `ask` line, or its `moved` one (is_typed), and never changes; every other thread is
read as today, and nothing here is asked about it. A thread from before the record is moved in by one `moved` line
(docs/THREAD-RECORD.md step 6): what its old files said, kept as data, is where fold_events starts it, and each of its
asks goes by the ordinary rules from the first later line that names it. Shabash gives every ID in a typed log
(mint_ids: R an ask, Q a question, C a check, D a decision, K a risk), while the log is the writer's alone, so two
writers never give one ID to two things and nothing is ever matched by its words.

fold_events reads the lines once, in the order they stand in the log, never by a clock and never by a line's own number:
a result counts for its ask when its line comes after the last commit line that names the ask, whatever either says of
the time. A line that was left out (the log's lock held, a full disk) is a result or a commit the record doesn't
have. A missing pass reads as less done. A missing fail, or a commit line missed after a pass, would read as more
done than it is until its line is there: the commit hook writes a commit's missed line at the thread's next event
after the pass, so the ask then reads rerun. Nothing reads a typed thread but through Record: what
each call refuses, the three files, the helper's answers and the Work tab.

Its parts: recordlines gathers what the lines made, recordchecks works out each check, taskcommits asks git what a commit
changed, records_task holds the record's kinds, and callrefusals says what each call to change the task lacks.

The hooks and the receipt carry a copy of all it imports, so they carry a copy of this too
(plugin/hooks/threadrecord.py and plugin/scripts/threadrecord.py, made by mac/build.sh).
"""

from __future__ import annotations

import itertools

import base  # times read as epoch seconds

import kinds  # the closed sets a call's words come from
import logshapes, threadlog  # the log's lines, its typed kinds and what an ID is
import recordlines, taskcommits, recordchecks

TYPE_CHECKING = False  # never true when it runs: the hooks carry this file and load no typing
if TYPE_CHECKING:
    from typing import Iterable, Iterator, Mapping, Optional
    import records_task

    from records_carried import (
        Changed,  # a decision that changed an ask: its ID, words and why
    )


def keeps_thread_open(ask: records_task.Ask) -> bool:
    """Whether an ask keeps its task open.

    It does when it isn't Shabash's own step, and is either dropped and not yet agreed, or neither done nor closed.
    """
    return not ask["own"] and (ask["dropped"] or ask["state"] not in ("done", "closed"))


def _ids(d: Mapping[str, object]) -> Iterator[object]:
    """Every ID a line holds, whatever its kind: its own, and those of its checks, decisions and risks."""
    yield d.get("id")
    for part in ("checks", "decisions", "risks", "asks", "questions"):  # a moved line's asks and questions are lists
        items = d.get(part)
        for item in items if isinstance(items, list) else []:
            if isinstance(item, dict):
                yield item.get("id")


def mint_ids(log: int, letter: str) -> Iterator[str]:
    """Give the next unused IDs of one letter in a task's log, in order.

    The letter is one of logshapes.LETTERS, and they go on from its highest in the open log plus 1.

    next() for each new thing of one line (a plan's checks). The highest is read from every line that holds a record,
    also one this build passes over (a newer build's kind, an ask of a type it doesn't know), so an older build never
    gives an ID a newer one's line holds. Only inside threadlog.append_made's make, where the log is the writer's
    alone until the line is written; an iterator kept past it gives IDs another writer may have. Cost: one read and
    parse of the whole log a call, a typed thread's being tens of lines. Raises ValueError for a letter that names
    nothing.
    """
    if len(letter) != 1 or letter not in logshapes.LETTERS:
        raise ValueError("not an ID's letter")
    top = max(
        (logshapes.parse_number(i, letter) or 0 for d in threadlog.read_open_records(log) for i in _ids(d)), default=0
    )
    return (f"{letter}{n}" for n in itertools.count(top + 1))


def fold_events(
    events: Iterable[logshapes.Event],
    files: Optional[records_task.Files] = None,
    heads: Optional[records_task.Heads] = None,
    ancestry: Optional[records_task.Ancestry] = None,
    outside: Optional[taskcommits.Outside] = None,
) -> records_task.Record:
    """Return a thread's Record from its log's lines, read in one pass in the order given.

    The order is the log's own, top to bottom; earlier and later are places in that pass, never a line's `n`. Each
    ask's state is _ask's (the table above it). A check's last result is the last that stands: an Undo takes back its
    maker's last. A line about an ID the log never gave (its own line was left out) is passed over. unplanned and
    undecided are read from the same pass (Record).

    A moved thread starts from its `moved` line: each of its asks done if the old list ticked it, else todo, until a
    later line names it (moved_in, names); its checks' results count as made at the move, so a later commit that
    names the ask makes them rerun. Until the thread is sized a fix or a change, a moved ask needs no plan, nor a
    follow-up the person took into its steps, as the old thread had none of the record's: nothing holds it before its
    first edit, and a commit and its checks do it.

    files: each commit's changed files by its ID, for a check whose run names a file (run_file): one the thread's own
    commits deleted last is failed, as it can no longer run; one they changed is marked changed. By default read from
    git in the ticked repos of the projects its commit lines name (Outside.files), so every caller's record says the
    same; a test gives its own. heads: an open PR's head and its jobs, by the PR's address, for a CI check (_by_ci); by
    default GitHub's last answers as the app keeps them (cistate.pr_heads), the same way. ancestry: whether one commit
    is in another, by default git's in the same repos. outside: what answers all three by default, given by a caller
    that keeps the record and asks it later whether the answers still hold (Outside.holds).
    """
    log, projects = recordlines.gather_lines(events)
    outside = outside or taskcommits.Outside(base.data_home())
    outside.projects = frozenset(projects)
    files, heads, ancestry = files or outside.files, heads or outside.heads, ancestry or outside.ancestry
    kept, by_ask, undecided = log.commits.now(log.asks)
    outside.commits = tuple(c["sha"] for c in kept if not c["brought"])  # the ones a check's file is looked for in
    checks, held = recordchecks.list_checks(log, by_ask, kept, files, heads, ancestry)
    asks = [
        _ask(log, i, [sha for _, sha in by_ask.get(i, [])], held.get(i, [])) for i in recordlines.sort_by_id(log.asks)
    ]
    return _record(log, asks, checks, kept, undecided, heads, ancestry)


def _unplanned(log: recordlines.TaskLines, asks: list[records_task.Ask]) -> list[str]:
    """Return each ask still open that a plan must cover and no saved plan names.

    Not a question's or a Research one, nor the person's own or a dropped one; a moved ask needs no plan until the
    thread is sized.
    """
    parts = (log.plan or {}).get("asks", {})
    if log.sized.get("work") is None:
        parts = {**parts, **dict.fromkeys(log.old_asks(), {})}
    planless = [a["id"] for a in asks if _answered(log, log.asks[a["id"]])]  # a question's asks, and Research ones
    return [
        a["id"]
        for a in asks
        if a["state"] not in ("done", "closed")
        and a["id"] not in planless
        and a["id"] not in parts
        and not (a["own"] or a["dropped"])
    ]


def _record(
    log: recordlines.TaskLines,
    asks: list[records_task.Ask],
    checks: list[records_task.Check],
    kept: list[records_task.Commit],
    undecided: list[records_task.Commit],
    heads: records_task.Heads,
    ancestry: records_task.Ancestry,
) -> records_task.Record:
    """Return the Record from the log's lines read, its asks and checks with their states, and its commits."""
    sized = log.sized
    m: logshapes.Moved = log.moved or {}
    answered = {(r["agent"], r["plan"]) for r in log.reads}  # each reader's start that has its return, by its plan
    return {
        "typed": bool(log.asks) or log.moved is not None,
        "title": log.title,
        "short": log.short,
        "spec": log.spec,
        "work": sized.get("work"),
        "ignored": sized.get("ignored", False),
        "hands_off": str(sized.get("hands_off") or ""),
        "owner": sized.get("owner"),
        "follows": sized.get("follows"),
        "company": sized.get("company"),
        "route": sized.get("route"),
        "scope": sized.get("scope"),
        "repos": sized.get("repos", []),
        "asks": asks,
        "checks": checks,
        "questions": [log.questions[i] for i in recordlines.sort_by_id(log.questions)],
        "plan": log.plan,
        "plans": log.plans,
        "approved": log.approved,
        "yes_words": log.yes_words,
        "reads": log.reads,
        "unanswered": [e for k, e in log.reading.items() if k not in answered],
        "decisions": log.decisions,
        "ids": {x: recordlines.sort_by_id(i for i in log.ids if i[:1] == x) for x in logshapes.LETTERS},
        "commits": kept,
        "plan_needed": log.needs_plan(),
        "unplanned": _unplanned(log, asks),
        "undecided": undecided,
        "moved": m.get("n"),
        "follow_up": _follow_up(log, m),
        "review": m.get("review", []),
        "handoff": m.get("handoff"),
        "proof": m.get("proof"),
        "task": m.get("task"),
        "doc": m.get("doc"),
        "plan_open": m.get("plan_open", []),
        "merged_in": log.merged_in,
        "pr_url": log.pr_url,
        "prs": list(log.prs),
        "pr_pages": {n: url for n, url in log.prs.items() if url},
        "ci_jobs": recordchecks.ci_jobs(heads(log.pr_url) if log.pr_url else None, kept, ancestry),
        "reviews": log.reviewed,
        "dropped_lines": [
            {"at": at, "text": t, "decided": at in log.lines_decided} for at, t in enumerate(m.get("dropped_lines", []))
        ],
        "order": m.get("order", []),
    }


def _follow_up(log: recordlines.TaskLines, m: logshapes.Moved) -> list[records_task.FollowUp]:
    """List a moved task's follow-ups that weren't taken into its steps, each by its place.

    Those started as their own task (the old list's, and a taken_up line's) are said so.
    """
    started = {s.get("at"): s.get("branch") for s in m.get("started", [])}
    out: list[records_task.FollowUp] = []
    for at, text in enumerate(m.get("follow_up", [])):
        taken = log.taken.get(at)
        if not (taken and taken.get("ask")):
            branch = started.get(at) or (taken.get("branch") if taken else None)
            out.append({"at": at, "text": text, "started": at in started or bool(taken), "branch": branch})
    return out


def _answered(log: recordlines.TaskLines, e: logshapes.Event) -> bool:
    """Whether an ask is done by a decision, never a commit, and so never planned.

    e is its ask line.

    A question's ask (its thread sized a question, also one sized again after its asks were saved) or a Research one.
    """
    return log.sized.get("work") == "question" or e.get("type") == "Research"


# An ask's state, as _ask sets it:
#     closed    a decision closed it (Not doing, Not a bug). That is final: no later decision opens or answers it,
#               and it stays on the list
#     done      in a fix or a change: a saved plan names it (only in a change that needs one, Record.plan_needed;
#               in any other a plan isn't asked for), it has a commit, and each of its checks that is the
#               agent's has a last result that passed, wasn't dirty and comes after the last commit line that names
#               the ask (so a rebase's copy asks for the run again). With no agent check of its own, the plan and
#               the commit are enough. A Research ask, or any ask of a question, is done by a decision that says
#               Answered and by nothing else. In a thread of only files git ignores it needs no commit, and one
#               agent check at least. Any other ask whose work was live before the task is done by a decision that
#               says Done, until one says Not finished
#     rerun     it would be done but for a result older than its last commit, or dirty
#     progress  a `started` line names it or a commit does; a failed or missing result, or no plan that names it
#               where one is needed, leaves it here. One started and planned whose holding checks have each passed,
#               with no commit yet, lacks only its commit (needs_commit): where the person does git themselves it
#               waits on theirs
#     todo      none of these
#
#   A decision that says Not finished puts an ask not closed or answered back in progress, whatever it has, and holds it
#   there until it's started again. From then it's done by the rules above, but only a commit or PR made or named for it
#   after that start counts, and only a result after it: an older commit stamped again, amended or rebased doesn't.
#
#   A commit counts for an ask its line names (`ask`, `touches`) and for one a decision with no result names it with
#   (one that closes or answers it ties none). Your own and a teammate's checks never hold an ask, nor does a check
#   a decision closed.
def _ask(log: recordlines.TaskLines, i: str, shas: list[str], held: list[records_task.Check]) -> records_task.Ask:
    """Return one ask, from its last line, with its state as the table above says.

    shas are its commits; held are the checks that hold it. A PR of the thread's own that a decision says did its work
    counts as its commits (Ask.pr).
    """
    e, by, why, pr = log.asks[i], log.closed.get(i), log.changed.get(i), log.by_pr.get(i)
    made, reopened = log.worked(i, shas), i in log.unfinished
    was = log.moved_asks.get(i)
    # a plan names it, or the thread needs none (a moved ask of a thread not sized since included: fold_events's)
    planned = i in log.planned or not log.needs_plan()
    started = i in log.started
    state: kinds.AskState = "progress" if started or made or reopened else "todo"
    answered = _answered(log, e)
    ignored, live = log.sized.get("ignored"), log.answered.get(i)
    passed = all(c["state"] in ("passed", "rerun") for c in held)
    change: Optional[Changed] = {"decision": why["id"], "text": why["text"], "why": why["why"]} if why else None
    if by:
        state = "closed"
    elif answered:
        by = live
        state = "done" if by else state
    elif live and live.get("result") == recordlines.DONE:
        by, state = live, "done"
    elif ((held and (started or not reopened)) if ignored else made and planned) and passed:
        state = "rerun" if any(c["stale"] for c in held) else "done"
    waits = started and state == "progress" and not (answered or ignored or made) and planned and passed
    closing = by.get("result") if by else None
    out: records_task.Ask = {
        "id": i,
        "text": e["text"],
        "plain": e.get("plain") is True,
        "type": e.get("type"),
        "state": state,
        "started": started,
        "made": made,
        "changed": change if state not in ("done", "closed") else None,
        "needs_commit": waits,
        "commits": shas,
        "pr": {"number": pr, "url": log.prs.get(pr), "merged": pr in log.merged} if pr is not None else None,
        "result": closing if closing != "Not finished" else None,  # it closes nothing, so it's never one of these
        "why": by.get("why") if by else None,
        "decision": by.get("id") if by else None,
        "said": by.get("text") if by else None,
        "unfinished": log.unfinished_why.get(i) if state in ("todo", "progress") else None,
        "moved": False,
        "dropped": False,
        "own": bool(was and was.get("own")),
        "until": was.get("until") if was else None,
        "now": None,
        "cause": None,
    }
    if was is not None and i not in log.ordinary:  # as the old list left it: no later line names it yet
        out["state"], out["moved"], out["dropped"] = "done" if was["done"] else "todo", True, bool(was.get("dropped"))
        out["result"], out["why"] = was.get("result"), was.get("why")
        out["now"], out["cause"] = was.get("now"), was.get("cause")
        out["changed"], out["needs_commit"], out["decision"] = None, False, None
    return out
