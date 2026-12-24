"""Write a typed thread's checklist, spec and plan from its record.

A typed thread's checklist, spec and plan, written from its record (docs/THREAD-RECORD.md step 3): the log is the
record, the three files a copy of it for people and agents to read. listread.read_file gives a reader the list from
the record (listread.from_record), never from this file's words; the list's steps are the ones it draws from.

render_files gives the three texts from a Record (threadrecord.fold_events), whole each time and in the lines
listread.py reads for any list: an ask is a step that ends with its spec id (ask R2 is S2 and plan part P2), ticked when
it's done or closed and by nothing else; a question a `You:` step; a check a `Test:` line under the spec's `## Testing`,
tried only while its result is newer than its ask's last commit. The plan holds no box, so only the list's ticks say
what's left.

write_files puts them where the thread's list is (the index, by the thread's ID), each replaced only when its text
differs. An old thread's files are never written. A write that fails is said in errors.log and leaves the file as it
was; the next event writes it again.

The Work tab's views of the same record are threadview's; the thread's PR description is threadpr's.

Every other writer of a list asks thread_of first: for a typed thread it writes a line of the log and then
write_files, never the file (save_head_change, for Shabash's own two header lines; srv_job, for the person's presses).

Imports only what the hooks carry, so they carry a copy of this too (plugin/hooks/threadfiles.py, mac/build.sh).
"""

from __future__ import annotations

import base, checklist_text, kinds, listindex, listread, listwrite, standards, threaddocs, threadid, logshapes, threadlog, threadrecord, threadview

TYPE_CHECKING = False  # never true when it runs: the hooks carry this file and load no typing
if TYPE_CHECKING:
    from typing import Iterable, Mapping, Optional
    import records_task

    from records_carried import ListStep

TEST = {"agent": "Test", "you": "Test (you)", "team": "Test (team)"}  # a check's line by whose it is to run


def _each(words: Iterable[str], mark: str = "") -> str:
    """Return a line's list of words, each plain, with commas between.

    A line's list of words, with commas between: each plain, on the one line (base.make_plain_line: a line break in a
    folder's name starts no line of its own), and inside mark (a name's backticks).
    """
    return ", ".join(f"{mark}{base.make_plain_line(w)}{mark}" for w in words)


def _step(item: ListStep) -> list[str]:
    """Return a step's list line and the lines under it.

    A step (threadview.build_step, threadview.build_question_step) as its list line and the lines under it: its kind,
    with its result once it has one, then its Now, Why and Cause.
    """
    lines = [checklist_text.item_line(item["text"], item["done"])]
    if "kind" in item:
        lines.append(f"  {item['kind']} · {item['result']}" if "result" in item else f"  {item['kind']}")
    said = (("Now", item.get("now")), ("Why", item.get("why")), ("Cause", item.get("cause")))
    return lines + [f"  {label}: {v}" for label, v in said if v]


def _list(record: records_task.Record) -> str:
    """Return a typed thread's list text.

    A typed thread's list: its name, its header lines, its product spec (a `Problem:`, a `Success:` and a
    `Non-goal:` line for each, as save_task last gave them), then its steps, each with its checks under it
    (threadview.puts_checks_under_steps), and a moved thread's In review and Follow-up.
    """
    said = (
        ("Short", record["short"]),
        ("Repos", ", ".join(record["repos"])),
        ("Carries on", record["follows"]),
        ("Owner", record["owner"]),
        ("Company", record["company"]),
        ("Route", record["route"]),
        ("Scope", record["scope"]),
        ("Hands-off", record["hands_off"]),
    )
    head = [f"# {base.make_plain_line(record['title']) or 'Work'}"]
    head += [f"{name}: {base.make_plain_line(v)}" for name, v in said if v]
    head += [checklist_text.IGNORED_LINE] if record["ignored"] else []
    proof = threadview.build_proof_line(record)
    head += [f"Proof: {proof}"] if proof is not None else []
    head += [
        f"{name}: {base.make_plain_line(v)}"
        for name, v in (("Hand-off", record["handoff"]), ("The task", record["task"]))
        if v
    ]
    spec = record["spec"]
    head += [
        f"{k}: {base.make_plain_line(v)}" for k, v in (("Problem", spec["problem"]), ("Success", spec["success"])) if v
    ]
    head += [f"Non-goal: {base.make_plain_line(g)}" for g in spec["non_goals"]]
    under = threadview.puts_checks_under_steps(record)
    steps: list[str] = []
    for item in threadview.list_steps(record):
        steps += _step(item)
        steps += [f"  {_test(c, record, True)}" for c in record["checks"] if under and c["ask"] == item.get("id")]
    asks = {a["id"] for a in record["asks"]}
    loose = [
        _test(c, record) for c in record["checks"] if under and c["ask"] not in asks
    ]  # a moved one tied to no step
    tests = ["", checklist_text.TESTING, *loose] if loose else _list_tests(record)
    return "\n".join([*head, "", *steps, *tests, *_after(record)]) + "\n"


