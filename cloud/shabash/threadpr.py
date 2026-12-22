"""Write a typed thread's PR description from its record, beside its list.

The file is `<list>.pr.md`. pr_text gives the description from a Record (threadrecord.fold_events), in prbody's parts; write_pr puts it beside the list
when /pr or /merge asks for it, for `gh pr create --body-file`: written then and not again, so what the agent adds to
it (the review's part, a step for after the merge) stays until the next command. pr_file tells a hook which files are
such descriptions.

Imports only what the hooks carry, so they carry a copy of this too (plugin/hooks/threadpr.py, mac/build.sh).
"""

from __future__ import annotations

import base, belowfiles, checklist_text, kinds, listindex, listread, prbody, threaddocs, logshapes, threadlog, threadrecord, threadview

TYPE_CHECKING = False  # never true when it runs: the hooks carry this file and load no typing
if TYPE_CHECKING:
    import records_task
    from records_carried import TestLine

PR = threaddocs.PR  # beside the list: the description of the thread's PR (write_pr), moved with it
STATE = {  # a check's state in its PR's description, as the Work tab words it
    "passed": "Passed",
    "failed": "Failed",
    "rerun": "Re-run",
    "todo": "To try",  # no result yet: never words that read as if it ran
    "unrecorded": "Not recorded",
}
WHOSE: dict[kinds.TestKind, str] = {"claude": "", "you": " (yours)", "team": " (a teammate's)"}  # whose to try
ASK_STATE = {"todo": "To do", "progress": "In progress", "done": "Done", "rerun": "Re-run"}


def pr_path(lst: str) -> str:
    """Return where a list's PR description goes, beside the list.

    Return where a list's PR description goes: `<list>.pr.md` beside it.
    """
    return threaddocs.build_sibling_path(lst, PR)


def pr_file(p: str) -> bool:
    """Return whether a path is a PR description Shabash writes for a thread's list.

    Whether p is a PR description Shabash writes (write_pr): `<list>.pr.md` beside a list the index files under a
    thread, found by the index and never by its name alone.
    """
    return p.endswith(PR) and bool(listindex.threads_of_file(p[: -len(PR)] + ".md"))


def _left(record: records_task.Record, tests: list[TestLine]) -> list[str]:
    """Return what the person still has to do before the PR finishes the work.

    What a person still has to do before the PR finishes the work: each ask not done or closed, each question
    unanswered and each check of the person's or a teammate's not passed, by its ID.
    """
    p = base.make_plain_line
    out = [f"{p(a['text'])} ({a['id']})" for a in record["asks"] if threadrecord.keeps_thread_open(a)]
    out += [f"{p(q['text'])} ({q['id']})" for q in record["questions"] if q["answer"] is None]
    out += [f"Try: {p(t['text'])} ({t['id']})" for t in tests if t["kind"] != "claude" and t["state"] != "passed"]
    return [checklist_text.item_line(x) for x in out]


def _does(record: records_task.Record, plan: logshapes.Event) -> list[str]:
    """Return each ask as the PR lists it, with its kind, state and result.

    Each ask, ticked as its list is, with its kind and its state, and, once it's done, what it gives (a closed one:
    its result and why), after a fix's cause.
    """
    p = base.make_plain_line
    out = [f"Cause: {p(plan['cause'])}"] if plan.get("cause") else []
    for a in record["asks"]:
        closed = a["state"] == "closed"
        state = a["result"] if closed else ASK_STATE[a["state"]]
        # what it gives only once it's done: an ask still open shows its state, never its plan as if done
        gives = (
            a["why"] if closed else plan.get("asks", {}).get(a["id"], {}).get("after") if a["state"] == "done" else None
        )
        named = ", ".join(x for x in (a["id"], a["type"], state) if x)  # a moved ask may say no kind
        said = f"{p(a['text'])} ({named})" + (f": {p(gives)}" if gives else "")
        out.append(checklist_text.item_line(said, a["state"] in ("done", "closed")))
    return out


