"""A recorded thread's list as every reader takes it, built from its record and never from its file's words
(docs/THREAD-RECORD.md step 6, P4): its steps, Proof line, checks and open plan, which checklist.from_record makes the
ListFile checklist.read_file returns for a typed or moved thread from.

Each step is the one threadfiles.render writes for the same record (step and question here are what render draws a
step from), so a reader gets what reading that file back gave, with each step's ID and flags beside its words: `id`
(R<n> an ask, Q<n> a question), `person` for a question, `own` for Shabash's own step on a moved list, and `until`
for one whose old step waited for a day. checklist's readers (ready, stage, left, claudes, next_item, asks,
work_steps, steps_done) decide by these, never by a step's opening words.

Below checklist, which reads a list through it, so it imports none of it. Imports only what the hooks and the
receipt carry, so they carry a copy of this too (plugin/hooks/threadview.py and plugin/scripts/threadview.py, made by
mac/build.sh)."""

from __future__ import annotations

import agents, base, kinds, threadlog

TYPE_CHECKING = False  # never true when it runs: the hooks carry this file and load no typing
if TYPE_CHECKING:
    from typing import Optional

    import threadrecord
    from records import ListStep, TestLine

DONE_KINDS = ("Feature", "Refactor")  # a done ask of these says Done; of any other, Fixed (standards/docs.md)
# whose a check is, as a `Test` line's kind
KIND: dict[kinds.CheckWhose, kinds.TestKind] = {"agent": "claude", "you": "you", "team": "team"}


def spec_id(ask: str) -> str:
    """An ask's spec id: R3 is S3, so a step, its spec part and its plan part are matched by one number."""
    return f"S{threadlog.number(ask, 'R')}"


def naming(text: str, ask: Optional[str]) -> str:
    """A step's or a check's words, plain, with the spec id of the ask it's for; a moved check tied to no one step
    names none."""
    return f"{base.plain(text)} ({spec_id(ask)})" if ask else base.plain(text)


def by(who: Optional[str]) -> str:
    """Who ran a check, as a tried `Test` line says it: you, or the agent's short name (Claude)."""
    kind, _, name = (who or "").partition(":")
    return agents.short(agents.of({"agent": name})) if kind == "agent" else kind


def step(ask: threadrecord.Ask, plan: threadlog.Event) -> ListStep:
    """An ask as its list step: its words with its spec id, ticked when it's done or closed, its kind, and once it's
    done or closed its result and Now or Why. A moved one's (Ask.moved) are its old step's own: its kind when it said
    one, its result once ticked, and each of its Now, Why and Cause lines. A line with no words is none."""
    ticked, kind = ask["state"] in ("done", "closed"), ask["type"]
    out: ListStep = {"text": naming(ask["text"], ask["id"]), "done": ticked, "id": ask["id"]}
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
    if base.plain(now):
        out["now"] = base.plain(now)
    if base.plain(why):
        out["why"] = base.plain(why)
    if base.plain(cause):
        out["cause"] = base.plain(cause)
    return out


def question(q: threadrecord.Question) -> ListStep:
    """A question as its `You:` step, ticked once answered: what it asks and what the agent would pick, then the
    answer in its place; a moved one's `You:` step words whole."""
    answered = q["answer"] is not None
    if q["pick"] is None:
        text = base.plain(q["text"])
    else:
        end = f"(I'd: {base.plain(q['pick'])})" if not answered else base.plain(q["answer"])
        text = f"You: {base.plain(q['text'])} {end}"
    return {"text": text, "done": answered, "id": q["id"], "person": True}


def steps(record: threadrecord.Record) -> list[ListStep]:
    """The list's steps in order: each question, then each ask but one taken off (dropped), which stays off the list
    until it's put back. A moved thread's in its old list's order (Record.order), so the step that comes next is the
    one that did, and those added since after them."""
    plan = record["plan"] or {}
    out = [*map(question, record["questions"]), *(step(a, plan) for a in record["asks"] if not a["dropped"])]
    place = {i: k for k, i in enumerate(record["order"])}
    return sorted(out, key=lambda x: place.get(x.get("id", ""), len(place)))


