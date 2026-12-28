"""Save the lines of a thread's log that the helper's four typed calls write, and answer each call.

What the helper's four typed calls save (docs/THREAD-RECORD.md step 3): the lines of a thread's log that save_task,
save_plan, start_ask and add_decision write, and each call's one-line answer. All four are saved in the call, by
Shabash's helper (shabash_mcp.py): a save_task that carries `work` is taken there by the mark's own taking
(mark_box.take_note), which writes its `sized`, `ask` and `question` lines through take_task here.

Each call is checked and written under one hold of the log's lock: the log is folded, callrefusals.list_missing asked,
the IDs minted (threadrecord.mint_ids) and the lines written all or none (threadlog.append_all), so two chats saving at
once are each checked against what the other wrote. What missing asks of its caller that needs git or a file is
looked up before the lock is taken (facts). A line holds only the fields its call takes (callwords.TAKES), each
text stripped. The log is the record: once the lines are in it the call is saved, and the thread's three files, a
copy, are written from it right after (threadfiles.write_files), or at the thread's next event when that fails."""

from __future__ import annotations

import errno, os, re

import agents, kinds, listindex, listread, threaddocs, threadfiles, logshapes, threadlog, threadrecord, recordlines, callrefusals
import recordchecks, callwords
from base import append_lines, ensure_list, ensure_object, ensure_text  # an agent's words read through their shape

TYPE_CHECKING = False  # never true when it runs: the hook loads no typing
if TYPE_CHECKING:
    from typing import Callable, Mapping
    import records_task

    from records_carried import ListFile
    from records_setup import StartFound
    from records_session import TookMark
    from session_types import ChatPlace

PLAN_IDS = (("checks", "C"), ("decisions", "D"), ("risks", "K"))  # a plan's lists whose records each get an ID
TASK_RECORD = ("work", "asks", "questions", "hands_off")  # what makes a save_task a typed thread's
# what a `sized` line keeps of a task's mark, besides its work and repos: each header line its list had before the
# record (mark_box.todo_list), so a typed thread's list still says whose it is, its company and its PR's route
SIZED = ("ignored", "owner", "follows", "company", "route", "scope")
NO_FOLDER = "Shabash doesn't know this chat's folder yet: make the call again after your next step"
NO_PLACE = "Shabash doesn't track this chat's folder (the person didn't tick it, or it isn't in a repo): no thread"


class Refused(ValueError):
    """A call that wasn't saved: its words are the one line the agent is told."""


def refused(lacks: list[str]) -> str:
    return callrefusals.format_refusal(lacks)


def record(home: str, tid: str | None) -> records_task.Record:
    """Fold thread tid's record from its log, or give an empty one when there's no thread yet.

    No thread yet means a new task's, whose ID isn't minted."""
    return threadrecord.fold_events(threadlog.read_events(home, tid) if tid else [])


def _guide_has_rule(rule: str) -> bool:
    """Whether the guide the person follows has this rule."""
    import standards

    return standards.find_rule_ids(rule, standards.guide_rules()) == [rule]


def _guide_rule_ids() -> list[str]:
    """List the rules the guide the person follows has."""
    import standards

    return list(standards.guide_rules())


def _section_ids(c: ListFile) -> set[str]:
    """Give the IDs of the ready docs' sections a thread's plan is shown."""
    import judgment

    return judgment.section_ids(os.path.realpath(c["path"]))


