"""Say what each of the helper's calls lacks to be saved, naming each thing by its ID.

list_missing decides from a call's own words and the task's record, and format_refusal is the one line the helper
answers with.
"""

from __future__ import annotations

import base, callwords, ghrepo, kinds, levers, planrefusals, recordlines, logshapes

TYPE_CHECKING = False  # true only for a type checker: the imports below are for hints, and typing isn't loaded
if TYPE_CHECKING:
    from typing import Mapping
    from records_task import Ask, Facts, Record


NO_ASKS = "the thread's asks (save_task first)"


TASK_TEXTS = ("task", "short", "owner", "follows", "problem", "success", *callwords.PICTURE)
TASK_CHARS = {"short": levers.SHORT_NAME_CHARS, "owner": levers.HEADER_CHARS}


def format_refusal(missing: list[str]) -> str:
    """The one line a refused call answers with: each thing missing names, in its order."""
    return f"Not saved: {' '.join('; '.join(missing).split())}."  # one line, whatever a call's words held


def _refuse_field_code(args: Mapping[str, object], field: str, facts: Facts) -> list[str]:
    """Refuse code in one of a call's own fields."""
    return callwords.refuse_code_words(field, callwords.read_said(args.get(field)), "", facts)


def _names_plain(
    args: Mapping[str, object],
    record: Record,
    asks: list[tuple[str, Mapping[str, object]]],
    facts: Facts,
) -> list[str]:
    """Refuse code in a task's name, its short name and its asks' texts, when they're new or changed.

    save_task's name and short name are each refused (refuse_code_words) only when it renames the thread, and each ask's
    text it sends when the ask is new or its saved words were read (plain).

    A saved ask sent by its ID alone is kept as it is, and one saved before these rules (a thread from before sending
    its asks again) is never read.
    """
    out: list[str] = []
    for f, was in (("task", record["title"]), ("short", record["short"])):
        if callwords.read_said(args.get(f)) != (was or ""):
            out += _refuse_field_code(args, f, facts)
    unread = {a["id"] for a in record["asks"] if not a["plain"]}
    for name, a in asks:
        if "text" in a and str(a.get("id")) not in unread:
            out += callwords.refuse_code_words(f"{name}'s text", callwords.read_said(a.get("text")), "", facts)
    return out


def _task_fields(args: Mapping[str, object]) -> list[str]:
    """List what's wrong with a saved task's own fields, besides its asks and questions.

    They're save_task's: each must be of the type its line takes, the names no longer than the list's readers take
    (checklist's header lines).
    """
    out = [] if callwords.read_said(args.get("task")) else ["task"]
    out += [
        f"{f} isn't text"
        for f in TASK_TEXTS[1:]
        if callwords.list_given(args.get(f)) and not isinstance(args.get(f), str)
    ]
    for f, most in TASK_CHARS.items():
        if len(callwords.read_said(args.get(f))) > most:
            out.append(f"{f} is {len(callwords.read_said(args.get(f)))} characters, {most} at most")
    repos = args.get("repos")
    if callwords.list_given(repos) and not all(
        callwords.is_plain_path(r, True) for r in callwords.read_words(repos) or [".."]
    ):
        out.append("repos isn't a list of plain folder names")
    if args.get("ignored") is not None and not isinstance(args.get("ignored"), bool):
        out.append("ignored isn't true or false")
    return out


def _hands_off_unsaid(args: Mapping[str, object], facts: Facts) -> list[str]:
    """Return what's wrong with the words that ask for a task to be done hands-off, if anything.

    It lifts keep going's limits for the task, so an agent can't give it to itself: it's the person's own words asking
    for it, found in their last message in this chat (facts' hands_off_typed), or false to take it back."""
    words = args.get("hands_off")
    if words is None or words is False:
        return []
    if not isinstance(words, str) or not words.strip():
        return ["hands_off isn't the person's words, or false"]
    return [] if facts["hands_off_typed"] else ["hands_off isn't words from the person's last message"]


