"""An old thread, one from before the record, read once into the lines that move it into its log (docs/THREAD-RECORD.md
step 6; its plan's section 3 and P2): its `moved` line, and the `named`, `sized`, `commit` and `pr` lines its log
lacks. moved_line only reads and returns them; the move at app open writes them (P3).

Every file is read through today's own readers: the list by listread.read_file (its steps, the lines under them,
its header lines) and its dropped steps from the record of steps (kept_steps, below), its `Test:` lines by tests_in and its doc's by
and_doc_tests, the spec by read_doc, the plan by read_plan and its open boxes by open_parts, the commit stamps by
commit_asks.stamped and the PR stamps by prmarks.stamps_of. Nothing is linked that an ID doesn't settle:

  an ask      R<n> from its step's `(S<n>)` only when that S-id is on exactly one step (one taken off counted too);
              every other step gets an ID minted after the highest S-id the list, the spec and the plan use, so no
              minted ask names a spec part
  a check     tied to an ask only through the spec part it's under (an S-id an ask has), or a plan part serving
              exactly one such S-id; one under `## Testing`, on the list, or under a part serving several: none
  a commit, a PR, the thread's kind (fix, change, question), a `You:` step's pick and answer: none

Each header line a reader acts on goes where a typed thread keeps it: its name and `Short:` in `named`; `Owner:`,
`Repos:`, `Carries on:`, `Company:`, `Files: ignored by git`, `Route:` and `Scope:` in `sized`; its Hand-off, Proof
and task lines in `moved`; `Merged in #` as a `pr` line. The list's lines of no known kind (a note, a heading of its
own, a Follow-up line ticked) are kept in `other_lines` word for word, in order, for the thread's notes file alone.

kept_steps keeps the list's record of steps as every read of a list did before the move: the one thing a call can
write. Nothing but the move reads that record (an unrecorded list's step taken off unticked holds nothing)."""

from __future__ import annotations

import datetime, json, os, re

import agents, base, belowfiles, checklist_text, commit_asks, endsteps, kinds, listchecks, listindex, listread, liststeps, own, prmarks, threaddocs, threadfiles, threadid
import threadlog, threadrecord

TYPE_CHECKING = False  # true only for a type checker: these imports are for hints
if TYPE_CHECKING:
    from typing import Callable, Collection, Iterable, Mapping, Optional

    from records_carried import DocPart, DocRead, ListFile, ListStep, PlanRead, StepEntry, TestLine

    Line = Mapping[str, object]  # a line as a writer hands it to the log (threadlog.append_all)
    Marks = dict[str, list[dict[str, object]]]  # each thread's marks, by its ID
    # a line under Follow-up or In review as kept_steps follows it: its words, whether it's ticked, and whether it's
    # under Follow-up (True) or In review (False)
    _There = tuple[str, bool, bool]

WHOSE: dict[str, kinds.CheckWhose] = {"claude": "agent", "you": "you", "team": "team", "time": "you"}  # a Test kind's
# the header lines the record keeps (sized, named, moved, pr) and a check's: each line read so is no other line
KNOWN = (
    checklist_text.CARRIES_ON,
    checklist_text.OWNER,
    checklist_text.IGNORED,
    checklist_text.HANDOFF,
    checklist_text.COMPANY,
    checklist_text.SHORT,
    checklist_text.PROOF,
    checklist_text.REPOS,
    checklist_text.MERGED_IN,
    checklist_text.ROUTE,
    checklist_text.SCOPE,
    checklist_text.TEST_LINE,
)


def moved_line(path: str, today: Optional[datetime.date] = None, by_thread: Optional[Marks] = None) -> list[Line]:
    """The lines that move the old thread whose own list is the file at path into its log, in the order they're
    written: a `named` line when the log has none, a `sized` line when the list has a header line for one and the
    log has none, the `moved` line, then a `commit` line for each commit stamped for the thread with no line in the
    log, and a `pr` line for each PR stamped for it with none, or for its `Merged in #` line's. [] for a list that
    is no one thread's own (none, or two), Shabash's draft, a list outside a company's folder, a thread whose log
    already holds an `ask` or `moved` line, and a cloud session's own thread (every mark naming it the cloud's).
    today: the day a step's wait is read against (checklist_text.waits_until). by_thread: every thread's marks
    (marks_by_thread), read once for a run over many lists."""
    tid = _thread(path)
    c = listread.read_file(path) if tid else None
    if not tid or not c or c["seeded"]:
        return []
    events = threadlog.read(listindex.DATA, tid)
    mine = (marks_by_thread() if by_thread is None else by_thread).get(tid, [])
    if threadlog.typed(events) or (mine and all(m.get("cloud") for m in mine)):
        return []
    c = _with_dropped(c)
    out: list[Line] = [*_named(c, events, mine), *_sized(c, events), _moved(c, today or datetime.date.today())]
    commits = [{k: v for k, v in e.items() if v is not None} for e in commit_asks.stamped(listindex.DATA, tid, events)]
    return out + commits + _prs(c, tid, events)


def marks_by_thread() -> Marks:
    """Every chat's marks, by the thread ID each names as it is now (marks.load_all), oldest first. marks is the
    engine's alone: the hook before a tool, which moves one thread (before_tool._sized_change), gives its own."""
    import marks

    out: Marks = {}
    for rows in marks.load_all().values():  # each chat's, oldest first
        for m in rows:
            tid = m.get("id")
            if isinstance(tid, str):
                out.setdefault(tid, []).append(dict(m))
    return out


def _thread(path: str) -> str | None:
    """The thread whose own list is the file at path, by the index (listindex.threads_of_file), as its ID is now;
    None for a list that is no one thread's own, one in a folder that holds no thread's (`_now`, `_jobs`: a name
    starting with `_`, as listread.by_id skips), or an ID that names no log."""
    company = os.path.relpath(path, listindex.ROOT).split(os.sep, 1)[0]
    tids = set() if company.startswith(("_", ".")) else listindex.threads_of_file(path)
    tid = threadid.resolve(next(iter(tids))) if len(tids) == 1 else None
    return tid if threadid.minted(tid) else None