def _list_tests(record: records_task.Record) -> list[str]:
    """Return a moved thread's checks that its old doc's parts don't hold.

    A moved thread's checks, while it has no plan saved since, that aren't a line of its doc's parts (the old
    list's own, and its spec's Testing): under Testing on the list, where an older build reads them still. The rest
    stay in their part's lines (_doc_text), so each check is written once.
    """
    if record["moved"] is None or record["plan"]:
        return []
    parts = set(_moved_doc(record).get("in_parts", []))
    tests = [_test(c, record) for c in record["checks"] if c["id"] not in parts]
    return ["", checklist_text.TESTING, *tests] if tests else []


def _moved_doc(record: records_task.Record) -> logshapes.MovedDoc:
    return record["doc"] or {}


def _after(record: records_task.Record) -> list[str]:
    """Return a moved thread's In review steps and Follow-up lines.

    A moved thread's In review steps and its Follow-up lines, each started one as the old list marked it
    (`[>]`, and the branch it went to), in the lines checklist_text.review_in and parse read.
    """
    out = ["", checklist_text.REVIEW_HEAD] + [
        checklist_text.item_line(base.make_plain_line(x["text"]), x["done"]) for x in record["review"]
    ]
    out = out if record["review"] else []
    follow = []
    for f in record["follow_up"]:
        branch = f" → `{base.make_plain_line(f['branch'])}`" if f["branch"] else ""
        follow.append(
            f"- [>] {base.make_plain_line(f['text'])}{branch}"
            if f["started"]
            else f"- {base.make_plain_line(f['text'])}"
        )
    return [*out, *(["", "## Follow-up", *follow] if follow else [])]


def _test(c: records_task.Check, record: records_task.Record, under: bool = False) -> str:
    """Return a check's line in the list.

    It goes under its step when `under` is set, else under Testing naming its step. It says tried (passed or failed,
    and by whom) only while that result is newer than its ask's last commit, else not tried, so every reader asks for
    it again. One a decision closed says that decision's result, in a line no reader takes for a check."""
    asked = base.make_plain_line(c["text"]) if under else threadview.add_spec_id(c["text"], c["ask"])
    if c["state"] == "closed":
        closing = [d for d in record["decisions"] if d.get("check") == c["id"] and d.get("result")]
        return f"{closing[-1]['result']}: {asked}"
    if c["state"] in ("passed", "failed"):
        return f"{TEST[c['whose']]} {c['state']}: {asked} · by {threadview.describe_runner(c['by'])}"
    return f"{TEST[c['whose']]}: {asked}"


def _spec(record: records_task.Record, plan: logshapes.Event) -> str:
    out: list[str] = []
    for ask in record["asks"]:
        said = plan.get("asks", {}).get(ask["id"], {})
        out.append(f"## {threadview.spec_id(ask['id'])}. {base.make_plain_line(ask['text'])}")
        out += [f"Shows: {base.make_plain_line(said['after'])}"] if said.get("after") else []
        out += [f"Where: {base.make_plain_line(said['where'])}"] if said.get("where") else []
        out += [f"Not when: {base.make_plain_line(case)}" for case in said.get("not_when", [])]
        out.append("")
    return "\n".join([*out, checklist_text.TESTING, *(_test(c, record) for c in record["checks"])]) + "\n"


