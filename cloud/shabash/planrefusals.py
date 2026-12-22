"""Say what keeps a plan from being saved: what each ask, check and standard it names lacks."""

from __future__ import annotations

import callwords, kinds, levers, recordchecks, logshapes

TYPE_CHECKING = False  # true only for a type checker: the imports below are for hints, and typing isn't loaded
if TYPE_CHECKING:
    from typing import Mapping, Optional
    from records_task import Facts, Record


NO_PLAN = "a question has no plan: answer it with add_decision"


# a moved thread's work, which no old list said, until its agent says it (save_task, or save_plan's own `work`)
NO_WORK = f"work: {' or '.join(kinds.PLAN_WORKS)}, as this task's old list didn't say which"


# what a plan says of each ask it must cover, by the thread's kind; a Research ask's part, when given, only its
# folders, as before: it's answered, so it changes no file and has no test. Each other ask names what it changes and
# how it's tested (logshapes.STEP_CODE), as an issue form's required fields do (GitHub's issue forms,
# `validations: required: true`), so a reviewer reads the files, names and tests before the code
ASK_NEEDS = {
    "fix": ("folders", *logshapes.STEP_CODE),
    "change": ("folders", *logshapes.STEP_CODE),
    "research": ("folders",),
}
# what a refusal for an ask's missing files, names or tests shows once, after the asks: one ask whole
STEP_EXAMPLE = (
    "each ask names its folders, the files it changes, the functions or names it touches and the tests that check it, "
    'e.g. "R1": {"folders": ["web/export"], "files": ["web/export/csv.py"], "names": ["write_rows"], '
    '"tests": ["tests/test_export.py::test_csv"]}'
)
PLAN_TEXTS, PLAN_LISTS = ("cause", "approach", "cost", "no_risks", "decides"), ("reuses", "standards", "docs")
# a fix always turns on one question (the case that breaks, and the rest); a change only when it decides something as
# it runs, so it gives decides then, never a branch made up for a rename or a copy edit
PLAN_NEEDS = {"fix": ("cause", "decides"), "change": ("approach", "cost", "reuses", "standards")}


def refuse_plan_ask(rid: str, said: object, needs: tuple[str, ...], facts: Facts, out: list[str]) -> bool:
    """Check one ask of a plan, adding what it lacks to the refusals; return whether it lacks its code.

    Each part its thread's kind needs, and each it gives, readable, the missing ones said in one line (`R1 has no
    files, names or tests`); its folders and files plain paths (is_plain_path) that lie in the repo. A file may be one the
    ask adds, so it's never looked for.
    """
    part: Mapping[str, object] = said if isinstance(said, dict) else {}
    out += callwords.find_extra_fields("save_plan", "asks", rid, part)
    lacks = tuple(
        f
        for f in ("folders", *logshapes.STEP_CODE)
        if not callwords.read_words(part.get(f)) and (f in needs or callwords.list_given(part.get(f)))
    )
    out += [f"{rid} has no {callwords.name_choices(lacks)}"] if lacks else []
    for kind, f in [(k[:-1], f) for k in ("folders", "files") for f in callwords.read_words(part.get(k))]:
        if not callwords.is_plain_path(f):
            out.append(f"{rid}'s {kind} {f} isn't a relative path with no .., *, ?, [ or leading -")
        elif facts["repos"] and f.split("/")[0] not in facts["repos"]:
            out.append(f"{rid}'s {kind} {f} needs its repo first: {facts['repos'][0]}/{f}")
        elif not facts["in_repo"](f):
            out.append(f"{rid}'s {kind} {f} isn't inside the repo")
    out += refuse_step_plan(rid, part, facts)
    return any(f in logshapes.STEP_CODE for f in lacks)  # only they are new, and shown by STEP_EXAMPLE


def refuse_step_plan(rid: str, part: Mapping[str, object], facts: Facts) -> list[str]:
    """Return what's wrong with an ask's own plan, as lines to fix.

    Each part of logshapes.STEP_PLAN may be left out: its parts a list of short names (a picture's box each, refuse_long_box),
    and how, picked and turned_down each one line of at most levers.STEP_PLAN_WORDS_MAX words; none holding code
    (refuse_code_words), since its step shows them as written."""
    out: list[str] = []
    parts = part.get("parts")
    if callwords.list_given(parts) and not callwords.read_words(parts):
        out.append(f"{rid}'s parts isn't a list of names")
    for i, name in enumerate(callwords.read_words(parts)):
        out += [b for b in (callwords.refuse_long_box(f"{rid}'s part {i + 1}", name),) if b]
        out += callwords.refuse_code_words(f"{rid}'s part {i + 1}", name, "", facts)
    for f in logshapes.STEP_PLAN[1:]:
        v = part.get(f)
        if not callwords.list_given(v):
            continue
        if not isinstance(v, str) or not callwords.is_one_line(v):
            out.append(f"{rid}'s {f} isn't one line of text")
            continue
        n = len(v.split())
        if n > levers.STEP_PLAN_WORDS_MAX:
            out.append(f"{rid}'s {f} is {n} words, {levers.STEP_PLAN_WORDS_MAX} at most: one line")
        out += callwords.refuse_code_words(f"{rid}'s {f}", v, ", and put the code in the commit", facts)
    return out