def _named(c: ListFile, events: list[threadlog.Event], mine: list[dict[str, object]]) -> list[Line]:
    """The thread's `named` line, with the name its row shows today: the list's `# ` line (else its last mark's name)
    and its `Short:` line, with that mark's time and chat, filed for later when that mark was. None when the log's
    last `named` line already says that name and short name (a step 1 log the hook named as the list still says)."""
    last = mine[-1] if mine else {}
    title = c["title"] or last.get("task")  # the list's own `# ` line, which its row shows today, before a mark's
    said = [e for e in events if e["kind"] == "named"]
    # its `Short:` line only: with none its row shows the name, so where the log's name has a short one (a step 1
    # log), the name stands in for it, as a named line can't take a short name back
    short = checklist_text.short_of(c["text"]) or (title if any(e.get("short") for e in said) else None)
    if said and (said[-1].get("title"), said[-1].get("short")) == (title, short):
        return []
    line: dict[str, object] = {
        "by": threadlog.SHABASH,
        "kind": "named",
        "title": title if isinstance(title, str) else None,
        "short": short,
        "at": last.get("at") if isinstance(last.get("at"), str) else None,
        "sid": last.get("sid") if isinstance(last.get("sid"), str) else None,
        "filed": True if last.get("asked") else None,
    }
    return [{k: v for k, v in line.items() if v is not None}]


def _sized(c: ListFile, events: list[threadlog.Event]) -> list[Line]:
    """A `sized` line from the list's header lines (Owner, Repos, Carries on, Company, Files: ignored by git, Route
    and Scope, as save_task's would keep them) when it has one and the log has none; never its work, which no old
    list says."""
    if any(e["kind"] == "sized" for e in events):
        return []
    said = {
        "owner": c.get("owner"),
        "repos": list(c["repos"]) or None,
        "follows": c.get("follows"),
        "company": c.get("company"),
        "ignored": True if c.get("ignored") else None,
        "route": c.get("route"),
        "scope": c.get("scope"),
    }
    kept = {k: v for k, v in said.items() if v is not None}
    return [{"by": threadlog.SHABASH, "kind": "sized", **kept}] if kept else []


def _moved(c: ListFile, today: datetime.date) -> Line:
    """The `moved` line: section 3's mapping, each field only when it has something."""
    p, text = c["path"], c["text"]
    spec, plan = threaddocs.doc_texts(p)
    read_spec, read_plan = threaddocs.read_doc(p), threaddocs.read_plan(p)
    asks, questions, rids, order = _steps(c, _highest(c, read_spec, read_plan), today)
    review, follow, started, other = _lines(c)
    checks = _checks(p, text, rids, read_plan)
    doc = _doc(spec, read_spec, read_plan)
    # the old list was told to write its plan while its doc was there without one (threaddocs.doc_open), and the
    # checks whose line is a spec or plan part's, so the files written from the record keep each once (threadfiles)
    plan_due = (spec is not None or plan is not None) and threaddocs.open_parts(spec, plan) is None
    in_parts = [x["id"] for x, t in checks if t.get("part")]
    doc.update({k: v for k, v in (("plan_due", plan_due), ("in_parts", in_parts)) if v})
    line: dict[str, object] = {
        "by": threadlog.SHABASH,
        "kind": "moved",
        "list": os.path.relpath(p, listindex.ROOT),
        "asks": asks,
        "questions": questions,
        "order": order,
        "checks": [x for x, _ in checks],
        "review": review,
        "follow_up": follow,
        "started": started,
        "handoff": checklist_text.words(checklist_text.HANDOFF.search(text)),
        "proof": checklist_text.words(checklist_text.PROOF.search(text)),
        "task": c["task"],
        "doc": doc,
        "plan_open": [{"part": part, "text": t} for part, t in threaddocs.open_parts(spec, plan) or []],
        # with a tried check's box taken off and not agreed: no ask and no question, so nothing to put back as; the
        # rewrite keeps it in the notes (_write), never holding the thread
        "other_lines": other + [t for t in c["dropped"] if threadlog.tried(t)],
        # the `You:` steps taken off and not agreed, words whole: they can be no ask
        "dropped_lines": [t for t in c["dropped"] if threadlog.yours(t)],
    }
    return {k: v for k, v in line.items() if v}


def _sid(text: str) -> int | None:
    """The number of the spec id a step's words end with (`(S3)`: 3), as threaddocs.step_said reads it; None for none."""
    m = checklist_text.STEP_ID.search(text.rstrip())
    return int(m.group(1)[1:]) if m else None


def _highest(c: ListFile, spec: Optional[DocRead], plan: Optional[PlanRead]) -> int:
    """The highest S-id the list's steps (those taken off too), its spec's parts and its plan's parts use: minted
    IDs start after it, so none names a part."""
    parts = (spec["parts"] if spec else []) + (plan["parts"] if plan else [])
    ids = [x["id"] for x in parts] + [s for x in parts for s in x.get("serves", [])]
    said = [_sid(i["text"]) for i in c["items"]] + [_sid(t) for t in c["dropped"]]
    said += [threadlog.number(i, "S") for i in ids]
    return max([n for n in said if n is not None], default=0)


def _steps(
    c: ListFile, highest: int, today: datetime.date
) -> tuple[list[threadlog.MovedAsk], list[threadlog.MovedQuestion], dict[str, str], list[str]]:
    """(the asks, the `You:` steps as questions, {S-id: the ask it settles}, the IDs of the list's steps in the order
    it had them, a question among the asks: what comes next is read from that order). An ask is each step above In review and
    Follow-up that isn't the person's or a tried check's box (read as that check), then each step taken off and not
    agreed (dropped); its ID is R<n> from its one step's `(S<n>)`, else minted after highest, in order. A person's
    step taken off is no ask and no question: an ask can't be one, and a question can't be taken off; it's kept, words
    whole, in the `moved` line's dropped_lines (_moved), so it holds the thread as it did."""
    count: dict[int, int] = {}
    for n in map(_sid, [i["text"] for i in c["items"]] + c["dropped"]):
        if n is not None:
            count[n] = count.get(n, 0) + 1
    own = endsteps.ending(c)
    steps: list[tuple[str, Optional[ListStep], bool]] = [(i["text"], i, j in own) for j, i in enumerate(c["items"])]
    steps += [(t, None, False) for t in c["dropped"]]
    asks: list[threadlog.MovedAsk] = []
    questions: list[threadlog.MovedQuestion] = []
    rids: dict[str, str] = {}
    order: list[str] = []
    for t, item, ending in steps:
        if threadlog.yours(t) or threadlog.tried(t):
            if item is not None and threadlog.yours(t):
                questions.append({"id": f"Q{len(questions) + 1}", "text": t, "done": item["done"]})
                order.append(questions[-1]["id"])
            continue  # one taken off: in dropped_lines
        n = _sid(t)
        if n is not None and count[n] == 1:
            rid = rids[f"S{n}"] = f"R{n}"
        else:
            highest += 1
            rid = f"R{highest}"
        asks.append(_ask(rid, t, item, ending, today))
        order += [rid] if item is not None else []
    return asks, questions, rids, order