def _spec_plain(args: Mapping[str, object], facts: Facts) -> list[str]:
    """Return what's wrong with a product spec's words, if anything.

    Its problem and success are each one line of a person's words, and its non_goals a list of them, none holding
    code (refuse_code_words), since the drawer shows them as written."""
    out: list[str] = []
    for f in ("problem", "success", *callwords.PICTURE):
        if isinstance(args.get(f), str) and callwords.read_said(args.get(f)):
            out += _refuse_field_code(args, f, facts)
    long = (callwords.refuse_long(f, args.get(f), levers.BEFORE_AFTER_WORDS_MAX, "one line") for f in callwords.PICTURE)
    out += [x for x in long if x]
    goals = args.get("non_goals")
    if callwords.list_given(goals) and (not isinstance(goals, list) or not all(isinstance(g, str) for g in goals)):
        return [*out, "non_goals isn't a list of words"]
    for i, g in enumerate(callwords.read_words(goals)):
        out += callwords.refuse_code_words(f"non_goals {i + 1}", g, "", facts)
    return out


def _unpictured(args: Mapping[str, object], record: Record) -> list[str]:
    """The refusal of a fix or change sized without its before and after.

    Empty for one that has both or isn't a fix or change. It's asked only as the thread is first sized, so a thread sized before pictures were asked never is."""
    sizing = not record["work"] and args.get("work") in ("fix", "change")
    spec = record["spec"]
    has = (callwords.read_said(args.get("before")) or spec["before"]) and (
        callwords.read_said(args.get("after")) or spec["after"]
    )
    if sizing and not has:
        return ["before and after: what the person sees now and once it's done, the exact screen, number or message"]
    return []


def refuse_task(args: Mapping[str, object], record: Record, facts: Facts, out: list[str]) -> None:
    """Add what keeps a task from being saved.

    A `work` that isn't one of the three, or another once a plan is saved or an ask has a commit; no asks, more open
    after the call than levers.ASKS_MAX or more ever than levers.ASKS_EVER_MAX; an ask with no text (a saved one sent
    by its ID alone is kept), too many words (levers.ASK_WORDS_MAX) or a type that isn't a step's kind (Research
    alone, for a question), or whose words start as a person's step (logshapes.is_persons_step); a question with no
    question mark or no pick; no `task`; a name of the wrong type or longer than its readers take, `repos` that aren't
    plain folder names. An ask's text, or a `task` or `short` that renames the thread, that holds code (refuse_code_words: a
    backtick, a path, a file the repo has).
    """
    work, known = args.get("work"), [a["id"] for a in record["asks"]]
    out += callwords.find_extra_fields("save_task", "", "the call", args)
    if work not in kinds.THREAD_WORKS:
        out.append(f"work isn't {callwords.name_choices(kinds.THREAD_WORKS)}")
    elif record["work"] and work != record["work"]:  # what makes an ask done can't change under work already planned
        held = (
            ["its plan is saved"]
            if record["plan"]
            else [f"{a['id']} has a commit" for a in record["asks"] if a["commits"]]
        )
        out += [f"work stays {record['work']}: {why}" for why in held[:1]]
    asks = callwords.name_items("save_task", args, "asks", "R", known, out)
    if not asks:
        out.append("asks: none given")
    new = sum(a.get("id") not in known for _, a in asks)  # an ask that sends no ID of the log's is a new one
    still = new + sum(a["state"] not in ("done", "closed") for a in record["asks"])
    if still > levers.ASKS_MAX:
        out.append(f"asks: {still} open after this call, {levers.ASKS_MAX} at most")
    if new + len(known) > levers.ASKS_EVER_MAX:
        out.append(f"asks: {new + len(known)} in the thread after this call, {levers.ASKS_EVER_MAX} at most")
    types = ("Research",) if work == "question" else kinds.STEP_KINDS
    out += _names_plain(args, record, asks, facts)
    out += _spec_plain(args, facts)
    out += _unpictured(args, record)
    for name, a in asks:
        if a.get("id") in known and "text" not in a:  # a saved ask sent with no text keeps its words
            out += (
                [f"{name}'s type isn't {callwords.name_choices(types)}"]
                if "type" in a and a.get("type") not in types
                else []
            )
            continue
        out += callwords.add_missing_words(name, a, ("text",))
        if len(callwords.read_said(a.get("text")).split()) > levers.ASK_WORDS_MAX:
            out.append(
                f"{name} is {len(callwords.read_said(a.get('text')).split())} words, {levers.ASK_WORDS_MAX} at most"
            )
        if a.get("type") not in types:
            out.append(f"{name}'s type isn't {callwords.name_choices(types)}")
        if logshapes.is_persons_step(callwords.read_said(a.get("text"))):  # the list would read it as the person's step
            out.append(f"{name} starts You:, which is a question for the person: send it in questions")
        if logshapes.is_tried_step(
            callwords.read_said(a.get("text"))
        ):  # its step, ticked, would read as a tried check (checklist_text.TEST_BOX)
            out.append(
                f"{name} starts as a check's result (Test passed:), which its step would read as: word it as the ask"
            )
    for name, q in callwords.name_items(
        "save_task", args, "questions", "Q", [q["id"] for q in record["questions"]], out
    ):
        if "?" not in callwords.read_said(q.get("text")):
            out.append(f"{name} has no question mark")
        out += callwords.add_missing_words(name, q, ("pick",))
        out += callwords.refuse_long_button(name, q)
        if callwords.list_given(q.get("ask")):
            out += callwords.find_unknown_id(q.get("ask"), known, "R", f"{name}'s ask ")
    out += _task_fields(args) + _hands_off_unsaid(args, facts) + callwords.find_line_breaks(args)


