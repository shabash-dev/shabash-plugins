"""A typed thread's checklist, spec and plan, written from its record (docs/THREAD-RECORD.md step 3): the log is the
record, the three files a copy of it for people and agents to read. checklist.read_file gives a reader the list from
the record (checklist.from_record), never from this file's words; the list's steps are the ones it draws from.

render gives the three texts from a Record (threadrecord.fold), whole each time and in the lines checklist.py reads
for any list: an ask is a step that ends with its spec id (ask R2 is S2 and plan part P2), ticked when it's done or
closed and by nothing else; a question a `You:` step; a check a `Test:` line under the spec's `## Testing`, tried
only while its result is newer than its ask's last commit. The plan holds no box, so only the list's ticks say what's
left.

write puts them where the thread's list is (the index, by the thread's ID), each replaced only when its text differs.
An old thread's files are never written. A write that fails is said in errors.log and leaves the file as it was; the
next event writes it again.

pr_text gives the description of the thread's PR from the same record, and write_pr puts it beside the list
(`<list>.pr.md`) when /pr or /merge asks for it, for `gh pr create --body-file`: written then and not again, so what
the agent adds to it (the review's part, a step for after the merge) stays until the next command.

Every other writer of a list asks thread_of first: for a typed thread it writes a line of the log and then write,
never the file (sized, for Shabash's own two header lines; srv_job, for the person's presses).

Imports only what the hooks carry, so they carry a copy of this too (plugin/hooks/threadfiles.py, mac/build.sh)."""

from __future__ import annotations

import agents, base, checklist, prbody, standards, threadid, threadlog, threadrecord, threadview

TYPE_CHECKING = False  # never true when it runs: the hooks carry this file and load no typing
if TYPE_CHECKING:
    from typing import Iterable, Optional

    import kinds
    from records import DecisionLine, ListStep, ReviewComment, TestLine

TEST = {"agent": "Test", "you": "Test (you)", "team": "Test (team)"}  # a check's line by whose it is to run


def _each(words: Iterable[str], mark: str = "") -> str:
    """A line's list of words, with commas between: each plain, on the one line (checklist.plain: a line break in a
    folder's name starts no line of its own), and inside mark (a name's backticks)."""
    return ", ".join(f"{mark}{checklist.plain(w)}{mark}" for w in words)


def _step(item: ListStep) -> list[str]:
    """A step (threadview.step, threadview.question) as its list line and the lines under it: its kind, with its
    result once it has one, then its Now, Why and Cause."""
    lines = [checklist.item_line(item["text"], item["done"])]
    if "kind" in item:
        lines.append(f"  {item['kind']} · {item['result']}" if "result" in item else f"  {item['kind']}")
    said = (("Now", item.get("now")), ("Why", item.get("why")), ("Cause", item.get("cause")))
    return lines + [f"  {label}: {v}" for label, v in said if v]


def _list(record: threadrecord.Record) -> str:
    said = (
        ("Short", record["short"]),
        ("Repos", ", ".join(record["repos"])),
        ("Carries on", record["follows"]),
        ("Owner", record["owner"]),
        ("Company", record["company"]),
        ("Route", record["route"]),
        ("Scope", record["scope"]),
    )
    head = [f"# {checklist.plain(record['title']) or 'Work'}"]
    head += [f"{name}: {checklist.plain(v)}" for name, v in said if v]
    head += [checklist.IGNORED_LINE] if record["ignored"] else []
    proof = threadview.proof(record)
    head += [f"Proof: {proof}"] if proof is not None else []
    head += [
        f"{name}: {checklist.plain(v)}"
        for name, v in (("Hand-off", record["handoff"]), ("The task", record["task"]))
        if v
    ]
    steps = [line for item in threadview.steps(record) for line in _step(item)]
    return "\n".join([*head, "", *steps, *_list_tests(record), *_after(record)]) + "\n"