def facts(
    home: str, sid: str, tid: str | None, args: Mapping[str, object], why: str | None = None
) -> Callable[[records_task.Record], records_task.Facts]:
    """Give what a call's check needs from git and files, as a function of the thread's record.

    It is what callrefusals.list_missing asks of its caller, for a call's words (args). Everything that reads git or the
    person's places is looked up here, before the log's lock is taken, for the folders the call names: where the chat's repo is (from the folder the hooks last saw the
    chat work in; nothing is listed), or, in a chat started in a folder of repos, where each repo a folder starts
    with is. The record then says only which of those the thread has (`repos`) and whether it is old (it has a list
    and its log isn't typed): the list, and the docs' sections, are read in of, as the log is, under its lock.
    standard: the guide the person follows has it (standards.guide_rules: a team's or
    their own pages when they replaced Shabash's). doc: the repo's ready docs have that section (judgment's lookup).
    file: the chat's repo, or one of the thread's repos in a folder of repos, tracks a file of that name
    (judgment.tracks); folder: has a folder of that name at its top that holds one. why: what a commit or PR the call
    names can't be claimed for (claims.look)."""
    import chat_place

    start, here, roots = _repo_roots(home, sid, args)

    import standards

    # written when missing or changed, so it's there to read
    guide = standards.shorten_shown_path(standards.write_guide(listindex.ROOT))
    said_at = person_said_at(home, sid)
    hands_off = args.get("hands_off")
    hands_off_typed = isinstance(hands_off, str) and said_last(home, sid, hands_off)

    def of(now: records_task.Record) -> records_task.Facts:
        c = listread.by_id(tid) if tid else None  # read with the log, under its lock: its list as it is then

        def in_repo(folder: str) -> bool:
            name, _, rest = folder.partition("/")
            root = roots.get(name if start else "", "") if not start or name in now["repos"] else ""
            inside = os.path.realpath(os.path.join(root, rest if start else folder)) + os.sep
            return bool(root) and inside.startswith(root + os.sep)

        def tracked(name: str, folder: bool = False) -> bool:
            import judgment

            places = [chat_place.repo_place(home, start, [r]) for r in now["repos"]] if start else [here]
            return any(judgment.tracks(os.path.realpath(p.folder), name, folder) for p in places if p and p.folder)

        return {
            "in_repo": in_repo,
            "file": tracked,
            "folder": lambda name: tracked(name, True),
            "old": c is not None and not now["typed"],
            "standard": _guide_has_rule,
            "guide": guide,
            "doc": lambda name: c is not None and name in _section_ids(c),
            "sections": lambda: sorted(_section_ids(c)) if c is not None else [],
            "rules": _guide_rule_ids,
            "repos": now["repos"] if start else [],
            "hands_off_typed": hands_off_typed,
            "said_at": said_at,
            "claim": lambda: why,
        }

    return of


def _repo_roots(
    home: str, sid: str, args: Mapping[str, object]
) -> tuple[StartFound | None, ChatPlace | None, dict[str, str]]:
    """Find the top of each repo the call's folders and files name, its folder of repos and its own repo.

    Answers (the folder of repos the chat started in, or None; the chat's repo when it didn't; each repo's top by the
    name a folder starts with, "" for the chat's own repo)."""
    import chat_place

    chat_place.forget_starts()  # the helper outlives a hook run: places.json may have changed since its last call
    cwd = chat_place.kept_folder(home, sid)
    start = chat_place.start_of(cwd, home)
    parts = [ensure_object(part) for part in ensure_object(args.get("asks")).values()]
    # the folders and files the asks name, each looked for in the repo it starts with (planrefusals.refuse_plan_ask)
    folders = [
        f for part in parts for k in ("folders", "files") for f in ensure_list(part.get(k)) if isinstance(f, str)
    ]
    roots: dict[str, str] = {}  # each repo's top, by the name a folder starts with ("": the chat's own repo)
    here = None if start else chat_place.where(cwd, home)  # the chat's repo, for the file names it tracks
    for name in {f.partition("/")[0] if start else "" for f in folders}:
        w = chat_place.repo_place(home, start, [name]) if start else here
        roots[name] = os.path.realpath(w.folder) if w and w.folder else ""
    return start, here, roots


def person_said_at(home: str, sid: str) -> str:
    """Return when the person last sent a message in chat sid, or "" when none is kept."""
    return person_said(home, sid)["said_at"]


