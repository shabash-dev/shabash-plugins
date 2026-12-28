"""Read a thread's list into one record, and find its file by any name the thread goes by.

Everyone who reads or writes a checklist finds it through find_list(): the app, the jobs Shabash starts, and the prompt
hook. Reads are cached by the file's identity, so an unchanged list is parsed once.

The readers, by what they're given and what they return:

  find_list   any of the work's names (session, branch, ticket, thread)  -> its list, the index updated
  find_head   a thread ID and its company                                -> the top of its list, the index updated
  find_list_by_key  a company and one index key                          -> its list, the index updated
  by_id       a thread ID alone, in any company                          -> its list
  by_file     a file named inside the company's folder, as the app does  -> its list
  file_of     a file named inside the company's folder                   -> its real path
  read_file   a path                                                     -> its list, kept from before if unchanged
  read_text   a path                                                     -> its list as its text says, never the record
  listindex.find_listed_path  a path                                               -> its real path, when an index names
it"""

from __future__ import annotations

import datetime, os, re
import base, belowfiles, buildkept, endsteps, flags, kinds, levers, listchecks, listindex, own, threaddocs, threadid
import recordlines, taskcommits, logshapes, threadlog, threadrecord
from checklist_text import (
    CARRIES_ON,
    COMPANY,
    FOLLOW,
    FOLLOWS_ID,
    HANDOFF,
    IGNORED,
    ITEM,
    MERGED_IN,
    OWNER,
    PROOF,
    ROUTE,
    SCOPE,
    SEEDED,
    shorten_text,
    follow_text,
    parse_checklist,
    review_in,
    title_of,
    read_matched_words,
    STEP_ID,
    repo_list,
    repo_names,
    short_of,
    waits_until,
)

TYPE_CHECKING = False  # typing.TYPE_CHECKING without importing typing (a hook's start-up time); mypy reads it as True

if TYPE_CHECKING:
    from typing import Callable, Iterable, Iterator, TypeVar
    import records_task
    from records_carried import ListFile, ListHead, ListSpec, ListStep, TestLine

    _T = TypeVar("_T")
    _Read = TypeVar("_Read", ListFile, ListHead)  # a list, or the top of one: what a lookup reads it as


def read_text(p: str) -> ListFile | None:
    """Return the list at p as its file's text says, recorded thread or not; None for no list.

    As an older build reads it: for the move of an old thread, which reads a list an agent edited after it was moved,
    oldthreads.move_again. None also when the file can't be read."""
    try:
        text, st = belowfiles.read_below(listindex.ROOT, p)
    except OSError:
        return None
    return _from_text(p, text, st)


def by_id(thread: str) -> ListFile | None:
    """Return a thread's list found by its ID alone, in any company's folder; None when no index has it.

    The ID is "<company slug>/<random hex>" (threadid). The folder the ID names is looked in first, then the rest;
    when the checklists folder can't be listed, only the first."""
    first = thread.split("/", 1)[0]
    c = _in_company(first, thread)
    if c:
        return c
    try:
        rest = sorted(d for d in own.list_folder(listindex.ROOT) if d != first and not d.startswith(("_", ".")))
    except OSError:  # no lists yet
        return None
    return next((c for company in rest if (c := _in_company(company, thread))), None)


def _in_company(company: str, thread: str) -> ListFile | None:
    """Return the list one company's index files under a thread's ID; None when it has none there."""
    rel = listindex.read_index(company)[0].get(kinds.thread_key(thread))
    p = listindex.in_folder(company, rel) if rel else None
    return read_file(p) if p and listindex.is_file(p) else None


def find_list(
    company: str,
    branch: str | None = None,
    sessions: Iterable[str] = (),
    ticket: str | None = None,
    thread: str | None = None,
    key: str | None = None,
    chat: bool = False,
) -> ListFile | None:
    """Return this work's list by any of its names; may update the index; None when there's none.

    Its thread's ID is tried first. When a list the index names has gone from its place and sits in done/ under the same
    file name, the index is rewritten to point at it there (_moved_to_done), so this lookup can write index.json. With
    no index entry, a file named after the key, branch, thread or sessions is tried.

    chat: the list of the chat asking (sessions), on its task's thread when it has one. A list another thread holds,
    or one put away in done/, is the chat's only by its thread or the chat's own session, named before it was put
    away (register_list), never by the branch the chat is on, a ticket or a key: otherwise a chat in a folder still on a
    merged thread's branch read that thread's list as its own, was told its new task was all ticked and its work
    merged, and was filed under it."""
    return _find(company, read_file, branch, sessions, ticket, thread, key, chat)