def _list_tests(record: threadrecord.Record) -> list[str]:
    """A moved thread's checks, while it has no plan saved since, that aren't a line of its doc's parts (the old
    list's own, and its spec's Testing): under Testing on the list, where an older build reads them still. The rest
    stay in their part's lines (_doc_text), so each check is written once."""
    if record["moved"] is None or record["plan"]:
        return []
    parts = set(_moved_doc(record).get("in_parts", []))
    tests = [_test(c, record) for c in record["checks"] if c["id"] not in parts]
    return ["", checklist.TESTING, *tests] if tests else []


def _moved_doc(record: threadrecord.Record) -> threadlog.MovedDoc:
    return record["doc"] or {}


def _after(record: threadrecord.Record) -> list[str]:
    """A moved thread's In review steps and its Follow-up lines, each started one as the old list marked it
    (`[>]`, and the branch it went to), in the lines checklist.review_in and parse read."""
    out = ["", checklist.REVIEW_HEAD] + [
        checklist.item_line(checklist.plain(x["text"]), x["done"]) for x in record["review"]
    ]
    out = out if record["review"] else []
    follow = []
    for f in record["follow_up"]:
        branch = f" → `{checklist.plain(f['branch'])}`" if f["branch"] else ""
        follow.append(
            f"- [>] {checklist.plain(f['text'])}{branch}" if f["started"] else f"- {checklist.plain(f['text'])}"
        )
    return [*out, *(["", "## Follow-up", *follow] if follow else [])]


def _test(c: threadrecord.Check, record: threadrecord.Record) -> str:
    """A check as its line under the spec's Testing, naming its step: tried (passed or failed, and by whom) only
    while that result is newer than its ask's last commit, else not tried, so every reader asks for it again. One a
    decision closed says that decision's result, in a line no reader takes for a check."""
    asked = threadview.naming(c["text"], c["ask"])
    if c["state"] == "closed":
        closing = [d for d in record["decisions"] if d.get("check") == c["id"] and d.get("result")]
        return f"{closing[-1]['result']}: {asked}"
    if c["state"] in ("passed", "failed"):
        return f"{TEST[c['whose']]} {c['state']}: {asked} · by {threadview.by(c['by'])}"
    return f"{TEST[c['whose']]}: {asked}"


def _spec(record: threadrecord.Record, plan: threadlog.Event) -> str:
    out: list[str] = []
    for ask in record["asks"]:
        said = plan.get("asks", {}).get(ask["id"], {})
        out.append(f"## {threadview.spec_id(ask['id'])}. {checklist.plain(ask['text'])}")
        out += [f"Shows: {checklist.plain(said['after'])}"] if said.get("after") else []
        out += [f"Where: {checklist.plain(said['where'])}"] if said.get("where") else []
        out += [f"Not when: {checklist.plain(case)}" for case in said.get("not_when", [])]
        out.append("")
    return "\n".join([*out, checklist.TESTING, *(_test(c, record) for c in record["checks"])]) + "\n"


def _part(ask: threadrecord.Ask, plan: threadlog.Event, head: str) -> list[str]:
    """An ask's part of the plan, P<its number> serving S<its number>: what its plan says of it, for one a decision
    changed the words and why of the last decision that names it with no result, and no box."""
    n = threadlog.number(ask["id"], "R")
    said = plan["asks"].get(ask["id"], {})
    lines = [f"{head} P{n}. {checklist.plain(ask['text'])} (S{n})"]
    lines += [f"Before: {checklist.plain(said['before'])}"] if said.get("before") else []
    lines += [f"After: {checklist.plain(said['after'])}"] if said.get("after") else []
    lines += ["Folders: " + _each(said["folders"], "`")] if said.get("folders") else []
    # kept once the ask is done, as what it was built to (Ask.last_change; Ask.changed is None then)
    did = ask["last_change"]
    lines += [f"Changed: {checklist.plain(did['text'])}, because {checklist.plain(did['why'])}"] if did else []
    return [*lines, ""]