def person_said(home: str, sid: str) -> dict[str, str]:
    """Return when the person last sent a message in chat sid, and how it starts.

    It's {"said_at", "words"}, each "" when none is kept, as the hooks keep it (said_record.SAID). Claude Code's prompt is only marked due at the prompt and settled from its transcript at the
    next step's hook, which no helper call has (Claude Code runs no hook before one): so it's settled here the same
    way first (turns.note_said, from the transcript the hooks last named for the chat), and a yes the person just
    sent counts though the agent's first step after it is this call. Another agent's is kept at its prompt."""
    import event_log, own, said_record, turns

    if not sid or os.path.basename(sid) != sid:
        return {"said_at": "", "words": ""}
    t = event_log.transcript_of(home, sid)
    if t:
        turns.note_said({"session_id": sid, "transcript_path": t, "hook_event_name": "PreToolUse"}, kinds.PRE_TOOL, home, sid)  # fmt: skip
    kept = own.read_dict(os.path.join(home, said_record.SAID, sid)) or {}
    at, words = kept.get("at"), kept.get("words")
    return {"said_at": at if isinstance(at, str) else "", "words": words if isinstance(words, str) else ""}


def said_last(home: str, sid: str, words: str) -> bool:
    """Whether the person's last message in this chat has these words.

    Whole words, whatever the spacing and capitals.

    Only their last one: words from an earlier message were said for other work, or before they took them back.

    A Claude Code chat's message is read from the transcript the hooks last named for it (asks.typed_at), a Cursor
    chat's from what its prompt hook kept (turns.typed). Where neither has it (Codex), the start of it, which
    the hooks keep for every agent (person_said), is all there is. One word alone never counts: a "yes" to
    something else would."""
    import asks, event_log, levers, turns

    def plain(text: str) -> str:
        return " ".join(text.lower().split())

    kept = person_said(home, sid)["words"]
    t = event_log.transcript_of(home, sid) if kept else None
    got = (asks.typed_at(t, levers.ASKS_READ_SECONDS) if t else None) or turns.typed(home, sid)
    last = got[-1][0] if got else kept
    return len(words.split()) > 1 and bool(re.search(rf"(?<!\w){re.escape(plain(words))}(?!\w)", plain(last)))


def said(call: str, args: Mapping[str, object]) -> dict[str, object]:
    """Keep only the fields a call takes from its words, each text stripped.

    A call's words as its line keeps them: only the fields the call takes (callwords.TAKES), at each level,
    each text stripped, one with nothing in it left out, and never the session. For a call missing let through."""
    takes = callwords.TAKES[call]

    def text(v: object) -> object:
        return v.strip() if isinstance(v, str) else [text(x) for x in v] if isinstance(v, list) else v

    def part(d: object, names: tuple[str, ...]) -> dict[str, object]:
        return {k: text(v) for k, v in ensure_object(d).items() if k in names and v not in (None, "", [])}

    out = part(args, tuple(k for k in takes[""] if k not in takes and k != "session"))
    for field in filter(None, takes):
        v = args.get(field)
        if isinstance(v, dict):
            out[field] = {i: part(x, takes[field]) for i, x in v.items()}
        elif isinstance(v, list) and v:
            out[field] = [part(x, takes[field]) for x in v]
    return out