def _ask(rid: str, t: str, item: Optional[ListStep], ending: bool, today: datetime.date) -> threadlog.MovedAsk:
    """One step as its ask: its words without its spec id, its tick and the lines under it; item None for one taken
    off. own: Shabash's own step, never the work, as today's readers of the work tell one (endsteps.work_steps: an
    old list's ending). The first and last steps of an old list ("Standards that apply", standards.is_end) are the
    work to them, so they stay the work: marked own, a thread untouched for weeks read as waiting on the person or
    finished."""
    ask: threadlog.MovedAsk = {"id": rid, "text": threaddocs.step_said(t) or t, "done": bool(item and item["done"])}
    if item is None:
        ask["dropped"] = True
    if ending:
        ask["own"] = True
    if item and "kind" in item:
        ask["type"] = item["kind"]
    if item and "result" in item:
        ask["result"] = item["result"]
    if item and item.get("now"):
        ask["now"] = item["now"]
    if item and item.get("why"):
        ask["why"] = item["why"]
    if item and item.get("cause"):
        ask["cause"] = item["cause"]
    until = checklist_text.waits_until(t, today)
    if until:
        ask["until"] = until
    return ask


def _checks(
    p: str, text: str, rids: dict[str, str], plan: Optional[PlanRead]
) -> list[tuple[threadlog.MovedCheck, TestLine]]:
    """The list's `Test:` lines, then its doc's not on it (threaddocs.and_doc_tests), each tied to an ask only through
    the part it's under: a spec part whose S-id an ask has, or a plan part serving exactly one such S-id. Each with
    the line it was read from."""
    serves = {x["id"]: x.get("serves", []) for x in (plan["parts"] if plan else [])}
    by = {agents.name_agent(a): threadlog.agent(a) for a in kinds.AGENTS}
    by[threadlog.YOU] = threadlog.YOU
    out: list[tuple[threadlog.MovedCheck, TestLine]] = []
    for k, t in enumerate(threaddocs.and_doc_tests(p, listchecks.tests_in(text, steps=True)), 1):
        check: threadlog.MovedCheck = {"id": f"C{k}", "text": t["text"], "whose": WHOSE[t["kind"]]}
        part = t.get("part", "")
        spec = [part] if threadlog.number(part, "S") is not None else serves.get(part, [])
        if len(spec) == 1 and spec[0] in rids:
            check["ask"] = rids[spec[0]]
        _tried(check, t, by)
        out.append((check, t))
    return out


def _tried(check: threadlog.MovedCheck, t: TestLine, by: Mapping[str, str]) -> None:
    """A check's result, what went wrong, who tried it (by: the name a tried line gives them, to theirs) and its day."""
    if "result" in t:
        check["result"] = t["result"]
    if t.get("problem"):
        check["problem"] = t["problem"]
    if t.get("by", "") in by:
        check["by"] = by[t.get("by", "")]
    if t.get("until"):
        check["until"] = t["until"]


def _doc(spec: Optional[str], read_spec: Optional[DocRead], plan: Optional[PlanRead]) -> dict[str, object]:
    """The spec and plan as the drawer reads them (read_doc, read_plan), in the `moved` line's shape; {} with
    neither."""
    doc: dict[str, object] = {
        "spec": [_part(x) for x in (read_spec["parts"] if read_spec else [])],
        "plan": [_part(x) for x in (plan["parts"] if plan else [])],
        "notes": [_part(x) for x in (plan["notes"] if plan else [])],
        "design": (plan["design"] if plan else None) or [],
        "standards": (plan["read"] if plan else read_spec["read"] if read_spec else []),
        "risks": [{k: v for k, v in r.items() if v} for r in (plan["risks"] if plan else [])],
        "holds_plan": spec is not None and threaddocs.holds_plan(spec),
    }
    return {k: v for k, v in doc.items() if v}


def _part(x: DocPart) -> dict[str, object]:
    """A spec's or plan's part as the `moved` line keeps it: its id (none for a note), its title (none for a heading
    that says only its id), the spec ids it serves and its lines, a box's with its tick."""
    out: dict[str, object] = {"lines": [dict(ln) for ln in x["lines"]]}
    if x["id"]:
        out["id"] = x["id"]
    if x["title"]:  # `## P1.` says no title
        out["title"] = x["title"]
    if x.get("serves"):
        out["serves"] = list(x.get("serves", []))
    return out


def _lines(c: ListFile) -> tuple[list[threadlog.MovedLine], list[str], list[threadlog.MovedStart], list[str]]:
    """(In review's steps, Follow-up's lines not ticked in order, those started as their own task by their place,
    the list's lines of no known kind, word for word). A line is known when today's readers read it: the list's name,
    a header line (KNOWN), a step and the lines under it that checklist_text.step_line reads, a `Test` line, the Testing,
    In review and Follow-up headings and their steps. The regions are checklist_text.parse's: In review up to Follow-up,
    Follow-up to the end."""
    text = c["text"]
    lines = text.splitlines()
    follow = checklist_text.FOLLOW.search(text)
    head = text[: follow.start()] if follow else text
    review = checklist_text.REVIEW.search(head)
    # each region's first line, by the lines before it (a heading always starts a line)
    at_follow = len(head.splitlines())
    at_review = len(head[: review.start()].splitlines()) if review else at_follow
    named, under = _title_line(lines), False  # under: the lines below are a step's, as parse reads them
    other: list[str] = []
    for k, line in enumerate(lines[:at_review]):
        item = checklist_text.ITEM.match(line)
        if item:
            under = item.group(1) != ">"
            other += [] if under else [line]  # `[>]` above Follow-up: parse reads no step there
        elif under and checklist_text.is_under_step(line):
            other += [] if _under(line) or _known(line) else [line]
        elif line.strip():
            under = False
            other += [] if k == named or _known(line) else [line]
    other += [
        x for x in lines[at_review + 1 : at_follow] if x.strip() and not checklist_text.ITEM.match(x) and not _known(x)
    ]
    review_steps: list[threadlog.MovedLine] = [{"text": x["text"], "done": x["done"]} for x in c.get("review", [])]
    follow_up, started, rest = _follow(lines[at_follow + 1 :])
    return review_steps, _in_order(follow_up, started, c["follow_up"]), started, other + rest