def _runs(c: threadrecord.Check) -> list[str]:
    """A check's `Runs:` line, what its agent said runs it, never a command read from the Mac: none for a check
    saved before ways were asked, which has no run (threadrecord._check), so an old thread's plan reads as it did."""
    return [f"Runs: {checklist.plain(c['run'])}"] if c["run"] else []


def _check_lines(c: threadrecord.Check) -> list[str]:
    """A check's lines in its plan: `Check:`, its `Runs:`, and for a CI job its PR's head doesn't report, the names
    it does (threadrecord.not_reported), so the agent can fix its run."""
    gone = checklist.plain(threadrecord.not_reported(c))
    return [f"Check: {checklist.plain(c['text'])}", *_runs(c), *([gone] if gone else [])]


def _plan(record: threadrecord.Record, plan: threadlog.Event) -> str:
    """The plan's text. A fix's: `## Cause`, then `## Fix` with a part for each ask and its checks' words (in lines
    that aren't `Test:` lines: the spec's Testing has those). A change's: `## Design`, `## Review Focus` from its
    risks (each `- Risk:` its words, and under it `Check:` the check that covers it: checklist.risks), and a part
    for each ask, with each of its checks that says what runs it (`Check:`, then `Runs:`).
    No line starts with the agent's words: each has its label first, so none reads as a line of
    another kind (a `Test passed:`, a heading, a fence)."""
    read = ["Standards read: " + _each(plan["standards"]), ""] if plan.get("standards") else []
    if record["work"] == "fix":
        out = [*read, "## Cause", f"Cause: {checklist.plain(plan.get('cause'))}", "", "## Fix"]
        for ask in record["asks"]:
            part = _part(ask, plan, "###")
            checks = [x for c in record["checks"] if c["ask"] == ask["id"] for x in _check_lines(c)]
            out += [*part[:-1], *checks, ""]
        return "\n".join(out[:-1]) + "\n"
    design = [
        *([f"Approach: {checklist.plain(plan['approach'])}"] if plan.get("approach") else []),
        *(
            f"Picked: {checklist.plain(d['picked'])}, because {checklist.plain(d['why'])}"
            for d in plan.get("decisions", [])
        ),
        *(
            f"Turned down: {checklist.plain(t['way'])}{checklist.WHY_NOT}{checklist.plain(t['why'])}"
            for t in plan.get("turned_down", [])
        ),
        *([f"Cost: {checklist.plain(plan['cost'])}"] if plan.get("cost") else []),
        *(["Reuses: " + _each(plan["reuses"], "`")] if plan.get("reuses") else []),
    ]
    texts = {c["id"]: c["text"] for c in record["checks"]}
    focus: list[str] = []
    for k in plan.get("risks", []):
        if checklist.plain(k.get("text")):  # a risk with no words is no line, and its check isn't said without it
            focus.append(f"- Risk: {checklist.plain(k['text'])}")
            focus += [f"  Check: {checklist.plain(texts[k['check']])}"] if k.get("check") in texts else []
    focus = focus or ([f"None: {checklist.plain(plan['no_risks'])}"] if plan.get("no_risks") else [])
    out = [*read, "## Design", *design, "", "## Review Focus", *focus, ""]
    for ask in record["asks"]:
        runs = [x for c in record["checks"] if c["ask"] == ask["id"] and _runs(c) for x in _check_lines(c)]
        out += [*_part(ask, plan, "##")[:-1], *runs, ""]
    return "\n".join(out[:-1]) + "\n"