def put_all(
    home: str,
    tid: str,
    make: Callable[[int], list[dict[str, object]]],
    new: bool = False,
    then: Callable[[], None] | None = None,
) -> list[dict[str, object]]:
    """Write one save's lines in a thread's log, all or none, made from the log once it's this writer's.

    The lines of one save in thread tid's log, made from the open log once it's this writer's alone (make) and
    written all or none (threadlog.append_all); the lines as written. new: lines that start with the thread's `named`
    one, which make its log when it has none. then: threadlog.append_all's, what the save also keeps, undone with
    the lines when it raises. Raises Refused: what make raises (the call lacks something, by the log
    as it is then), or why the lines weren't written (no log, its lock held, a full disk, a line that isn't its
    kind's shape), never a path. The log is then as it was."""
    wrote: list[dict[str, object]] = []

    def lines(log: int) -> list[dict[str, object]]:
        wrote[:] = make(log)
        return wrote

    try:
        if threadlog.append_all(home, tid, lines, new, then) is None:
            raise OSError(errno.ENOENT, "the thread has no log")
    except Refused:
        raise
    except (OSError, ValueError) as e:
        why = "its lock is held" if isinstance(e, TimeoutError) else (isinstance(e, OSError) and e.strerror) or str(e)
        raise Refused(f"Not saved: the thread's log didn't take it ({why}).")
    return wrote


def _checked(
    call: str, args: Mapping[str, object], log: int, of: Callable[[records_task.Record], records_task.Facts]
) -> records_task.Record:
    """Give the open log's record once the call is found to lack nothing by it.

    The open log's record, once the call is found to lack nothing by it (callrefusals.list_missing): asked while the
    log is this writer's alone, so it is checked against every line any other chat wrote. Raises Refused."""
    now = threadrecord.fold_events(threadlog.read_open_events(log))
    lacks = callrefusals.list_missing(call, args, now, of(now))
    if lacks:
        raise Refused(refused(lacks))
    return now


def take_task(
    home: str,
    sid: str,
    tid: str,
    agent: str,
    rec: TookMark,
    typed: Mapping[str, object],
    company: str,
    repos: object,
    named: Mapping[str, object],
    then: Callable[[], None] | None = None,
) -> tuple[ListFile | None, str]:
    """Save a typed task's work, asks and questions on the thread its mark lands on.

    A typed task's record (save_task's work, asks and questions), saved on the thread its mark lands on (tid):
    checked against that thread's own log, then its mark's `named` line (named), a `sized` line, a `spec` line when
    it gives its problem, success or non-goals, an `ask` line for each ask and a `question` line for each question, as one save (put_all), which starts the log of a thread with
    none, then (the mark, kept while the log is still this writer's: the lines are taken back out when it fails),
    and the three files written from the log, its list made where a new task's is (company). -> (the list,
    None when it couldn't be made: threadfiles.write_files makes it at the thread's next event, and says so in
    errors.log; what the agent is told: the IDs its asks have). Raises Refused, with the line the agent is told, when
    the lines aren't written."""
    args = {"task": rec["task"], **typed}
    by, words, of = logshapes.name_agent(agent), said("save_task", typed), facts(home, sid, tid, args)
    sized: dict[str, object] = {"by": by, "kind": "sized", "work": words["work"], "repos": repos}
    sized.update({k: rec.get(k) for k in SIZED})
    if "hands_off" in words:
        sized["hands_off"] = words["hands_off"]  # false takes it back

    def lines(log: int) -> list[dict[str, object]]:
        saved = {a["id"]: a for a in _checked("save_task", args, log, of)["asks"]}
        # a saved ask sent with no text keeps its words, and whether they were read (plain): a line only for what
        # else it says (a new type); one with text had it read (callrefusals.list_missing)
        asks = [
            {"by": by, "kind": "ask", "sid": sid, **_words(a, saved.get(str(a.get("id"))))}
            for a in map(ensure_object, ensure_list(words.get("asks")))
            if not _kept(a, saved)
        ]
        questions = [{"by": by, "kind": "question", **ensure_object(q)} for q in ensure_list(words.get("questions"))]
        spec = {k: words[k] for k in callwords.SPEC_PARTS if k in words}
        out = [{**named}, sized, *([{"by": by, "kind": "spec", **spec}] if spec else [])]
        for made, letter in ((asks, "R"), (questions, "Q")):
            new = threadrecord.mint_ids(log, letter)
            out += [e if e.get("id") else {**e, "id": next(new)} for e in made]
        return out

    wrote = put_all(home, tid, lines, True, then)
    threadfiles.write_files(home, tid, company)
    ids = [str(e["id"]) for e in wrote if e["kind"] == "ask"]
    ids += [
        str(a["id"]) for a in map(ensure_object, ensure_list(words.get("asks"))) if a.get("id") and a.keys() == {"id"}
    ]
    return listread.by_id(tid), asks_saved(ids, words["work"], bool(rec.get("asked")))