def _in_order(follow: list[str], started: list[threadlog.MovedStart], said: list[str]) -> list[str]:
    """Follow-up's lines in the order today's reader gives them (said: checklist_text.parse's, which reads an In review
    step written below Follow-up before Follow-up's own), the started ones kept at their places; as found when the
    lines aren't the same ones."""
    at = {s["at"] for s in started}
    rest = [x for k, x in enumerate(follow) if k not in at]
    if sorted(rest) != sorted(said):
        return follow
    queue = iter(said)
    return [x if k in at else next(queue) for k, x in enumerate(follow)]


def _title_line(lines: list[str]) -> int | None:
    """Which line is the list's name, as checklist_text.title_of reads it: its first `# ` line, else its first line."""
    heads = [k for k, x in enumerate(lines) if x.strip().startswith("# ")]
    k = next(iter(heads or [k for k, x in enumerate(lines) if x.strip()]), None)
    return k if k is not None and checklist_text.title_of(lines[k]) is not None else None


def _known(line: str) -> bool:
    """A line today's reader reads on its own: a header line the record keeps or a `Test` line (KNOWN), the task's,
    the Testing heading or Shabash's draft mark. A `Test` line indented under its step is read too (tests_in)."""
    s = line.rstrip()
    return (
        any(r.match(s) for r in KNOWN)
        or bool(checklist_text.TEST_LINE.match(s.lstrip()))
        or s.startswith("The task: ")
        or s.strip() in (checklist_text.TESTING, checklist_text.SEEDED)
    )


def _under(line: str) -> bool:
    """A line under a step that checklist_text.step_line reads: its kind and result, or its Now, Why or Cause."""
    probe: ListStep = {"text": "", "done": False}
    checklist_text.step_line(probe, line)
    return len(probe) > 2


def _follow(lines: list[str]) -> tuple[list[str], list[threadlog.MovedStart], list[str]]:
    """(Follow-up's lines not ticked, in order: those checklist_text.parse lists, and those started as their own task;
    each started one by its place, with the branch it went to; its other lines)."""
    follow: list[str] = []
    started: list[threadlog.MovedStart] = []
    other: list[str] = []
    for line in lines:
        item, said = checklist_text.ITEM.match(line), checklist_text.follow_text(line)
        if item and item.group(1) == ">":
            words, _, went = item.group(2).partition("→")
            branch = went.strip().strip("`").strip()
            started.append({"at": len(follow), "branch": branch} if branch else {"at": len(follow)})
            follow.append(words.rstrip())
        elif said is not None:
            follow.append(said)
        elif line.strip() and not _known(line):
            other.append(line)
    return follow, started, other


def _prs(c: ListFile, tid: str, events: list[threadlog.Event]) -> list[Line]:
    """A `pr` line for each PR stamped for the thread whose number has no line in its log, as its stamp says it,
    then one for the PR its `Merged in #` line names when nothing else did."""
    have = {e.get("number") for e in events if e["kind"] == "pr"}
    out: list[Line] = []
    for m in prmarks.stamps_of(tid, listindex.DATA):
        if m.get("number") not in have:
            said = {k: m.get(k) for k in ("at", "url", "how", "sid", "branch", "repo")}
            kept = {k: v for k, v in said.items() if isinstance(v, str) and v}
            out.append({"by": threadlog.SHABASH, "kind": "pr", "number": m.get("number"), **kept})
    merged = c.get("merged_in")
    if merged is None:
        return out
    # the PR its list was put away with, marked so, so the record says which one shipped it (threadrecord merged_in):
    # on its stamp's line, else a line of its own, even where the log has one for that number from before the move
    stamped = [k for k, e in enumerate(out) if e.get("number") == merged]
    if stamped:
        out[stamped[0]] = {**out[stamped[0]], "merged": True}
    else:
        out.append({"by": threadlog.SHABASH, "kind": "pr", "number": merged, "merged": True})
    return out


# ---------- the move at app open (P3) ----------

MOVE_FILE = "thread-move.json"  # the data folder's: {"done": true} once a pass moved nothing; "checked" once rechecked
PASSES_MAX = 3  # a pass moves what an old hook made while the one before ran; the last finds nothing to move


def move_old_threads(today: Optional[datetime.date] = None) -> dict[str, object] | None:
    """The move, once per Mac, at app open before anything reads a list (server.py, after migrate_ids): every old
    thread's lines written to its log (move), skipping one whose log holds a `moved` or `ask` line, so a move stopped
    after any thread starts again at the next. Before a pass moves anything, one backup of every file it may change
    (backup). Passes repeat until one moves nothing with nothing failed; then MOVE_FILE says done and later opens do
    no work. A thread that can't be read or written is said in errors.log and left for the next open. -> {"moved",
    "failed", "backups"}, or None when it ran before."""
    if _state().get("done"):
        return None
    # skip: no lines to move this run (a cloud session's, a draft), or moved by an earlier pass
    by_thread, skip = marks_by_thread(), set[str]()
    moved, failed, backups = 0, 0, list[str]()
    for _ in range(PASSES_MAX):
        todo = _old(skip)
        if not todo:
            break
        backups.append(backup(todo))
        n = failed = 0
        for p, tid in todo:
            try:
                n += int(move(p, tid, by_thread, today))
                skip.add(tid)  # moved, or nothing to move: a later pass looks only at threads an old hook made since
            except (OSError, ValueError):
                failed += 1
                base.log_failure(f"oldthreads.move {p}")
        moved += n
        if not n:
            break
    else:
        failed = 1  # still moving at the last pass: the next open goes on
    if not failed:
        _save_state({**_state(), "done": True, "at": base.format_local_time()})
    return {"moved": moved, "failed": failed, "backups": backups}


