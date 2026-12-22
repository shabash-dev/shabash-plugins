"""Build a recorded thread's list, checks and Work tab views from its record.

A recorded thread's list as every reader takes it, built from its record and never from its file's words
(docs/THREAD-RECORD.md step 6, P4): its steps, Proof line, checks and open plan, which listread.from_record makes the
ListFile listread.read_file returns for a typed or moved thread from.

Each step is the one threadfiles.render_files writes for the same record (build_step and build_question_step here are
what render_files draws a step from), so a reader gets what reading that file back gave, with each step's ID and flags
beside its words: `id` (R<n> an ask, Q<n> a question), `person` for a question, `own` for Shabash's own step on a moved
list, and `until` for one whose old step waited for a day. The list's readers (listprogress's ready, stage, left,
claudes, next_item and persons_steps; endsteps' work_steps and steps_done) decide by these, never by a step's opening
words.

The Work tab's views of a typed thread are here too: its checks, its steps with their commits and review comments
(steps_with_commits), its reviews and its decisions made after the plan.

Below checklist, which reads a list through it, so it imports none of it. Imports only what the hooks and the
receipt carry, so they carry a copy of this too (plugin/hooks/threadview.py and plugin/scripts/threadview.py, made by
mac/build.sh).
"""

from __future__ import annotations

import agents, base, kinds, logshapes, threadrecord, recordlines

TYPE_CHECKING = False  # never true when it runs: the hooks carry this file and load no typing
if TYPE_CHECKING:
    from typing import Optional
    import records_task

    from records_carried import DecisionLine, DesignShown, ListStep, ReviewComment, StepPlan, TestLine
    from records_plan import Choice

DONE_KINDS = ("Feature", "Refactor")  # a done ask of these says Done; of any other, Fixed (standards/docs.md)
# whose a check is, as a `Test` line's kind
KIND: dict[kinds.CheckWhose, kinds.TestKind] = {"agent": "claude", "you": "you", "team": "team"}


def spec_id(ask: str) -> str:
    """Return an ask's spec id, so its step, spec part and plan part share one number.

    An ask's spec id: R3 is S3, so a step, its spec part and its plan part are matched by one number.
    """
    return f"S{logshapes.parse_number(ask, 'R')}"


def add_spec_id(text: str, ask: Optional[str]) -> str:
    """Return a step's or a check's words with the spec id of the ask it's for.

    A step's or a check's words, plain, with the spec id of the ask it's for; a moved check tied to no one step
    names none.
    """
    return f"{base.make_plain_line(text)} ({spec_id(ask)})" if ask else base.make_plain_line(text)


def describe_runner(who: Optional[str]) -> str:
    """Return who ran a check, as its tried line says it.

    Who ran a check, as a tried `Test` line says it: you, or the agent's short name (Claude).
    """
    kind, _, name = (who or "").partition(":")
    return agents.name_agent(agents.find_agent({"agent": name})) if kind == "agent" else kind


def build_step(ask: records_task.Ask, plan: logshapes.Event) -> ListStep:
    """Return an ask as its list step.

    An ask as its list step: its words with its spec id, ticked when it's done or closed, its kind, and once it's
    done or closed its result and Now or Why. A moved one's (Ask.moved) are its old step's own: its kind when it said
    one, its result once ticked, and each of its Now, Why and Cause lines. One a decision ended has that decision's
    words, and one last said Not finished has why. A line with no words is none.
    """
    ticked, kind = ask["state"] in ("done", "closed"), ask["type"]
    out: ListStep = {"text": add_spec_id(ask["text"], ask["id"]), "done": ticked, "id": ask["id"]}
    if ask["own"]:
        out["own"] = True
    if ask["until"]:
        out["until"] = ask["until"]
    if kind:
        out["kind"] = kind
    now = why = cause = None
    if ask["moved"]:
        if ticked and kind and ask["result"]:
            out["result"] = ask["result"]
        now, why, cause = ask["now"], ask["why"], ask["cause"]
    elif ticked and kind:
        out["result"] = ask["result"] or ("Done" if kind in DONE_KINDS else "Fixed")
        if ask["result"]:
            why = ask["why"]
        else:
            now = plan.get("asks", {}).get(ask["id"], {}).get("after")
    if base.make_plain_line(now):
        out["now"] = base.make_plain_line(now)
    if base.make_plain_line(why):
        out["why"] = base.make_plain_line(why)
    if base.make_plain_line(cause):
        out["cause"] = base.make_plain_line(cause)
    if base.make_plain_line(ask["said"]):
        out["said"] = base.make_plain_line(ask["said"])
    if base.make_plain_line(ask["unfinished"]):
        out["unfinished"] = base.make_plain_line(ask["unfinished"])
    return out