def _kept(a: Mapping[str, object], saved: Mapping[str, object]) -> bool:
    """Tell whether an ask is a saved one sent by its ID alone, kept as it is with no line.

    The ask is one that save_task sends."""
    return a.get("id") in saved and a.keys() == {"id"}


def _words(sent: Mapping[str, object], was: records_task.Ask | records_task.Check | None) -> dict[str, object]:
    """Give an ask or check a call sends with its words, or its saved words when none were sent.

    An ask or check a call sends, with its words: the ones sent, read for code (callrefusals.list_missing), or with
    none sent its saved ones, as read as they were then."""
    if "text" in sent or was is None:
        return {**sent, "plain": True}
    return {"text": was["text"], **sent, "plain": was["plain"]}


REUSES_ASKED = "reuses-asked"  # ~/.shabash/reuses-asked/<session>.jsonl: the plans already looked for (fixcheck.once)


def reuses_said(home: str, sid: str, tid: str, cwd: str) -> str:
    """Say which helpers a saved plan reuses that the chat's repo doesn't define.

    After save_plan, with Plan before coding on: the helpers the thread's saved plan names in its `reuses` that no tracked
    file of the chat's repo defines (judgment.not_in_repo, one `git grep` by name in a folder the person ticked),
    said once a session per plan (its line's number); "" when each is there,
    the plan names none, or it was looked for already. Nothing found is kept or sent."""
    import fixcheck, flags, judgment

    plan = record(home, tid)["plan"] or {}
    names = judgment.reused([str(x) for x in ensure_list(plan.get("reuses"))])
    if not (names and flags.person_on("design_checks")) or not fixcheck.once(
        home, REUSES_ASKED, sid, f"{tid} {plan.get('n')}"
    ):
        return ""
    unknown = judgment.not_in_repo(names, cwd)
    if not unknown:
        return ""
    said = ", ".join(f"`{n}`" for n in unknown)
    return (
        f" Its reuses names {said}, which {'isn' if len(unknown) == 1 else 'aren'}'t in the repo: name each helper "
        "as the code names it, or plan it as new."
    )


def _plan(by: str, words: dict[str, object], now: records_task.Record, log: int) -> dict[str, object]:
    """Make a plan line from a saved plan's words, each new check, decision and risk under its next ID.

    A `plan` line from save_plan's words: each new check, decision and risk under the next ID of its letter, and a
    saved check the call rewords under its own ask and whose, which never change."""
    saved = {c["id"]: c for c in now["checks"]}
    e: dict[str, object] = {"asks": {}, **words, "by": by, "kind": "plan"}
    for field, letter in PLAN_IDS:
        new = threadrecord.mint_ids(log, letter)
        e[field] = [x if x.get("id") else {**x, "id": next(new)} for x in map(ensure_object, ensure_list(e.get(field)))]
    e["checks"] = [  # a saved check sent by its ID alone keeps its text
        {**_words(c, saved[i]), "ask": saved[i]["ask"], "whose": saved[i]["whose"]} if i in saved else _words(c, None)
        for c, i in ((c, str(c["id"])) for c in map(ensure_object, ensure_list(e["checks"])))
    ]
    return {k: v for k, v in e.items() if v != [] or k == "checks"}