def _old(skip: Collection[str] = ()) -> list[tuple[str, str]]:
    """(each list, its thread) of every old thread not in skip: a list one thread's own whose log holds no `moved` or
    `ask` line."""
    lines = (threadlog.MOVED_LINE, threadlog.ASK_LINE)
    return [
        (p, tid)
        for p, tid in _lists()
        if tid not in skip and not any(threadlog.holds(listindex.DATA, tid, b) for b in lines)
    ]


def _lists() -> list[tuple[str, str]]:
    """(each list, its thread) of every list one thread's own (_thread), in each company's folder (never `_now`,
    `_jobs`: a name starting with `_`)."""
    root = listindex.ROOT
    companies = sorted(c for c in own.listdir(root) if not c.startswith(("_", "."))) if own.isdir(root) else []
    out = [(p, _thread(p)) for company in companies for p in listindex.lists_of(company)]
    return [(p, tid) for p, tid in out if tid]


def _sides(p: str) -> list[str]:
    """The files the move writes for the open list at p: it, its spec, its plan and its notes."""
    return [p, *threaddocs.doc_paths(p), threaddocs.notes_path(p)]


def backup(todo: list[tuple[str, str]]) -> str:
    """One archive, only the person can read (migrate_ids.backup), of every file the move may change for these
    threads, as it is: each open list's files (_sides), each log and the record of steps (steps_root).
    -> its path."""
    import migrate_ids

    steps = [os.path.join(top, n) for top, _, files in own.walk(steps_root()) for n in files]
    logs = [threadlog.path(listindex.DATA, tid) or "" for _, tid in todo]
    files = [x for p, _ in todo if _open_list(p) for x in _sides(p)] + logs + steps
    return migrate_ids.backup(listindex.DATA, [x for x in files if x], "thread-move")


def _open_list(p: str) -> bool:
    return (os.sep + "done" + os.sep) not in p  # a list put away in done/ is never written


def move(p: str, tid: str, by_thread: Marks, today: Optional[datetime.date] = None) -> bool:
    """One old thread into its log, under its list's lock and its log's: its lines (moved_line) in one append_all,
    and, for an open list, its list, spec and plan written from the record and its list's lines of no known kind
    added to its notes, the `moved` line carrying the list's identity as written (ident). Whether it wrote. A file
    written and then not kept by the log (a full disk) is put back as it was. Raises OSError, ValueError."""

    def make(log: int) -> list[Line]:
        if threadlog.typed(threadlog.events(log)):
            return []  # moved, or typed, while this one waited
        lines = moved_line(p, today, by_thread)
        if lines and _open_list(p):
            _write(p, log, lines, was)
        return lines

    with listindex.held(_company(p)):
        was = {x: _text(x) for x in _sides(p)} if _open_list(p) else {}
        try:
            return bool(threadlog.append_all(listindex.DATA, tid, make, new=True))
        except BaseException:
            _put_back(was)
            raise


def recheck(today: Optional[datetime.date] = None) -> int:
    """Once, after the new hooks are in (server.py's refresh_hooks): each moved open thread whose list an agent or an
    older build's hook changed between the move and then (its identity isn't the `moved` line's, and its text isn't
    what the record writes now) moved again from the list as it is, keeping the checks and doc the last `moved` line
    read, which only the list's edit could have changed. The newer `moved` line is the one fold starts from. After it,
    every change to those files is Shabash's own. -> how many were moved again."""
    if _state().get("checked"):
        return 0
    again = 0
    for p, tid in _lists():
        try:
            if _open_list(p) and threadlog.holds(listindex.DATA, tid, threadlog.MOVED_LINE):
                again += _again(p, tid, today)
        except (OSError, ValueError):
            base.log_failure(f"oldthreads.recheck {p}")
    _save_state({**_state(), "checked": True})
    return again


def _again(p: str, tid: str, today: Optional[datetime.date]) -> int:
    def make(log: int) -> Line | None:
        events = threadlog.events(log)
        last = [e for e in events if threadlog.moved(e)][-1:]
        if not last or last[0].get("ident") == _ident(own.stat(p)):
            return None
        if _text(p) == threadfiles.render(threadrecord.fold(events))[0]:
            return None  # Shabash's own write since: the record's list as it is
        c = listread.read_text(p)
        if not c:
            return None
        line = dict(_moved(_with_dropped(c), today or datetime.date.today()))
        for k in ("checks", "doc", "plan_open"):
            line.pop(k, None)
            if last[0].get(k):
                line[k] = last[0][k]
        lines: list[Line] = [line]
        _write(p, log, lines, was)
        return lines[0]

    with listindex.held(_company(p)):
        was = {x: _text(x) for x in _sides(p)}
        try:
            return int(threadlog.append_made(listindex.DATA, tid, make) is not None)
        except BaseException:
            _put_back(was)
            raise


def _write(p: str, log: int, lines: list[Line], was: dict[str, Optional[str]]) -> None:
    """The open list at p's files written from the record its log will hold once these lines are added (numbered
    after its last line, as append_all numbers them, and read as the log reads them), each only where its text
    differs; every line of the old list, spec and plan the new ones don't hold added to the notes file (_dropped); and
    the list's identity as written set on the `moved` line."""
    last = max((n for r in threadlog.records(log) if isinstance(n := r.get("n"), int)), default=0)
    now = json.loads(json.dumps([{"n": last + k, "at": base.format_local_time(), **e} for k, e in enumerate(lines, 1)]))
    texts: list[Optional[str]] = list(threadfiles.render(threadrecord.fold([*threadlog.events(log), *now])))
    notes = _dropped([(x, was[x], t) for x, t in zip(_sides(p), texts)])
    # the moved line's other lines no file held (a tried check's box taken off the list), whole, in order
    moved = next(e for e in lines if e.get("kind") == "moved")
    said = moved.get("other_lines")
    off = [t for t in (said if isinstance(said, list) else []) if isinstance(t, str) and t not in (was[p] or "")]
    notes += (
        "\n".join([*([""] if notes else []), "## Taken off the list before it moved into the record", *off, ""])
        if off
        else ""
    )
    if notes:
        had = was[threaddocs.notes_path(p)]
        texts.append((had.rstrip("\n") + "\n\n" if had else "") + notes)
    for x, text in zip(_sides(p), texts):
        if text is not None and text != was[x]:
            # a file rewritten keeps the time it last changed: the move isn't work, so a thread untouched for weeks
            # still reads as untouched (its row's age is its list's time)
            at = own.stat(x).st_mtime_ns if was[x] is not None else None
            belowfiles.replace_below(listindex.ROOT, x, text)
            if at is not None:
                os.utime(x, ns=(at, at))
    i = next(k for k, e in enumerate(lines) if e.get("kind") == "moved")
    lines[i] = {**lines[i], "ident": _ident(own.stat(p))}