def render(record: threadrecord.Record) -> tuple[str, Optional[str], Optional[str]]:
    """(the list's text, the spec's, the plan's) of a typed thread, from its record alone; a moved one's spec and
    plan from its old doc until a plan is saved (_doc_text), either None where the old doc had none. The plan's is None, no
    file, for a question, which has none, and for a fix or change whose plan isn't saved yet. Never an empty file:
    today's readers take a plan file with no part for a spec step as that part still to write (checklist._open_boxes),
    so a finished question would never read as finished; with no file they hold nothing once every step is ticked."""
    if record["moved"] is not None and not record["plan"]:
        doc = _moved_doc(record)
        return _list(record), _doc_text(doc, False), _doc_text(doc, True)
    plan = record["plan"] or {}
    planned = _plan(record, plan) if record["plan"] and record["work"] != "question" else None
    return _list(record), _spec(record, plan), planned


def _doc_text(doc: threadlog.MovedDoc, plan: bool) -> Optional[str]:
    """A moved thread's spec (plan False) or plan, while no plan is saved since, from its `moved` line's doc: its
    parts, and a plan's Design and notes, each line as the old file had it, so read_doc and read_plan read them as
    they did. None, no file written, for a side the doc hasn't: a file that wasn't there stays away."""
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
        out += [checklist.item_line(ln["text"], ln["done"]) if "done" in ln else ln["text"] for ln in x["lines"]]
        out += [""]
    return "\n".join(out[:-1]) + "\n"


def write(home: str, tid: str, company: str | None = None) -> list[str]:
    """Writes thread tid's list, spec and plan from its log in the data folder home, each only when its text
    differs (checklist.replace_changed), and returns the paths it replaced; [] for a thread that isn't typed, whose
    files are never touched, and for a list put away in done/, which isn't written again. A typed thread with no
    list gets one here, made and filed (checklist.make_list) under company, its project's key, else under the folder
    its ID names: the log is the record, so a list that couldn't be made at a save is made at the next event. The log is read, and the
    list looked up again, once the list's own lock is held: the later of two writers at once writes what the log
    says then, and a list archived while this writer waited gets nothing written where it was. A write that fails
    (no list in the index, a full disk) is said in errors.log and leaves each file not yet replaced whole, as it
    was; the files replaced before it are still returned."""
    try:
        events = threadlog.read(home, tid)
        if not threadrecord.typed(events):
            return []
        # a typed thread with no list (its first save, or one whose list couldn't be made then): made here, the one
        # place that makes one, from the log, under its project's key, else the folder its ID names
        c = checklist.by_id(tid) or checklist.make_list(
            company or tid.partition("/")[0], f"thread:{tid}", render(threadrecord.fold(events))[0], thread=tid
        )
        if not c:
            raise FileNotFoundError(f"no list for {tid}")
        if c["archived"]:
            return []

        def made() -> dict[str, str | None]:
            """The three texts by their paths, from the list and the log as they are once the lock is held; none
            for a list that was put away, or is gone, since it was first looked up."""
            now = checklist.by_id(tid)
            if not now or now["archived"]:
                return {}
            paths = [now["path"], *checklist.doc_paths(now["path"])]
            return dict(zip(paths, render(threadrecord.fold(threadlog.read(home, tid)))))

        return checklist.replace_changed(c["path"], made)
    except OSError:
        base.log_failure(f"threadfiles.write {tid}")
        return []


_UNREAD: set[str] = set()  # the threads whose log thread_of couldn't read, said once each in a process


def thread_of(home: str, p: str) -> str | None:
    """The typed thread whose own list is the file p, by the index and its log in the data folder home; None for
    any other list (an old thread's, one that is no one thread's own), which is written as today. A log that can't
    be read (a link where it should be, which threadlog never follows, or a permission refused) is no record of
    Shabash's, so its thread reads as an old one, as every thread did before its log was read here: said once in
    errors.log."""
    tids = checklist.threads_of_file(p)
    tid = threadid.resolve(next(iter(tids))) if len(tids) == 1 else None
    if not tid:
        return None
    try:
        log = threadlog.read(home, tid)
    except OSError:
        if tid not in _UNREAD:
            _UNREAD.add(tid)
            base.log_failure(f"threadfiles.thread_of {tid}: its log can't be read")
        return None
    return tid if threadrecord.typed(log) else None