def find_head(company: str, thread: str, key: str | None = None) -> ListHead | None:
    """Return the top of a thread's list, or None when it has none.

    It's found as find_list finds it by the same thread and key.

    For a build, which asks it of every thread of every project and takes nothing else from the list. A recorded
    thread's steps and checks aren't worked out, so git and GitHub's answers aren't read for them."""
    return _find(company, _read_head, thread=thread, key=key)


def _find(
    company: str,
    read: Callable[[str], _Read | None],
    branch: str | None = None,
    sessions: Iterable[str] = (),
    ticket: str | None = None,
    thread: str | None = None,
    key: str | None = None,
    chat: bool = False,
) -> _Read | None:
    """Return this work's list, read whole or only its top.

    read reads the file; which file is this work's is find_list's rule."""
    idx, filed = listindex.read_index(company)
    # a list another task owns isn't this one's because a session did both: once a workstream's sessions are split
    # into tasks, each task starts its own list rather than every task in the workstream showing the old one
    own: str = kinds.thread_key(thread) if thread else ""
    # the thread's own ID first, the most exact name work has: a ticket or a branch can cover more than one thread, and
    # a branch's link can point at another thread's list, which a row whose PR names this thread must never show
    order: list[str] = listindex.index_names(
        branch=branch, sessions=list(sessions or []), ticket=ticket, thread=thread, key=key
    )
    order = [own, *[n for n in order if n != own]] if thread else order
    for n in order:
        rel = idx.get(n)
        mine = kinds.is_thread_or_chat_key(n)  # the thread's own name, or the chat's
        if rel and thread and (kinds.is_session_key(n) or (chat and not mine)) and filed.get(rel, set()) - {own}:
            continue
        # a ticket's merged list isn't a new branch's: the ticket carrying on in new work starts a new list
        if (
            rel
            and branch
            and kinds.key_value(n, "branch") is None
            and rel.startswith("done" + os.sep)
            and idx.get(kinds.name_key("branch", branch)) != rel
        ):
            continue
        p = listindex.in_folder(company, rel) if rel else None
        c = read(p) if p and listindex.is_file(p) else None
        if not c and rel and p and not listindex.is_file(p):
            c = _moved_to_done(company, rel, read)
        if c and chat and c["archived"] and not mine:
            continue
        if c:
            return c  # one that can't be read as a list: the next name
    # files from before the index: named after the work's key, its branch, its thread or a session
    for k in [key, branch, thread and kinds.thread_key(thread)] + [
        kinds.session_key(s) for s in reversed(list(sessions or []))
    ]:
        c = (
            read(listindex.make_list_path(company, k))
            if k and listindex.is_file(listindex.make_list_path(company, k))
            else None
        )
        if c:
            return c
    return None


def _moved_to_done(company: str, was: str, read: Callable[[str], _Read | None]) -> _Read | None:
    """Point the index at a list moved into the done folder by hand, and return it; None if not there.

    A list the index names that's gone from where it was, put in done/ under the same file name by something other
    than archive, such as a chat moving a finished thread's list there with mv. Its index entries are pointed at the
    new place under the company's lock and the index saved; a failed save is said in errors.log and the list still
    returned. Without this the work read as having no list, and the draft Shabash wrote for it took the thread's
    name, so the thread showed another thread's list. The file name is the thread's own (path), never a guess. None
    when was is already in done/ or no list is there."""
    if was.startswith("done" + os.sep):
        return None
    now = os.path.join("done", os.path.basename(was))
    p = listindex.in_folder(company, now)
    c = read(p) if p and listindex.is_file(p) else None
    if not c:
        return None
    try:
        with listindex.locked(company):
            idx = listindex.index_of(company)
            moved = {k: now for k, v in idx.items() if v == was}
            if moved:
                idx.update(moved)
                listindex.save_index(company, idx)
    except OSError:
        base.log_failure(
            "listread._moved_to_done"
        )  # the index can't be written: found here again the same way next time
    return c