class Claim:
    """What was found of the commit or PR a decision names that its thread's record doesn't have."""

    def __init__(self, args: Mapping[str, object]) -> None:
        self.args = args  # the call's words, its commit by whole ID and its PR by address once found
        self.why: str | None = None  # what it's refused for, None when the thread may have it
        self.line: logshapes.Event | None = None  # its line for the thread's log
        self.file = ""  # the file of stamps its stamps go to
        self.stamps: list[dict[str, object]] = []
        self.was: str | None = None  # the thread a wrong stamp gave it to
        self.gone: logshapes.Event | None = None  # that thread's line saying it left
        self.changed: tuple[str, str, list[str], bool] | None = None  # what a commit changed (commit_asks.Changed)

    def keep(self) -> None:
        """Write its stamps, with the thread's own lines."""
        if self.stamps:
            append_lines(self.file, self.stamps)

    def tell(self, home: str, tid: str) -> None:
        """Carry a check that passed on these changes to the commit, and tell the thread that had it."""
        import check_runs

        if self.line and self.changed:
            check_runs.carry_passes(home, tid, ensure_text(self.line.get("sha")), self.changed)
        if self.was and self.gone:
            threadlog.note_event(home, self.was, self.gone)
            threadfiles.write_files(home, self.was)


def save(call: str, home: str, sid: str, tid: str, agent: str, args: Mapping[str, object], claim: Claim | None) -> str:
    """Check and save a plan, a started ask, a decision or an approval on a thread, and give the answer.

    save_plan, start_ask, add_decision or approve_plan on thread tid: checked against its log and saved as one line of it
    (a plan on a thread moved in with no work, with its `sized` line first) under one hold of the log's lock, then the
    three files written from it. A decision that names a commit or PR the thread doesn't have claims it first (claim, from claims.look, whose words are args): its line and its stamp are saved with the decision. -> the call's
    answer. Raises Refused, with nothing written, when the call lacks something or its line isn't written."""
    by, words = logshapes.name_agent(agent), said(call, args)
    of = facts(home, sid, tid, args, claim.why if claim else None)
    at = callrefusals.pr_address(args.get("pr")) if call == "add_decision" else None
    if at:  # a PR named by its address: the decision keeps its number, and its address with it
        words.update({"pr": at[0], "url": at[1]})

    def lines(log: int) -> list[dict[str, object]]:
        now = _checked(call, args, log, of)
        if call == "save_plan":  # a moved thread's work, which its old list didn't say, sized with its first plan
            sized = [] if now["work"] else [{"by": by, "kind": "sized", "work": words["work"]}]
            return [*sized, _plan(by, {k: v for k, v in words.items() if k != "work"}, now, log)]
        if call == "start_ask":
            return [{"by": by, "kind": "started", "ask": words["ask"], "sid": sid}]
        if call == "approve_plan":
            plan = now["plan"] or {}  # there: _checked refuses a thread with none
            return [{"by": by, "kind": "approved", "plan": plan["n"], **person_said(home, sid), "sid": sid}]
        decided = {**words, "by": by, "kind": "decision", "id": next(threadrecord.mint_ids(log, "D"))}
        return [{**claim.line}, decided] if claim and claim.line else [decided]

    wrote = put_all(home, tid, lines, then=claim.keep if claim else None)[-1]
    if claim:
        claim.tell(home, tid)
    threadfiles.write_files(home, tid)
    done = str(wrote.get("ask" if call == "start_ask" else "id") or "")  # approve_plan's names nothing
    return ANSWERS[call](record(home, tid), agent, done, tid, home)


def by_number(args: Mapping[str, object]) -> Mapping[str, object]:
    """Give a call's words with the step its list shows named as the ask it is.

    The thread's list numbers each ask's step as the ask is numbered (threadview), so S1 and R1 name one ask."""
    n = logshapes.parse_number(args.get("ask"), "S")
    return args if n is None else {**args, "ask": f"R{n}"}


# ---------- each call's answer: one line, from the record and the agent's name ----------