def proof(record: threadrecord.Record) -> Optional[str]:
    """The list's Proof line's words once every ask is ticked, counted from the record and never typed: a question's
    says answered; else how many checks have passed since their ask's last commit, and the commit the last of them ran
    on; with none passed, that every step is closed when each is, else that every step is done, with the last commit
    stamped for the thread (asks done by their commits alone: their checks are yours). A moved thread's own Proof
    line is said as it was, and one with none says none, until a check passes after the move or a later line takes up
    one of its steps; an ignored one with no commit has nothing to commit, and says so. Shabash's own steps never
    hold it, and a step taken off does until it's agreed (threadrecord.holding). None while one holds."""
    import threadrecord

    asks, commits = record["asks"], record["commits"]
    passed = sorted((c for c in record["checks"] if c["state"] == "passed"), key=lambda c: c["n"] or 0)
    # a moved thread's own Proof line, or none when it had none, until a check passes after the move or a later line
    # takes up one of its steps: a step ticked on the old list was done by no commit and no decision of the record's
    untouched = all(c["n"] == record["moved"] for c in passed)
    if record["moved"] is not None and untouched and (record["proof"] or all(a["moved"] for a in asks)):
        if record["proof"] or not record["ignored"] or commits:  # its commits may be on no branch that merged
            return base.plain(record["proof"]) or None
    if not asks or any(threadrecord.holding(a) for a in asks):  # a moved list with no step has nothing to prove
        return None
    if record["moved"] is not None and record["ignored"] and not passed and not commits:
        return "every step done, with nothing to commit"
    if passed:
        last = passed[-1]["sha"]
        count = f"{len(passed)} check{'' if len(passed) == 1 else 's'} passed"
        return f"{count}, the last on {last[:7]}" if last else count
    if all(a["state"] == "closed" for a in asks):
        return "every step closed"
    if record["work"] == "question" or not commits:
        return "answered"  # by a decision: the one way an ask is done with no commit and no check
    return f"every step done, the last commit {commits[-1]['sha'][:7]}"


def tests(record: threadrecord.Record) -> list[TestLine]:
    """Each check not closed as its line under the spec's Testing gives it: its words naming its step, whose it is,
    its ID, which a press and a test run send back, and its result and who made it while that result stands (passed or failed)."""
    out: list[TestLine] = []
    for c in (c for c in record["checks"] if c["state"] != "closed"):
        t: TestLine = {"text": naming(c["text"], c["ask"]), "kind": KIND[c["whose"]], "id": c["id"]}
        if c["state"] == "passed" or c["state"] == "failed":
            t["result"] = c["state"]
            if by(c["by"]):
                t["by"] = by(c["by"])
        out.append(t)
    return out


def plan_boxes(record: threadrecord.Record) -> Optional[list[str]]:
    """What of its plan is still open, each ending with its part's id (checklist.doc_open): for a moved thread with
    no plan saved since, its old plan's open boxes as the move read them; for a saved plan, none, since it has a part
    for every ask and no box; none for a thread that needs no plan (a question's, whose asks are answered by
    decisions, stop_sends.next_move; a fix's; a change's not grown past levers.PLAN_LINES, or with
    Plan before coding off, Record.plan_needed); None
    for a plan needed and not saved yet, where the plan itself is what's open until every step is ticked."""
    if record["moved"] is not None and not record["plan"]:
        if (record["doc"] or {}).get("plan_due"):
            return None  # a spec whose plan wasn't written: the plan is still what's open, as the old list was told
        return [f"{x['text']} ({x['part']})" for x in record["plan_open"]]
    return [] if record["plan"] or not record["plan_needed"] else None