def file_of(company: str, rel: object) -> str | None:
    """Return the real path of a list named by its file in the company's folder; None outside it.

    How the app names a list. Never outside the folder, and never an agent's notes beside a list (NOTES), which the
    app neither reads nor writes; None too for a file that isn't .md."""
    p = os.path.realpath(os.path.join(listindex.find_company_folder(company), str(rel)))
    inside = p.startswith(os.path.realpath(listindex.find_company_folder(company)) + os.sep)
    return p if inside and p.endswith(".md") and not p.endswith(threaddocs.NOTES) else None


def by_file(company: str, rel: object) -> ListFile | None:
    """Return a list by its file inside the company's folder, as the app names one; None outside it."""
    p = file_of(company, rel)
    return read_file(p) if p else None


def find_list_by_key(company: str, key: str | None) -> ListFile | None:
    """Return the list for this key, by the index first; may update the index; None when there's none.

    The archived list wins over an open copy archive couldn't remove, then a file named after the key is tried. When
    the list the index names has moved into done/, the index is rewritten to point at it there."""
    return find_list(company, key=key)


# each list as read_file last read it, by its folder and path: (the files that read took, _list_inputs; what its record
# took from outside its log, taskcommits.Outside; its answer), so a build reads only the lists whose inputs changed,
# not every list of every company. One answer a list (keep_read): each caller gets its own copy
_LISTS: buildkept.Kept[tuple[str, str], tuple[tuple[object, ...], taskcommits.Outside, Callable[[], ListFile]]] = (
    buildkept.Kept()
)


def _ident(p: str) -> tuple[int, ...] | None:
    """Return a file's identity from one lstat, or None when nothing is there or it can't be looked at."""
    try:
        return belowfiles.file_identity(belowfiles.link_stat(p))
    except OSError:  # not there (no spec yet), or unreachable: read_file's own read says which
        return None


def _list_inputs(p: str) -> tuple[object, ...]:
    """Return every file of its own a list's read depends on.

    A kept read is used only while none of them changed.     The list's identity, its spec and plan by identity (with_doc_tests), the Plan checks switch, and its thread's log
    by identity, since a recorded thread's list is read from it; the log's part is None for a list that isn't one
    thread's own or has no log. What a record takes from outside its log, such as its PR's jobs in CI, is
    taskcommits.Outside's to say."""

    log = threadlog.build_log_path(listindex.DATA, _own_thread(p))
    return (_ident(p), *doc_inputs(p), log and _ident(log))


def _own_thread(p: str) -> str | None:
    """Return the one thread whose own list p is, by the index, as its ID is now; else None.

    None for a list that is no one thread's own, or whose index can't be read: it's read as an old thread's, as
    before its log was read here."""

    try:
        tids = listindex.threads_of_file(p)
    except OSError:
        return None
    return threadid.resolve_only_id(tids)


def _events(p: str) -> list[logshapes.Event]:
    """Return the log of the thread whose own list p is; empty when there's none or it can't be read.

    Empty for a list that is no one thread's own, a thread with no log, or a log that can't be read, such as a link
    in its place, which is said in errors.log: its list reads as an old thread's, as threadfiles.thread_of reads it."""

    try:
        return threadlog.read_events(listindex.DATA, _own_thread(p))
    except OSError:
        base.log_failure(f"listread._events {p}")
        return []


def doc_inputs(p: str) -> tuple[object, ...]:
    """Return what the list at p's doc gives a reader: spec and plan by identity, and the checks switch.

    For with_doc_tests and doc_open. A missing spec or plan is None."""

    return (*(_ident(d) for d in threaddocs.doc_paths(p)), flags.person_on("design_checks"))