def asks_saved(ids: list[str], work: object, later: bool) -> str:
    """Answer a saved task with its asks' IDs and the call to make next.

    What save_task answers once its lines are in the log, after the task's name: the IDs its asks have, in a run
    (`R1 to R3`) when they are one, and the call to make next: a question's answers, else each ask's start; for a
    change, with Plan before coding on, the size past which its plan comes first (levers.PLAN_LINES), and for every
    change, with the switch on or off, the standards to pick its plan's from (pick_standards). later: filed for
    later, so its start waits and nothing is picked yet."""
    run = [logshapes.parse_number(i, "R") or 0 for i in ids]
    span = (
        f"{ids[0]} to {ids[-1]}" if len(ids) > 1 and run == list(range(run[0], run[0] + len(run))) else ", ".join(ids)
    )
    import levers, rulebook

    each = "each" if len(ids) > 1 else "it"
    then = f"Answer {each} with add_decision" if work == "question" else f"Call start_ask for {each}"
    picks = work == "change" and not later
    if picks and rulebook.Due().rule("R-plan-first"):
        then += f"; a change past {levers.PLAN_LINES} lines needs save_plan first"
    then = "Call start_ask once this chat takes it up" if later else then
    return f"Ask{'' if len(ids) == 1 else 's'} {span}. {then}." + (pick_standards() if picks else "")


def pick_standards() -> str:
    """List the guide's standards, one line each, once a change is saved.

    The guide's standards, one line each (standards.build_rule_index), said once a change is saved, with Plan before
    coding on or off: the one moment the agent picks the few its plan is built to, so the index costs its tokens once a
    thread, before its code, and is never in a tool's description, which is sent with every request. With the switch off
    nothing is refused: save_plan is still listed and takes the same plan, and its answer gives each one picked whole
    (plan_saved)."""
    import levers, standards

    return (
        f" Before writing code, call save_plan with up to {levers.PLAN_STANDARDS_MAX} of these in its standards, the "
        f"ones this change most needs, best first; its answer gives each one's whole text:\n"
        f"{standards.build_rule_index(standards.guide_rules())}\n\n"
    )


def task_saved(task: str, tid: str, saved: str) -> str:
    """Answer a typed task's save with its thread's ID, its name and what its lines are.

    A typed save_task's answer: its thread's ID, its name, and what its lines are (asks_saved). The ID comes first,
    where no name can stand in for it: the hook after the call reads which thread it saved from it (saved_thread)."""
    return f"Saved `{tid}`: {task}. {saved}"


def saved_thread(answer: str) -> str | None:
    """Read which thread a typed task's answer says it saved, by its ID.

    The thread a typed save_task's answer (task_saved) says it saved, by its ID, or None for any other answer: a
    refusal, or a save_task with no `work` ("Saved the task: …")."""
    import re

    got = re.match(r"Saved `([^`\s]+)`: ", answer)
    return got.group(1) if got else None


def plan_saved(now: records_task.Record, agent: str, _done: str, tid: str, home: str) -> str:
    """Answer a saved plan with its checks, the next call and where the agent's notes go.

    save_plan's answer: its checks by whose they are, each CI check whose job its PR's head doesn't report with the
    names it does (recordchecks.not_reported), the next call, where the agent's own notes go (notes), when the plan
    just saved is due its reader, the sentence that has the chat start it (planread.asked), last, as its next step;
    between them, on lines of their own, each standard it names, whole (picked)."""
    import planread

    by = {w: [c["id"] for c in now["checks"] if c["whose"] == w and c["state"] != "closed"] for w in kinds.CHECK_WHOSE}
    mine = by["agent"]
    said = [f'{", ".join(mine)} (yours to run: add " # SHABASH_CHECK={mine[0]}" after the command)'] if mine else []
    said += [f"{', '.join(by[w])} ({callwords.WHOSE[w]})" for w in kinds.CHECK_WHOSE[1:] if by[w]]
    return (
        "Saved. "
        + (f"Checks {', '.join(said)}. " if said else "")
        + "".join(f"{c['id']}: {recordchecks.not_reported(c)}. " for c in now["checks"] if c["jobs"])
        + "Call start_ask before each ask."
        + notes(agent, tid)
        + picked(now)
        + planread.asked(now, agent, home)
    )