def read_due(record: Record) -> bool:
    """Whether the task's last saved plan is due a read by its reader.

    That's step 5: it has no `read` line, and the plan saved before it, if any, has no `read` line that is unclear.

    A plan saved in answer to its reader is so not sent to it again, so a reader that keeps naming lines can't loop:
    "the plan goes back once" is two lines of the log, never a count. A reader that was stopped, or never started,
    leaves its plan due. False with no plan.
    """
    plans = record["plans"]
    if not plans:
        return False
    found = {(r["plan"], r["found"]) for r in record["reads"]}
    read = {n for n, _ in found}
    return plans[-1] not in read and not (len(plans) > 1 and (plans[-2], "unclear") in found)


def is_unplanned(record: Record, ask: Ask) -> bool:
    """Whether an ask can't be started because it needs a plan and none names it.

    It's when start_ask refuses it: an ask of a change that needs a plan (Record.plan_needed) that no saved plan names
    (a Research ask needs none).
    """
    was = record["plan"]
    return record["plan_needed"] and ask["type"] != "Research" and not (was and ask["id"] in was["asks"])


def _start(args: Mapping[str, object], record: Record, out: list[str]) -> None:
    """Add what keeps an ask from being started.

    An ask the log doesn't have, a closed one, or one with no plan in a change that needs one (Record.plan_needed; a
    Research ask needs none).
    """
    rid = args.get("ask")
    ask = next((a for a in record["asks"] if a["id"] == rid), None)
    out += callwords.find_extra_fields("start_ask", "", "the call", args)
    if ask is None:
        out += callwords.find_unknown_id(rid, (), "R") if callwords.read_said(rid) else ["ask"]
    elif ask["state"] == "closed":
        out.append(f"{ask['id']} is closed")
    elif is_unplanned(record, ask):
        out.append(f"{ask['id']} has no plan (save_plan first)")