def _plan(record: records_task.Record, plan: logshapes.Event) -> str:
    """Return the plan's text, the thread's design doc.

    The plan's text, the thread's design doc: the standards read, then a fix's `## Cause`, or a change's
    `## Design` (its approach, each way picked and turned down, its cost and what it reuses) and `## Review Focus`
    from its risks (each `- Risk:` its words, and under it `Check:` the check that covers it: threaddocs.read_risks),
    then `## Steps`: what each step changes and how it's tested (_steps). No build steps to tick: the commits say what
    was built, and the list what each step is checked by.
    No line starts with the agent's words: each has its label first, so none reads as a line of
    another kind (a `Test passed:`, a heading, a fence). A plan the person approved says so first, with how the
    message taken as their yes starts.
    """
    yes = record["approved"] == plan.get("n") and record["approved"] is not None
    words = base.make_plain_line(record["yes_words"])
    read = [f"Approved by you: “{words}”" if words else "Approved by you", ""] if yes else []
    read += ["Standards read: " + _each(plan["standards"]), ""] if plan.get("standards") else []
    if record["work"] == "fix":
        return (
            "\n".join([*read, "## Cause", f"Cause: {base.make_plain_line(plan.get('cause'))}", *_steps(record, plan)])
            + "\n"
        )
    design = [
        *([f"Approach: {base.make_plain_line(plan['approach'])}"] if plan.get("approach") else []),
        *(
            f"Picked: {base.make_plain_line(d['picked'])}, because {base.make_plain_line(d['why'])}"
            for d in plan.get("decisions", [])
        ),
        *(
            f"Turned down: {base.make_plain_line(t['way'])}{threaddocs.WHY_NOT}{base.make_plain_line(t['why'])}"
            for t in plan.get("turned_down", [])
        ),
        *([f"Cost: {base.make_plain_line(plan['cost'])}"] if plan.get("cost") else []),
        *(["Reuses: " + _each(plan["reuses"], "`")] if plan.get("reuses") else []),
    ]
    texts = {c["id"]: c["text"] for c in record["checks"]}
    focus: list[str] = []
    for k in plan.get("risks", []):
        if base.make_plain_line(k.get("text")):  # a risk with no words is no line, and its check isn't said without it
            focus.append(f"- Risk: {base.make_plain_line(k['text'])}")
            focus += [f"  Check: {base.make_plain_line(texts[k['check']])}"] if k.get("check") in texts else []
    focus = focus or ([f"None: {base.make_plain_line(plan['no_risks'])}"] if plan.get("no_risks") else [])
    return "\n".join([*read, "## Design", *design, "", "## Review Focus", *focus, *_steps(record, plan)]) + "\n"


# each step's lines under Steps, by its field in the plan (logshapes.STEP_CODE): never a box, nor a `Test:` line a
# reader would take for a check (checklist_text.TEST_LINE needs `Test` then a colon, a space or a bracket)
STEP_LINES = dict(zip(logshapes.STEP_CODE, ("Files", "Names", "Tests")))


def _steps(record: records_task.Record, plan: logshapes.Event) -> list[str]:
    """Return the plan's Steps part: what each step changes and its tests, after a blank line.

    Each step it names is its spec id and words (`S1. Export offers CSV`), then a labelled line for each of its
    files, names and tests, in backticks, so a reviewer reads what each step changes and how it's tested before the
    code. A step whose plan gave none of them is left out, and a plan saved before they were asked has no part: its
    file reads as it did."""
    said = plan.get("asks", {})
    out: list[str] = []
    for ask in record["asks"]:
        part: Mapping[str, object] = said.get(ask["id"], {})
        # a backtick of the agent's own would close the line's mark early
        lines = [
            f"{label}: {_each((str(w).replace('`', '') for w in got), '`')}"
            for k, label in STEP_LINES.items()
            if isinstance(got := part.get(k), list) and got
        ]
        out += [f"{threadview.spec_id(ask['id'])}. {base.make_plain_line(ask['text'])}", *lines, ""] if lines else []
    return ["", "## Steps", *out[:-1]] if out else []