FROM = ("list", "spec", "plan")  # the notes' heading for the lines each file had that its rewrite doesn't (_dropped)


def _dropped(files: list[tuple[str, Optional[str], Optional[str]]]) -> str:
    """The notes' text for every line the old list, spec and plan had (files: each path, its text before, its text
    now, None where it isn't rewritten) that none of the files holds now: whole and in order, under one heading for
    the file it came from, so nothing the person could open is lost. A line written back is one: a step by its words
    and tick whatever its spec id (_kept_as), a check or a header line as it was. "" for none."""
    now = {_kept_as(ln) for _, old, new in files for ln in (new if new is not None else old or "").splitlines()}
    out: list[str] = []
    for name, (_, old, new) in zip(FROM, files):
        gone = [ln for ln in (old or "").splitlines() if new is not None and ln.strip() and _kept_as(ln) not in now]
        out += [f"## From the {name} before it moved into the record", *gone, ""] if gone else []
    return "\n".join(out[:-1]) + "\n" if out else ""


def _kept_as(line: str) -> str:
    """A line as the files written from the record would say it again: a step its tick and words without its spec id
    (one minted at the move gains one), any other line stripped."""
    m = checklist_text.ITEM.match(line)
    return f"[{m.group(1)}] {threaddocs.step_said(m.group(2))}" if m else line.strip()


def _put_back(was: dict[str, Optional[str]]) -> None:
    """Each file as it was before a move that wasn't kept: its text, or none where there was no file."""
    for x, text in was.items():
        if _text(x) == text:
            continue
        if text is None:
            os.unlink(x)
        else:
            belowfiles.replace_below(listindex.ROOT, x, text)


def _text(x: str) -> Optional[str]:
    try:
        return belowfiles.read_below(listindex.ROOT, x)[0]
    except FileNotFoundError:
        return None


def _ident(st: os.stat_result) -> dict[str, int]:
    return {"size": st.st_size, "mtime_ns": st.st_mtime_ns, "ino": st.st_ino}


def _company(p: str) -> str:
    return os.path.relpath(p, listindex.ROOT).split(os.sep, 1)[0]


def _state() -> dict[str, object]:
    """MOVE_FILE as saved; {} for none, or one that can't be read, which is said in errors.log: the move then runs, and
    skips every thread it moved by its log."""
    try:
        with own.open_text(os.path.join(listindex.DATA, MOVE_FILE)) as fh:
            d = json.load(fh)
        if not isinstance(d, dict):
            raise ValueError(f"{MOVE_FILE} holds no object")
        return d
    except FileNotFoundError:
        return {}
    except (OSError, ValueError):
        base.log_failure(f"oldthreads: {MOVE_FILE}")
        return {}


def _save_state(d: dict[str, object]) -> None:
    import filewrites

    filewrites.write_atomic(os.path.join(listindex.DATA, MOVE_FILE), json.dumps(d, indent=1, sort_keys=True))


# ---------- the record of steps: what an old list lost unticked ----------


def _follow_items(text: str, marks: str) -> list[str]:
    """The words of the checklist lines under Follow-up whose mark is one of marks."""
    m = checklist_text.FOLLOW.search(text)
    return [
        x.group(2)
        for x in map(checklist_text.ITEM.match, text[m.end() :].splitlines() if m else [])
        if x and x.group(1) in marks
    ]


def _started(text: str) -> list[str]:
    """The follow-ups already started as their own task ("- [>] Docs → `branch`"), by their words: still the list's."""
    return [re.sub(r"(?:(?<!\s)|(?!\s))\s*→.*$", "", t) for t in _follow_items(text, ">")]


def _with_dropped(c: ListFile) -> ListFile:
    """c, an old thread's list read from its text, with the steps taken off it unticked that the person hasn't agreed
    to drop (kept_steps), counted in its total, as every read of it gave them before the move. A step moved under
    Follow-up or In review is still the list's, read word for word there, never as dropped."""
    if c.get("recorded") or c["archived"]:
        return c
    text = c["text"]
    moved = c["follow_up"] + _started(text)
    # word for word: In review's steps, and Follow-up's ticked ones (follow_up leaves those out), ticked or not
    review, ticked = checklist_text.review_in(text), _follow_items(text, "xX")
    same = [r["text"] for r in review] + ticked
    done = [r["text"] for r in review if r["done"]] + ticked
    c["dropped"] = kept_steps(c["path"], c["items"], c["seeded"], moved, same, done)
    c["total"] += len(c["dropped"])
    return c


def steps_root() -> str:
    """Where every step each company's lists ever had is kept (kept_steps): beside the checklists folder, never in it,
    since Claude may edit that folder, so a list made shorter there can't take its old steps, or the person's say on
    them, with it."""
    return os.path.join(os.path.dirname(listindex.ROOT), "steps")


_LEDGERS: dict[str, tuple[tuple[int, int, int], dict[str, object]]] = {}  # steps.json path -> (its stat, parsed)
_LEDGERS_MAX = 64  # companies, as _INDEXES


def _ledger_at(p: str) -> tuple[str, str, str] | None:
    """(the company's folder name, its record of steps, the list's name in it) for a company's open list at p; None
    for anything else (the task mailbox, a job, a list put away)."""
    names = belowfiles.names_below(listindex.ROOT, p)
    if not names or len(names) < 2 or names[0].startswith(("_", ".")) or names[1] == "done":
        return None
    return names[0], os.path.join(steps_root(), names[0], "steps.json"), "/".join(names[1:])