def waits_approval(record: Record) -> bool:
    """Whether the thread's last saved plan still waits for the person's approval.

    True with no plan saved, or one saved since the one they approved: a revision needs its own yes. What the
    plan-approval block holds a tracked file's edit by."""
    return not record["plans"] or record["approved"] != record["plans"][-1]


# what approve_plan says is missing when the person sent nothing since the plan was saved
NOT_SAID = "the person's yes: they sent no message since this plan was saved. Show them the plan and wait for it"
# and when a time it compares doesn't read as one: no order can be told, so it's refused as NOT_SAID is
PLAN_TIME = "a plan whose time Shabash can read: this one was saved at {!r}. Save it again with save_plan and wait for the person's yes"  # fmt: skip
SAID_TIME = "the person's yes: Shabash couldn't read when they last sent a message ({!r}). Show them the plan and wait for it"  # fmt: skip


def refuse_approval(args: Mapping[str, object], record: Record, facts: Facts, out: list[str]) -> None:
    """Add what keeps the thread's last plan from being approved.

    No saved plan, one approved already, or no message of the person's since it was saved (facts' said_at, compared
    as times: Claude Code's are UTC, the log's local), so an agent can't approve a plan in the turn that saved it. The
    log keeps whole seconds, so a message counts only from the second after the plan's: one sent in the same second
    could be from before it, and is asked again. A time that doesn't read as one is refused too, saying which: with no
    order to tell, a yes can't be shown to come after the plan."""
    out += callwords.find_extra_fields("approve_plan", "", "the call", args)
    plan = record["plan"]
    if plan is None:
        out.append("a saved plan (save_plan first)")
    elif record["approved"] == plan["n"]:
        out.append("a plan saved since the last approval: this one is approved")
    else:
        said, saved = base.read_epoch(facts["said_at"]), base.read_epoch(plan["at"])
        if saved is None:
            out.append(PLAN_TIME.format(plan["at"]))
        elif said is None and facts["said_at"]:
            out.append(SAID_TIME.format(facts["said_at"]))
        elif said is None or int(said) <= saved:
            out.append(NOT_SAID)


def pr_address(got: object) -> tuple[int, str] | None:
    """Return the number and address of a PR named by its page on GitHub, or None for anything else.

    The address is the PR's own page, as logshapes.PR_ADDRESS reads it: its owner/name and number, in any repo."""
    url = got.strip() if isinstance(got, str) else ""
    m = logshapes.PR_ADDRESS.match(url)
    return (int(m.group(2)), url) if m else None


def _pr_named(got: object, record: Record, facts: Facts) -> str | None:
    """Return what a decision is refused for in the PR it names, or None.

    One the thread's `pr` lines name, or one it may claim (Facts.claim). A number the thread has under another address
    is refused: the record keeps one PR a number."""
    at = pr_address(got)
    if at is None:
        if type(got) is int and got in record["prs"]:
            return None
        if type(got) is int:
            return f"PR {got} isn't one of the thread's PRs" + _found(facts)
        return "PR number isn't one of the thread's PRs: give a number, or the PR's link"
    n, url = at
    had = record["pr_pages"].get(n) or ("" if n in record["prs"] else None)
    if had is not None and not logshapes.same_pr(had, url, ghrepo.names_now(base.data_home())):
        return f"PR {url} has the number of the thread's PR {had or f'#{n}'}: name that one by its number"
    why = None if had is not None else facts["claim"]()
    return f"PR {url} isn't one of the thread's PRs: {why}" if why else None


def _found(facts: Facts) -> str:
    """Return the end of a refusal that says what a claim found: what has the commit or PR, and what works."""
    why = facts["claim"]()
    return f": {why}" if why else ""