def build_question_step(q: records_task.Question) -> ListStep:
    """Return a question as its step for the person, ticked once answered.

    A question as its `You:` step, ticked once answered: what it asks and what the agent would pick, then the
    answer in its place; a moved one's `You:` step words whole. An open one has its button's word, when it was given one.
    """
    answered = q["answer"] is not None
    if q["pick"] is None:
        text = base.make_plain_line(q["text"])
    else:
        end = f"(I'd: {base.make_plain_line(q['pick'])})" if not answered else base.make_plain_line(q["answer"])
        text = f"You: {base.make_plain_line(q['text'])} {end}"
    out: ListStep = {"text": text, "done": answered, "id": q["id"], "person": True}
    if q["button"] and not answered:
        out["button"] = q["button"]
    return out


def list_steps(record: records_task.Record) -> list[ListStep]:
    """Return the list's steps in order, questions first.

    The list's steps in order: each question, then each ask but one taken off (dropped), which stays off the list
    until it's put back. A moved thread's in its old list's order (Record.order), so the step that comes next is the
    one that did, and those added since after them.
    """
    plan = record["plan"] or {}
    out = [
        *map(build_question_step, record["questions"]),
        *(build_step(a, plan) for a in record["asks"] if not a["dropped"]),
    ]
    place = {i: k for k, i in enumerate(record["order"])}
    return sorted(out, key=lambda x: place.get(x.get("id", ""), len(place)))


def build_proof_line(record: records_task.Record) -> Optional[str]:
    """Return the list's Proof line once every ask is ticked, counted from the record.

    The list's Proof line's words once every ask is ticked, counted from the record and never typed: a question's
    says answered; else how many checks have passed since their ask's last commit, and the commit the last of them ran
    on; with none passed, that every step is closed when each is, else that every step is done, with the last commit
    stamped for the thread (asks done by their commits alone: their checks are yours), or the PRs that did them when
    none of their commits is stamped (a PR in another repo, add_decision's `pr`). A moved thread's own Proof
    line is said as it was, and one with none says none, until a check passes after the move or a later line takes up
    one of its steps; an ignored one with no commit has nothing to commit, and says so. Shabash's own steps never
    hold it, and a step taken off does until it's agreed (threadrecord.keeps_thread_open). None while one holds.
    """

    asks, commits = record["asks"], record["commits"]
    passed = sorted((c for c in record["checks"] if c["state"] == "passed"), key=lambda c: c["n"] or 0)
    # a moved thread's own Proof line, or none when it had none, until a check passes after the move or a later line
    # takes up one of its steps: a step ticked on the old list was done by no commit and no decision of the record's
    untouched = all(c["n"] == record["moved"] for c in passed)
    if record["moved"] is not None and untouched and (record["proof"] or all(a["moved"] for a in asks)):
        if record["proof"] or not record["ignored"] or commits:  # its commits may be on no branch that merged
            return base.make_plain_line(record["proof"]) or None
    if not asks or any(
        threadrecord.keeps_thread_open(a) for a in asks
    ):  # a moved list with no step has nothing to prove
        return None
    if record["moved"] is not None and record["ignored"] and not passed and not commits:
        return "every step done, with nothing to commit"
    if passed:
        last = passed[-1]["sha"]
        count = f"{len(passed)} check{'' if len(passed) == 1 else 's'} passed"
        return f"{count}, the last on {last[:7]}" if last else count
    if all(a["state"] == "closed" for a in asks):
        return "every step closed"
    prs = list(dict.fromkeys(str(p["url"] or f"#{p['number']}") for a in asks if (p := a.get("pr"))))
    if prs and not commits and record["work"] != "question":  # done by PRs with none of their commits stamped here
        return f"every step done, in {', '.join(prs)}"
    if any(a["result"] == recordlines.DONE for a in asks) and not commits:
        return "every step done, with nothing to commit"  # live before the task
    if record["work"] == "question" or not commits:
        return "answered"  # by a decision
    return f"every step done, the last commit {commits[-1]['sha'][:7]}"