def _ledger(lp: str, copy: bool = True) -> dict[str, object]:
    """A company's record of steps ({list: {"steps": [[text, ticked when last seen]], "gone": [taken off unticked],
    "agreed": [gone, and the person said drop it], "parked": [[a Follow-up or In review line steps moved to, ticked
    when last seen]], "seen": [the Follow-up and In review lines at the last read]}}), a fresh dict
    the caller may change; {} when there's none or it doesn't parse. Parsed again only when the file changed.
    copy=False hands back the kept dict itself, for a reader that never changes it: copying the whole record for
    each list read would be a large part of building Work, once per list."""
    try:
        text, st = belowfiles.read_below(steps_root(), lp)
    except OSError:
        return {}  # no record yet
    key = (st.st_mtime_ns, st.st_size, st.st_ino)
    hit = _LEDGERS.get(lp)
    if hit and hit[0] == key:
        return json.loads(json.dumps(hit[1])) if copy else hit[1]
    try:
        parsed = json.loads(text)
    except ValueError:
        parsed = {}  # a broken record: the steps are recorded again from the lists as they are now
    d: dict[str, object] = parsed if isinstance(parsed, dict) else {}
    if len(_LEDGERS) >= _LEDGERS_MAX:
        _LEDGERS.clear()
    _LEDGERS[lp] = (key, d)
    return json.loads(json.dumps(d)) if copy else d


def _entry(d: dict[str, object], name: str) -> StepEntry:
    """One list's record in a company's record of steps, in its one shape."""
    got = d.get(name)
    e: dict[str, object] = got if isinstance(got, dict) else {}

    def said(k: str) -> list[object]:  # one of its lists, as the file has it
        return base.ensure_list(e.get(k))

    steps = [x for x in said("steps") if isinstance(x, list) and len(x) == 2 and isinstance(x[0], str)]
    parked = [x for x in said("parked") if isinstance(x, list) and len(x) == 2 and isinstance(x[0], str)]
    return {
        "steps": [(str(t), bool(x)) for t, x in steps],
        "gone": [str(x) for x in said("gone")],
        "agreed": [str(x) for x in said("agreed")],
        # the Follow-up and In review lines steps moved to, and whether each was seen ticked (kept_steps)
        "parked": [(str(t), bool(x)) for t, x in parked],
        # the Follow-up and In review lines at the last read, plain: which are new (kept_steps)
        "seen": [str(x) for x in said("seen")],
        # the steps Shabash told Claude to take off the list (an older build's told_off): taken off, they hold nothing
        "told": [str(x) for x in said("told")],
    }


def _save_entry(p: str, change: Callable[[StepEntry], None]) -> None:
    """Changes one list's record (change(entry) edits it in place) under the record's lock, read fresh inside it, so
    the person's say on a step is never lost to a write made at the same moment. A record that can't be written (a
    link, a full disk) raises its OSError to the caller, who says so or knows why it can do without (kept_steps,
    archive, rewrite_end)."""
    at = _ledger_at(p)
    if not at:
        return
    co, lp, name = at
    with listindex.held(co, steps_root()):
        d = _ledger(lp)
        e = _entry(d, name)
        change(e)
        if e == _entry(d, name):
            return
        d[name] = e
        # lists put away or gone: their record goes with them, so the file holds only open lists
        for k in [k for k in d if k != name and not listindex.is_file(os.path.join(listindex.ROOT, co, k))]:
            del d[k]
        belowfiles.replace_below(steps_root(), lp, json.dumps(d, indent=1, sort_keys=True), mode=0o600)


def _stems(t: object) -> set[str]:
    """A step's words cut to their stems ("Added" and "add", "users" and "user"), without glue words: how a step
    reworded is still known."""
    return {re.sub(r"(ing|ed|es|s)$", "", w) if len(w) > 4 else w for w in liststeps.step_words(t)}


def _alike(old: str, new: str) -> float:
    """How surely new is old reworded: the share of the shorter one's stems the other has (1.0 for the same words),
    0 below the bar (levers.STEP_ALIKE_PERCENT_MIN)."""
    import levers

    a, b = _stems(old), _stems(new)
    if not a or not b:
        return 0.0
    x = len(a & b) / min(len(a), len(b))
    return x if x * 100 >= levers.STEP_ALIKE_PERCENT_MIN else 0.0


def _pairs(old: list[str], now: list[str]) -> dict[int, int]:
    """{old step: the step it is now}, each one at most once: the same words first, then the surest rewordings. Two old
    steps never become one, so a step gone is never counted twice."""
    out: dict[int, int] = {}
    used: set[int] = set()
    plain = [base.make_plain_line(x).lower() for x in now]
    for j, t in enumerate(old):
        k = next((k for k, x in enumerate(plain) if k not in used and x == base.make_plain_line(t).lower()), None)
        if k is not None:
            out[j] = k
            used.add(k)
    scored = sorted(
        ((_alike(t, x), j, k) for j, t in enumerate(old) if j not in out for k, x in enumerate(now) if k not in used),
        key=lambda z: -z[0],
    )
    for score, j, k in scored:
        if score and j not in out and k not in used:
            out[j] = k
            used.add(k)
    return out


def _place(there: list[_There], texts: list[str], ks: list[int]) -> dict[int, int]:
    """Return which line of there each text is now, one to one.

    Each answer is one of ks.

    The same words first, then the surest rewording among Follow-up's lines (_pairs). An In review line matches by
    the same words only, since In review also holds steps there from the start and a loose match there would hide a
    real drop ("Write the migration" against "Migration applied with the commit").
    """
    out: dict[int, int] = {}
    for j, t in enumerate(texts):
        k = next(
            (
                k
                for k in ks
                if k not in out.values()
                and base.make_plain_line(there[k][0]).lower() == base.make_plain_line(t).lower()
            ),
            None,
        )
        if k is not None:
            out[j] = k
    rest = [j for j in range(len(texts)) if j not in out]
    loose = [k for k in ks if k not in out.values() and there[k][2]]
    for a, b in _pairs([texts[j] for j in rest], [there[k][0] for k in loose]).items():
        out[rest[a]] = loose[b]
    return out