RUN_EXAMPLE = 'as way "test", run "tests/test_export.py::test_csv"'


def _check_words(name: str, text: str, facts: Facts) -> list[str]:
    """Refuse a check's text that's too long or holds code.

    It should say what to try, starting with the verb, in a few words, with its code in `run`.
    """
    n = len(text.split())
    out = (
        [f"{name}'s text is {n} words, {levers.CHECK_WORDS_MAX} at most: say what to try, starting with the verb"]
        if n > levers.CHECK_WORDS_MAX
        else []
    )
    return out + callwords.refuse_code_words(f"{name}'s text", text, ", and put the test or command in run", facts)


def _check_way(name: str, c: Mapping[str, object], whose: object, new: bool, jobs: Optional[list[str]]) -> list[str]:
    """Refuse a check that says how it's run wrongly, or doesn't say when it must.

    That's its way and run: both on a new agent's check, neither on the person's or the team's; a saved one may say
    them anew.

    A check saved before they were asked keeps having neither. A CI check's run is a job the thread's open PR's head
    reports, when that answer is whole and for its current work (jobs: the record's ci_jobs).
    """
    way, run = c.get("way"), c.get("run")
    if whose != "agent":
        return (
            [f"{name} is {callwords.WHOSE[str(whose)]}: way and run are for the agent's checks"]
            if callwords.list_given(way) or callwords.list_given(run)
            else []
        )
    if callwords.list_given(way) and way not in kinds.CHECK_WAYS:
        return [f"{name}'s way isn't {callwords.name_choices(kinds.CHECK_WAYS)}"]
    if callwords.list_given(run) and not isinstance(run, str):
        return [f"{name}'s run isn't text"]
    if (new or callwords.list_given(way) or callwords.list_given(run)) and not (
        callwords.list_given(way) and callwords.read_said(run)
    ):
        return [
            f"{name} needs way and run: way {callwords.name_choices(kinds.CHECK_WAYS)}, and run the test's ID, the CI job's name or "
            f"the command, {RUN_EXAMPLE}"
        ]
    refused = jobs and recordchecks.WAYS.get(callwords.read_said(way)) == "ci" and callwords.read_said(run) not in jobs
    return [f"{name}'s run isn't a job its PR's CI reports: {', '.join(jobs or [])}"] if refused else []


def _plan_checks(
    checks: list[tuple[str, Mapping[str, object]]],
    record: Record,
    facts: Facts,
    out: list[str],
) -> tuple[dict[str, list[object]], set[str]]:
    """Check a plan's checks as a call sends them, and return who runs each ask's checks once it's saved.

    A new one is sent whole, a saved one (by its ID) reworded and never moved to another ask or another's to run. A
    saved check a call leaves out stays as it is.

    It gives (for each ask, whose each of its checks is that no decision closed, once the call is saved; the asks with
    a check at all).
    """
    saved, known = {c["id"]: c for c in record["checks"]}, [a["id"] for a in record["asks"]]
    held: dict[str, list[object]] = {}
    for kept in record["checks"]:
        if kept["ask"]:  # a moved check tied to no step holds none
            held.setdefault(kept["ask"], []).extend([] if kept["state"] == "closed" else [kept["whose"]])
    for name, c in checks:
        was = saved.get(name)
        out += (
            [] if was and "text" not in c else callwords.add_missing_words(name, c, ("text",))
        )  # by its ID alone: kept as it is
        if kinds.PROBLEM.strip() in callwords.read_said(
            c.get("text")
        ):  # a failed Test line is split there (listchecks.tests_in)
            out.append(f"{name}'s text can't hold '{kinds.PROBLEM}'")
        if callwords.read_said(c.get("text")) and (
            not was or was["plain"]
        ):  # one saved before these rules is never read
            out += _check_words(name, callwords.read_said(c.get("text")), facts)
        if was:
            if any(
                callwords.list_given(got) and got != its
                for got, its in ((c.get("ask"), was["ask"]), (c.get("whose"), was["whose"]))
            ):
                out.append(f"{name} stays {was['ask']}'s and {callwords.WHOSE[was['whose']]}: add a new check instead")
            out += _check_way(name, c, was["whose"], new=False, jobs=record["ci_jobs"])
            continue
        out += callwords.find_unknown_id(c.get("ask"), known, "R", f"{name}'s ask ")
        if c.get("whose") not in kinds.CHECK_WHOSE:
            out.append(f"{name}'s whose isn't {callwords.name_choices(kinds.CHECK_WHOSE)}")
        else:
            out += _check_way(name, c, c.get("whose"), new=True, jobs=record["ci_jobs"])
        said = (c.get("ask"), c.get("whose"), callwords.read_said(c.get("text")))
        same = [k["id"] for k in record["checks"] if (k["ask"], k["whose"], k["text"]) == said]
        out += [f"{same[0]} already says this: send its id to reword it"] if same else []
        held.setdefault(callwords.read_said(c.get("ask")), []).append(c.get("whose"))
    return held, set(held)