def _decision_names(args: Mapping[str, object], about: list[str], record: Record, facts: Facts) -> list[str]:
    """Return what a decision is refused for in the things it names.

    about lists them: one ask, check or question at most, and one commit or one PR at most, only with its ask and no
    result: a commit one of the thread's own that wasn't brought in or one it may claim (Facts.claim), a PR one
    _pr_named takes."""
    out: list[str] = []
    one = [k for k in about if k not in ("commit", "pr")]  # each is named with the ask it counts for
    if len(one) > 1:
        out.append(f"{' and '.join(one)} are given: one at most")
    if "commit" in about and "pr" in about:
        out.append("commit and pr are given: one at most")
    for k in (k for k in ("commit", "pr") if k in about):
        if "ask" not in about:
            out.append(f"the ask the {'commit' if k == 'commit' else 'PR'} counts for")
        if callwords.list_given(args.get("result")):
            out.append(
                f"result: a decision that names a {'commit' if k == 'commit' else 'PR'} closes nothing, so leave result out"
            )
    shas = {c["sha"]: c["brought"] for c in record["commits"]}
    have = {"ask": ("R", record["ids"]["R"]), "check": ("C", record["ids"]["C"]), "question": ("Q", record["ids"]["Q"])}
    for k in about:
        if k in have:
            out += callwords.find_unknown_id(args.get(k), have[k][1], have[k][0], its=f"the {k}'s ")
        elif k == "pr":
            out += [x for x in (_pr_named(args.get(k), record, facts),) if x]
        elif args.get(k) not in shas:
            if not callwords.read_said(args.get(k)):
                out.append("commit ID isn't in the thread's commits")
            elif facts["claim"]():
                out.append(f"commit {callwords.read_said(args.get(k))} isn't in the thread's commits" + _found(facts))
        elif shas[str(args.get(k))]:
            out.append(
                f"{args.get(k)} was brought in, not made for an ask: name the commit it brought, or its PR's link as `pr`"
            )
    return out


def _said_done(args: Mapping[str, object], record: Record, answered: set[str]) -> list[str]:
    """Return why a decision can't say Done: it's for an ask whose work was live before the task.

    Refused for a check (its run says), an ask that's answered, one with a commit or PR of its own here (they and its
    checks finish it), and one with an agent's check that hasn't passed. answered: the asks done by their answer."""
    if callwords.list_given(args.get("check")):
        return ["Done is said of an ask: run the check instead"]
    ask = next((a for a in record["asks"] if a["id"] == args.get("ask")), None)
    if not ask:
        return []
    i = ask["id"]
    if i in answered:
        return [f"{i} is a question: give result Answered"]
    if ask["commits"] or ask["pr"]:
        return [f"{i} has its own {'commit' if ask['commits'] else 'PR'} here, which finishes it once its checks pass"]
    own = [c for c in record["checks"] if c["ask"] == i and c["whose"] == "agent"]
    left = [c["id"] for c in own if c["state"] not in ("passed", "closed")]
    return [f"{i}'s {', '.join(left)} hasn't passed: run it first"] if left else []