def recorded(home: str, p: object) -> bool:
    """Whether the list at p is a recorded (typed) thread's (thread_of): the one rule every note about a thread's
    list, spec, plan or ticks asks before it's sent. Shabash writes those files from the log, so nothing in them is
    the agent's to write or tick, and none of those notes goes to its agent (the step plan's section 4). False for
    no list, and for every old thread, which is told what it was told before."""
    return isinstance(p, str) and bool(p) and thread_of(home, p) is not None


def sized(
    home: str, p: str, repos: Iterable[str] = (), follows: str | None = None, ignored: bool | None = None
) -> bool:
    """Shabash's own change to the head of the list at p (a repo its work reached, the thread it's built on, its
    work named as only files git ignores, or taken back), for a typed thread: a `sized` line by Shabash, these repos after the ones
    the record has, the thread it follows and ignored, each only when new, then its files. -> False for any other list: its caller writes the file as today. A log
    that can't be read or written is said in errors.log, and the files stay as they were."""
    try:
        tid = thread_of(home, p)
        if not tid:
            return False

        def made(log: int) -> threadlog.Event | None:
            now = threadrecord.fold(threadlog.events(log))
            e: threadlog.Event = {"by": threadlog.SHABASH, "kind": "sized"}
            more = [r for r in repos if r not in now["repos"]]
            if more:
                e["repos"] = [*now["repos"], *more]
            if follows and follows != now["follows"]:
                e["follows"] = follows
            if ignored is not None and ignored != now["ignored"]:  # False: named `not ignored`, taken back
                e["ignored"] = ignored
            return e if len(e) > 2 else None

        if threadlog.append_made(home, tid, made) is not None:
            write(home, tid)
    except (OSError, ValueError):
        base.log_failure(f"threadfiles.sized {p}")
    return True


KIND = threadview.KIND  # whose a check is, as a `Test` line's kind


def checks(record: threadrecord.Record) -> list[TestLine]:
    """A typed thread's checks as the Work tab and Testing draw them, from its record and never from its files'
    words: each a `Test` line as checklist.tests_in reads one (its words, whose it is, the spec step it checks, and
    its result and who made it only while that result stands, so every count reads as today), and with it its ID,
    which a press sends back, its state (kinds.CHECK_STATES; `unrecorded` for an agent's check with no result when
    the agent that saved the plan has hooks that can't tell how a run went: agents' tells_passed), whether it's
    stale, who made its last result and the commit that ran on, 7 long, and, for a check that is the agent's, that
    agent's short name (the one that saved the plan) and how it's run (its way and run, saved since 3 Dec: a test's
    links to its file), and a CI check's result its job's page. One a decision closed is left out, as its line in the
    spec is no check's."""
    saved = (record["plan"] or {}).get("by", "").partition(":")
    agent = agents.of({"agent": saved[2]}) if saved[0] == "agent" else None
    told = not agent or agents.get(agent).tells_passed
    out: list[TestLine] = []
    for c in record["checks"]:
        if c["state"] == "closed":
            continue
        blank = c["state"] == "todo" and c["whose"] == "agent" and not told
        t: TestLine = {"text": c["text"], "kind": KIND[c["whose"]], "id": c["id"]}
        if c["ask"]:
            t["part"] = threadview.spec_id(c["ask"])
        t["state"], t["stale"] = "unrecorded" if blank else c["state"], c["stale"]
        if c["state"] == "passed" or c["state"] == "failed":
            t["result"] = c["state"]
        if agent and c["whose"] == "agent":
            t["agent"] = agents.short(agent)
        if c["by"]:
            t["by"] = threadview.by(c["by"])
        if c["sha"]:
            t["sha"] = c["sha"][:7]
        if c["way"] and c["run"]:
            t["way"], t["run"] = c["way"], c["run"]
        if c["url"]:
            t["url"] = c["url"]
        out.append(t)
    return out