# the check a refusal shows when an ask has none: one check, naming its ask
CHECK_EXAMPLE = (
    'each ask needs a check that names it, e.g. {"ask": "R1", "text": "a report with rows exports as CSV", '
    '"whose": "agent", "way": "test", "run": "tests/test_export.py::test_csv"}'
)


def _plan_reads(args: Mapping[str, object], facts: Facts) -> list[str]:
    """Return what's wrong with the standards and docs sections a plan says it read.

    A standard the guide doesn't have, never matched to a near one, with the ids it has; more than
    levers.PLAN_STANDARDS_MAX; a docs section the repo's docs don't have, with the ones they do.
    """
    out: list[str] = []
    named = callwords.read_words(args.get("standards"))
    wrong = [s for s in named if not facts["standard"](s)]
    if wrong:  # the ids it has, whose titles save_task's answer gave
        has = ", ".join(facts["rules"]())
        out += [f"standard {s} isn't in {facts['guide']} (it has: {has})" for s in wrong]
    if len(named) > levers.PLAN_STANDARDS_MAX:
        out.append(f"standards: at most {levers.PLAN_STANDARDS_MAX}, the ones this change most needs, best first")
    unknown = [s for s in callwords.read_words(args.get("docs")) if not facts["doc"](s)]
    if unknown:
        have = facts["sections"]()
        words = (  # what tells two READMEs apart
            "each one's words are in `~/.shabash/checklists/_docs/<section>.md`, and the path of the file they're from in "
            "`~/.shabash/checklists/_docs/<the part before its first slash>.json`"
        )
        there = f"they have: {', '.join(have)}; {words}" if have else "the repo has none Shabash reads: leave docs out"
        out += [f"section {s} isn't in the repo's docs ({there})" for s in unknown]
    return out


def refuse_plan(args: Mapping[str, object], record: Record, facts: Facts, out: list[str]) -> None:
    """Add what keeps a plan from being saved.

    A question's thread. An ask the plan must cover (not closed, not Research) left out, without the parts its kind
    needs (ASK_NEEDS: its folders, and the files, names and tests it changes and is checked by, with one example after
    the asks), or with no check that no decision closed, counting the saved checks the call leaves out, which
    stay; in a thread of only files git ignores, with none of those the agent's. A folder or file that isn't a plain
    path (is_plain_path) inside the repo, or, in a chat started in a folder of repos, doesn't start with one of the thread's
    repos.
    A new check with no text, ask or whose, whose words hold kinds.PROBLEM, or that says what a saved one does (the
    same ask, whose and words: sent again without its ID it would be a second check); a saved one moved to another
    ask or another's to run. A check's text past levers.CHECK_WORDS_MAX words or holding code (a saved check sent by
    its ID alone is kept); an agent's new check without its way (kinds.CHECK_WAYS) and run, a way or run on another's
    (_check_way). The plan's own parts its kind needs (PLAN_NEEDS), and for a change a decision, a way turned down and
    its risks; a decision under the ID of one add_decision made; a risk's check that isn't a saved check; a standard or
    a docs section that isn't there.

    Its work is the thread's, or for a thread moved in with none (Record.work, no old list says it) the call's own
    `work`, saved with the plan: refused when it's neither a fix nor a change, missing then (NO_WORK), or not the work
    the thread already has.
    """
    had, said = record["work"], args.get("work")
    if had is not None and callwords.list_given(said) and said != had:
        out.append(f"work is {had}: leave it out, or change it with save_task")
        return
    work = had or next((w for w in kinds.PLAN_WORKS if w == said), None)
    if work != "fix" and work != "change":
        wrong = f"work isn't {callwords.name_choices(kinds.PLAN_WORKS)}" if callwords.list_given(said) else NO_WORK
        out.append(NO_PLAN if (work or said) == "question" else wrong)
        return
    out += callwords.find_extra_fields("save_plan", "", "the call", args)
    said, known = args.get("asks"), [a["id"] for a in record["asks"]]
    parts: Mapping[object, object] = said if isinstance(said, dict) else {}
    for rid in parts:
        out += callwords.find_unknown_id(rid, known, "R")
    notes: list[str] = []  # what its checks lack, said after its asks
    checks = callwords.name_items("save_plan", args, "checks", "C", record["ids"]["C"], notes)
    held, checked = _plan_checks(checks, record, facts, notes)
    lacking = False  # an ask lacks one of the parts its kind needs: the example is said once, after the asks
    for a in record["asks"]:
        rid, research = a["id"], a["type"] == "Research"  # a Research ask is answered: no part, no check
        must = a["state"] != "closed" and not research
        if rid in parts:
            lacking = (
                refuse_plan_ask(rid, parts[rid], ASK_NEEDS["research" if research else work], facts, out) or lacking
            )
        elif must:
            out.append(f"{rid} is left out of asks")
        if must and not held.get(rid):
            out.append(f"{rid}'s checks are all closed: add a new one" if rid in checked else f"{rid} has no check")
        elif must and record["ignored"] and "agent" not in held[rid]:
            out.append(
                f"{rid} needs a check whose is agent: its files are ignored by git, so no commit can show it done"
            )
    out += [STEP_EXAMPLE] if lacking else []
    out += [CHECK_EXAMPLE] if any(x.endswith(" has no check") for x in out) else []
    out += notes
    own: list[str] = []  # the plan's own parts it lacks, a missing standards told where they're named
    _plan_parts(args, record, work, own)
    out += [f"standards: the ids of the rules you read in {facts['guide']}" if p == "standards" else p for p in own]
    out += _plan_reads(args, facts)
    out += callwords.find_line_breaks(args)