def old_spec(record: records_task.Record) -> bool:
    """Return whether a thread was planned before its checklist became its product spec.

    Its asks say what each shows (`after`, which save_plan asked for then). Its spec file is written on as before, with its checks
    under Testing, until it closes; a new thread has no spec file, and its checks sit under their steps."""
    return any("after" in a for a in (record["plan"] or {}).get("asks", {}).values())


def puts_checks_under_steps(record: records_task.Record) -> bool:
    """Return whether a thread's checks go under their steps in its list.

    All do but an old one's (old_spec), whose spec has them, and a moved one's with no plan since, whose old doc does
    (threadfiles._list_tests)."""
    return not old_spec(record) and not (record["moved"] is not None and not record["plan"])


def list_file_checks(record: records_task.Record) -> list[TestLine]:
    """Return each check not closed as its line in the thread's files gives it.

    Each check not closed as its line in the files gives it (threadfiles): under its step, its words with that
    step's spec id as its part (listchecks.tests_in with steps), or under Testing, its words naming its step; whose it
    is, its ID, which a press and a test run send back, and its result and who made it while that result stands
    (passed or failed).
    """
    out: list[TestLine] = []
    at_steps = puts_checks_under_steps(record)
    asks = {a["id"] for a in record["asks"]}
    shown = record["checks"]
    if at_steps:  # in the list's order: each step's under it, then those tied to no step (threadfiles._list)
        order = [x.get("id") for x in list_steps(record)]
        shown = [c for i in order for c in shown if c["ask"] == i] + [c for c in shown if c["ask"] not in asks]
    for c in (c for c in shown if c["state"] != "closed"):
        mine = at_steps and c["ask"] in asks
        t: TestLine = {
            "text": base.make_plain_line(c["text"]) if mine else add_spec_id(c["text"], c["ask"]),
            "kind": KIND[c["whose"]],
        }
        t["id"] = c["id"]
        if mine and c["ask"]:
            t["part"] = spec_id(c["ask"])
        if c["state"] == "passed" or c["state"] == "failed":
            t["result"] = c["state"]
            if describe_runner(c["by"]):
                t["by"] = describe_runner(c["by"])
        out.append(t)
    return out


def plan_boxes(record: records_task.Record) -> Optional[list[str]]:
    """Return what of the thread's plan is still open.

    What of its plan is still open, each ending with its part's id (threaddocs.doc_open): for a moved thread with
    no plan saved since, its old plan's open boxes as the move read them, while an ask of it is open: once every ask
    is done or closed the thread is finished and nothing is held for a plan; for a saved plan, none, since it has a part
    for every ask and no box; none for a thread that needs no plan (a question's, whose asks are answered by
    decisions, stop_sends.next_move; a fix's; a change's not grown past levers.PLAN_LINES, or with
    Plan before coding off, Record.plan_needed); None
    for a plan needed and not saved yet, where the plan itself is what's open until every step is ticked.
    """
    if record["moved"] is not None and not record["plan"]:
        if (record["doc"] or {}).get("plan_due"):
            return None  # a spec whose plan wasn't written: the plan is still what's open, as the old list was told
        if record["asks"] and not any(threadrecord.keeps_thread_open(a) for a in record["asks"]):
            return []
        return [f"{x['text']} ({x['part']})" for x in record["plan_open"]]
    return [] if record["plan"] or not record["plan_needed"] else None