def steps(record: threadrecord.Record, items: list[ListStep]) -> list[ListStep]:
    """A typed thread's list steps (items, as checklist.read_file gives them from the record: threadview.steps) as
    the Work tab draws them, each with its commits (Ask.commits: the shas that name it, a review fix's included),
    listed where the step opens, its lines added and removed over them, only when every one of them was counted (a
    merge's never is: commit_asks), the thread's own PR a decision says did its work (Ask.pr), and its PRs' review
    comments made on one of them, by any whole sha it has had
    (Commit.ids), as GitHub and the hooks both give it (reviews): a comment made before a rebase stays on its step.
    Matched by the ask's ID each step carries; a question's step (Q<n>) is never an ask's."""
    by, said = {a["id"]: a for a in record["asks"]}, reviews(record)
    ids = {c["sha"]: c["ids"] for c in record["commits"]}
    counts = {c["sha"]: (c["added"], c["removed"]) for c in record["commits"]}
    out: list[ListStep] = []
    for x in items:
        a = by.get(x.get("id", ""))
        y: ListStep = {**x}
        if a and a["pr"]:
            y["pr"] = a["pr"]
        if a and a["commits"]:
            y["commits"] = a["commits"]
            each = [counts.get(s, (None, None)) for s in a["commits"]]
            if all(add is not None and rm is not None for add, rm in each):
                y["added"], y["removed"] = sum(add or 0 for add, _ in each), sum(rm or 0 for _, rm in each)
            made = {i for s in a["commits"] for i in ids.get(s, [s])}
            on = [c for c in said if c["sha"] in made]
            if on:
                y["reviews"] = on
        out.append(y)
    return out


def reviews(record: threadrecord.Record) -> list[ReviewComment]:
    """A typed thread's PRs' review comments (Record.reviews), each with its PR's number, as the Work tab draws them:
    each under the step whose commits hold the commit it was made on, by sha (steps), and counted on its PR's link,
    by number."""
    out: list[ReviewComment] = []
    for n, cs in record["reviews"].items():
        for c in cs:
            x: ReviewComment = {**c}
            x["pr"] = n
            out.append(x)
    return out


def decisions(record: threadrecord.Record) -> list[DecisionLine]:
    """A typed thread's decisions made after its plan (each `decision` line, add_decision's), in the order made, as
    the Work tab's Decisions lists them: its ID, words and why, the result it closed with, and what it names, by
    that thing's words (an ask's, a check's) or a commit's sha, 7 long. One that names a question is that
    question's answer, which the list's `You:` step already shows, so it isn't listed twice."""
    asks = {a["id"]: a["text"] for a in record["asks"]}
    checks = {c["id"]: c["text"] for c in record["checks"]}
    lines = {d["at"]: d["text"] for d in record["dropped_lines"]}  # a moved thread's `You:` steps taken off
    out: list[DecisionLine] = []
    for d in record["decisions"]:
        if d.get("question"):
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


PR = checklist.PR  # beside the list: the description of the thread's PR (write_pr), moved with it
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
    return checklist.beside(lst, PR)


def pr_file(p: str) -> bool:
    """Whether p is a PR description Shabash writes (write_pr): `<list>.pr.md` beside a list the index files under a
    thread, found by the index and never by its name alone."""
    return p.endswith(PR) and bool(checklist.threads_of_file(p[: -len(PR)] + ".md"))


def _left(record: threadrecord.Record, tests: list[TestLine]) -> list[str]:
    """What a person still has to do before the PR finishes the work: each ask not done or closed, each question
    unanswered and each check of the person's or a teammate's not passed, by its ID."""
    p = checklist.plain
    out = [f"{p(a['text'])} ({a['id']})" for a in record["asks"] if threadrecord.holding(a)]
    out += [f"{p(q['text'])} ({q['id']})" for q in record["questions"] if q["answer"] is None]
    out += [f"Try: {p(t['text'])} ({t['id']})" for t in tests if t["kind"] != "claude" and t["state"] != "passed"]
    return [checklist.item_line(x) for x in out]