def picked(now: records_task.Record) -> str:
    """Give each standard a saved plan names, whole, for the agent to build to.

    Each standard the plan just saved names, whole (standards.format_rules), for the agent to build to; nothing when it
    names none. Every id is the guide's: save_plan refuses any other (planrefusals.refuse_plan)."""
    import standards

    ids = [str(s) for s in ensure_list(ensure_object(now["plan"]).get("standards"))]
    got = standards.format_rules(ids, standards.guide_rules())
    return f"\n\nThe standards you picked, to build to:\n{got}\n\n" if got else ""


def notes(agent: str, tid: str) -> str:
    """Say where the agent keeps its own notes for the thread's task.

    Where the agent keeps its own notes for the thread's task (threaddocs.NOTES), said at the end of each saved plan:
    the moment it would have written its tasks into the plan, which Shabash writes. An agent that can't write in the
    checklists folder itself (one whose saves include save_checklist: Codex's, Cursor's) is told to save them there.
    Nothing when the thread's list isn't made yet (threadfiles.write_files makes it at the next event)."""
    import standards

    c = listread.by_id(tid)
    if not c:
        return ""
    at = f"`{standards.shorten_shown_path(threaddocs.notes_path(c['path']))}`"
    return (
        f" Thread notes: save_checklist {at}."
        if "save_checklist" in agents.get_profile(agent).saves
        else f" Your thread notes: {at}."
    )


# what save_plan's answer adds where the repo has the plan-approval block (approval_said)
WAIT_FOR_YES = (
    "\n\nBut first this repo waits for the person's yes: show them this plan and end your turn. Save it again on "
    "their notes; once they say yes, call approve_plan."
)


def approval_said(cwd: str) -> str:
    """Return what a saved plan's answer adds where the chat's repo waits for the person's yes to it.

    That is the plan-approval block's rule, R-plan-approved: the plan waits for their yes, how to ask for it and when
    to call approve_plan. "" elsewhere."""
    import repotop

    return WAIT_FOR_YES if repotop.due(cwd).rule("R-plan-approved") else ""


def plan_approved(_now: records_task.Record, _agent: str, _done: str, _tid: str, _home: str) -> str:
    return "Approved. Build it now: call start_ask before each ask."


def ask_started(_now: records_task.Record, _agent: str, done: str, _tid: str, _home: str) -> str:
    return f"Started {done}."


def decision_saved(now: records_task.Record, _agent: str, done: str, _tid: str, _home: str) -> str:
    """Answer a saved decision, with the checks still to run when it named its ask's commit or PR.

    An ask's commit alone doesn't finish it: each agent check of it has to pass, marked, since that commit. So the agent
    is told which while it's on the ask (check_runs.RUN, the line a commit's own note uses). An ask said Not finished is
    told open, with the call to make before more work on it, as only work after that call finishes it."""
    import check_runs

    d = next((d for d in now["decisions"] if d["id"] == done), None)
    if d and d.get("result") == recordlines.NOT_FINISHED:
        return f"Saved {done}. {d['ask']} is open again: call start_ask before more work on it."
    ask = d.get("ask") if d and (d.get("commit") or d.get("pr")) else None
    left = check_runs.to_run(now, ask) if ask else []
    return " ".join([f"Saved {done}.", *(check_runs.RUN.format(check=c) for c in left)])


ANSWERS = {
    "save_plan": plan_saved,
    "start_ask": ask_started,
    "add_decision": decision_saved,
    "approve_plan": plan_approved,
}