def keep_read(v: _T) -> Callable[[], _T]:
    """Keep a list as read, or a part of it, and return the call that gives each reader a copy of its own.

    Changing a copy changes no other reader's. It's kept as bytes, which take far less memory than its objects, and a
    copy is made in a fraction of copy.deepcopy's time."""
    import pickle  # lazy: start-up

    packed = pickle.dumps(v, protocol=pickle.HIGHEST_PROTOCOL)

    def load() -> _T:
        out: _T = pickle.loads(packed)
        return out

    return load


def read_file(p: str) -> ListFile | None:
    """Return the list at p, read now or kept from before; None when it isn't a list in the folder.

    None for a file that isn't a list inside the checklists folder. {path, title, text, items, done, total,
    follow_up, seeded, archived, merged_in?, mtime, kind, task}. A recorded thread's list is read from its record
    (from_record), never from its words; any other from its text. Read again only when one of its inputs changed,
    GitHub's last answer about its open PR included; kept only when none changed while it was read, such as a hook
    writing the list or its log meanwhile, so a kept answer is never older than its key. None also when the file can't be read. Each caller gets its own copy. Writes
    no files; a log that can't be read is said in errors.log."""
    if not p.endswith(".md") or not belowfiles.names_below(listindex.ROOT, p):
        return None  # not a list inside the checklists folder: nothing at p is looked at, as read_below refuses it
    before, kept = _list_inputs(p), _LISTS.get((listindex.ROOT, p))
    if kept is not None and kept[0] == before and kept[1].holds():
        return kept[2]()
    outside = taskcommits.Outside(listindex.DATA)
    got = _read_file_now(p, outside)
    if got is not None and _list_inputs(p) == before:  # kept only when nothing it read changed meanwhile
        _LISTS[(listindex.ROOT, p)] = (before, outside, keep_read(got))
    return got


def read_ahead(companies: Iterable[str]) -> Iterator[None]:
    """Read the lists these companies' indexes name that this run hasn't read yet, one each step.

    For a build to take while it waits on git, so its rows find their lists kept. A list changed since is read again,
    by read_file's own rule. One that raises is said in errors.log and left for whoever asks for it, since no row may:
    reading early never ends the build."""
    for company in companies:
        for rel in dict.fromkeys(listindex.read_index(company)[0].values()):
            p = listindex.in_folder(company, rel)
            if p and (listindex.ROOT, p) not in _LISTS:
                try:
                    read_file(p)
                except ValueError:  # git's answer about its commits, in a layout not read here (taskcommits)
                    base.log_failure(f"listread.read_ahead {p}")
                yield


def _read_file_now(p: str, outside: taskcommits.Outside) -> ListFile | None:
    """Read the list at p now, from its record or its text; None when it can't be read.

    What read_file keeps. A recorded thread's list is built from its log's record, any other from the file's text.
    outside: what the record asks beyond its log, for read_file to keep with it."""
    try:
        text, st = belowfiles.read_below(listindex.ROOT, p)
    except OSError:  # gone, unreadable, or not a plain list file inside the folder: no list
        return None

    events = _events(p)
    if logshapes.is_typed(
        events
    ):  # a recorded (typed or moved) thread's list, from its record (threadrecord.fold_events)
        return from_record(threadrecord.fold_events(events, outside=outside), p, text, st.st_mtime)
    return _from_text(p, text, st, events)


def _read_head(p: str) -> ListHead | None:
    """Return the top of the list at a path, or None when it isn't a list.

    Each part is as read_file gives it."""
    if not p.endswith(".md") or not belowfiles.names_below(listindex.ROOT, p):
        return None
    try:
        text, st = belowfiles.read_below(listindex.ROOT, p)
    except OSError:
        return None
    events = _events(p)
    if logshapes.is_typed(events):
        sized = recordlines.gather_lines(events)[0].sized
        follows, company = _follows_said(sized.get("follows")), base.make_plain_line(sized.get("company"))
    else:
        c = _from_text(p, text, st, events)
        follows, company = c.get("follows", ""), c.get("company", "")
    return {"archived": listindex.is_put_away(p), "follows": follows, "company": company}


def _follows_said(said: object) -> str:
    """Return the thread ID a record says its thread carries on, or "" for words that aren't one."""
    follows = base.make_plain_line(said)
    return follows if FOLLOWS_ID.fullmatch(follows) else ""