def _decision(args: Mapping[str, object], record: Record, facts: Facts, out: list[str]) -> None:
    """Add what keeps a decision from being saved.

    No text or why; more than one of an ask, a check and a question; a commit with no ask, with a result, brought in
    (a merge, a carried commit), or that's neither the thread's now nor one it may claim; a PR with no ask, with a
    result, with a commit, or that's neither one the thread's `pr` lines name nor one it may claim; an ask or a check a decision already closed
    or answered (Not finished takes back a Done); Answered for a check, or for an ask that isn't a question's or
    Research; Done as _said_done says; a result that isn't one of them, or with no ask or check; Not finished for a
    check.
    """
    about = [k for k in logshapes.DECISION_NAMES if callwords.list_given(args.get(k))]
    out += callwords.find_extra_fields("add_decision", "", "the call", args)
    if not callwords.read_said(args.get("text")):
        out.append("text (your answer)" if "question" in about else "text")
    if not callwords.read_said(args.get("why")):
        out.append("why")
    out += _decision_names(args, about, record, facts)
    answered = {a["id"] for a in record["asks"] if a["type"] == "Research" or record["work"] == "question"}
    if args.get("ask") in answered and ("commit" in about or "pr" in about):  # done by its answer alone (_answered)
        out.append(f"{args.get('ask')} is answered, never done by a commit or PR: give result Answered instead")
    reopens = args.get("result") == recordlines.NOT_FINISHED
    ended = {
        a["id"]: ("answered" if a["result"] == "Answered" else "closed", a["decision"])
        for a in record["asks"]
        if not (reopens and a["result"] == recordlines.DONE)
    }
    ended.update({d["check"]: ("closed", d["id"]) for d in record["decisions"] if d.get("check") and d.get("result")})
    for i in (callwords.read_said(args.get("ask")), callwords.read_said(args.get("check"))):
        how, by = ended.get(i, ("", None))
        out += [f"{i} is {how} by {by}"] if by else []
    if args.get("result") == "Answered":  # only a question's ask or a Research one is answered, and never a check
        asked = [a["id"] for a in record["asks"] if a["id"] not in answered]
        for i in (i for i in (*asked, *record["ids"]["C"]) if i in (args.get("ask"), args.get("check"))):
            done = (
                ""
                if i.startswith("C")
                else ". Done already? Name its `commit` or `pr` in place of result, or give Done when it was live before this thread"
            )
            out.append(f"{i} isn't a question: close it with Not doing or Not a bug, or leave result out{done}")
    if args.get("result") == recordlines.DONE:
        out += _said_done(args, record, answered)
    if reopens and "check" in about:
        out.append("Not finished is said of an ask: name the ask in place of the check")
    if callwords.list_given(args.get("result")):
        if args.get("result") not in kinds.DECISION_RESULTS:
            out.append(f"result isn't {callwords.name_choices(kinds.DECISION_RESULTS)}")
        if "ask" not in about and "check" not in about:
            out.append("the ask or check the result closes")
    out += callwords.find_line_breaks(args)


def list_missing(call: str, args: Mapping[str, object], record: Record, facts: Facts) -> list[str]:
    """Return what keeps one of the helper's calls from being saved, or nothing when it may be.

    Each thing is named by its ID, or by its place in the call when it has none yet (`R2 has no check`, `ask 3 has no
    text`). args is the call's own words, as the agent sent them, of any type; record is the chat's thread, folded. It
    reads nothing else: facts answers what only its caller can (Facts). Raises ValueError for a call that isn't one of
    the five.

    save_task with no `work`, asks or questions, on a thread that isn't typed, is made as today and asked nothing
    (asks or questions with no `work` are refused for it: they'd make no thread the old way). Any other call on a
    thread started before the record (facts' `old`) is refused with one line (OLD), and any call but save_task on a
    thread with no asks yet with one (NO_ASKS). Every call refuses a field it doesn't take (TAKES), at each level, an
    ID Shabash never gave or another thing's ID, and (but start_ask) a text of its own that holds a line break
    (find_line_breaks). What each call refuses besides is in its checker's docstring: refuse_task,
    planrefusals.refuse_plan, _start, _decision and refuse_approval.
    """
    if call not in callwords.CALLS:
        raise ValueError("not one of the helper's calls")
    asked = any(args.get(f) is not None for f in ("asks", "questions", "hands_off"))  # what only a typed thread takes
    if call == "save_task" and args.get("work") is None and not asked and not record["typed"]:
        return []  # a thread made the old way: nothing here is asked of it
    if facts["old"]:
        return [callwords.OLD]
    if call != "save_task" and not record["typed"]:
        return [NO_ASKS]
    out: list[str] = []
    if call == "save_task":
        refuse_task(args, record, facts, out)
    elif call == "save_plan":
        planrefusals.refuse_plan(args, record, facts, out)
    elif call == "start_ask":
        _start(args, record, out)
    elif call == "approve_plan":
        refuse_approval(args, record, facts, out)
    else:
        _decision(args, record, facts, out)
    return out