def _plan_parts(args: Mapping[str, object], record: Record, work: str, out: list[str]) -> None:
    """A plan's own parts: those its thread's kind needs, and each it gives, whole."""
    for field in (*PLAN_TEXTS, *PLAN_LISTS):
        v = args.get(field)
        if not (callwords.read_said(v) if field in PLAN_TEXTS else callwords.read_words(v)) and (
            field in PLAN_NEEDS[work] or callwords.list_given(v)
        ):
            out.append(field)
    made = [d["id"] for d in record["decisions"]]  # add_decision's lines: a plan's decision never takes one's ID
    decisions = callwords.name_items("save_plan", args, "decisions", "D", record["ids"]["D"], out)
    for name, d in decisions:
        out += [f"{name} is a decision already made: leave its ID out for a new one"] if name in made else []
        out += callwords.add_missing_words(name, d, ("picked", "why"))
    turned = callwords.name_items("save_plan", args, "turned_down", "", (), out)
    for name, t in turned:
        out += callwords.add_missing_words(name, t, ("way", "why"))
    risks = callwords.name_items("save_plan", args, "risks", "K", record["ids"]["K"], out)
    out += (
        [callwords.refuse_long_box("decides", args.get("decides"))]
        if callwords.refuse_long_box("decides", args.get("decides"))
        else []
    )
    outcomes = callwords.name_items("save_plan", args, "outcomes", "", (), out)
    for name, o in outcomes:
        out += callwords.add_missing_words(name, o, ("when", "then"))
        out += (
            []
            if o.get("kind") in kinds.OUTCOME_KINDS
            else [f"{name}'s kind isn't {callwords.name_choices(kinds.OUTCOME_KINDS)}"]
        )
        out += [b for f in ("when", "then") if (b := callwords.refuse_long_box(f"{name}'s {f}", o.get(f)))]
    if len(outcomes) < 2 and ("decides" in PLAN_NEEDS[work] or outcomes or callwords.read_said(args.get("decides"))):
        out.append("outcomes: where each answer to decides ends, two at least")
    if outcomes and not callwords.read_said(args.get("decides")) and "decides" not in PLAN_NEEDS[work]:
        out.append("decides")  # outcomes answer it, so they never come without it
    for name, k in risks:
        out += callwords.add_missing_words(name, k, ("text",))
        out += [b] if (b := callwords.refuse_long_box(f"{name}'s then", k.get("then"))) else []
        if callwords.list_given(k.get("check")):  # a saved check, by its ID: a new one has none to name yet
            out += callwords.find_unknown_id(k.get("check"), record["ids"]["C"], "C", f"{name}'s check ")
    if work == "change":
        out += [] if decisions else ["a decision picked, with its why"]
        out += [] if turned else ["a way turned down, with its why"]
        out += [] if risks or callwords.read_said(args.get("no_risks")) else ["risks, or no_risks with its reason"]