def list_tab_checks(record: records_task.Record) -> list[TestLine]:
    """Return a typed thread's checks as the Work tab and Testing draw them.

    A typed thread's checks as the Work tab and Testing draw them, from its record and never from its files'
    words: each a `Test` line as listchecks.tests_in reads one (its words, whose it is, the spec step it checks, and
    its result and who made it only while that result stands, so every count reads as today), and with it its ID,
    which a press sends back, its state (kinds.CHECK_STATES; `unrecorded` for an agent's check with no result when
    the agent that saved the plan has hooks that can't tell how a run went: agents' tells_passed), whether it's
    stale, who made its last result and the commit that ran on, 7 long, and, for a check that is the agent's, that
    agent's short name (the one that saved the plan) and how it's run (its way and run, a test's links to its file), and a CI check's result its job's page. One a decision closed is left out, as its line in the
    spec is no check's.
    """
    saved = (record["plan"] or {}).get("by", "").partition(":")
    agent = agents.find_agent({"agent": saved[2]}) if saved[0] == "agent" else None
    told = not agent or agents.get_profile(agent).tells_passed
    out: list[TestLine] = []
    for c in record["checks"]:
        if c["state"] == "closed":
            continue
        blank = c["state"] == "todo" and c["whose"] == "agent" and not told
        t: TestLine = {"text": c["text"], "kind": KIND[c["whose"]], "id": c["id"]}
        if c["ask"]:
            t["part"] = spec_id(c["ask"])
        t["state"], t["stale"] = "unrecorded" if blank else c["state"], c["stale"]
        if c["state"] == "passed" or c["state"] == "failed":
            t["result"] = c["state"]
        if agent and c["whose"] == "agent":
            t["agent"] = agents.name_agent(agent)
        if c["by"]:
            t["by"] = describe_runner(c["by"])
        if c["sha"]:
            t["sha"] = c["sha"][:7]
        if c["way"] and c["run"]:
            t["way"], t["run"] = c["way"], c["run"]
        if c["url"]:
            t["url"] = c["url"]
        out.append(t)
    return out


def steps_with_commits(record: records_task.Record, items: list[ListStep]) -> list[ListStep]:
    """Return the list's steps as the Work tab draws them, each with its commits and PR.

    A typed thread's list steps (items, as listread.read_file gives them from the record: list_steps) as
    the Work tab draws them, each with its commits (Ask.commits: the shas that name it, a review fix's included),
    shown as short hashes at its right, the thread's own PR a decision says did its work (Ask.pr), and its PRs' review
    comments made on one of them, by any whole sha it has had
    (Commit.ids), as GitHub and the hooks both give it (list_review_comments): a comment made before a rebase stays
    on its step. Matched by the ask's ID each step carries; a question's step (Q<n>) is never an ask's. Each has its own
    plan too (step_plan), which it opens to.
    """
    by, said = {a["id"]: a for a in record["asks"]}, list_review_comments(record)
    ids = {c["sha"]: c["ids"] for c in record["commits"]}
    out: list[ListStep] = []
    for x in items:
        a = by.get(x.get("id", ""))
        y: ListStep = {**x}
        if a and (planned := step_plan(record, a["id"])):
            y["plan"] = planned
        if a and a["pr"]:
            y["pr"] = a["pr"]
        if a and a["commits"]:
            y["commits"] = a["commits"]
            made = {i for s in a["commits"] for i in ids.get(s, [s])}
            on = [c for c in said if c["sha"] in made]
            if on:
                y["reviews"] = on
        out.append(y)
    return out