def _does(record: threadrecord.Record, plan: threadlog.Event) -> list[str]:
    """Each ask, ticked as its list is, with its kind and its state, and, once it's done, what it gives (a closed one:
    its result and why), after a fix's cause."""
    p = checklist.plain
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
        out.append(checklist.item_line(said, a["state"] in ("done", "closed")))
    return out


def _ran(t: TestLine) -> str:
    """A check as its PR says it: its ID, its state, who made its result and the commit that ran on, its words and
    its ask; whose to try, when it isn't the agent's."""
    said = " · ".join(x for x in (t["id"], STATE[t["state"]], t.get("by") or t.get("agent"), t.get("sha")) if x)
    ask = f" (R{t['part'][1:]})" if t.get("part") else ""
    return f"- {said}: {checklist.plain(t['text'])}{ask}{WHOSE[t['kind']]}"


def _decided(record: threadrecord.Record, plan: threadlog.Event) -> list[str]:
    """The plan's picks and the ways it turned down, then each decision made since, by its ID."""
    p = checklist.plain
    out = [f"- {d['id']} Picked: {p(d['picked'])}, because {p(d['why'])}" for d in plan.get("decisions", [])]
    out += [f"- Turned down: {p(t['way'])}{checklist.WHY_NOT}{p(t['why'])}" for t in plan.get("turned_down", [])]
    out += [
        f"- {d['id']}: {p(d.get('text'))}" + (f", because {p(d['why'])}" if d.get("why") else "")
        for d in record["decisions"]
    ]
    return out


def _risks(record: threadrecord.Record, plan: threadlog.Event) -> list[str]:
    """Each risk with words, by its ID, and the check that covers it; else why there are none."""
    p, ids = checklist.plain, {c["id"] for c in record["checks"]}
    out = [
        f"- {k['id']} {p(k['text'])}" + (f" (checked by {k['check']})" if k.get("check") in ids else "")
        for k in plan.get("risks", [])
        if p(k.get("text"))
    ]
    return out or ([f"None: {p(plan['no_risks'])}"] if plan.get("no_risks") else [])


def pr_text(record: threadrecord.Record) -> str:
    """The PR's description from the record, in prbody's order: `## Before you merge` (_left, else
    prbody.NOTHING_LEFT), what it does, each check with its result, who made it and its commit, the decisions and the
    risks; a part with nothing in it is left out. The `## Review` part is the reviewer's to add."""
    plan = record["plan"] or {}
    closed = {a["id"] for a in record["asks"] if a["state"] == "closed"}
    ask_of = {c["id"]: c["ask"] for c in record["checks"]}
    tests = [t for t in checks(record) if ask_of.get(t["id"]) not in closed]  # a closed ask's checks hold nothing
    parts = (
        (prbody.BEFORE, _left(record, tests) or [prbody.NOTHING_LEFT]),
        (prbody.DOES, _does(record, plan)),
        (prbody.TESTING, [_ran(t) for t in tests]),
        (prbody.DECISIONS, _decided(record, plan)),
        (prbody.RISKS, _risks(record, plan)),
    )
    return "\n\n".join("\n".join([head, *lines]) for head, lines in parts if lines) + "\n"


def write_pr(home: str, tid: str) -> str | None:
    """Writes thread tid's PR description (pr_text) beside its list, whole, and returns its path; None for a thread
    that isn't typed, one with no list, or a write that fails, which is said in errors.log: its caller asks for the
    description as it does for an old thread."""
    try:
        events = threadlog.read(home, tid)
        c = checklist.by_id(tid) if threadrecord.typed(events) else None
        if not c or c["archived"]:
            return None
        p = pr_path(c["path"])
        checklist.replace_below(checklist.ROOT, p, pr_text(threadrecord.fold(events)))
        return p
    except OSError:
        base.log_failure(f"threadfiles.write_pr {tid}")
        return None