def render_files(record: records_task.Record) -> tuple[str, Optional[str], Optional[str]]:
    """Return the list's, spec's and plan's texts of a typed thread, from its record alone.

    (the list's text, the spec's, the plan's) of a typed thread, from its record alone; a moved one's spec and
    plan from its old doc until a plan is saved (_doc_text), either None where the old doc had none. The spec's is
    "", its file removed, but for a thread planned before the checklist became the spec (threadview.old_spec). The plan's is None, no
    file, for a question, which has none, and for a fix or change whose plan isn't saved yet. Never an empty file:
    today's readers take a plan file with no part for a spec step as that part still to write (threaddocs._open_boxes),
    so a finished question would never read as finished; with no file they hold nothing once every step is ticked.
    """
    if record["moved"] is not None and not record["plan"]:
        doc = _moved_doc(record)
        return _list(record), _doc_text(doc, False), _doc_text(doc, True)
    plan = record["plan"] or {}
    planned = _plan(record, plan) if record["plan"] and record["work"] != "question" else None
    return _list(record), _spec(record, plan) if threadview.old_spec(record) else "", planned


def _doc_text(doc: logshapes.MovedDoc, plan: bool) -> Optional[str]:
    """Return a moved thread's spec or plan from its old doc, while no plan is saved since.

    A moved thread's spec (plan False) or plan, while no plan is saved since, from its `moved` line's doc: its
    parts, and a plan's Design and notes, each line as the old file had it, so read_doc and read_plan read them as
    they did. None, no file written, for a side the doc hasn't: a file that wasn't there stays away.
    """
    parts = doc.get("plan", []) if plan else doc.get("spec", [])
    notes, design = (doc.get("notes", []), doc.get("design", [])) if plan else ([], [])
    if not (parts or notes or design):
        return None
    # the standards read: the plan's when there was one, so the spec says them only when it was the whole doc
    said = doc.get("standards") if plan or not (doc.get("plan") or doc.get("notes") or doc.get("design")) else None
    out = [f"{standards.DOC_READ} {', '.join(said)}", ""] if said else []
    out += ["## Design", *design, ""] if design else []
    for x in [*notes, *parts]:
        serves = f" ({', '.join(x['serves'])})" if x.get("serves") else ""
        head = f"{x['id']}. {x.get('title', '')}".strip() if x.get("id") else x.get("title", "")
        out += [f"## {head}{serves}"]
        out += [checklist_text.item_line(ln["text"], ln["done"]) if "done" in ln else ln["text"] for ln in x["lines"]]
        out += [""]
    return "\n".join(out[:-1]) + "\n"