def _parked_now(
    e: StepEntry, there: list[_There], old: list[str], pairs: dict[int, int]
) -> tuple[set[int], list[tuple[str, bool]], list[str]]:
    """Return the old steps moved to the list's ending, the parked lines now, and those gone from there.

    A step moved under Follow-up or In review is still the list's: the line it went to is kept on record (parked) and
    followed from read to read as the list's own steps are. Reworded there it's still there, seen ticked there it's
    done, and gone from there unticked it counts as taken off. Only a step with a line of its own there counts as
    moved: of two moved to one line, one counts. A parked line gone unticked whose place a new unticked Follow-up line
    took in the same write was rewritten, one for one, in order; new means not under Follow-up or In review at the
    last read.
    """
    held = _place(there, [t for t, _ in e["parked"]], list(range(len(there))))
    free = [k for k in range(len(there)) if k not in set(held.values())]
    gave = [j for j in range(len(old)) if j not in pairs]
    to = _place(there, [old[j] for j in gave], free)
    moved = {gave[a] for a in to}
    parked: list[tuple[str, bool]] = [
        (there[held[j]][0], was or there[held[j]][1]) for j, (_, was) in enumerate(e["parked"]) if j in held
    ]
    parked += [(there[k][0], there[k][1]) for a, k in to.items() if not e["steps"][gave[a]][1]]
    was_there = set(e["seen"])
    took_up = set(held.values()) | set(to.values())
    new = [
        k
        for k in free
        if k not in took_up
        and there[k][2]
        and not there[k][1]
        and base.make_plain_line(there[k][0]).lower() not in was_there
    ]
    left = [t for j, (t, was) in enumerate(e["parked"]) if j not in held and not was]
    parked += [(there[k][0], False) for k in new[: len(left)]]
    return moved, parked, left[len(new) :]


def _gone_now(
    e: StepEntry,
    items: list[ListStep],
    pairs: dict[int, int],
    moved: set[int],
    left: list[str],
) -> list[str]:
    """Return every step taken off the list unticked, the ones taken off before included.

    A step taken off before and back on the list now (put back, by Claude or the person) isn't gone: back as a new
    line of this write, or in its own words whatever else the write did. An unticked step whose place a new unticked
    step took in the same write was rewritten, not taken off, one for one, in order: the list is as long as before, so
    it can't have been shortened into finished ("Add the export button" -> "Put a Download CSV link in the toolbar").
    Nothing counts as taken off in a write that also ticked something (a step ticked, or a new ticked step).
    """
    now = [i["text"] for i in items]
    fresh = [k for k in range(len(items)) if k not in set(pairs.values())]
    ticked = any(items[k]["done"] and not e["steps"][j][1] for j, k in pairs.items()) or any(
        items[k]["done"] for k in fresh
    )
    taken = [*e["gone"], *(t for t in left if t not in e["gone"])]
    back = _pairs(taken, [now[k] for k in fresh])
    here = {base.make_plain_line(x).lower() for x in now}
    gone = [t for j, t in enumerate(taken) if j not in back and base.make_plain_line(t).lower() not in here]
    took = len([k for i, k in enumerate(fresh) if i not in set(back.values()) and not items[k]["done"]])
    lost = [j for j, (_, was) in enumerate(e["steps"]) if j not in pairs and j not in moved and not was]
    rewritten = set(lost[:took])
    for j, (text, was) in enumerate(e["steps"]):
        if j not in pairs and j not in moved and j not in rewritten and not was and not ticked and text not in gone:
            gone.append(text)
    return gone


def _holding(gone: list[str], agreed: list[str], told: list[str], follow: list[str]) -> list[str]:
    """Return the steps taken off that still hold the list open.

    Not one the person agreed to drop, matched by its words whatever marks they carry (`Test:` and Test: are one
    step). Not one under Follow-up now in its own words, which is kept as one moved there in the same write is and
    counts again once taken off Follow-up too; its exact words only, so a short or loose Follow-up line written later
    never hides a step taken off earlier ("Docs" would hide "Update the docs for the export"). Not a git step
    (endsteps.is_ending), which was never the work and could only be ticked by the merge it held. Not one Shabash told
    the agent to take off (an older build's told_off), which would otherwise be a step only the person can drop.
    """
    later = {base.make_plain_line(x).lower() for x in follow}
    said = {base.make_plain_line(a).replace("`", "").lower() for a in [*agreed, *told]}
    under = [t for t in gone if base.make_plain_line(t).lower() in later]
    return [
        t
        for t in gone
        if base.make_plain_line(t).replace("`", "").lower() not in said and t not in under and not endsteps.is_ending(t)
    ]


def kept_steps(
    p: str,
    items: list[ListStep],
    seeded: bool = False,
    follow: Iterable[str] = (),
    same: Iterable[str] = (),
    done: Iterable[str] = (),
) -> list[str]:
    """Return the steps gone from the list unticked that the person hasn't agreed to drop.

    A list can't be shortened into finished. Shabash keeps every step a list ever had beside the checklists folder
    (steps_root), and records new ones and ticks as it reads them.

    A false "dropped" holds finished work open, so a step counts as dropped only when it clearly vanished unticked and
    nothing took its place: never when it's still there reworded (_pairs, one to one), moved under Follow-up (follow)
    or In review (same), was ticked when last seen, or went in a change that also ticked something (reworded as done,
    split into done parts, or ticked and taken off in one write, which can't be told apart). Shabash's own draft
    (seeded) isn't recorded until Claude has checked it against the code.
    """
    at = _ledger_at(p)
    if not at or seeded:
        return []
    e = _entry(_ledger(at[1], copy=False), at[2])  # _entry makes its own lists: the kept record is never changed
    old = [t for t, _ in e["steps"]]
    now = [i["text"] for i in items]
    pairs = _pairs(old, now)
    follow = list(follow)
    ended = {base.make_plain_line(x).lower() for x in done}
    there: list[_There] = [(t, base.make_plain_line(t).lower() in ended, True) for t in follow] + [
        (t, base.make_plain_line(t).lower() in ended, False) for t in same
    ]
    moved, parked, left = _parked_now(e, there, old, pairs)
    seen = [base.make_plain_line(t).lower() for t, _, _ in there]
    gone = _gone_now(e, items, pairs, moved, left)
    steps = [(i["text"], i["done"]) for i in items]
    # a step agreed dropped and on the list again is the list's again: taken off once more, it counts
    agreed = [
        t
        for t in e["agreed"]
        if not any(base.make_plain_line(t).lower() == base.make_plain_line(x).lower() for x in now)
    ]
    if (steps, gone, agreed, parked, seen) != (e["steps"], e["gone"], e["agreed"], e["parked"], e["seen"]):

        def write(x: StepEntry) -> None:
            x["steps"], x["gone"], x["agreed"], x["parked"], x["seen"] = steps, gone, agreed, parked, seen

        try:
            _save_entry(p, write)
        except OSError:
            # this read's answer is worked out above, in memory, and right without the record: the move reads each
            # list once, so a record that lags by this read changes nothing it writes; errors.log says so
            base.log_failure("oldthreads.kept_steps")
    return _holding(gone, agreed, e["told"], follow)