def list_read(
    p: str,
    text: str,
    mtime: float,
    title: str | None,
    items: list[ListStep],
    dropped: list[str],
    follow: list[str],
    seeded: bool,
    task: str | None,
    repos: list[str],
) -> ListFile:
    """Return a list as every reader gives it, built from what that reader found in the file.

    The same keys in the same order for every reader: its path, title, text and steps, how many are done, a total
    that counts dropped steps too, whether it's put away in done/, and its kind."""
    return {
        "path": p,
        "title": title,
        "text": text,
        "items": items,
        "done": sum(i["done"] for i in items),
        "total": len(items) + len(dropped),
        "dropped": dropped,
        "follow_up": follow,
        "seeded": seeded,
        "archived": listindex.is_put_away(p),
        "mtime": mtime,
        "kind": "code",  # every task is code: an older list's "kind: research" line is ignored
        "task": task,
        "repos": repos,
    }


def _pressed_by(
    out: ListFile,
    dropped: list[records_task.Ask],
    lines: list[records_task.DroppedLine],
    follow: list[records_task.FollowUp],
) -> None:
    """Set on a recorded thread's list what a press sends back for its steps taken off and its follow-ups.

    Each is by its place, in order, never its words (srv_checklist_press._typed_press): the asks' IDs, then the places of the
    moved thread's steps that can be no ask, and each follow-up's place. Only the keys with something in them are
    set; out is changed in place."""
    if dropped:
        out["dropped_ids"] = [a["id"] for a in dropped]
    if lines:  # after the asks'
        out["dropped_at"] = [d["at"] for d in lines]
    if follow:
        out["follow_at"] = [f["at"] for f in follow]


def _set_header(
    out: ListFile,
    *,
    follows: str,
    merged_in: int | None,
    owner: str,
    ignored: bool,
    handoff: str,
    company: str,
    short: str,
    route: str | None,
    scope: str,
    proof: str,
    spec: ListSpec | None,
    tests: list[TestLine],
    review: list[ListStep],
) -> None:
    """Put the header fields a list has on it, each only when it has one, in one order for every reader.

    Both readers call this, a list's file (_from_text) and a recorded thread's record (from_record), so a key added
    here reads the same from either. The hand-off and proof are cut to what a row shows; a route counts only when
    it's a task's (kinds.is_task_route). out is changed in place."""

    if follows:
        out["follows"] = follows
    if merged_in is not None:
        out["merged_in"] = merged_in
    if owner:
        out["owner"] = owner
    if ignored:
        out["ignored"] = True
    if handoff:
        out["handoff"] = shorten_text(handoff, levers.HANDOFF_SHOWN_MAX)
    if company:
        out["company"] = company
    if short:
        out["short"] = short
    if kinds.is_task_route(route):
        out["route"] = route
    if scope:
        out["scope"] = scope
    if proof:
        out["proof"] = shorten_text(proof, levers.PROOF_SHOWN_MAX)
    if spec:
        out["spec"] = spec
    if tests:
        out["tests"] = tests
    if review:
        out["review"] = review