def _ran(t: TestLine) -> str:
    """Return a check's line as its PR says it.

    A check as its PR says it: its ID, its state, who made its result and the commit that ran on, its words and
    its ask; whose to try, when it isn't the agent's.
    """
    said = " · ".join(x for x in (t["id"], STATE[t["state"]], t.get("by") or t.get("agent"), t.get("sha")) if x)
    ask = f" (R{t['part'][1:]})" if t.get("part") else ""
    return f"- {said}: {base.make_plain_line(t['text'])}{ask}{WHOSE[t['kind']]}"


def _decided(record: records_task.Record, plan: logshapes.Event) -> list[str]:
    """Return the plan's picks, the ways it turned down and each decision made since.

    The plan's picks and the ways it turned down, then each decision made since, by its ID.
    """
    p = base.make_plain_line
    out = [f"- {d['id']} Picked: {p(d['picked'])}, because {p(d['why'])}" for d in plan.get("decisions", [])]
    out += [f"- Turned down: {p(t['way'])}{threaddocs.WHY_NOT}{p(t['why'])}" for t in plan.get("turned_down", [])]
    out += [
        f"- {d['id']}: {p(d.get('text'))}" + (f", because {p(d['why'])}" if d.get("why") else "")
        for d in record["decisions"]
    ]
    return out


def _risks(record: records_task.Record, plan: logshapes.Event) -> list[str]:
    """Return each risk with the check that covers it, or why there are none.

    Each risk with words, by its ID, and the check that covers it; else why there are none.
    """
    p, ids = base.make_plain_line, {c["id"] for c in record["checks"]}
    out = [
        f"- {k['id']} {p(k['text'])}" + (f" (checked by {k['check']})" if k.get("check") in ids else "")
        for k in plan.get("risks", [])
        if p(k.get("text"))
    ]
    return out or ([f"None: {p(plan['no_risks'])}"] if plan.get("no_risks") else [])


def pr_text(record: records_task.Record) -> str:
    """Return the PR's description built from the thread's record.

    The PR's description from the record, in prbody's order: `## Before you merge` (_left, else
    prbody.NOTHING_LEFT), what it does, each check with its result, who made it and its commit, the decisions and the
    risks; a part with nothing in it is left out. The `## Review` part is the reviewer's to add.
    """
    plan = record["plan"] or {}
    closed = {a["id"] for a in record["asks"] if a["state"] == "closed"}
    ask_of = {c["id"]: c["ask"] for c in record["checks"]}
    tests = [
        t for t in threadview.list_tab_checks(record) if ask_of.get(t["id"]) not in closed
    ]  # a closed ask's checks hold nothing
    parts = (
        (prbody.BEFORE, _left(record, tests) or [prbody.NOTHING_LEFT]),
        (prbody.DOES, _does(record, plan)),
        (prbody.TESTING, [_ran(t) for t in tests]),
        (prbody.DECISIONS, _decided(record, plan)),
        (prbody.RISKS, _risks(record, plan)),
    )
    return "\n\n".join("\n".join([head, *lines]) for head, lines in parts if lines) + "\n"


def write_pr(home: str, tid: str) -> str | None:
    """Write a thread's PR description beside its list and return its path.

    Writes thread tid's PR description (pr_text) beside its list, whole, and returns its path; None for a thread
    that isn't typed, one with no list, or a write that fails, which is said in errors.log: its caller asks for the
    description as it does for an old thread.
    """
    try:
        events = threadlog.read_events(home, tid)
        c = listread.by_id(tid) if logshapes.is_typed(events) else None
        if not c or c["archived"]:
            return None
        p = pr_path(c["path"])
        belowfiles.replace_below(listindex.ROOT, p, pr_text(threadrecord.fold_events(events)))
        return p
    except OSError:
        base.log_failure(f"threadpr.write_pr {tid}")
        return None