def write_files(home: str, tid: str, company: str | None = None) -> list[str]:
    """Write a thread's list, spec and plan from its log, and return the paths replaced.

    Writes thread tid's list, spec and plan from its log in the data folder home, each only when its text
    differs (listindex.replace_changed), and returns the paths it replaced; [] for a thread that isn't typed, whose
    files are never touched, and for a list put away in done/, which isn't written again. A typed thread with no
    list gets one here, made and filed (listwrite.make_list) under company, its project's key, else under the folder
    its ID names: the log is the record, so a list that couldn't be made at a save is made at the next event. The log is read, and the
    list looked up again, once the list's own lock is held: the later of two writers at once writes what the log
    says then, and a list archived while this writer waited gets nothing written where it was. A write that fails
    (no list in the index, a full disk) is said in errors.log and leaves each file not yet replaced whole, as it
    was; the files replaced before it are still returned.
    """
    try:
        events = threadlog.read_events(home, tid)
        if not logshapes.is_typed(events):
            return []
        # a typed thread with no list (its first save, or one whose list couldn't be made then): made here, the one
        # place that makes one, from the log, under its project's key, else the folder its ID names
        c = listread.by_id(tid) or listwrite.make_list(
            company or tid.partition("/")[0],
            kinds.thread_key(tid),
            render_files(threadrecord.fold_events(events))[0],
            thread=tid,
        )
        if not c:
            raise FileNotFoundError(f"no list for {tid}")
        if c["archived"]:
            return []

        def made() -> dict[str, str | None]:
            """Return the three texts by their paths, read once the lock is held.

            The three texts by their paths, from the list and the log as they are once the lock is held; none
            for a list that was put away, or is gone, since it was first looked up.
            """
            now = listread.by_id(tid)
            if not now or now["archived"]:
                return {}
            paths = [now["path"], *threaddocs.doc_paths(now["path"])]
            return dict(zip(paths, render_files(threadrecord.fold_events(threadlog.read_events(home, tid)))))

        return listindex.replace_changed(c["path"], made)
    except OSError:
        base.log_failure(f"threadfiles.write {tid}")
        return []


_UNREAD: set[str] = set()  # the threads whose log thread_of couldn't read, said once each in a process


def thread_of(home: str, p: str) -> str | None:
    """Return the typed thread whose own list is this file, or None.

    The typed thread whose own list is the file p, by the index and its log in the data folder home; None for
    any other list (an old thread's, one that is no one thread's own), which is written as today. A log that can't
    be read (a link where it should be, which threadlog never follows, or a permission refused) is no record of
    Shabash's, so its thread reads as an old one, as every thread did before its log was read here: said once in
    errors.log.
    """
    tids = listindex.threads_of_file(p)
    tid = threadid.resolve_only_id(tids)
    if not tid:
        return None
    try:
        log = threadlog.read_events(home, tid)
    except OSError:
        if tid not in _UNREAD:
            _UNREAD.add(tid)
            base.log_failure(f"threadfiles.thread_of {tid}: its log can't be read")
        return None
    return tid if logshapes.is_typed(log) else None


def is_recorded_list(home: str, p: object) -> bool:
    """Return whether a list belongs to a recorded thread.

    Whether the list at p is a recorded (typed) thread's (thread_of): the one rule every note about a thread's
    list, spec, plan or ticks asks before it's sent. Shabash writes those files from the log, so nothing in them is
    the agent's to write or tick, and none of those notes goes to its agent (the step plan's section 4). False for
    no list, and for every old thread, which is told what it was told before.
    """
    return isinstance(p, str) and bool(p) and thread_of(home, p) is not None


def save_head_change(
    home: str, p: str, repos: Iterable[str] = (), follows: str | None = None, ignored: bool | None = None
) -> bool:
    """Write Shabash's own change to the head of a typed thread's list.

    Shabash's own change to the head of the list at p (a repo its work reached, the thread it's built on, its
    work named as only files git ignores, or taken back), for a typed thread: a `sized` line by Shabash, these repos after the ones
    the record has, the thread it follows and ignored, each only when new, then its files. -> False for any other list: its caller writes the file as today. A log
    that can't be read or written is said in errors.log, and the files stay as they were.
    """
    try:
        tid = thread_of(home, p)
        if not tid:
            return False

        def made(log: int) -> logshapes.Event | None:
            now = threadrecord.fold_events(threadlog.read_open_events(log))
            e: logshapes.Event = {"by": logshapes.SHABASH, "kind": "sized"}
            more = [r for r in repos if r not in now["repos"]]
            if more:
                e["repos"] = [*now["repos"], *more]
            if follows and follows != now["follows"]:
                e["follows"] = follows
            if ignored is not None and ignored != now["ignored"]:  # False: named `not ignored`, taken back
                e["ignored"] = ignored
            return e if len(e) > 2 else None

        if threadlog.append_made(home, tid, made) is not None:
            write_files(home, tid)
    except (OSError, ValueError):
        base.log_failure(f"threadfiles.sized {p}")
    return True