def from_record(record: records_task.Record, p: str, text: str, mtime: float) -> ListFile:
    """Return the list at p of a recorded thread, built from its record rather than its file's words.

    A typed or moved thread; text and mtime are its file's, kept for its writers. Every key a reader takes is filled
    as reading back the file threadfiles.render_files writes would give it, with each step's ID and flags
    (threadview.list_steps), whether the list is a recorded thread's, and its plan's open boxes (threadview.plan_boxes).
    Its handoff and proof are cut to what's shown. Its checks are the spec's `Test:` lines, so they're there only
    with design checks on, as a doc's are (with_doc_tests), and one whose words open with "none" is no check
    (tests_in). A list put away in done/ says the PR it shipped in by the line Shabash wrote there when it put it
    away (archive)."""
    import threadview  # lazy: start-up

    items = threadview.list_steps(record)
    dropped = [a for a in record["asks"] if a["dropped"]]
    lines = [d for d in record["dropped_lines"] if not d["decided"]]
    follow = [f for f in record["follow_up"] if not f["started"]]
    # a moved thread's steps taken off that can be no ask after its asks, so dropped_ids, the asks', keeps its places
    said = (
        [threadview.add_spec_id(a["text"], a["id"]) for a in dropped] + [d["text"] for d in lines],
        [base.make_plain_line(f["text"]) for f in follow],
    )
    title, task = (
        base.make_plain_line(record["title"]) or "Work",
        base.make_plain_line(record["task"]) if record["task"] else None,
    )
    out = list_read(p, text, mtime, title, items, *said, False, task, repo_list(record["repos"]))
    _pressed_by(out, dropped, lines, follow)
    spec = record["spec"]
    tests = [t for t in threadview.list_file_checks(record) if not listchecks.RISK_NONE.match(t["text"])]
    # checks under their steps are the list's own, shown whatever the design checks switch says, as its file reads
    # them (with_doc_tests); an older thread's are its spec's, hidden with it
    shown = threadview.puts_checks_under_steps(record) or flags.person_on("design_checks")
    _set_header(
        out,
        follows=_follows_said(record["follows"]),
        merged_in=_merged_in(record, text) if out["archived"] else None,
        owner=base.make_plain_line(record["owner"]),
        ignored=bool(record["ignored"]),
        handoff=base.make_plain_line(record["handoff"]),
        company=base.make_plain_line(record["company"]),
        short=base.make_plain_line(record["short"]),
        route=record["route"],
        scope=base.make_plain_line(record["scope"]),
        proof=threadview.build_proof_line(record) or "",
        spec=_spec_shown(spec),
        tests=tests if shown else [],
        review=[{"text": base.make_plain_line(x["text"]), "done": x["done"]} for x in record["review"]],
    )
    out["recorded"] = True
    out["checks_over"] = [c["id"] for c in record["checks"] if c["state"] in ("passed", "closed")]
    if record["moved"] is not None:
        out["moved"] = True
    out["plan_boxes"] = threadview.plan_boxes(record)
    if record["plan"]:  # its saved plan's `docs`, the sections it read, by id; none saved, its plan file says them
        out["docs_read"] = [str(x) for x in record["plan"].get("docs") or []]
    return out


def _spec_shown(spec: logshapes.Spec) -> ListSpec | None:
    """Return a recorded thread's spec as the Work tab shows it, or None when it says nothing.

    Its picture (before, after) is there only when save_task gave them."""
    if not any(spec.values()):
        return None
    shown: ListSpec = {
        "problem": base.make_plain_line(spec["problem"]),
        "success": base.make_plain_line(spec["success"]),
        "non_goals": [base.make_plain_line(g) for g in spec["non_goals"]],
    }
    if spec["before"]:
        shown["before"] = base.make_plain_line(spec["before"])
    if spec["after"]:
        shown["after"] = base.make_plain_line(spec["after"])
    return shown


def _merged_in(record: records_task.Record, text: str) -> int | None:
    """Return the PR a recorded thread's list put away in done/ shipped in, or None.

    A moved thread's by its `pr` line the move marked merged, never its file's words; a typed one's by the line
    archive wrote there."""
    if record["moved"] is not None:
        return record["merged_in"]
    g = MERGED_IN.search(text)
    return int(g.group(1)) if g else None


def _ids_on(text: str) -> set[str]:
    """Return the spec ids at the end of every box on a list, in any part, and of Follow-up's plain lines.

    The parts are the steps, In review, Follow-up and one started as its own task: each step still on the list,
    wherever it is."""
    m = FOLLOW.search(text)
    tail = text[m.end() :].splitlines() if m else []
    said = [x.group(2) for x in map(ITEM.match, text.splitlines()) if x]
    said += [t for l in tail if not ITEM.match(l) and (t := follow_text(l)) is not None]
    return {g.group(1) for t in said if (g := STEP_ID.search(t.rstrip()))}