def step_plan(record: records_task.Record, rid: str) -> Optional[StepPlan]:
    """Return an ask's own plan as its step opens to it on the Work tab, or None when there is none.

    Its part of the thread's latest `plan` line, by the ask's ID (logshapes.STEP_PLAN): the product parts it changes,
    how, and the way picked over the one turned down; for a fix, the plan's cause too, the one cause its asks share.
    Only what the plan gave: a plan saved before these were asked gives none, and its step opens to nothing."""
    plan = record["plan"] or {}
    part = plan.get("asks", {}).get(rid, {})
    out: StepPlan = {}
    if record["work"] == "fix" and plan.get("cause"):
        out["cause"] = plan["cause"]
    if part.get("parts"):
        out["parts"] = list(part["parts"])
    if part.get("how"):
        out["how"] = part["how"]
    if part.get("picked"):
        out["picked"] = part["picked"]
    if part.get("turned_down"):
        out["turned_down"] = part["turned_down"]
    return out or None


def list_review_comments(record: records_task.Record) -> list[ReviewComment]:
    """Return the thread's PRs' review comments, each with its PR's number.

    A typed thread's PRs' review comments (Record.reviews), each with its PR's number, as the Work tab draws them:
    each under the step whose commits hold the commit it was made on, by sha (steps_with_commits), and counted on its
    PR's link, by number.
    """
    out: list[ReviewComment] = []
    for n, cs in record["reviews"].items():
        for c in cs:
            x: ReviewComment = {**c}
            x["pr"] = n
            out.append(x)
    return out


def build_design(record: records_task.Record) -> Optional[DesignShown]:
    """Return a typed thread's latest plan as the Work tab draws it, or None with no plan.

    Its decisions and the ways it turned down, under Decisions; its risks under What could go wrong, each tested once
    its check has passed (a check's state reads as of its last commit, threadrecord.fold_events). Each ask's own plan is
    its step's (step_plan)."""
    plan = record["plan"]
    if not plan:
        return None
    passed = {c["id"] for c in record["checks"] if c["state"] == "passed"}
    picked: list[Choice] = [{"picked": True, "way": d["picked"], "why": d["why"]} for d in plan.get("decisions", [])]
    down: list[Choice] = [{"picked": False, "way": t["way"], "why": t["why"]} for t in plan.get("turned_down", [])]
    return {
        "choices": picked + down,
        "risks": [
            {"text": k["text"], "then": k.get("then", ""), "tested": k.get("check") in passed}
            for k in plan.get("risks", [])
        ],
    }


def list_decisions(record: records_task.Record) -> list[DecisionLine]:
    """Return the decisions made after the plan, in the order made.

    A typed thread's decisions made after its plan (each `decision` line, add_decision's), in the order made, as
    the Work tab's Decisions lists them: its ID, words and why, the result it closed with, and what it names, by
    that thing's words (an ask's, a check's) or a commit's sha, 7 long. One its step already says isn't listed twice:
    a question's answer, the one that ended an ask, and the last one that says an open ask isn't finished (build_step).
    """
    asks = {a["id"]: a["text"] for a in record["asks"]}
    open_again = {a["id"] for a in record["asks"] if a["unfinished"]}
    last = {d.get("ask"): d["id"] for d in record["decisions"] if d.get("result") == recordlines.NOT_FINISHED}
    on_step = {a["decision"] for a in record["asks"]} | {i for ask, i in last.items() if ask in open_again}
    checks = {c["id"]: c["text"] for c in record["checks"]}
    lines = {d["at"]: d["text"] for d in record["dropped_lines"]}  # a moved thread's `You:` steps taken off
    out: list[DecisionLine] = []
    for d in record["decisions"]:
        if d.get("question") or d["id"] in on_step:
            continue
        x: DecisionLine = {"id": d["id"], "text": d["text"], "why": d["why"]}
        if d.get("result"):
            x["result"] = d["result"]
        if d.get("ask") in asks:
            x["ask"] = asks[d["ask"]]
        if d.get("line") in lines:
            x["ask"] = lines[d["line"]]  # the step it names, shown where an ask's words are
        if d.get("check") in checks:
            x["check"] = checks[d["check"]]
        if d.get("commit"):
            x["commit"] = d["commit"][:7]
        out.append(x)
    return out