def taken_off(text: str, events: Iterable[logshapes.Event]) -> list[str]:
    """Return the steps of an unrecorded thread taken off its list unticked, in their words as last kept.

    Such a thread is a chat whose helper isn't ready, or a cloud session. Read from its log's `steps` lines (log_steps
    keeps each list a hook reads): a step whose spec id a line had, unticked in the last line that had it, and that is
    nowhere on the list's text now (_ids_on). A list can't be shortened into finished (D38). Settled on the list, by its
    id: put back unticked to do it, or ticked with a `<Kind> · Not doing` line and a `Why:` line
    (chat_branch.DROP_ON_LIST).

    Followed by spec id only, never by words: a step with no spec id has no identity across edits
    (docs/THREAD-RECORD.md), so one taken off can't be told from one reworded, and it holds nothing. A git step
    (is_ending) was never the work: left on, it could only be ticked by the merge it held."""
    last: dict[str, tuple[str, bool]] = {}  # each spec id: its words and tick in the last line that had it
    for e in events:
        if e["kind"] == "steps":
            for s in e.get("steps") or []:
                if s.get("id"):
                    last[s["id"]] = (s.get("text", ""), bool(s.get("done")))
    now = _ids_on(text)
    return [t for i, (t, done) in last.items() if not done and i not in now and not endsteps.is_ending(t)]


SPEC_LINE = re.compile(r"(?i)^(Problem|Success|Non-goal):(.*)$")  # a part of the task's spec


def spec_of(text: str) -> ListSpec | None:
    """Return a list's product spec, or None when it has none.

    It comes from the `Problem:`, `Success:` and `Non-goal:` lines before its first step, so a check's `· Problem:`
    under a step is never one. The last Problem and Success line count, and every Non-goal line, in order."""
    out: ListSpec = {"problem": "", "success": "", "non_goals": []}
    for line in (text or "").splitlines():
        if ITEM.match(line):
            break
        if (m := SPEC_LINE.match(line)) and m.group(2).strip():
            said, kind = base.make_plain_line(m.group(2).strip()), m.group(1).lower()
            if kind == "non-goal":
                out["non_goals"].append(said)
            else:
                out["problem" if kind == "problem" else "success"] = said
    return out if out["problem"] or out["success"] or out["non_goals"] else None


def _from_text(p: str, text: str, st: os.stat_result, events: Iterable[logshapes.Event] = ()) -> ListFile:
    """Return the list at p read from its text, st its file's stat.

    An unrecorded thread's, its steps taken off read by spec id from its log's events (taken_off), or one that is no
    thread's own. A Shabash draft or a list put away has no steps taken off. Each step's waiting day is set on it.
    read_text passes no log: the move reads an old list's steps taken off itself (oldthreads). Its checks include its
    doc's when design checks are on, which reads the doc's files and Settings."""
    items, follow = parse_checklist(text)
    today = datetime.date.today()
    for i in items:  # the day a step waits for, as a recorded step carries it (stop_sends.later_day reads only this)
        day = waits_until(i["text"], today)
        if day:
            i["until"] = day
    # a step taken off unticked holds the thread until it's settled on the list (taken_off); never on Shabash's own
    # draft, nobody's work yet, or a list put away in done/, as log_steps keeps neither
    seeded, archived = SEEDED in text, listindex.is_put_away(p)
    gone = [] if seeded or archived else taken_off(text, events)
    task = next((l[len("The task: ") :].strip() for l in text.splitlines() if l.startswith("The task: ")), None)
    out = list_read(p, text, st.st_mtime, title_of(text), items, gone, follow, seeded, task, repo_names(text))
    route = ROUTE.search(text)
    merged = MERGED_IN.search(text) if out["archived"] else None
    _set_header(
        out,
        follows=m.group(1) if (m := CARRIES_ON.search(text)) else "",
        merged_in=int(merged.group(1)) if merged else None,
        owner=o.group(1) if (o := OWNER.search(text)) else "",
        ignored=bool(IGNORED.search(text)),
        handoff=read_matched_words(HANDOFF.search(text)),
        company=k.group(1) if (k := COMPANY.search(text)) else "",
        short=short_of(text),  # the name rows show: Claude's `Short:` line; without one, the full name
        route=route.group(1).lower() if route else "",
        scope=g.group(1) if (g := SCOPE.search(text)) else "",
        proof=read_matched_words(PROOF.search(text)),
        spec=spec_of(text),
        tests=threaddocs.with_doc_tests(p, listchecks.tests_in(text, steps=True)),
        review=review_in(text),
    )
    return out
